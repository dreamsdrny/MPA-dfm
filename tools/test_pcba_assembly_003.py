"""Eight requested assembly topics on the PCB route; synthetic data only."""
from copy import deepcopy
import json

import pytest
from shapely.geometry import box

from src.application.assembly_reference_fixture import assembly_fixture,evaluate_fixture
from src.domain.pcba_assembly import CHECKS


def findings(result,field):return [r for r in result["checks"] if r["field"]==field]


def test_all_eight_requested_topics_execute():
    result=evaluate_fixture()
    assert not result["errors"]
    assert {"assembly_"+k for k in CHECKS}|{"pcba_component_spacing","pcba_heel_max"} <= {r["field"] for r in result["checks"]}
    assert all(r["status"] in ("fail","warn_limit") for r in result["checks"])


def test_laser_dimensions_holes_traces_and_tests_are_independent():
    result=evaluate_fixture()
    rows=findings(result,"assembly_laser_design")
    assert any(r["measured"]==6 and r["capability"]==8 for r in rows)
    assert any("孔轮廓" in r["note"] for r in rows)
    assert any("实际走线" in r["note"] for r in rows)
    assert any("测试点铜边" in r["note"] for r in rows)
    assert next(r for r in result["coverage"] if r["rule"]=="assembly_laser_design")["missing"]>0


def test_laser_opposite_side_trace_does_not_trigger():
    fixture=assembly_fixture();raw=fixture[1]["pcba_requirements"]
    raw["traces"][0]["side"]="BOTTOM"
    assert not any("实际走线" in r["note"] for r in findings(evaluate_fixture(fixture),"assembly_laser_design"))


def test_unknown_hole_span_is_review_not_hard_fail():
    fixture=assembly_fixture();fixture[2][0][1]["start_layer"]=None
    rows=findings(evaluate_fixture(fixture),"assembly_laser_design")
    assert next(r for r in rows if "孔轮廓" in r["note"])["status"]=="warn_limit"


def test_thermal_uses_actual_diameter_and_policy_not_generic_ban():
    fixture=assembly_fixture();rows=findings(evaluate_fixture(fixture),"assembly_thermal_ground_pad")
    assert any(r["measured"]==.2 and r["capability"]==.35 for r in rows)
    assert any("开孔/填孔盖铜" in r["note"] and r["status"]=="fail" for r in rows)
    hole=fixture[2][0][1];hole.update(diameter_mm=.35,resin_filled=False,capped=False)
    rows=findings(evaluate_fixture(fixture),"assembly_thermal_ground_pad")
    assert not any("孔径不足" in r["note"] and r["status"]=="fail" for r in rows)
    assert not any("开孔/填孔盖铜" in r["note"] for r in rows)


@pytest.mark.parametrize("complete,status",[(False,"warn_limit"),(True,"fail")])
def test_no_thermal_holes_needs_complete_inventory(complete,status):
    fixture=assembly_fixture();fixture[2].clear();fixture[1]["pcba_requirements"]["complete"]["holes"]=complete
    rows=findings(evaluate_fixture(fixture),"assembly_thermal_ground_pad")
    assert next(r for r in rows if "未取得" in r["note"])["status"]==status


def test_void_rate_needs_xray_not_via_geometry():
    fixture=assembly_fixture();target=fixture[1]["pcba_requirements"]["thermal_pads"][0]
    target["void_evidence"]=dict(method="xray",value=.45,confirmed=True,source="SYNTHETIC_XRAY")
    rows=findings(evaluate_fixture(fixture),"assembly_thermal_ground_pad")
    assert any(r.get("unit")=="ratio" and r["measured"]==.45 for r in rows)
    target["void_evidence"]["method"]="design"
    assert not any(r.get("unit")=="ratio" for r in findings(evaluate_fixture(fixture),"assembly_thermal_ground_pad"))


def test_body_edge_distance_not_component_origin():
    rows=findings(evaluate_fixture(),"assembly_component_edge")
    assert rows[0]["measured"]==pytest.approx(.1) and rows[0]["capability"]==1.27
    assert rows[0]["evidence_geometry"] and rows[0]["witness_mm"]


def test_testpad_uses_same_and_different_network_edges():
    fixture=assembly_fixture();raw=fixture[1]["pcba_requirements"];test=raw["test_pads"][0]
    rows=findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")
    assert rows and rows[0]["measured"]==pytest.approx(.2) and rows[0]["capability"]==.4064
    test["net"]="N2"
    rows=findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")
    assert rows[0]["capability"]==.2032
    assert rows[0]["net_relation"]=="same"


def test_unknown_component_height_does_not_apply_under5mm_rule():
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["components"][0].pop("height_mm")
    assert not findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")


def test_unknown_net_does_not_guess_different_net():
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["test_pads"][0]["net"]=""
    assert not findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")


def test_test_opening_edge_is_not_silently_copper_edge():
    fixture=assembly_fixture();test=fixture[1]["pcba_requirements"]["test_pads"][0]
    test["measurement_basis"]="mask_opening_edge"
    assert not findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")
    test["opening_outline"]=list(box(4.55,1.95,4.85,2.25).exterior.coords)
    rows=findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")
    assert rows[0]["measured"]==pytest.approx(.15)


def test_no_panel_marks_is_fail_only_for_complete_panel():
    fixture=assembly_fixture();panel=fixture[1]["pcba_requirements"]["panel"]
    assert findings(evaluate_fixture(fixture),"assembly_panel_marks")[0]["status"]=="fail"
    panel["marks_complete"]=False
    assert findings(evaluate_fixture(fixture),"assembly_panel_marks")[0]["status"]=="warn_limit"


def test_three_panel_marks_must_use_panel_side_edge_and_asymmetry():
    fixture=assembly_fixture();panel=fixture[1]["pcba_requirements"]["panel"]
    panel["marks"]=[dict(id=f"M{i}",side="TOP",x_mm=x,y_mm=y,confirmed=True) for i,(x,y) in enumerate(((4,4),(35,4),(4,20)))]
    assert not findings(evaluate_fixture(fixture),"assembly_panel_marks")
    panel["marks"][0]["x_mm"]=1
    assert any("中心" in r["note"] for r in findings(evaluate_fixture(fixture),"assembly_panel_marks"))
    for mark in panel["marks"]:mark["side"]="BOTTOM"
    assert any("数量不足" in r["note"] for r in findings(evaluate_fixture(fixture),"assembly_panel_marks"))


def test_unconfirmed_mark_does_not_turn_partial_list_into_hard_absence():
    fixture=assembly_fixture();panel=fixture[1]["pcba_requirements"]["panel"]
    panel["marks"]=[dict(id="M1",side="TOP",confirmed=False)]
    assert findings(evaluate_fixture(fixture),"assembly_panel_marks")[0]["status"]=="warn_limit"


def test_duplicate_mark_ids_rejected():
    fixture=assembly_fixture();panel=fixture[1]["pcba_requirements"]["panel"]
    panel["marks"]=[dict(id="M1",side="TOP",x_mm=4,y_mm=4,confirmed=True)]*3
    with pytest.raises(ValueError,match="重复"):evaluate_fixture(fixture)


def test_explicit_silk_to_copper_is_not_mask_clearance():
    fixture=assembly_fixture();rows=findings(evaluate_fixture(fixture),"assembly_silk_smd")
    assert rows and rows[0]["status"]=="fail" and rows[0]["capability"]==.01
    fixture[1]["pcba_requirements"]["silk_smd"]={}
    rows=findings(evaluate_fixture(fixture),"assembly_silk_smd")
    assert rows and all(r["status"]=="warn_limit" for r in rows)


def test_source_geometry_binding_guards_new_requirements():
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["geometry_sha256"]="wrong"
    result=evaluate_fixture(fixture)
    assert not any(r["status"]=="fail" and r["field"].startswith("assembly_") for r in result["checks"])
    assert result["errors"]


@pytest.mark.parametrize("bad",[True,-1,float("inf"),float("nan"),"bad"])
def test_invalid_laser_limits_rejected(bad):
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["laser_regions"][0]["min_size_mm"]=bad
    with pytest.raises(ValueError):evaluate_fixture(fixture)


def test_template_has_new_categories_and_no_customer_default_threshold(tmp_path):
    from src.application.reports import write_pcba_reference_template
    path=tmp_path/"template.json";write_pcba_reference_template(path)
    raw=json.loads(path.read_text(encoding="utf-8"))["geometry_options"]["pcba_requirements"]
    assert all(k in raw for k in ("laser_regions","thermal_pads","test_pads","panel","silk_smd"))
    assert not raw["laser_regions"] and not raw["thermal_pads"] and raw["panel"] is None


def test_no_caller_mutation():
    fixture=assembly_fixture();before=deepcopy(fixture)
    evaluate_fixture(fixture)
    assert fixture==before


def test_real_pcb_pipeline_report_and_object_pictures(tmp_path):
    from src.application.assembly_reference_fixture import analyze_fixture
    from src.adapters.review_report import build_review_workbook
    from src.adapters.issue_pictures import IssuePictureContext
    result=analyze_fixture()
    fields={r["field"] for r in result["problem_locations"]}
    assert {"assembly_"+k for k in CHECKS}|{"pcba_heel_max","pcba_component_spacing"} <= fields
    assert result["releasable"] is False and result["error_count"]>0
    book=build_review_workbook("pcb",result,board_meta=dict(report_style="delivery_v3"))
    summary="\n".join(str(c.value or "") for row in book["Issue summary"] for c in row)
    assert all(label in summary for label,_ in CHECKS.values())
    context=IssuePictureContext(result)
    for key in ("assembly_laser_design","assembly_thermal_ground_pad","assembly_component_edge","assembly_test_pad_clearance","assembly_panel_marks","assembly_silk_smd"):
        row=next(r for r in result["problem_locations"] if r["field"]==key)
        assert row["evidence_geometry"]
        assert context.render(dict(row,scope="PCB"))[0]
    book.save(tmp_path/"assembly8.xlsx");book.close()


def test_normalized_odb_smd_attribute_is_real_identity_not_package_guess(tmp_path,monkeypatch):
    from tools.test_normalized_manufacturing_units import base_layout,film,fake_scan
    from src.adapters.normalized_manufacturing import scan_normalized_layout
    seen=fake_scan(monkeypatch);layout=base_layout(tmp_path)
    pad=box(1,1,2,2)
    layout["films"]=[film("TOP","copper",index=1,records=[dict(index=0,polarity="P",refdes="Q1",pin="EP",
        geometry_wkb=pad.wkb_hex,attributes={".smd":True})])]
    scan_normalized_layout(layout,dict(layer_count=2,copper_um=35),{}, {})
    assert seen["options"]["pad_geometry"]["pads"][0]["smd"] is True
    with pytest.raises(ValueError,match="冲突"):
        scan_normalized_layout(layout,dict(layer_count=2,copper_um=35),{},dict(pad_policies={"Q1.EP":dict(smd=False)}))


def test_unknown_smd_identity_does_not_guess_from_rectangle():
    fixture=assembly_fixture()
    for pad in fixture[1]["pad_geometry"]["pads"]:pad.pop("smd")
    assert not findings(evaluate_fixture(fixture),"assembly_silk_smd")
    assert not findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")


def test_body_edge_measures_cutout_not_outer_bbox():
    fixture=assembly_fixture();board=box(0,0,40,30).difference(box(10,10,20,20))
    fixture[1]["_pcba_board_outline"]=board
    raw=fixture[1]["pcba_requirements"];raw["bodies"]=[dict(refdes="D38",side="TOP",confirmed=True,
        outline=list(box(9,12,9.9,13).exterior.coords),edge_min_mm=1.27)]
    rows=findings(evaluate_fixture(fixture),"assembly_component_edge")
    assert rows[0]["measured"]==pytest.approx(.1)


def test_non_panel_declaration_does_not_fabricate_missing_marks():
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["panel"]["is_panel"]=False
    assert not findings(evaluate_fixture(fixture),"assembly_panel_marks")


def test_panel_of_different_outline_never_authorizes_fail():
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["panel"]["outline"]=list(box(0,0,500,500).exterior.coords)
    assert not findings(evaluate_fixture(fixture),"assembly_panel_marks")


def test_thermal_unknown_fill_is_review_not_failure():
    fixture=assembly_fixture();fixture[2][0][1].pop("process_source")
    rows=findings(evaluate_fixture(fixture),"assembly_thermal_ground_pad")
    assert next(r for r in rows if "开孔/填孔盖铜" in r["note"])["status"]=="warn_limit"


def test_void_percentage_input_40_is_not_40_percent():
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["thermal_pads"][0]["void_ratio_max"]=40
    with pytest.raises(ValueError,match="0..1"):evaluate_fixture(fixture)


def test_same_coordinates_on_other_surface_do_not_compare_testpad():
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["test_pads"][0]["side"]="BOTTOM"
    assert not findings(evaluate_fixture(fixture),"assembly_test_pad_clearance")


def test_frozen_acceptance_runs_all_eight_and_real_pipeline():
    from src.application.pcba_reference_diagnostic import check_pcba_reference
    result=check_pcba_reference()
    assert result["valid"] and result["checks"]["assembly_003_pcb_pipeline"]
    assert all(result["checks"]["assembly_003_"+k] for k in CHECKS)


@pytest.mark.parametrize("key",["test_pads","laser_regions","thermal_pads","traces"])
def test_malformed_requirement_arrays_are_rejected_even_if_unused(key):
    fixture=assembly_fixture();fixture[1]["pcba_requirements"][key]={}
    with pytest.raises(ValueError,match="数组"):evaluate_fixture(fixture)


@pytest.mark.parametrize("key",["is_panel","marks_complete","asymmetric_required"])
def test_panel_flags_cannot_use_strings(key):
    fixture=assembly_fixture();fixture[1]["pcba_requirements"]["panel"][key]="true"
    with pytest.raises(ValueError,match="布尔"):evaluate_fixture(fixture)


def test_testpad_picture_retains_both_object_labels():
    rows=findings(evaluate_fixture(),"assembly_test_pad_clearance")
    assert [(r["refdes"],r["pin"]) for r in rows[0]["evidence_geometry"]]==[("TP1","1"),("R2","1")]
