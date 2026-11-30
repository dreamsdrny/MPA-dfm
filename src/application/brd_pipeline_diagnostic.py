"""Packaged seven-stage acceptance. Export producers are simulated, not CAD."""
import json
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch


def _exports(command, work, timeout, environment=None):
    from src.application.brd_auto_fixture import simulated_nc
    if Path(command[0]).name == "brd2odb.exe":
        from src.application.source_bundle_fixture import create_source_bundle_fixture
        create_source_bundle_fixture(work)
    elif Path(command[0]).name == "ncroute.exe":
        (work/"route.rou").write_text("M48\nMETRIC\nT01C.3\n%\nG90\nT01\nX5.0Y5.0G85X6.0Y5.0\nM30\n", encoding="ascii")
        (work/"ncroute.log").write_text("FORMAT 3.5\nOUTPUT-UNITS METRIC\nENHANCED_EXCELLON YES\nMACHINE-OFFSET x:0.00000 y:0.00000\n", encoding="ascii")
    else:
        return simulated_nc(command, work, timeout, environment)
    return 0, "Synthetic exporter only; no native CAD executed"


def check_brd_pipeline(output):
    from src.application.brd_auto_fixture import create_fixture, simulated_artwork
    from src.application.brd_pipeline import run_brd_pipeline
    from src.application.contracts import PCBAnalysisRequest
    from src.application.reports import export_report
    from src.application.smt_bom import inspect_bom, compare_bom
    from src.brd_input import content_sha256, brd_signature
    root = Path(mkdtemp(prefix="brd_seven_stages_", dir=Path(output).resolve().parent))
    cases = []
    for kind in ("rigid", "flex"):
        folder = root/kind
        board, editor = create_fixture(folder)
        (folder/"brd2odb.exe").write_bytes(b"SYNTHETIC TOOL PLACEHOLDER, NOT EXECUTABLE")
        extraction = folder/"extraction"
        extraction.mkdir()
        native = dict(status="extracted", directory=str(extraction), unit="mm", components_complete=True,
            source_brd=str(board), source_brd_sha256=content_sha256(board),
            components=[dict(refdes="R1", footprint="CHIP", part_number="A", side="TOP",dnp=False,x_mm=0,y_mm=0,rotation=0),
                        dict(refdes="R2", footprint="CHIP", part_number="A", side="TOP",dnp=False,x_mm=1.143,y_mm=0,rotation=0)],
            updates=dict(layer_count=2, layers=["TOP","BOTTOM"]), warnings=[])
        bom = folder/"bom.csv"
        bom.write_text("refdes,quantity,part_number,footprint,side,dnp\nR1-R2,2,A,CHIP,TOP,false\n", encoding="utf-8")
        for with_bom in (False, True):
            stages = []
            request = PCBAnalysisRequest(str(board),dict(_brd_signature=brd_signature(board),_brd_sha256=content_sha256(board)),
                board_type=kind, native_data=native, bom_path=str(bom) if with_bom else "", editor_path=str(editor),
                odb_exporter=str(folder/"brd2odb.exe"), output_dir=str(folder/"runs"), allow_partial_sources=True)
            with patch("src.gerber_export.export_brd_gerbers", side_effect=simulated_artwork), \
                    patch("src.manufacturing_export._run", side_effect=_exports):
                result = run_brd_pipeline(request, progress=stages.append)
            assert stages.index("design_checks") < stages.index("gerber") < stages.index("export_consistency")
            assert len(result["workflow_stages"]) == 7
            assert all(r["status"] == "exported" for r in result["manufacturing_export"]["stages"].values())
            if with_bom:
                assert result["bom_analysis"]["matched"] == 2
                assert stages.index("bom_checks") < stages.index("gerber")
            else:
                assert result["bom_optional"] and "bom_analysis" not in result
            assert not result["releasable"]
            report = folder/("with_bom.xlsx" if with_bom else "without_bom.xlsx")
            export_report("pcb", report, pcb=result)
            from openpyxl import load_workbook
            wb = load_workbook(report, read_only=True)
            assert {"BRD七阶段流程", "同源导出一致性"} <= set(wb.sheetnames)
            wb.close()
            cases.append(dict(board_type=kind, bom_imported=with_bom, stages=stages,
                native_exports_simulated=True, all_four_export_stages=True, report=str(report), releasable=False))
        bad = folder/"bom_defects.csv"
        bad.write_text("refdes,quantity,part_number,footprint,side,dnp,object_role\nR1,1,A,CHIP,TOP,false,\nR1,1,B,CHIP,TOP,false,\nR2,3,A,CHIP,TOP,false,\nMECH1,1,,,,false,mechanical\nMARK1,1,,,,false,fiducial\nDNP1,1,,,,true,\n", encoding="utf-8")
        design = dict(_input_brd=str(board),_brd_sha256=content_sha256(board),_native_payload=native)
        audit = compare_bom(inspect_bom(bad), design)
        assert audit["duplicate_bom_refdes"] == ["R1"]
        assert any(f["rule"] == "BOM 数量与展开位号" and f["status"] == "fail" for f in audit["findings"])
        assert not any(f["status"] == "fail" and f["refdes"] in ("MECH1","MARK1","DNP1") for f in audit["findings"])
        (folder/"bom_defects_result.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    return dict(valid=True, synthetic=True, real_customer_board_tested=False, real_cad_executed=False,
        example_directory=str(root), cases=cases, bom_quantity_duplicate_classification=True)
