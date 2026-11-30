"""Seven-stage BRD-led workflow, optional BOM and honest export comparison."""
from copy import deepcopy
from unittest.mock import patch

import pytest
from shapely.geometry import box

from src.application.smt_bom import inspect_bom, compare_bom
from src.application.brd_pipeline import run_brd_pipeline
from src.application.contracts import PCBAnalysisRequest
from src.brd_input import content_sha256, brd_signature
from src.domain.export_consistency import compare_export_snapshot
from tools.brd_bom_fixtures import bound_design
from tools.test_manufacturing_pipeline import native_fixture, fake_run, fake_gerber


def test_bom_audit_expands_ranges_and_reports_quantity_duplicates_without_discard(tmp_path):
    bom = tmp_path/"bom.csv"
    bom.write_text('refdes,quantity,part_number,footprint,side,dnp\nR1-R3,3,A,0402,TOP,false\nR2,1,B,0402,TOP,false\nR4 R5,1,A,0402,TOP,false\n')
    doc = inspect_bom(bom)
    assert [r["refdes"] for r in doc["rows"]] == ["R1","R2","R3","R4","R5"]
    design = bound_design(tmp_path, [dict(refdes="R"+str(i), part_number="A", footprint="0402", side="TOP", dnp=False) for i in range(1,6)])
    r = compare_bom(doc, design)
    assert r["duplicate_bom_refdes"] == ["R2"]
    assert r["duplicate_bom_records"][0]["part_number"] == "B"
    assert any(f["rule"] == "BOM 数量与展开位号" and f["status"] == "fail" for f in r["findings"])
    assert r["matched"] == 2  # R1/R3 only; duplicate and quantity-conflicted rows cannot match


@pytest.mark.parametrize("role", ["mechanical","fiducial","dnp"])
def test_missing_special_bom_object_is_classified_review_not_layout_error(tmp_path, role):
    bom = tmp_path/"bom.csv"
    bom.write_text('refdes,object_role,dnp\nX1,'+role+','+('true' if role == 'dnp' else 'false')+'\n')
    r = compare_bom(inspect_bom(bom), bound_design(tmp_path, [dict(refdes="R1")]))
    assert r["rows"][0]["object_role"] == role
    assert not any(f["status"] == "fail" for f in r["findings"])
    assert r["matched"] == 0


def test_bom_invalid_quantity_and_non_finite_quantity_stay_reportable(tmp_path):
    bom = tmp_path/"bom.csv"
    bom.write_text('refdes,quantity\nR1,nan\nR2,-1\nR3,hello\n')
    doc = inspect_bom(bom)
    assert all(r["status"] == "invalid" for r in doc["stats"]["quantity_checks"])


def test_optional_bom_absent_runs_same_pipeline_and_design_checks_precede_export(tmp_path):
    board, editor = native_fixture(tmp_path)
    digest = content_sha256(board)
    native = dict(status="partial", source_brd_sha256=digest, source_brd=str(board), components_complete=True,
        components=[dict(refdes="R1", footprint="0402", side="TOP", part_number="A", dnp=False,x_mm=5,y_mm=5,rotation=0)],
        directory=str(tmp_path/"extract"), unit="mm", updates=dict(layer_count=2), warnings=[])
    (tmp_path/"extract").mkdir()
    stages=[]
    request = PCBAnalysisRequest(str(board),dict(_brd_sha256=digest,_brd_signature=brd_signature(board),layer_count=2), native_data=native,
        output_dir=str(tmp_path/"out"),editor_path=str(editor),odb_exporter=str(tmp_path/"brd2odb.exe"),allow_partial_sources=True)
    with patch("src.gerber_export.export_brd_gerbers",side_effect=fake_gerber), patch("src.manufacturing_export._run",side_effect=fake_run):
        r = run_brd_pipeline(request,progress=stages.append)
    assert stages.index("design_checks") < stages.index("gerber") < stages.index("export_consistency")
    assert len(r["workflow_stages"]) == 7 and r["bom_optional"]
    assert "bom_analysis" not in r
    assert r["design_snapshot"]["brd_sha256"] == digest
    assert r["export_consistency"]["status"] in ("review", "fail") and not r["releasable"]  # synthetic ODB deliberately differs


@pytest.mark.parametrize("board_type", ["rigid","flex"])
def test_bom_checks_happen_before_export_and_final_report_preserves_seven_stages(tmp_path, board_type):
    board, editor = native_fixture(tmp_path)
    native = dict(status="extracted", source_brd_sha256=content_sha256(board), source_brd=str(board), components_complete=True,
        components=[dict(refdes="R1", footprint="0402", side="TOP", part_number="A", dnp=False,x_mm=5,y_mm=5,rotation=0)],
        directory=str(tmp_path/"extract"), unit="mm", updates=dict(layer_count=2), warnings=[])
    (tmp_path/"extract").mkdir()
    bom=tmp_path/"bom.csv";bom.write_text('refdes,quantity,part_number,footprint,side,dnp\nR1,1,A,0402,TOP,false\n')
    request=PCBAnalysisRequest(str(board),dict(_brd_sha256=content_sha256(board),_brd_signature=brd_signature(board)),native_data=native,bom_path=str(bom),board_type=board_type,
        editor_path=str(editor),odb_exporter=str(tmp_path/"brd2odb.exe"),output_dir=str(tmp_path/"out"),allow_partial_sources=True)
    stages=[]
    with patch("src.gerber_export.export_brd_gerbers",side_effect=fake_gerber),patch("src.manufacturing_export._run",side_effect=fake_run):
        r=run_brd_pipeline(request,progress=stages.append)
    assert stages.index("bom_checks") < stages.index("gerber")
    assert r["bom_analysis"]["matched"] == 1 and not r["bom_optional"]
    from src.application.reports import export_report
    export_report("pcb",tmp_path/"report.xlsx",pcb=r)
    from openpyxl import load_workbook
    wb=load_workbook(tmp_path/"report.xlsx",read_only=True)
    assert {"BRD七阶段流程","同源导出一致性","BOM数量与重复"} <= set(wb.sheetnames)
    assert wb["BRD七阶段流程"].max_row == 8
    wb.close()


def test_brd_or_bom_mutation_during_run_rejects_results(tmp_path):
    board=tmp_path/"board.brd";board.write_bytes(b"synthetic")
    bom=tmp_path/"bom.csv";bom.write_text('refdes\nR1\n')
    req=PCBAnalysisRequest(str(board),dict(_brd_signature=brd_signature(board)),bom_path=str(bom),output_dir=str(tmp_path/"out"))
    def change(*_):
        bom.write_text('refdes\nR2\n')
        return dict(source_brd_sha256=content_sha256(board))
    with patch("src.application.brd_extraction.prepare_brd_data",side_effect=change),pytest.raises(ValueError,match="变化"):
        run_brd_pipeline(req)


def export_snapshot():
    return dict(stages={k:dict(status="exported") for k in ("gerber","drill","route","odb")},manifest_path="synthetic",
        odb=dict(copper_layer_count=2,component_complete=True,components=[dict(refdes="R1",side="TOP",part_number="A",x_mm=2,y_mm=3)],copper={1:box(0,0,2,2).wkb_hex}),
        gerber_copper={1:box(0,0,2,2).wkb_hex},alignment_confirmed=True)


def test_same_brd_export_identity_and_explicit_aligned_copper_detect_real_differences():
    native=dict(components_complete=True,components=[dict(refdes="R1",side="TOP",part_number="A",x_mm=2,y_mm=3)])
    snap=export_snapshot()
    r=compare_export_snapshot(native,dict(layer_count=2),snap)
    assert not any(c["status"] == "fail" for c in r["checks"])
    bad=deepcopy(snap);bad["odb"]["components"][0]["side"]="BOTTOM";bad["odb"]["copper"][1]=box(5,5,7,7).wkb_hex
    r=compare_export_snapshot(native,dict(layer_count=2),bad)
    assert any(c["check_key"] == "brd_odb_side" and c["status"] == "fail" for c in r["checks"])
    assert any(c["check_key"] == "gerber_odb_copper" and c["status"] == "fail" for c in r["checks"])
    assert not r["full_board_complete"]


def test_unaligned_export_never_compares_space_or_claims_full_consistency():
    snap=export_snapshot();snap["alignment_confirmed"]=False
    r=compare_export_snapshot(dict(components=[dict(refdes="R1",side="TOP",part_number="A")]),dict(layer_count=2),snap)
    assert not any(c["check_key"] == "brd_odb_origin" and c["status"] == "pass" for c in r["checks"])
    assert any(c["check_key"] == "gerber_odb_copper" and c["status"] == "review" for c in r["checks"])


def test_packaged_seven_stage_diagnostic_contract(tmp_path):
    from src.application.brd_pipeline_diagnostic import check_brd_pipeline
    assert check_brd_pipeline(tmp_path/"result.json")["valid"]


def test_native_duplicate_refdes_is_retained_for_reconciliation(tmp_path):
    from src.adapters.extracta import parse_components
    path=tmp_path/"components.out"
    from tools.test_extracta import view_file
    view_file(path,"components",[dict(REFDES=r,SYM_X="1",SYM_Y="2",SYM_ROTATE="0",SYM_MIRROR="NO",SYM_TYPE="PACKAGE",SYM_NAME="CHIP") for r in ("R1","r1")])
    result=parse_components(path)
    assert len(result["objects"]) == 2 and not result["complete"]
    assert any("重复" in row for row in result["warnings"])


def test_special_objects_attribute_difference_not_a_layout_failure(tmp_path):
    p=tmp_path/"bom.csv"
    p.write_text('refdes,quantity,part_number,footprint,side,dnp,object_role\nM1,1,MECH,BODY,TOP,false,mechanical\n')
    design=bound_design(tmp_path,[dict(refdes="M1",part_number="OTHER",footprint="OTHER",side="BOTTOM",dnp=False,object_role="mechanical")])
    r=compare_bom(inspect_bom(p),design)
    assert r["matched"] == 0 and not any(f["status"] == "fail" for f in r["findings"])


def test_xlsx_quantity_and_duplicate_evidence_preserved(tmp_path):
    from openpyxl import Workbook
    p=tmp_path/"bom.xlsx"
    wb=Workbook();ws=wb.active
    ws.append(["位号","数量","料号"])
    ws.append(["R1~3",2,"A"]);ws.append(["R2",1,"B"])
    wb.save(p);wb.close()
    doc=inspect_bom(p)
    assert len(doc["rows"]) == 3
    assert doc["stats"]["duplicate_refdes"] == ["R2"]
    assert doc["stats"]["quantity_checks"][0]["status"] == "conflict"


@pytest.mark.parametrize("value",["R3-R1", "R1-C3", "R1-R20000"])
def test_ambiguous_or_excessive_ref_range_is_not_guessed(tmp_path,value):
    p=tmp_path/"bom.csv";p.write_text('refdes,quantity\n'+value+',3\n')
    with pytest.raises(ValueError):
        inspect_bom(p)


def test_same_prefix_does_not_classify_mechanical_or_mark_automatically(tmp_path):
    p=tmp_path/"bom.csv";p.write_text('refdes,quantity,dnp\nMARK1,1,false\n')
    r=compare_bom(inspect_bom(p),bound_design(tmp_path,[dict(refdes="R1")]))
    assert r["rows"][0]["object_role"] == "component"
    assert any(f["status"] == "fail" and f["refdes"] == "MARK1" for f in r["findings"])


def test_export_stage_with_wrong_brd_hash_or_unrecorded_file_rejected(tmp_path):
    from src.manufacturing_export import export_brd_manufacturing, verify_export_manifest
    board,editor=native_fixture(tmp_path)
    with patch("src.gerber_export.export_brd_gerbers",side_effect=fake_gerber),patch("src.manufacturing_export._run",side_effect=fake_run):
        manifest=export_brd_manufacturing(board,tmp_path/"out",str(editor),str(tmp_path/"brd2odb.exe"))
    bad=deepcopy(manifest);bad["stages"]["odb"]["source_brd_sha256"]="wrong"
    with pytest.raises(ValueError,match="哈希不一致"):
        verify_export_manifest(bad)
    bad=deepcopy(manifest);bad["stages"]["drill"]["files"].append(str(tmp_path/"older.drl"))
    with pytest.raises(ValueError,match="未纳入"):
        verify_export_manifest(bad)


def test_conflicting_brd_properties_never_reset_to_later_value_in_export_comparison(tmp_path):
    from src.application.export_consistency import reconcile_native_exports
    from src.manufacturing_export import export_brd_manufacturing
    board,editor=native_fixture(tmp_path)
    with patch("src.gerber_export.export_brd_gerbers",side_effect=fake_gerber),patch("src.manufacturing_export._run",side_effect=fake_run):
        manifest=export_brd_manufacturing(board,tmp_path/"out",str(editor),str(tmp_path/"brd2odb.exe"))
    native=dict(source_brd_sha256=manifest["brd_sha256"],components_complete=True,
        components=[dict(refdes="R1",side="TOP",part_number="A")],
        objects=dict(properties=[dict(refdes="R1",part_number=v) for v in ("B","A")]))
    r=reconcile_native_exports(manifest,dict(layer_count=2),native)
    assert any(row["check_key"] == "export_parse" and "冲突" in row["note"] for row in r["checks"])
    assert any(row["check_key"] == "brd_odb_part_number" and row["status"] == "review" for row in r["checks"])


def test_bom_missing_declared_quantity_is_not_full_match(tmp_path):
    p=tmp_path/"bom.csv";p.write_text('refdes,quantity,part_number,footprint,side,dnp\nR1,,A,0402,TOP,false\n')
    design=bound_design(tmp_path,[dict(refdes="R1",part_number="A",footprint="0402",side="TOP",dnp=False)])
    r=compare_bom(inspect_bom(p),design)
    assert r["matched"] == 0
    assert any("数量列为空" in f["reason"] for f in r["findings"])
