"""Explicit per-pin reports: no invented identities or erased review evidence."""
from copy import deepcopy

import pytest
from shapely.geometry import box,Point

from src.domain.pin_findings import pin_findings
from src.adapters.review_report import build_review_workbook


def pin(**overrides):
    return dict(dict(field="object_pad_spacing",refdes="U2",pin="7",other_refdes="R1",other_pin="1",
        object_id="U2.7",other_object_id="R1.1",measured=.1,required=.254,unit="mm",status="fail",source="source-a",
        source_id="A",coordinate_frame_id="A",x_mm=1,y_mm=2,layer="copper_top",note="当前明确限值不足"),**overrides)


def entries(rows):
    return [dict(scope="PCB",label="引脚盘间距",status="fail",severity="高",members=rows)]


def pcb(rows):
    from src.domain.finding_identity import tag_finding
    points=[tag_finding(dict(r,item="引脚盘间距",capability=r["required"])) for r in rows]
    return dict(verdict="不通过（存在不符合项）",items=[],problem_locations=points,issues=[dict(code="X",rule="引脚盘间距",
        field="object_pad_spacing",severity="高",status="fail",required=.254,unit="mm",member_ids=[r["finding_id"] for r in points])])


def test_primary_confirmed_table_uses_per_pin_status_not_parent_fail():
    data=pin_findings(entries([pin(),pin(pin="8",status="warn_limit")]))
    assert len(data["confirmed"])==1 and data["confirmed"][0]["pin"]=="7"
    assert len(data["candidates"])==1 and data["candidates"][0]["original_status"]=="warn_limit"


@pytest.mark.parametrize("changes",[dict(pin=""),dict(refdes="未获取"),dict(pin=None),dict(pin="unknown")])
def test_unknown_identity_cannot_be_invented_from_position(changes):
    data=pin_findings(entries([pin(other_refdes="",other_pin="",**changes)]))
    assert not data["confirmed"] and not data["candidates"] and data["other"]


@pytest.mark.parametrize("changes",[dict(required=None),dict(measured=None),dict(x_mm=None),dict(source=""),dict(reference_only=True)])
def test_missing_measurement_or_reference_fail_is_review_not_certified_defect(changes):
    data=pin_findings(entries([pin(**changes)]))
    assert not data["confirmed"] and data["candidates"][0]["original_status"]=="fail"


def test_exact_duplicate_folds_but_limit_source_status_and_net_do_not():
    original=pin();rows=[original,deepcopy(original),pin(required=.3),pin(source_id="B",coordinate_frame_id="B"),
        pin(status="warn_limit"),pin(net="GND"),pin(pin="8"),pin(other_object_id="R1.2")]
    data=pin_findings(entries(rows))
    assert data["folded_records"]==1
    assert len(data["confirmed"])+len(data["candidates"])==7


def test_same_pin_can_have_different_real_problems():
    data=pin_findings(entries([pin(),pin(field="object_pad_mask_covered",measured=20,required=0,unit="percent")]))
    assert len(data["confirmed"])==2


def test_non_pin_and_pass_not_in_defect_table():
    rows=[pin(pin="",refdes="",other_pin="",other_refdes="",field="gerber_silk_width"),pin(status="pass")]
    data=pin_findings(entries(rows))
    assert not data["confirmed"] and not data["candidates"] and len(data["other"])==2


def test_secondary_known_pin_can_anchor_without_guess():
    data=pin_findings(entries([pin(refdes="",pin="",other_refdes="U1",other_pin="2")]))
    assert data["confirmed"][0]["pin_identity"]=="U1.2"


def test_pin_workbook_only_four_sheets_no_issue_page_noise(tmp_path):
    result=pcb([pin(),pin(pin="8",status="warn_limit")]);before=deepcopy(result)
    book=build_review_workbook("pcb",result,board_meta=dict(report_layout="pin"))
    assert book.sheetnames==["Main","Pin问题清单","Pin待复核","分析依据"]
    assert book["Pin问题清单"]["B2"].value=="U2" and book["Pin问题清单"]["C2"].value=="7"
    assert book["Pin待复核"]["C2"].value=="8"
    assert "不通过" in str(book["Main"]["B4"].value)
    assert result==before
    book.save(tmp_path/"pin.xlsx");book.close()


def test_pin_workbook_no_formula_evaluation(tmp_path):
    result=pcb([pin(refdes="=NOW()",note="=HYPERLINK(1)")])
    book=build_review_workbook("pcb",result,board_meta=dict(report_layout="pin"))
    assert not any(c.data_type=="f" for s in book for row in s for c in row)
    book.save(tmp_path/"literal.xlsx");book.close()


def test_invalid_copper_pad_never_reaches_smd_hole_check(tmp_path):
    from tools.test_pcb_geometry_checks import setup_films,pad_options,metadata
    from src.adapters.gerber_analysis import analyze_gerbers
    setup_films(tmp_path)
    (tmp_path/"holes.drl").write_text("M48\nMETRIC\nT01C0.3\n%\nT01\nX25.0Y25.0\nM30\n")
    options=pad_options();options["drills"]={"holes.drl":metadata()}
    options["pad_geometry"]["pads"][0].update(smd=True,refdes="U2",pin="7",outline=list(box(24,24,26,26).exterior.coords))
    result=analyze_gerbers(tmp_path,layer_count=2,geometry_options=options)
    assert any("最终铜箔不一致" in e for e in result["errors"])
    assert not any(r["field"]=="design_smd_pad_hole" and r.get("refdes")=="U2" for r in result["checks"])


def test_known_filled_capped_smd_hole_not_repeated_as_open_hole():
    from src.domain.pcb_design_checks import scan_design_rule_checks
    from src.adapters.design_configuration import design_rules
    from src.domain.layout_geometry import ScanLimits
    shape=box(0,0,2,2);hole=dict(index=0,id="V1",geometry=Point(1,1).buffer(.2),alignment_confirmed=True,
        start_layer=1,end_layer=2,resin_filled=True,capped=True,process_source="APPROVED_PLAN")
    pad=dict(id="U2.7",refdes="U2",pin="7",geometry=shape,layer="copper_top",smd=True)
    film=dict(role="copper_top",path="top",geometry=shape,copper_index=1,brd_alignment=False)
    checks=[]
    scan_design_rule_checks({"copper_top":film},[(dict(path="drill"),hole)],box(-1,-1,3,3),{},
        [dict(index=1,outer=True),dict(index=2,outer=True)],{},ScanLimits(),lambda *a,**k:checks.append((a,k)),
        lambda *a:iter(()),[],[],design_rule_bundle=design_rules(),pads=[pad])
    assert not any(args[3]=="design_smd_pad_hole" for args,_ in checks)


def test_explicit_tht_barrel_not_mistaken_for_unopened_copper():
    from tools.test_pcb_object_checks import pad,film
    from src.pcb_object_checks import scan_object_checks
    from src.domain.layout_geometry import ScanLimits
    copper=box(0,0,2,2);hole=Point(1,1).buffer(.3)
    obj=pad("J1.1",copper);obj.update(smd=False,own_plated_hole_geometry=hole)
    films={"copper_top":film("copper_top",copper),"mask_top":film("mask_top",copper.difference(hole))}
    result=scan_object_checks(films,[obj],[],ScanLimits())
    assert not any(r["field"]=="object_pad_mask_covered" for r in result["checks"])


def test_gui_default_pin_report_without_changing_engineering_index():
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    app=QApplication.instance() or QApplication([]);window=QtWorkbench()
    try:
        options=window._report_options(pcb([pin()]),None)
        assert options["layout"].currentData()=="pin"
        assert options["layout"].itemData(2)=="engineering"
        options["dialog"].deleteLater()
    finally:window.close();app.processEvents()


def test_many_positions_same_pin_topic_one_action_with_all_witnesses(tmp_path):
    rows=[pin(field="assembly_silk_smd",measured=i/1000,x_mm=1+i/100,other_refdes="",other_pin="",other_object_id="") for i in range(5)]
    data=pin_findings(entries(rows))
    assert len(data["confirmed"])==1 and data["confirmed"][0]["observation_count"]==5
    assert data["grouped_observations"]==4 and len(data["confirmed"][0]["observations"])==5
    book=build_review_workbook("pcb",pcb(rows),board_meta=dict(report_layout="pin"))
    assert "Pin位置证据" in book and book["Pin位置证据"].max_row>=6
    book.save(tmp_path/"witnesses.xlsx");book.close()


def test_actual_export_pin_layout_does_not_append_huge_joint_pages(tmp_path):
    from src.application.assembly_reference_fixture import analyze_fixture
    from src.application.reports import export_report
    from openpyxl import load_workbook
    result=analyze_fixture();result["joint_analysis"]={"checks":[dict(rule="product_identity",status="review")],"sources":[]}
    path=tmp_path/"pin_export.xlsx"
    export_report("pcb",path,result,board_meta=dict(report_layout="pin"))
    book=load_workbook(path)
    assert "Pin问题清单" in book and "联合分析核对" not in book
    assert not any(s.startswith("Issue") for s in book.sheetnames)
    assert not any(c.data_type=="f" for s in book for row in s for c in row)
    book.close()


def test_tht_unrelated_hole_never_excuses_covered_pad():
    from tools.test_pcb_object_checks import pad,film
    from src.pcb_object_checks import scan_object_checks
    from src.domain.layout_geometry import ScanLimits
    copper=box(0,0,2,2);hole=Point(1,1).buffer(.3)
    obj=pad("J1.1",copper);obj.update(smd=False)
    films={"copper_top":film("copper_top",copper),"mask_top":film("mask_top",copper.difference(hole))}
    result=scan_object_checks(films,[obj],[],ScanLimits())
    assert any(r["field"]=="object_pad_mask_covered" for r in result["checks"])


def test_mismatched_coordinate_owner_cannot_certify_pin_defect():
    data=pin_findings(entries([pin()]),{"A":dict(coordinate_frame_id="B")})
    assert not data["confirmed"] and data["candidates"][0]["original_status"]=="fail"


def test_unknown_hole_span_cannot_become_fail_from_explicit_review_rule():
    from src.domain.pcb_design_checks import scan_design_rule_checks
    from src.adapters.design_configuration import design_rules
    from src.domain.layout_geometry import ScanLimits
    shape=box(0,0,2,2);hole=dict(index=0,geometry=Point(1,1).buffer(.2),alignment_confirmed=True,
        start_layer=None,end_layer=None,process=None)
    pad=dict(id="U2.7",refdes="U2",pin="7",geometry=shape,layer="copper_top",smd=True)
    film=dict(role="copper_top",path="top",geometry=shape,copper_index=1,brd_alignment=False)
    checks=[]
    scan_design_rule_checks({"copper_top":film},[(dict(path="drill"),hole)],box(-1,-1,3,3),{},
        [dict(index=1,outer=True),dict(index=2,outer=True)],{},ScanLimits(),lambda *a,**k:checks.append((a,k)),
        lambda *a:iter(()),[],[],design_rule_bundle=design_rules(dict(smd_pad_hole_review=True)),pads=[pad])
    args,_=next((a,k) for a,k in checks if a[3]=="design_smd_pad_hole")
    assert args[6]=="warn_limit"


def test_many_missing_capabilities_are_compact_by_category_not_hundreds_of_rows():
    result=dict(verdict="需复核",items=[],issues=[dict(code=f"G{i}",rule=f"缺数据{i}",category="能力库覆盖",status="info",severity="低",description="缺资料") for i in range(100)])
    book=build_review_workbook("pcb",result,board_meta=dict(report_layout="pin"))
    assert book["分析依据"].max_row<10
    assert "100条" in "\n".join(str(c.value) for row in book["分析依据"] for c in row)
    book.close()


def test_missing_member_status_never_inherits_group_fail():
    row=pin();row.pop("status")
    data=pin_findings(entries([row]))
    assert not data["confirmed"] and data["candidates"][0]["original_status"]=="review"


def test_consolidated_missing_member_status_never_becomes_confirmed_pin():
    from src.adapters.report_families import consolidate_report_families
    row=pin();row.pop("status")
    grouped=consolidate_report_families(entries([row]))
    data=pin_findings(grouped)
    assert not data["confirmed"] and data["candidates"][0]["original_status"]=="review"
