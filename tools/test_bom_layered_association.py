"""Regression for sparse engineering BOMs, not a physical-library approval."""
from copy import deepcopy
from unittest.mock import patch

import pytest

from src.adapters.bom_reader import read_bom
from src.application.smt_bom import compare_bom, inspect_bom
from src.domain.bom_association import associate_material
from tools.brd_bom_fixtures import bound_design


def sparse_bom(tmp_path):
    from openpyxl import Workbook
    path=tmp_path/"engineering.xlsx"
    w=Workbook();s=w.active
    s.append(["Item","IPN","MPN","Manufacturer","Quantity","Value","Reference","Description"])
    s.append([1,"E-1","CONN-D","Vendor",1,"CONN-D","J1","Connector,30POS"])
    s.append([2,"E-2",2049280501,"Molex",1,"204928-0501","J2","Connector,50POS"])
    s.append([3,"PASTE",None,None,.25,None,"PASTE1","Lead-free Solder Paste Type 4"])
    s.append([4,"ASSY",None,None,None,None,None,"PCBA,Assembly"])
    s.append([5,"BOARD",None,None,1,None,"PCB1","PCB,Board"])
    s.append([6,"SCHEM",None,None,1,None,"SCH1","SCH,Drawing"])
    s.append([7,"DWG",None,None,1,None,"DWG1","ASSY DWG,Drawing"])
    w.save(path);w.close()
    return path


def test_sparse_bom_links_two_instances_and_five_nonplacement_records(tmp_path):
    path=sparse_bom(tmp_path);original=path.read_bytes()
    bom=inspect_bom(path)
    native=[dict(refdes="J1",footprint="CONN-C",side="BOTTOM",x_mm=-1,y_mm=0),
            dict(refdes="J2",footprint="MOLEX_204928-0501",side="TOP",x_mm=2,y_mm=3)]
    design=bound_design(tmp_path,native,objects=dict(properties=[dict(refdes="J1",value="CONN-D")]))
    before=deepcopy(design)
    with patch("src.adapters.gerber_analysis.analyze_gerbers",side_effect=AssertionError("Gerber must not run")):
        result=compare_bom(bom,design)
    assert result["placement_total"]==result["refdes_matched"]==result["matched"]==2
    assert result["nonplacement_total"]==5 and len(result["rows"])==7
    assert not result["findings"] and not bom["warnings"]
    j1=result["rows"][0]
    assert j1["x_mm"]==-1 and j1["y_mm"]==0 and j1["footprint"]=="CONN-C"
    assert j1["verification"]["material"]=="unverified" and j1["verification"]["assembly"]=="missing"
    assert j1["material"]["value_candidate"]["status"]=="text_equal"
    assert not j1["material"]["value_candidate"]["approved"]
    assert all(r["x_mm"] is None and r["location_status"]=="无板上位置，不适用" for r in result["rows"] if r["status"]=="not_applicable")
    graph=result["association_graph"]
    assert len(graph["instances"])==len(graph["cad_models"])==2 and len(graph["materials"])==7
    assert not graph["library_models"] and result["physical_verified"]==0
    assert design==before and path.read_bytes()==original


@pytest.mark.parametrize("field,left,right",[("part_number","P1","P2"),("footprint","A","B"),("side","TOP","BOTTOM"),
    ("manufacturer_part_number","ABC-1","ABC1"),("customer_part_number","C1","C2")])
def test_explicit_conflicts_still_fail_without_geometry(tmp_path,field,left,right):
    bom=dict(rows=[dict(refdes="R1",**{field:left})],input_fingerprints=[dict(path="bom.csv",sha256="x")])
    result=compare_bom(bom,bound_design(tmp_path,[dict(refdes="R1",x_mm=0,y_mm=0,**{field:right})]))
    assert result["rows"][0]["status"]=="conflict"
    assert result["rows"][0]["refdes_status"]=="associated"
    assert any(f["status"]=="fail" for f in result["findings"])


def test_typed_identifiers_placeholders_and_dnp_remain_unverified():
    r=associate_material(dict(refdes="U1",part_number="IPN",manufacturer_part_number="MPN"),
                         dict(refdes="U1",part_name="???",value="MPN",footprint="QFN",dnp=False,dnp_explicit=False))
    assert r["verification"]["material"]=="unverified"
    assert r["verification"]["assembly"]=="missing"
    assert r["physical_model"]["compatibility"]=="unverified"
    assert not r["conflicts"]
    assert associate_material(dict(part_number="ABC"),dict(manufacturer_part_number="ABC"))["verification"]["material"]=="unverified"
    assert associate_material(dict(dnp=True,dnp_explicit=True),dict(dnp=False,dnp_explicit=True))["conflicts"]


def test_empty_refdes_component_warns_but_assembly_record_is_preserved(tmp_path):
    p=tmp_path/"bom.csv";p.write_text("refdes,description,part_number\n,PCBA:Assembly,A\n,Connector,B\nR1,Resistor,C\n")
    b=read_bom(p,strict="audit")
    assert len(b["nonplacement_rows"])==1 and len(b["warnings"])==1
    assert "3" in b["warnings"][0]


def test_bom_location_is_identity_scoped_and_no_gerber_fallback():
    from src.pick import locate_failures
    result=dict(items=[dict(field="bom_consistency",status="fail",refdes="J1"),dict(field="bom_consistency",status="fail",refdes="J2"),
                      dict(field="bom_consistency",status="warn_limit",refdes="PCB1")],
                bom_analysis=dict(rows=[dict(refdes="J1",x_mm=0,y_mm=0),dict(refdes="J2",x_mm=10,y_mm=20),
                                        dict(refdes="PCB1",placement_applicable=False)]))
    rows=locate_failures(result,{})
    assert rows[0]["coords"][0]["x_mm"]==0 and rows[1]["coords"][0]["x_mm"]==10
    assert rows[2]["note"]=="无板上位置，不适用" and not rows[2]["coords"]


def test_odb_bom_retains_coords_and_only_reports_actual_problems(tmp_path):
    from src.application.pcb_materials import _bom_manufacturing
    from src.infrastructure.snapshots import capture_sources
    bom=inspect_bom(sparse_bom(tmp_path))
    source=tmp_path/"job.zip";source.write_bytes(b"inventory fixture only")
    imported=dict(kind="odb",source=str(source),sources=capture_sources([source]),data=dict(component_complete=True,selected_step="pcb",
        component_records=[dict(refdes="J1",package="CONN",side="TOP",x_mm=0,y_mm=0),dict(refdes="J2",package="M",side="BOTTOM",x_mm=1,y_mm=2)]))
    result={};_bom_manufacturing(result,bom,imported)
    analysis=result["manufacturing_bom_analysis"]
    assert analysis["refdes_matched"]==2 and analysis["nonplacement_total"]==5
    assert not analysis["findings"] and not result.get("issues")
    j1=next(r for r in analysis["rows"] if r["refdes"]=="J1")
    assert j1["x_mm"]==0 and j1["comparison_source"]==str(source)
    imported["data"]["component_records"][0]["part_number"]="WRONG"
    result={};_bom_manufacturing(result,bom,imported)
    assert any(r["status"]=="fail" for r in result["items"])
    assert result["problem_locations"][0]["x_mm"]==0


def test_report_keeps_nonplacement_and_separate_verification(tmp_path):
    from openpyxl import load_workbook
    from src.adapters.bom_association_report import append_bom_associations
    from openpyxl import Workbook
    bom=inspect_bom(sparse_bom(tmp_path))
    result=compare_bom(bom,bound_design(tmp_path,[dict(refdes="J1"),dict(refdes="J2")]))
    wb=Workbook();append_bom_associations(wb,dict(bom_analysis=result))
    p=tmp_path/"report.xlsx";wb.save(p);wb.close()
    wb=load_workbook(p);ws=wb["BOM分层关联"]
    assert ws.max_row==8
    assert sum(ws.cell(i,8).value=="not_applicable" for i in range(2,9))==5
    assert "unverified" in ws.cell(2,12).value
    wb.close()


def test_native_origin_only_view_does_not_require_cam():
    from src.application.native_board_view import native_board_model
    model=native_board_model(dict(input_brd="board.brd",native_extraction=dict(components=[dict(refdes="J1",x_mm=0,y_mm=0)])))
    from src.application.source_identity import geometry_identity
    assert model["source"]=="board.brd" and model["coordinate_frame_id"]==geometry_identity("board.brd","brd")
    assert "非本体" in model["layers"][0]["name"]


def test_odb_inventory_never_parses_cam_geometry(tmp_path):
    from tools.test_pcb_object_checks import odb_job
    from src.adapters.odb_reader import read_odb_inventory
    path=tmp_path/"job.zip";odb_job(path)
    with patch("src.design_inputs.odb_features.parse_features",side_effect=AssertionError("CAM geometry forbidden")):
        data=read_odb_inventory(path)
    assert len(data["component_records"])==2 and data["films"]==[]
    assert data["render_scope"]=="component_inventory_only"


def test_bom_diagnostic_contract():
    from src.application.bom_link_diagnostic import check_bom_links
    assert check_bom_links()["valid"]


def test_joint_graph_does_not_reintroduce_optional_column_issues():
    from src.domain.pcb_joint import analyze_joint
    sources=[dict(id="brd",kind="brd",path="b.brd",data=dict(components=[dict(refdes="J1",footprint="CONN",side="TOP")],components_complete=True)),
             dict(id="bom",kind="bom",path="bom.csv",data=dict(rows=[dict(refdes="J1",part_number="IPN"),dict(refdes="PCB1",description="PCB,Board")]))]
    result=analyze_joint(sources)
    assert not any(r["status"]=="review" and r["rule"]=="joint_component_unknown_attributes" for r in result["checks"])
    assert not any(r.get("scope")=="PCB1" for r in result["checks"])
    obj=next(r for r in result["object_mappings"] if r["key"]=="PCB1")
    assert obj["status"]=="not_applicable" and obj["location_status"]=="无板上位置，不适用"
    obj=next(r for r in result["object_mappings"] if r["key"]=="J1")
    assert obj["status"]=="mapped" and obj["unverified_attributes"]


def test_qt_bom_location_selects_only_own_source_and_exempts_documents():
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    app=QApplication.instance() or QApplication([])
    w=QtWorkbench()
    try:
        w.result=dict(input_brd="board.brd")
        own=dict(source="board.brd",layers=[],issues=[],coordinate_frame_id="native-brd")
        other=dict(source="unrelated.zip",layers=[],issues=[],coordinate_frame_id="other")
        w.view_models=[dict(label="other",model=other),dict(label="native",model=own)]
        w.view_source.addItems(["other","native"])
        w.bom_check_model.replace([dict(refdes="J1",x_mm=0,y_mm=1),dict(refdes="PCB1",placement_applicable=False)])
        with patch.object(w,"_verified_focus") as focus:
            w._locate_bom(w.bom_check_proxy.index(0,0))
            focus.assert_called_once_with(0,1)
            assert w.model is own
            w._locate_bom(w.bom_check_proxy.index(1,0))
            assert focus.call_count==1 and w.statusBar().currentMessage()=="无板上位置，不适用"
    finally:
        w.close();app.processEvents()
