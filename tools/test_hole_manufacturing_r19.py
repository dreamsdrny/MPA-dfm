"""R19 manufacturing geometry & white classic UI; no real-board certification."""
import json
from unittest.mock import patch

import pytest
from shapely.geometry import Point, box

from src.domain.hole_manufacturing import scan_hole_manufacturing


def hole(ident="V1", x=0, y=0, diameter=.1, start=1, end=6, **attrs):
    return dict(id=ident,geometry=Point(x,y).buffer(diameter/2,quad_segs=64),diameter_mm=diameter,
                start_layer=start,end_layer=end,kind="via",net="GND",alignment_confirmed=True,
                source="confirmed drill",**attrs)


def scan(holes, films=(), **rules):
    return scan_hole_manufacturing(holes,list(films),6,
        dict(hole_process_rules=dict(source="fabrication process document",**rules)))


def by_rule(result, key):
    return [r for r in result["measurements"] if r["rule"] == key]


@pytest.mark.parametrize("mil,status", [(12.7,"fail"),(15,"pass"),(16,"pass")])
def test_resin_limit_is_center_distance_not_wall(mil,status):
    result=scan([hole(resin_filled=True),hole("H2",x=mil*.0254,diameter=.3,resin_filled=False,is_large=True)],
                large_hole_diameter_compensation_mm=0)
    row=by_rule(result,"resin_center")[0]
    assert row["measured"]==pytest.approx(mil*.0254)
    assert row["capability"]==pytest.approx(.381) and row["status"]==status
    assert row["nominal_wall_gap_mm"]==pytest.approx(mil*.0254-.2,abs=.00002)
    assert "不是孔边距" in row["note"]


def test_compensation_is_diameter_increment_and_never_modifies_source():
    a,b=hole(resin_filled=True),hole("H2",x=.4,diameter=.3,resin_filled=False,is_large=True)
    before=b["geometry"].wkb
    row=by_rule(scan([a,b],large_hole_diameter_compensation_mm=.1),"resin_center")[0]
    assert row["nominal_wall_gap_mm"]==pytest.approx(.2,abs=.00002)
    assert row["compensated_wall_gap_mm"]==pytest.approx(.15,abs=.00002)
    assert b["geometry"].wkb==before


def test_compensated_collision_has_its_own_rule_not_false_center_failure():
    rows=[hole(resin_filled=True),hole("H2",x=.4,diameter=.3,resin_filled=False,is_large=True)]
    result=scan(rows,large_hole_diameter_compensation_mm=.5)
    center=next(r for r in result["measurements"] if r["field"]=="hole_process_resin_center")
    collision=next(r for r in result["measurements"] if r["field"]=="hole_process_compensated_collision")
    assert center["status"]=="pass" and center["measured"]>.381
    assert collision["status"]=="fail" and collision["measured"]==0


def test_budget_exhaustion_and_unaligned_input_never_pass():
    from src.domain.layout_geometry import ScanLimits
    rows=[hole(str(i),x=i*.01) for i in range(5)]
    result=scan_hole_manufacturing(rows,[],6,{},limits=ScanLimits(max_findings=1,max_candidates=1))
    assert result["errors"] and all(r["status"]=="incomplete" for r in result["coverage"])
    rows=[hole(resin_filled=True),hole("H2",x=.4,resin_filled=False,is_large=True)]
    rows[0]["alignment_confirmed"]=False
    assert by_rule(scan(rows),"resin_center")[0]["status"]=="review"


def test_unknown_fill_size_rule_and_compensation_do_not_prove_release():
    rows=[hole(resin_filled=True),hole("H2",x=.4,diameter=.3,resin_filled=False)]
    result=scan(rows)
    assert by_rule(result,"resin_center")[0]["status"]=="review"
    result=scan(rows,large_hole_min_mm=.3)
    row=by_rule(result,"resin_center")[0]
    assert row["status"]=="pass" and row["compensated_wall_gap_mm"] is None
    cov=next(r for r in result["coverage"] if r["rule"]=="hole_process_resin_center")
    assert cov["status"]=="partial" and cov["missing"]>0
    result=scan([hole(),hole("H2",x=.3)])
    assert not by_rule(result,"resin_center")
    assert next(r for r in result["coverage"] if r["rule"]=="hole_process_resin_center")["status"]=="missing"


def test_inner_clearance_excludes_only_proven_same_net_copper():
    same=Point(0,0).buffer(.15,quad_segs=64)
    other=box(.25,-.2,.4,.2)
    film=dict(role="copper_L2",copper_index=2,path="inner.g2",geometry=same.union(other),
              net_regions=[dict(net="GND",geometry=same),dict(net="VCC",geometry=other)])
    result=scan([hole(start=1,end=2)],[film],inner_copper_min_mm=.21)
    row=by_rule(result,"inner_copper")[0]
    assert row["layer"]=="L2" and row["measured"]==pytest.approx(.2)
    assert row["status"]=="fail"
    film["net_regions"]=[]
    row=by_rule(scan([hole(start=1,end=2)],[film],inner_copper_min_mm=.21),"inner_copper")[0]
    assert row["status"]=="review" and row["measured"]==0
    assert "连接关系不全" in row["note"]


def test_inner_clearance_only_applies_to_hole_span():
    film=dict(role="copper_L4",copper_index=4,path="inner.g4",geometry=box(-1,-1,1,1))
    result=scan([hole(start=1,end=2)],[film],inner_copper_min_mm=.2)
    assert {r["layer"] for r in by_rule(result,"inner_copper")}=={"L2"}
    assert by_rule(result,"inner_copper")[0]["status"]=="review"


def test_blind_buried_overlap_requires_shared_depth_and_policy():
    a,b=hole(start=1,end=3),hole("B2",x=.03,start=2,end=5)
    row=by_rule(scan([a,b]),"span_overlap")[0]
    assert row["status"]=="review" and "L2–L3" in row["note"]
    row=by_rule(scan([a,b],overlap_policy="forbid_shared_volume"),"span_overlap")[0]
    assert row["status"]=="fail"
    b["start_layer"],b["end_layer"]=4,6
    assert not by_rule(scan([a,b],overlap_policy="forbid_shared_volume"),"span_overlap")


def test_stacked_vias_need_explicit_layer_same_net_and_center():
    a,b=hole(start=1,end=2),hole("B2",start=2,end=5)
    assert by_rule(scan([a,b]),"span_overlap")[0]["status"]=="review"
    rules=dict(allow_stacked=True,stacked_connection_layers=[2])
    assert by_rule(scan([a,b],**rules),"span_overlap")[0]["status"]=="pass"
    b["net"]="VCC"
    assert by_rule(scan([a,b],**rules),"span_overlap")[0]["status"]=="review"
    assert by_rule(scan([a,b],allow_stacked=False),"span_overlap")[0]["status"]=="fail"


def test_profile_copper_is_separate_and_missing_rule_stays_review():
    film=dict(role="copper_L2",copper_index=2,path="inner.g2",geometry=box(.1,.1,9.9,9.9))
    result=scan_hole_manufacturing([], [film], 6, {}, box(0,0,10,10))
    assert by_rule(result,"profile_copper")[0]["status"]=="review"
    result=scan_hole_manufacturing([], [film], 6, dict(hole_process_rules=dict(source="fab",profile_copper_min_mm=.2)),box(0,0,10,10))
    assert by_rule(result,"profile_copper")[0]["status"]=="fail"


def test_gerber_drill_attributes_end_to_end_report_and_identities(tmp_path):
    from tools.test_pcb_geometry_checks import setup_films
    from src.adapters.gerber_analysis import analyze_gerbers,attach_gerber_result
    from src.dfm_engine import analyze_design
    from src.adapters.pcb_report import build_dfm_workbook
    setup_films(tmp_path)
    (tmp_path/"holes.drl").write_text("M48\nMETRIC\nT01C0.1\nT02C0.3\n%\nT01\nX5.0Y5.0\nT02\nX5.32258Y5.0\nM30\n")
    meta=dict(plated=True,process="mechanical",start_layer=1,end_layer=2,alignment_confirmed=True,
        hole_attributes={"0":dict(kind="via",resin_filled=True),"1":dict(kind="pin",resin_filled=False,is_large=True)})
    config=dict(drills={"holes.drl":meta},hole_process_rules=dict(source="fab drawing",large_hole_diameter_compensation_mm=.05))
    (tmp_path/"dfm_geometry.json").write_text(json.dumps(config))
    bundle=analyze_gerbers(tmp_path,layer_count=2)
    rows=by_rule(dict(measurements=bundle["hole_measurements"]),"resin_center")
    assert rows[0]["status"]=="fail" and rows[0]["measured"]==pytest.approx(12.7*.0254)
    assert rows[0]["diameter_compensation_mm"]==.05
    pcb=attach_gerber_result(analyze_design({}),bundle)
    assert any(r["field"]=="hole_process_resin_center" and r["status"]=="fail" for r in pcb["items"])
    assert not pcb["releasable"]
    issue=next(r for r in pcb["issues"] if r.get("field")=="hole_process_resin_center")
    assert issue["member_ids"]
    wb=build_dfm_workbook(pcb)
    assert "孔工艺实测" in wb.sheetnames and wb["孔工艺实测"].max_row>=2
    wb.save(tmp_path/"r19.xlsx");wb.close()


def test_extracta_hole_contract_preserves_span_not_padstack_guess():
    from src.adapters.extracta_objects import pcb_geometry_options
    payload=dict(updates=dict(layers=["TOP","IN1","IN2","BOTTOM"]),objects=dict(holes=[
        dict(kind="VIA",x_mm=1,y_mm=2,drill_mm=.1,start_layer="TOP",end_layer="IN2",source="pads.out",
             resin_filled=True,net="GND")]))
    row=pcb_geometry_options(payload,4,True)["manufacturing_holes"]["holes"][0]
    assert (row["start_layer"],row["end_layer"],row["resin_filled"])==(1,3,True)
    assert row["kind"]=="via" and row["diameter_mm"]==.1


def test_process_rules_reject_nan_bool_and_unnamed_source():
    for rules in (dict(inner_copper_min_mm=float("nan"),source="fab"),dict(inner_copper_min_mm=True,source="fab"),
                  dict(inner_copper_min_mm=.2)):
        with pytest.raises(ValueError):scan_hole_manufacturing([],[],6,dict(hole_process_rules=rules))


def odb_process_fixture(path):
    from tools.test_manufacturing_coordination import write_zip
    definitions=[("SIGNAL","top"),("SIGNAL","inner2"),("SIGNAL","inner3"),("SIGNAL","bottom")]
    matrix="STEP {\nNAME=PCB\n}\n"+"".join(f"LAYER {{\nROW={i}\nCONTEXT=BOARD\nTYPE={kind}\nNAME={name}\nPOLARITY=POSITIVE\n}}\n"
                                             for i,(kind,name) in enumerate(definitions,1))
    matrix+="LAYER {\nROW=5\nCONTEXT=BOARD\nTYPE=DRILL\nNAME=drill12\nSTART_NAME=top\nEND_NAME=inner2\n}\n"
    files={"job/matrix/matrix":matrix.encode(),"job/misc/info":b"ODB_VERSION_MAJOR=8\nODB_VERSION_MINOR=0\n",
           "job/steps/pcb/layers/drill12/features":b"U MM\n$0 r100\n$1 r300\nP 1 1 0 P 0 8 0\nP 1.32258 1 1 P 0 8 0\n",
           "job/steps/pcb/eda/data":b"LYR inner2 drill12\nNET VCC\nSNT VIA\nFID C 0 0\nNET GND\nSNT VIA\nFID H 1 0\n"}
    for name in ("top","inner2","inner3","bottom"):
        files[f"job/steps/pcb/layers/{name}/features"]=b"U MM\n$0 r100\nP 1.15 1 0 P 0 8 0\n"
    options=dict(hole_process_rules=dict(source="fabrication Rev A",inner_copper_min_mm=.1,
        overlap_policy="forbid_shared_volume",large_hole_diameter_compensation_mm=.05),
        odb_hole_attributes={"drill12:0":dict(kind="via",resin_filled=True),
                             "drill12:1":dict(kind="pin",resin_filled=False,is_large=True)})
    files["job/dfm_geometry.json"]=json.dumps(options).encode()
    write_zip(path,files)


def test_odb_reads_inner_layers_native_spans_and_document_rules(tmp_path):
    from src.odb_dfm import analyze_odb
    path=tmp_path/"process.zip";odb_process_fixture(path)
    result=analyze_odb(path)
    assert result["copper_layer_count"]==4
    assert any(r["name"]=="inner2" for r in result["parsed_layers"])
    resin=by_rule(dict(measurements=result["hole_measurements"]),"resin_center")[0]
    assert resin["status"]=="fail" and resin["measured"]==pytest.approx(12.7*.0254)
    inner=by_rule(dict(measurements=result["hole_measurements"]),"inner_copper")[0]
    assert inner["layer"]=="L2" and inner["measured"]==pytest.approx(.05,abs=.002)
    assert inner["status"]=="fail" and inner["rule_source"]=="fabrication Rev A"
    assert result["verdict_code"]=="fail" and not result["releasable"]
    json.dumps(result,allow_nan=False)


def test_default_gui_is_white_original_comparison_not_sidebar():
    import tkinter as tk
    from src.ui.dfm_dialog import DFMDialog
    from src.ui.theme import COLORS
    from tools.tk_env import tk_unavailable
    try:root=tk.Tk()
    except tk.TclError as exc:
        if tk_unavailable(exc):pytest.skip(str(exc))
        raise
    root.withdraw()
    with patch("src.ui.prefs.load_prefs",return_value={"ui_layout":"classic","ui_theme":"dark"}),patch("src.ui.prefs.save_prefs"):
        ui=DFMDialog(root,standalone=True,auto_process_brd=False)
        try:
            root.geometry("1440x900");root.deiconify();root.update()
            assert ui._classic_layout and ui.color_mode.get()=="Light" and COLORS["card"]=="#FFFFFF"
            assert not hasattr(ui,"nav_host")
            assert ui.params.winfo_viewable() and ui.results.winfo_viewable()
            assert ui.workbench.select()==str(ui.brd_body)
            ui.results.show_hole_measurements([dict(item="孔铜距离",status="fail",measured=.1,capability=.2,
                object_id="V1",layer="L2",note="file",rule_source="fab")])
            assert ui.results.hole_tree.item("0","values")[0]=="不符合"
            assert ui.results.result_filter.get()=="不符合 / 待复核"
        finally:ui._finish_close()


def test_packaged_diagnostic_obeys_license_before_work(tmp_path):
    from evan_dfm import main
    path=tmp_path/"blocked.json"
    with patch("src.bootstrap.prepare_startup",side_effect=ValueError("授权无效")),patch("src.application.hole_process_diagnostic.check_hole_process") as run:
        assert main(["--check-hole-process",str(path)])==1
        run.assert_not_called()
    assert not json.loads(path.read_text(encoding="utf-8"))["valid"]


def test_hole_process_packaged_acceptance_service(tmp_path):
    from src.application.hole_process_diagnostic import check_hole_process
    result=check_hole_process(tmp_path/"check.json")
    assert result["valid"] and not result["releasable"]
    assert result["measured_center_mil"]==pytest.approx(12.7)
    assert result["compensation_diameter_mm"]==.05
