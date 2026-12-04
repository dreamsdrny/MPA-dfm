"""Product names, real wall witnesses, BOM scope and readable review regressions."""
from copy import deepcopy
import math

import pytest

from src.domain.hole_wall_spacing import scan_hole_walls
from src.domain.layout_geometry import ScanLimits


@pytest.mark.parametrize("source,expected",[
    ("S-860-000905_FAB_BRD_Rev_A.brd","S-860-000905_FAB_Rev_A-DFM.xlsx"),
    ("S-860-000905_ODB++_Rev_A.tgz","S-860-000905_ODB++_Rev_A-DFM.xlsx"),
    ("C:/产品/A_BRD_rev.tar.gz","A_rev-DFM.xlsx"),
    ("C:/产品/A_BRD_rev-DFM.brd","A_rev-DFM.xlsx"),
    ("BRD.brd","MPA-DFM.xlsx"),
    ("myBRDpart.brd","myBRDpart-DFM.xlsx"),
    ("","MPA-DFM.xlsx"),
])
def test_delivery_names(source,expected):
    from src.domain.report_naming import delivery_report_name
    assert delivery_report_name(source)==expected


def holes():
    return [dict(id="h1",x_mm=0.,y_mm=0.,drill_mm=.3,net="GND",plated=True,start_layer="TOP",end_layer="BOTTOM",source="pads.out"),
            dict(id="h2",x_mm=.5,y_mm=0.,drill_mm=.3,net="VCC",plated=True,start_layer="TOP",end_layer="BOTTOM",source="pads.out")]


def test_wall_exact_measurement_witness_and_layers():
    scan=scan_hole_walls(holes(),["TOP","GND","VCC","BOTTOM"],.3,complete=True)
    row=scan["findings"][0]
    assert row["measured"]==pytest.approx(.2)
    assert math.dist(*row["witness_mm"])==pytest.approx(.2)
    assert row["net"]=="GND" and row["other_net"]=="VCC"
    assert row["start_layer"]==1 and row["end_layer"]==4
    assert len(row["layers"])==4
    assert scan["coverage"]["status"]=="measured"
    assert not scan["coverage"]["full_board_complete"]


@pytest.mark.parametrize("change",[dict(net=""),dict(plated=None),dict(start_layer=2),dict(drill_mm=None),dict(x_mm=float("nan")),dict(drill_mm=True),dict(slot_length_mm=.5)])
def test_wall_unknown_not_zero(change):
    rows=holes();rows[1].update(change)
    scan=scan_hole_walls(rows,["TOP","BOTTOM"],.3,complete=True)
    assert not scan["findings"]
    assert scan["coverage"]["missing"]==1
    assert scan["coverage"]["status"]!="measured"


def test_same_net_and_budget():
    rows=holes();rows[1]["net"]="GND"
    assert not scan_hole_walls(rows,["TOP","BOTTOM"],.3)["findings"]
    rows=holes()+[dict(holes()[1],id="h3",x_mm=.6,net="A")]
    scan=scan_hole_walls(rows,["TOP","BOTTOM"],.3,limits=ScanLimits(max_candidates=1))
    assert scan["coverage"]["status"]=="incomplete"


def test_clean_wall_scan_keeps_nearest_compliant_pair():
    rows=holes();rows[1]["x_mm"]=.7
    scan=scan_hole_walls(rows,["TOP","BOTTOM"],.3,complete=True)
    assert not scan["findings"]
    assert scan["measurements"][0]["measured"]==pytest.approx(.4)
    assert scan["measurements"][0]["status"]=="pass"


def test_duplicate_coordinates_with_conflicting_nets_are_not_used():
    rows=holes()+[dict(holes()[0],net="UNKNOWN_OTHER")]
    scan=scan_hole_walls(rows,["TOP","BOTTOM"],.3,complete=True)
    assert not scan["findings"]
    assert scan["coverage"]["status"]!="measured"


def test_bom_nonplacement_requires_description_not_ref_prefix():
    from src.domain.bom_scope import nonplacement_reason
    assert nonplacement_reason(dict(refdes="PCB1"))==""
    assert nonplacement_reason(dict(refdes="PCB1",description="PCB,Main board"))
    assert nonplacement_reason(dict(refdes="PASTE1",description="Lead-free Solder Paste Type 4"))
    assert not nonplacement_reason(dict(description="PCB connector"))


def test_nonplacement_not_missing_component_failure():
    from src.domain.brd_bom_rules import compare_brd_bom
    bom=dict(rows=[dict(refdes="PCB1",description="PCB,Main board")],input_fingerprints=[dict(path="bom.csv",sha256="x")])
    result=compare_brd_bom(bom,dict(components=[dict(refdes="R1")]),inventory_complete=True)
    row=next(r for r in result["rows"] if r["refdes"]=="PCB1")
    assert row["placement_applicable"] is False
    assert row["status"]=="not_applicable"
    assert row["location_status"]=="无板上位置，不适用"
    assert not any(f["status"]=="fail" and f.get("refdes")=="PCB1" for f in result["findings"])


def test_native_inventory_preserves_missing_xy_and_property_only(tmp_path):
    from src.adapters.extracta import parse_components,reconcile_component_inventory
    from tools.test_extracta import view_file
    file=view_file(tmp_path/"c.out","components",[
        dict(REFDES="R1",SYM_TYPE="PACKAGE",SYM_X="",SYM_Y="1",SYM_ROTATE="0",SYM_MIRROR="NO"),
        dict(REFDES="U1",SYM_TYPE=" PACKAGE ",SYM_X="0",SYM_Y="0",SYM_ROTATE="0",SYM_MIRROR="NO")])
    parsed=parse_components(file)
    assert len(parsed["inventory"])==2 and len(parsed["objects"])==1
    assert parsed["inventory"][0]["x_mm"] is None
    payload=dict(components=parsed["objects"],component_inventory=parsed["inventory"],components_complete=True,updates=dict(comp_count=1),
        objects=dict(properties=[dict(refdes="J1",footprint="CONN")]))
    reconcile_component_inventory(payload)
    assert len(payload["component_inventory"])==3 and not payload["components_complete"]
    assert "comp_count" not in payload["updates"]


def test_native_wall_report_embeds_dimensions_and_retains_state(tmp_path):
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.adapters.review_report import build_review_workbook
    from src.excel_layout import format_workbook
    native=dict(source_brd="board.brd",source_brd_sha256="x",updates=dict(layers=["TOP","BOTTOM"]),
        objects=dict(holes=holes(),complete=dict(pads=True)))
    result=dict(verdict="不通过",items=[dict(field="pth_to_pth_spacing",capability=.3)],issues=[],native_extraction=native)
    attach_native_hole_spacing(result,native,{}, {})
    before=deepcopy(result)
    wb=format_workbook(build_review_workbook("pcb",result))
    assert len(wb["Issue1"]._images)==2
    assert len(wb["Issue summary"]._images)==1
    assert wb["Issue1"].cell(2,9).value==pytest.approx(.2)
    assert "L1" in wb["Issue1"].cell(2,6).value
    assert wb["Issue summary"].row_dimensions[2].height>=110
    assert not wb["Issue1"].row_breaks.brk
    wb.save(tmp_path/"measured.xlsx")
    assert result==before


def test_long_evidence_rows_continue_without_losing_text():
    from openpyxl import Workbook
    from src.adapters.review_report import _sheet,_record
    from src.excel_layout import format_workbook
    wb=Workbook();wb.remove(wb.active)
    ws=_sheet(wb,"Issue1",["id","依据 / 图片状态"],[8,65])
    text="客户路径与依据说明"*500
    _record(ws,[1,text]);format_workbook(wb)
    assert ws.max_row>2
    assert "".join(str(ws.cell(i,2).value or "") for i in range(2,ws.max_row+1))==text
    assert all((ws.row_dimensions[i].height or 0)<395 for i in range(2,ws.max_row+1))


def test_brd_plus_odb_bom_comparisons_are_independent(monkeypatch,tmp_path):
    from src.application.pcb_materials import attach_materials
    board=tmp_path/"b.brd";board.write_bytes(b"board")
    from src.infrastructure.snapshots import capture_sources
    imported=dict(kind="brd",source=str(board),sources=capture_sources([board]),data={})
    odb=dict(kind="odb",source="odb.tgz",sources=[],data=dict(component_records=[dict(refdes="R1",package="0402")],component_complete=True))
    bom=dict(rows=[dict(refdes="R1")],input_fingerprints=[],warnings=[])
    calls=[]
    monkeypatch.setattr("src.application.smt_bom.inspect_bom",lambda path:bom)
    monkeypatch.setattr("src.application.pcb_materials._bom_manufacturing",lambda result,bom,source:calls.append(source))
    result=dict(native_extraction={},bom_analysis=dict(inventory_kind="brd_components"))
    attach_materials(dict(result=result),imported,dict(supplements=[odb],options={}),"bom.csv",analyze_geometry=False)
    assert calls==[odb]
    assert result["bom_analysis"]["inventory_kind"]=="brd_components"


def test_round_pair_search_matches_bruteforce():
    import random
    rng=random.Random(721)
    for _ in range(12):
        rows=[dict(id=str(i),x_mm=rng.uniform(-5,5),y_mm=rng.uniform(-5,5),drill_mm=rng.uniform(.1,.6),
            net=str(i%3),plated=True,start_layer="TOP",end_layer="BOTTOM") for i in range(25)]
        distances=[]
        for i,a in enumerate(rows):
            for b in rows[i+1:]:
                if a["net"]!=b["net"]:
                    distances.append(max(0.,math.hypot(a["x_mm"]-b["x_mm"],a["y_mm"]-b["y_mm"])-(a["drill_mm"]+b["drill_mm"])/2))
        scan=scan_hole_walls(rows,["TOP","BOTTOM"],.3,complete=True)
        assert scan["coverage"]["status"]=="measured"
        if min(distances)<.304:
            assert len(scan["findings"])==sum(d<.304 for d in distances)
        assert min(r["measured"] for r in scan["measurements"])==pytest.approx(min(distances))


def test_ui_default_uses_frozen_result_product():
    # QApplication is deliberately local to avoid an implicit pytest-qt plugin.
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    from unittest.mock import patch
    app=QApplication.instance() or QApplication([])
    w=QtWorkbench()
    try:
        w.result=dict(input_brd="S-860-000905_FAB_BRD_Rev_A.brd",verdict="review")
        w.output.setText("C:/reports")
        options=w._report_options(w.result,None)
        with patch.object(w,"_report_options",return_value=options),patch.object(options["dialog"],"exec",return_value=1):
            with patch("src.ui.qt_workbench.QFileDialog.getSaveFileName",return_value=("","")) as save:
                w.export_report()
                assert save.call_args.args[2].replace("\\","/")=="C:/reports/S-860-000905_FAB_Rev_A-DFM.xlsx"
        options["dialog"].close()
    finally:
        w.close();app.processEvents()


def test_bom_distinct_reasons_keep_members_and_refdes(monkeypatch,tmp_path):
    from src.application.source_bundle import attach_bom
    from src.adapters.review_report import review_entries
    from tools.brd_bom_fixtures import bound_design
    bom=dict(rows=[dict(refdes="PCB1",description="PCB,Main board"),dict(refdes="C999",description="Capacitor")],
        warnings=[],input_fingerprints=[dict(path=str(tmp_path/"bom.csv"),sha256="x")])
    result=dict(items=[],issues=[])
    design=bound_design(tmp_path,[dict(refdes="R1")])
    monkeypatch.setattr("src.application.source_bundle.verify_sources",lambda sources:None)
    attach_bom(result,"bom.csv",design,bom=bom)
    entries=review_entries(result)
    cap=next(e for e in entries if "完整BRD" in e["description"])
    assert {r["refdes"] for r in cap["members"]}=={"C999"}
    assert not any("裸板/图纸" in e["description"] for e in entries)
    assert next(r for r in result["bom_analysis"]["rows"] if r["refdes"]=="PCB1")["status"]=="not_applicable"


def test_constraint_and_compliant_geometry_share_evidence_not_values(tmp_path):
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.adapters.review_report import build_review_workbook
    from src.domain.pcb_issues import make_issue
    rows=holes();rows[1]["x_mm"]=.7
    native=dict(source_brd="b.brd",source_brd_sha256="s",updates=dict(layers=["TOP","BOTTOM"]),
        objects=dict(holes=rows,complete=dict(pads=True)))
    issue=make_issue("C1","线路","不同网络孔壁间距","危险","BRD约束0.1524 < 0.3",measured=.1524,required=.3,unit="mm")
    issue.update(field="pth_to_pth_spacing",picture=False)
    result=dict(items=[dict(field="pth_to_pth_spacing",design=.1524,capability=.3,status="fail")],issues=[issue],native_extraction=native)
    attach_native_hole_spacing(result,native,{}, {})
    assert result["items"][0]["design"]==.1524 and result["items"][0]["status"]=="fail"
    assert issue["measured"]==.1524
    book=build_review_workbook("pcb",result)
    assert book["Issue1"].cell(2,9).value==pytest.approx(.4)
    assert len(book["Issue1"]._images)==2
    assert "约束设置" in book["Issue summary"].cell(2,2).value
    book.save(tmp_path/"constraint.xlsx")
