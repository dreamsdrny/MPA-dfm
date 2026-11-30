"""Independent ODB/Gerber and simultaneous BOM checks keep uncertainty explicit."""
from unittest.mock import patch

import pytest

from src.application.gerber_analysis import GerberAnalysisRequest, import_gerber
from src.application.source_bundle import import_odb, run_independent
from src.application.reports import export_report
from tools.test_pcb_object_checks import odb_job
from tools.test_gerber_standalone import films


def test_odb_only_real_parser_analysis_report_and_changed_source(tmp_path):
    odb = tmp_path / "board.zip"
    odb_job(odb)
    info = import_odb(odb)
    request = GerberAnalysisRequest(str(odb), tuple(info["input_fingerprints"]), {})
    result = run_independent(request, kind="odb", odb_step=info["selected_step"])
    assert result["analysis_mode"] == "odb_only" and result["geometry_executed"]
    assert result["odb_object_result"]["object_counts"]["verified_pads"] == 2
    assert result["problem_locations"] and not result["releasable"]
    assert not any(row.get("command") for row in result["problem_locations"])
    export_report("pcb", tmp_path / "report.xlsx", pcb=result)
    odb.write_bytes(odb.read_bytes() + b"changed")
    with pytest.raises(ValueError):
        export_report("pcb", tmp_path / "stale.xlsx", pcb=result)


def test_gerber_odb_bom_all_contribute_without_cross_file_alignment(tmp_path):
    gerber = tmp_path / "films"
    films(gerber)
    odb = tmp_path / "board.zip"
    odb_job(odb)
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number,footprint,side,dnp\nR1,PN1,WRONG,BOTTOM,false\nR2,PN2,CHIP,TOP,false\n", encoding="utf-8")
    info = import_gerber(gerber)
    result = run_independent(GerberAnalysisRequest(str(gerber), tuple(info["input_fingerprints"]), {"layer_count": 2, "copper_um": 35}),
                             odb_path=str(odb), bom_path=str(bom))
    assert result["analysis_mode"] == "gerber_odb"
    assert {row.get("source") for row in result["items"]} >= {"BOM", "ODB++", "Gerber"}
    assert result["bom_analysis"]["brd_total"] == 0  # ODB++ is never the BRD component authority
    assert result["bom_analysis"]["matched"] == 0
    assert all(r["status"] == "review" for r in result["bom_findings"])
    assert any("版本" in r for r in result["release_blockers"])
    assert not result["releasable"]
    assert any(r["rule"] == "object_pad_spacing" for r in result["geometry_coverage"])
    export_report("pcb", tmp_path / "all.xlsx", pcb=result)
    from openpyxl import load_workbook
    wb = load_workbook(tmp_path / "all.xlsx")
    assert {"BOM与BRD器件核对", "BOM核对问题"} <= set(wb.sheetnames)
    wb.close()


def test_gerber_with_bom_and_no_cad_is_review_not_identity_pass(tmp_path):
    folder = tmp_path / "films"
    films(folder)
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number,footprint,side,dnp\nR1,A,0402,TOP,false\n", encoding="utf-8")
    info = import_gerber(folder)
    result = run_independent(GerberAnalysisRequest(str(folder), tuple(info["input_fingerprints"])), bom_path=str(bom))
    assert result["bom_analysis"]["cad_total"] == 0
    assert result["bom_analysis"]["matched"] == 0
    assert all(r["status"] == "review" for r in result["bom_findings"])
    assert not result["releasable"]


def test_brd_external_both_sources_and_hashes_are_used(tmp_path):
    from src.application.pcb_workflow import run_pcb_analysis
    from src.application.contracts import PCBAnalysisRequest
    from src.brd_input import brd_signature
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic board contract")
    gerber = tmp_path / "films"
    films(gerber)
    odb = tmp_path / "board.zip"
    odb_job(odb)
    req = PCBAnalysisRequest(str(board), {"layer_count": 2, "copper_um": 35, "_brd_signature": brd_signature(board)},
        gerber_dir=str(gerber), odb_path=str(odb), auto_gerber=False, auto_manufacturing=False, extract_native=False)
    result = run_pcb_analysis(req)
    assert result["analysis_mode"] == "external_gerber_odb"
    assert {r["path"] for r in result["input_fingerprints"]} >= {str(odb.resolve()), str(gerber.resolve())}
    assert result["odb_object_result"] and result["gerber_copper_layer_checks"]
    assert not result["releasable"]


def test_brd_partial_no_native_geometry_cannot_release(tmp_path):
    from src.application.manufacturing_workflow import analyze_brd_manufacturing
    from tools.test_manufacturing_pipeline import native_fixture
    board, _ = native_fixture(tmp_path)
    with patch("src.gerber_export.export_brd_gerbers", side_effect=ValueError("missing exporter")), \
            patch("src.manufacturing_export.discover_editor", return_value=""), \
            patch("src.manufacturing_export.discover_odb_exporter", return_value=""):
        result = analyze_brd_manufacturing(board, {"copper_um": 35}, out_dir=str(tmp_path / "out"), allow_partial_sources=True)
    assert result["geometry_executed"] is False
    assert not result["releasable"] and result["release_blockers"]
    assert any(r["rule"] == "manufacturing_geometry_unavailable" for r in result["geometry_coverage"])


def test_brd_inventory_remains_authoritative_and_odb_bom_is_not_checked(tmp_path):
    from src.application.source_bundle import attach_bom
    from src.dfm_engine import analyze_design
    odb = tmp_path / "job.zip"
    odb_job(odb)
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number,footprint,side,dnp\nR1,A,0402,TOP,false\n", encoding="utf-8")
    from tools.brd_bom_fixtures import bound_design
    design = bound_design(tmp_path, [dict(refdes="R1", footprint="0402", side="TOP", part_number="A")])
    result = attach_bom(analyze_design({}), str(bom), design, odb_path=str(odb))
    assert result["bom_analysis"]["cad_total"] == 1
    assert result["bom_analysis"]["matched"] == 0  # CAD DNP missing: identity exists, full attributes not verified
    assert result["bom_analysis"]["rows"][0]["field_states"]["dnp"] == "missing"
    assert "bom_odb_analysis" not in result
    assert not any(r["rule"].startswith("ODB++") for r in result["bom_findings"])


def test_multi_source_view_never_overlays_other_source_coordinates(tmp_path):
    from src.application.geometry_view import result_view
    gerber = tmp_path / "films"
    films(gerber)
    odb = tmp_path / "job.zip"
    odb_job(odb)
    info = import_gerber(gerber)
    result = run_independent(GerberAnalysisRequest(str(gerber), tuple(info["input_fingerprints"]), {"layer_count": 2, "copper_um": 35}), odb_path=str(odb))
    odb_id = result["primary_odb_source_id"]
    gerber_id = result["primary_gerber_source_id"]
    result["problem_locations"] = [dict(item="ODB_ONLY", x_mm=1, y_mm=2, source=str(odb)+"/steps/pcb/top", source_id=odb_id, coordinate_frame_id=odb_id),
                                    dict(item="GERBER_ONLY", x_mm=3, y_mm=4, source=str(gerber)+"/board.gtl", source_id=gerber_id, coordinate_frame_id=gerber_id)]
    for kind, expected in (("gerber", "GERBER_ONLY"), ("odb", "ODB_ONLY")):
        view = result_view(result, kind)
        assert [r["label"] for r in view["model"]["issues"]] == [expected]


def test_brd_plus_gerber_archive_remains_read_only_and_reportable(tmp_path):
    import zipfile
    from src.application.pcb_workflow import run_pcb_analysis
    from src.application.contracts import PCBAnalysisRequest
    from src.brd_input import brd_signature
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic contract")
    folder = tmp_path / "films"
    films(folder)
    archive = tmp_path / "films.zip"
    with zipfile.ZipFile(archive, "x") as z:
        for p in folder.iterdir():
            z.write(p, p.name)
    req = PCBAnalysisRequest(str(board), {"_brd_signature": brd_signature(board), "layer_count": 2, "copper_um": 35},
        gerber_dir=str(archive), auto_gerber=False, auto_manufacturing=False, extract_native=False)
    result = run_pcb_analysis(req)
    assert result["geometry_executed"] and not result["releasable"]
    export_report("pcb", tmp_path / "archive_report.xlsx", pcb=result)
