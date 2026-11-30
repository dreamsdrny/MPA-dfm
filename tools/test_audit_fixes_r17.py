"""Regression contracts for the six 2026-11-30 audit fixes (not only fixture counts)."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import time
import threading
from unittest.mock import patch

import openpyxl
import pytest
from PIL import Image
from shapely.geometry import box

from src.domain.finding_identity import tag_finding
from src.domain.pcb_coverage import coverage_rows
from src.domain.pcb_rules import _num, _to_mm
from src.domain.pcb_issues import _items_to_issues, group_issues, issue_locations
from src.domain.inspection_state import reconcile_inspections
from src.domain.results import summarize
from src.domain.smt_rules import summarize_smt


def test_placeholder_does_not_count_as_a_judgment_and_keeps_need():
    rows, stats = coverage_rows({"drill": {"min_mech_drill": {"value": .2, "unit": "mm"}}}, {},
        [dict(item="最小机械钻孔", field="min_mech_drill", status="info", design=None)], _num, _to_mm)
    assert not rows and stats["judged_total"] == 0 and stats["missing"] == 1
    assert stats["ledger"][0]["state"] == "缺数据" and stats["ledger"][0]["need"]


def test_partial_capability_evidence_remains_partial_and_idempotent():
    items = [dict(item="丝印到阻焊", field="silkscreen_to_mask", status="info", design=None, source="能力库")]
    _, stats = coverage_rows({"silkscreen": {"min_to_solder_mask": {"value": .2, "unit": "mm"}}}, {}, items, _num, _to_mm)
    result = dict(items=items, capability_coverage=stats,
        issues=_items_to_issues(items),
        inspection_evidence=[dict(check_key="silkscreen_to_mask", inspected=True, complete=False, scope="TOP")])
    reconcile_inspections(result)
    assert stats["judged_total"] == 0 and stats["missing"] == 1 and stats["partial"] == 1
    assert stats["ledger"][0]["state"] == "部分检查" and stats["ledger"][0]["need"]
    assert result["issues"][0]["coverage_state"]=="部分检查"
    before = deepcopy(stats)
    reconcile_inspections(result)
    assert result["capability_coverage"] == before


def test_unjudged_marker_survives_actual_item_issue_workbook_pipeline():
    from src.adapters.pcb_report import build_dfm_workbook
    items = [dict(item="孔壁粗糙度", category="钻孔", status="info", design=None, capability=.03,
                  unit="mm", message="没有检测报告", coverage_state="未接入", field="roughness")]
    issues = _items_to_issues(items)
    wb = build_dfm_workbook(dict(issues=issues, items=items))
    assert issues[0]["coverage_state"] == "未接入"
    assert wb["Issue summary"].cell(5,7).value == "未接入·未判定"
    wb.close()


@pytest.mark.parametrize("field", ["object_findings", "bom_findings", "assembly_findings", "supplement_findings"])
def test_any_smt_failure_has_fail_in_normalized_summary(field):
    result = dict(items=[dict(status="pass", field="spacing", severity="high")],
                  manual_requirements=[], **{field:[dict(status="fail", severity="high")]})
    if field in ("bom_findings", "assembly_findings"):
        summarize_smt(result)
        assert result["verdict"] == "不符合所选能力"
    summary = summarize("smt", result)
    assert summary.verdict.value == "fail" and not summary.releasable


def test_same_label_layer_different_thresholds_have_disjoint_members():
    issues = [dict(rule="铜间距", code=f"A{i}", required=limit, unit="mm", layer="TOP", severity="高")
              for i,limit in enumerate((.1,.2))]
    points = [dict(item="铜间距", required=limit, unit="mm", layer="TOP", x_mm=i, y_mm=i, refdes=f"R{i}")
              for i,limit in enumerate((.1,.2))]
    groups = group_issues(issues, points)
    assert len(groups)==2 and {g["coordinate_count"] for g in groups}=={1}
    assert set(groups[0]["member_ids"]).isdisjoint(groups[1]["member_ids"])
    for g in groups:
        assert [p["required"] for p in issue_locations(g,points)] == [g["required"]]
    # Zero/None and close but unequal limits must not collide.
    zero=dict(issues[0],required=0)
    assert len(group_issues([zero,dict(zero,required=None)]))==2
    assert len(group_issues([dict(zero,required=.10000001),dict(zero,required=.10000002)]))==2


def test_explicit_membership_is_not_rejoined_by_mutable_label():
    point=tag_finding(dict(field="spacing",item="旧标题",required=.1,unit="mm",layer="TOP",x_mm=1,y_mm=2))
    issue=dict(rule="更换标题",code="A1",severity="高",required=.1,unit="mm",member_ids=[point["finding_id"]])
    g=group_issues([issue],[point])[0]
    assert issue_locations(g,[point])==[point]


def test_scan_adapter_assigns_ids_before_grouping():
    from src.adapters.gerber_analysis import attach_gerber_result
    checks=[dict(item="间距",field="gerber_copper_spacing",layer="TOP",capability=limit,
        measured=.05,x_mm=i,y_mm=i,status="fail",source="same.gtl",note="",unit="mm")
        for i,limit in enumerate((.1,.2))]
    bundle=dict(checks=checks,parsed_layers=[],errors=[],folder="",copper_um=None,
        mask_bridge_checks=[],copper_layer_checks=[],source_label="Gerber")
    result=attach_gerber_result(dict(items=[],issues=[],coverage={}),bundle)
    groups=group_issues(result["issues"],result["problem_locations"])
    assert len(groups)==2
    for group in groups:
        assert group["coordinate_count"]==1 and len(group["member_ids"])==1
        point=issue_locations(group,result["problem_locations"])[0]
        assert point["rule_id"]==group["rule_id"] and point["limit_id"]==group["limit_id"]
        assert point["capability"]==group["required"]


def test_transparent_upper_hole_reveals_lower_layer():
    from src.domain.geometry_view import build_view_model
    from src.adapters.geometry_raster import render_png, BACKGROUND_RGB
    model=build_view_model([dict(name="BOTTOM",role="copper",geometry=box(0,0,10,10)),
        dict(name="TOP",role="mask",geometry=box(0,0,10,10).difference(box(3,3,7,7)))])
    image,stats=render_png(model,[0,0,10,10],(400,400),scale_bar=False)
    lower,_=render_png(model,[0,0,10,10],(400,400),layers=[model["layers"][0]],scale_bar=False)
    assert Image.open(BytesIO(image)).getpixel((200,216))!=BACKGROUND_RGB
    assert Image.open(BytesIO(image)).getpixel((200,216))==Image.open(BytesIO(lower)).getpixel((200,216))


def test_analysis_view_rejects_changed_film_and_keeps_zero_values(tmp_path):
    from tools.test_gerber_standalone import films
    from src.application.geometry_view import result_view, _issue_rows
    from src.infrastructure.snapshots import capture_sources
    folder=tmp_path/"films";films(folder)
    result=dict(gerber_folder=str(folder),input_fingerprints=capture_sources([folder]))
    assert result_view(result)["model"]["layers"]
    source=folder/"board.gtl";source.write_text(source.read_text()+"G04 changed*\n")
    with pytest.raises(ValueError,match="变化"):result_view(result)
    assert _issue_rows(dict(issues=[dict(measured=0,design=9,required=0,capability=3)]))[0]["measured"]==0


def test_report_full_member_table_preserves_headers_after_final_save(tmp_path):
    from src.adapters.workbench_report import export_report
    points=[dict(item="间距",required=.1,unit="mm",layer="TOP",x_mm=i,y_mm=i,refdes=f"R{i}") for i in range(3105)]
    pcb=dict(items=[],issues=[dict(rule="间距",code="A1",severity="高",layer="TOP",required=.1,unit="mm")],
             problem_locations=points,coverage={})
    target=tmp_path/"report.xlsx";export_report("pcb",target,pcb=pcb)
    wb=openpyxl.load_workbook(target)
    page=wb["Issue1"]
    assert page.freeze_panes=="A9" and page.cell(8,3).value=="位号"
    actual=[row for row in page.iter_rows(min_row=9,values_only=True) if isinstance(row[0],int)]
    assert len(actual)==3105 and actual[-1][2]=="R3104"
    wb.close()


@pytest.fixture
def root():
    import tkinter as tk
    from tools.tk_env import tk_unavailable
    try: root=tk.Tk()
    except tk.TclError as exc:
        if tk_unavailable(exc):pytest.skip(str(exc))
        raise
    root.withdraw()
    yield root
    root.destroy()


def pump(root,until,seconds=4):
    deadline=time.monotonic()+seconds
    root.update()  # process newly mapped geometry before inspecting a condition
    while time.monotonic()<deadline and not until():
        root.update();time.sleep(.01)
    assert until()


def test_wheel_stops_and_restores_high_resolution_with_bounded_queue(root):
    from src.ui.geometry_viewer import GeometryViewer
    from src.domain.geometry_view import build_view_model
    view=GeometryViewer(root);view.pack(fill="both",expand=True)
    root.geometry("1000x700");root.deiconify()
    view.set_model(build_view_model([dict(name="A",role="copper",geometry=box(0,0,10,10))]))
    pump(root,lambda:view._photo is not None and view._photo.width()==view.canvas.winfo_width())
    view._wheel(type("E",(),dict(delta=120,x=200,y=180))())
    pump(root,lambda:not view._interactive and view._settle_job is None and
         view._photo.width()==view.canvas.winfo_width() and view._job is None)
    before=view.revision
    deadline=time.monotonic()+.5
    while time.monotonic()<deadline:root.update();time.sleep(.01)
    assert view.revision==before and view._requests.maxsize==view._results.maxsize==1
    for i in range(50):view._latest_put(view._requests,(view.revision-1,None,None,None,None,False))
    assert view._requests.qsize()<=1
    assert len(view.canvas.find_all())==1
    view.destroy()


def test_only_one_animation_timer_and_error_does_not_complete_stages(root):
    from src.ui.progress_matrix import ProgressMatrix
    view=ProgressMatrix(root)
    view.start(["a","b","c","d"])
    view.advance("b");view.advance("c")
    assert len(root.tk.call("after","info"))==1
    view.finish("error")
    assert not root.tk.call("after","info")
    assert view.snapshot()["completed"]==2 and view.snapshot()["target"]<1
    view.destroy()


def test_idle_matrix_is_drawn_at_actual_mapped_size(root):
    from src.ui.progress_matrix import ProgressMatrix
    view=ProgressMatrix(root,width=340,height=112,columns=18,rows=5)
    view.pack();root.deiconify();root.update()
    dots=[item for item in view.find_all() if view.type(item)=="oval"]
    assert len(dots)==90
    for item in dots:
        x0,y0,x1,y1=view.coords(item)
        assert 0 < x0 < x1 < view.winfo_width()
        assert 0 < y0 < y1 < view.winfo_height()-20
    view.destroy()


def test_semantic_tabs_do_not_relabel_or_hide_locations(root):
    from src.ui.dfm_results import ResultPanel
    panel=ResultPanel(root)
    panel.show_components([])
    assert panel.nb.tab(panel.location_tab,"text")=="问题 X/Y 坐标"
    panel.set_input_mode(True)
    assert panel.nb.tab(panel.component_tab,"state")=="hidden"
    assert panel.nb.tab(panel.location_tab,"state")!="hidden"
    panel.set_input_mode(False)
    assert panel.nb.tab(panel.component_tab,"state")=="normal"
    panel.destroy()


def test_all_measured_geometry_is_not_a_gap():
    from src.application.overall_analysis import has_inspection_gaps
    assert not has_inspection_gaps(dict(geometry_coverage=[dict(status="measured")]))
    assert has_inspection_gaps(smt=dict(assembly_coverage=[dict(phase="partial",missing=1)]))


def test_overview_purpose_is_explicit_and_routes_verified_inputs(tmp_path):
    from tools.test_workbench_ui import WorkbenchUI
    from tools.test_gerber_standalone import films
    t=WorkbenchUI();t.setUp()
    try:
        ui=t.dialog
        folder=tmp_path/"films";films(folder)
        ui._load_viewer("gerber",str(folder))
        t.wait(lambda:not ui.tasks.pending,timeout=20)
        state=ui.viewer_models["gerber"]
        assert state["purpose"].get()=="仅查看"
        assert not ui.gerber_panel.source.get() and state["loaded"]
        state["purpose"].set("参与本轮分析");ui._apply_viewer_input("gerber")
        t.wait(lambda:not ui.tasks.pending,timeout=20)
        assert ui.gerber_panel.source.get()==str(folder)
        assert ui.gerber_panel.info
        # BRD-bound ODB must populate both services, never silently assert alignment.
        t.import_board()
        odb=tmp_path/"job.zip"
        from tools.test_pcb_object_checks import odb_job
        odb_job(odb)
        ui._load_viewer("odb",str(odb))
        t.wait(lambda:not ui.tasks.pending,timeout=20)
        state=ui.viewer_models["odb"]
        state["purpose"].set("参与本轮分析");ui._apply_viewer_input("odb")
        t.wait(lambda:not ui.tasks.pending,timeout=20)
        assert ui.odb_path.get()==ui.smt.odb_path.get()==str(odb.resolve())
        assert ui.odb_step.get()==ui.smt.odb_step.get()=="PCB"
        assert not ui.smt.odb_confirmed.get()
    finally:
        t.dialog.tasks.pending.clear();t.tearDown()


def test_combined_uses_one_group_list_and_one_image_owner(tmp_path):
    from tools.test_issue_pictures import pcb_fixture
    from tools.test_workbench_report import Reports
    from src.adapters.workbench_report import build_combined_workbook
    Reports.setUpClass()
    pcb=pcb_fixture(tmp_path)
    wb=build_combined_workbook(pcb,Reports.smt)
    assert [s for s in wb.sheetnames if s.endswith("Issue summary")]==["Issue summary"]
    assert sum(len(ws._images) for ws in wb if "Issue" in ws.title)==len(wb["Issue summary"]._images)
    for row in wb["Issue summary"]:
        for cell in row:
            if cell.hyperlink:
                assert cell.hyperlink.target.split("'")[1] in wb.sheetnames
    wb.close()


def test_smt_stage_progress_reaches_overall_service_without_tk_access():
    from src.application.overall_analysis import compute_smt_snapshot
    from src.adapters.smt_configuration import load_smt_profile
    doc=load_smt_profile(Path(__file__).resolve().parents[1]/"config/suppliers/smt/smt_capability_txd.yaml")
    stages=[]
    snapshot=dict(doc=doc,key="smt",fields=[],overrides={},auto_sources=False)
    result=compute_smt_snapshot(snapshot,{},None,progress=stages.append)
    assert stages==["rules"] and result["items"]


def test_resize_reflow_does_not_livelock_startup(root):
    from src.ui.responsive import FlowBar
    bar=FlowBar(root);bar.pack(fill="x")
    from tkinter import ttk
    for i in range(10):bar.add(ttk.Button(bar,text="用途选择 "+str(i)))
    root.geometry("600x400");root.deiconify()
    root.update_idletasks()
    pump(root,lambda:bar._job is None)
    bar.destroy()


def test_fullscreen_escape_restores_window_instead_of_destroying(root):
    from src.ui.geometry_viewer import open_viewer
    from src.domain.geometry_view import build_view_model
    window=open_viewer(root,build_view_model([dict(name="A",role="copper",geometry=box(0,0,10,10))]))
    window.geometry("900x650+20+20");window.deiconify()
    root.update()
    window.viewer.toggle_fullscreen()
    root.update()
    assert window.viewer._fullscreen
    window._escape()
    root.update()
    assert window.winfo_exists() and not window.viewer._fullscreen
    window.destroy()


def test_final_excel_contains_only_correct_threshold_members(tmp_path):
    from src.adapters.workbench_report import export_report
    issues=[dict(rule="同名",code=f"A{i}",severity="高",required=limit,unit="mm",layer="TOP")
            for i,limit in enumerate((.1,.2))]
    points=[dict(item="同名",required=limit,unit="mm",layer="TOP",x_mm=i,y_mm=i,refdes=f"R{i}")
            for i,limit in enumerate((.1,.2))]
    path=tmp_path/"limits.xlsx"
    export_report("pcb",path,pcb=dict(items=[],issues=issues,problem_locations=points,coverage={}))
    wb=openpyxl.load_workbook(path)
    assert [wb[f"Issue{i+1}"].cell(9,3).value for i in range(2)]==["R0","R1"]
    assert [wb[f"Issue{i+1}"].cell(10,3).value for i in range(2)]==[None,None]
    wb.close()


def test_smt_summary_links_every_member_without_duplicate_images():
    from openpyxl import Workbook
    from src.adapters.issue_pictures import add_issue_summary,smt_entries
    findings=[dict(field="spacing",side="TOP",refdes=f"R{i}",other_refdes=f"C{i}",status="fail",
                   x_mm=i,y_mm=i,actual=.05,requirement=.1,unit="mm",label="spacing",reason="too close")
              for i in range(12)]
    entries=smt_entries(dict(items=[],object_findings=findings))
    assert len(entries)==1
    wb=Workbook();wb.remove(wb.active)
    add_issue_summary(wb,entries,smt={})
    link=wb["Issue summary"].cell(2,3).hyperlink.target
    detail=wb[link.split("'")[1]]
    assert detail.max_row==17 and detail.cell(17,3).value=="R11"
    assert not detail._images and detail.freeze_panes=="A6"
    wb.close()


def test_slow_render_drops_stale_frame_and_never_builds_backlog(root):
    from src.ui.geometry_viewer import GeometryViewer
    from src.domain.geometry_view import build_view_model
    from src.application.geometry_view import render_view
    view=GeometryViewer(root);view.pack(fill="both",expand=True)
    root.geometry("1000x700");root.deiconify();root.update()
    entered=threading.Event();release=threading.Event();calls=[]
    def slow(model,area,size,**options):
        calls.append(tuple(area))
        if len(calls)==1:
            entered.set()
            if not release.wait(5):raise TimeoutError("test release timeout")
        return render_view(model,area,size,**options)
    with patch("src.application.geometry_view.render_view",side_effect=slow):
        view.set_model(build_view_model([dict(name="A",role="copper",geometry=box(0,0,10,10))]))
        pump(root,entered.is_set)
        for i in range(30):
            view.area=[i,i,i+10,i+10]
            view._schedule(immediate=True)
            view._request()
        assert view._requests.qsize()==1 and view._photo is None
        last=tuple(view.area)
        release.set()
        pump(root,lambda:view._photo is not None and not view._requests.qsize())
        # Window mapping may request the latest viewport more than once at a
        # new pixel size, but none of the 29 superseded viewports may render.
        assert calls[-1]==last and all(area==last for area in calls[1:])
        assert len(calls)<6 and view._requests.qsize()<=1
    view.destroy()


def test_changed_cached_view_is_rejected_before_open(tmp_path):
    from src.application.geometry_view import gerber_view,verify_view_sources
    from tools.test_gerber_standalone import films
    folder=tmp_path/"films";films(folder)
    cached=gerber_view(folder)
    verify_view_sources(cached)
    target=folder/"board.gtl";target.write_text(target.read_text()+"G04 changed*\n")
    with pytest.raises(ValueError,match="变化"):verify_view_sources(cached)
