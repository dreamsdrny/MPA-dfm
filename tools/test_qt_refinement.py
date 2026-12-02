"""GUI execution, additional IPC geometry and source-bound network regression."""
import threading
from unittest.mock import patch

import pytest
from shapely import from_wkb
from shapely.geometry import Point, box

from tools.test_deep_manufacturing_qt import ipc_fixture, wait, film
from src.adapters.ipc2581_reader import parse_ipc2581
from src.domain.net_connectivity import check_connectivity


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_ipc_scaled_dictionary_stroke_width_and_location(tmp_path):
    from defusedxml.ElementTree import fromstring
    from src.adapters.ipc2581_geometry import GeometryDecoder
    decoder=GeometryDecoder(1)
    entry=fromstring('<EntryUser><UserSpecial><Line startX="0" startY="0" endX="2" endY="0"><LineDesc lineWidth="0.1"/></Line></UserSpecial></EntryUser>')
    decoder.user["line"]=(decoder,entry)
    ref=fromstring('<Features><Xform scale="2" rotation="90"/><Location x="3" y="4"/><UserPrimitiveRef id="line"/></Features>')
    shape,_=decoder.decode(ref)
    strokes=decoder.strokes(ref)
    assert strokes[0][1]==pytest.approx(.2)
    assert [shape.centroid.x,shape.centroid.y]==pytest.approx([3,6])
    assert shape.equals_exact(strokes[0][0],1e-8)
    nested=fromstring('<UserPrimitiveRef id="line"><Xform scale="3"/><Location x="1" y="2"/></UserPrimitiveRef>')
    shape,_=decoder.decode(nested)
    assert decoder.strokes(nested)[0][1]==pytest.approx(.3)
    assert [shape.centroid.x,shape.centroid.y]==pytest.approx([4,2])


def test_ipc_slot_cavity_transforms_and_does_not_guess_cutter(tmp_path):
    extra='<LayerFeature layerRef="DRILL"><Set net="GND"><SlotCavity name="S1" platingStatus="NONPLATED"><Xform rotation="90"/><Location x="4" y="2"/><Oval width="2" height="0.5"/></SlotCavity></Set></LayerFeature>'
    data=parse_ipc2581(ipc_fixture(tmp_path/"slot.xml",extra))
    hole=next(h for h in data["holes"] if h["id"]=="S1")
    assert hole["diameter_mm"] is None and hole["process"] is None and hole["plated"] is False
    shape=from_wkb(hole["geometry_wkb"])
    assert shape.bounds==pytest.approx((3.75,1,4.25,3))
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    imported=import_deep_source(tmp_path/"slot.xml","ipc2581")
    out=analyze_deep_source(imported,DeepRequest(str(tmp_path/"slot.xml"),"ipc2581",options={"hole_attributes":{"S1":{"process":"mechanical"}}}))
    assert not any(r["check_key"]=="min_mech_drill" and r.get("inspected") for r in out["result"]["inspection_evidence"])
    assert out["result"]["layer_measurements"]


def test_ipc_partial_rounding_and_chamfer_geometry():
    from defusedxml.ElementTree import fromstring
    from src.adapters.ipc2581_geometry import GeometryDecoder
    decoder=GeometryDecoder(1)
    round_shape,_=decoder.decode(fromstring('<RectRound width="2" height="2" radius="0.5" upperLeft="true" upperRight="false" lowerLeft="false" lowerRight="false"/>'))
    assert round_shape.covers(Point(1,1)) and not round_shape.covers(Point(-1,1))
    assert round_shape.area==pytest.approx(4-(1-3.141592653589793/4)*.25,abs=.0001)
    chamfer,_=decoder.decode(fromstring('<RectCham width="2" height="2" chamfer="0.4"/>'))
    assert chamfer.area==pytest.approx(4-4*.4*.4/2)


def test_network_counts_missing_terminals_and_locates_open_without_fake_zero():
    f=film("TOP",box(0,0,1,1).union(box(3,0,4,1)))
    terminals=[dict(refdes=ref,pin="1",net="GND",layer="TOP",geometry_wkb=Point(x,.5).buffer(.1).wkb_hex)
               for ref,x in (("R1",.5),("R2",3.5))]
    logical={"GND":[dict(refdes="R1",pin="1"),dict(refdes="R2",pin="1"),dict(refdes="R3",pin="1")]}
    r=check_connectivity([f],terminals,logical_nets=logical)
    row=r["net_summaries"][0]
    assert row["expected_terminals"]==3 and row["matched_terminals"]==2 and row["physical_components"]==2
    finding=r["findings"][0]
    assert finding["measured"]==2 and len(finding["witness_mm"])==2
    assert finding["witness_mm"][0][0]==1 and finding["witness_mm"][1][0]==3
    assert finding["status"]=="warn_limit" and not r["complete"]


def test_independent_copper_spacing_is_measured_with_witness():
    from src.domain.layer_measurements import measure_layer_spacing
    shape=box(0,0,1,1).union(box(1.2,0,2.2,1)).union(box(8,0,9,1))
    r=measure_layer_spacing(shape)
    assert r["stats"]["complete"] and r["min_component_spacing"]["measured"]==pytest.approx(.2)
    assert len(r["min_component_spacing"]["witness_mm"])==2
    one=measure_layer_spacing(box(0,0,1,1))
    assert one["min_component_spacing"] is None  # No pair != infinite gap


def test_neck_witness_belongs_to_split_not_equal_width_dead_end():
    from shapely.ops import unary_union
    from src.domain.layer_measurements import measure_layer_width
    shape=unary_union([box(0,0,2,2),box(2,.9,4,1.1),box(4,0,6,2),box(-1,.9,0,1.1)])
    neck=measure_layer_width(shape)["min_neck_width"]
    assert neck["measured"]==pytest.approx(.2) and 2<=neck["x_mm"]<=4
    assert neck["local_split_verified"]


def test_valid_net_tie_does_not_get_overridden_by_later_invalid_region():
    f=film("TOP",box(0,0,1,1),"A")
    f["records"].append(dict(net="B",polarity="P",geometry_wkb=box(0,0,1,1).wkb_hex))
    ties=[dict(nets=["A","B"],layer="TOP",source="explicit fixture",geometry_wkb=box(-1,-1,2,2).wkb_hex),
          dict(nets=["A","B"],layer="TOP",source="other region",geometry_wkb=box(5,5,6,6).wkb_hex)]
    r=check_connectivity([f],net_ties=ties)
    assert not any(row["check_key"]=="net_short" for row in r["findings"])


def test_virtual_table_numeric_sort_status_filter_and_full_details(app):
    from src.ui.qt_tables import table,TablePanel
    from PySide6.QtCore import Qt
    view,model,proxy=table([("design","值"),("status","状态"),("note","说明")],[
        dict(design=10,status="fail",note="ten"),dict(design=2,status="pass",note="two"),dict(design=0,status="info",note="zero")])
    panel=TablePanel(view,model,proxy);panel.show();app.processEvents()
    try:
        proxy.sort(0,Qt.SortOrder.AscendingOrder)
        assert [proxy.index(i,0).data() for i in range(3)]==["0","2","10"]
        panel.status.setCurrentIndex(1);app.processEvents()
        assert proxy.rowCount()==1 and "1 / 3" in panel.count.text()
        view.selectRow(0);app.processEvents()
        assert "ten" in panel.details.toPlainText()
        panel.search.setText("absent");app.processEvents()
        assert proxy.rowCount()==0
    finally:panel.close()


def test_stale_analysis_and_failures_do_not_restore_results(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    started=threading.Event();release=threading.Event()
    window=QtWorkbench();errors=[];window._error=errors.append
    p=ipc_fixture(tmp_path/"board.xml")
    window.load_source(str(p),"ipc2581");wait(app,lambda:not window.tasks.pending)
    def delayed(*args):
        started.set();assert release.wait(5)
        return dict(result={"items":[],"verdict":"stale"},model=None)
    try:
        with patch("src.ui.qt_workbench.analyze_source",side_effect=delayed):
            window.run_analysis();assert started.wait(2)
            window.invalidate();release.set();wait(app,lambda:not window.tasks.pending)
        assert window.result is None and window.check_model.rowCount()==0
        with patch("src.ui.qt_workbench.analyze_source",side_effect=ValueError("explicit failure")):
            window.run_analysis();wait(app,lambda:not window.tasks.pending)
        assert window.result is None and "explicit failure" in window.summary.toPlainText()
        assert errors==["explicit failure"]
    finally:
        release.set();window.close();app.processEvents()


def test_source_change_before_locate_clears_result(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    window=QtWorkbench();errors=[];window._error=errors.append
    p=ipc_fixture(tmp_path/"source.xml")
    window.load_source(str(p),"ipc2581");wait(app,lambda:not window.tasks.pending)
    window.run_analysis();wait(app,lambda:not window.tasks.pending)
    try:
        assert window.result and window.width_model.rowCount()
        p.write_bytes(p.read_bytes()+b" ")
        window._locate_width(window.width_table.model().index(0,0))
        wait(app,lambda:not window.tasks.pending)
        assert window.result is None and errors
    finally:window.close();app.processEvents()


def test_network_empty_filter_clears_geometry_and_closes_safely(app):
    from src.ui.qt_workbench import NetworkDialog
    from src.application.import_first_fixture import network_view_fixture
    dialog=NetworkDialog(network_view_fixture());dialog.show();app.processEvents()
    try:
        wait(app,lambda:not dialog.tasks.pending)
        dialog.search.setText("not-a-real-net");app.processEvents()
        assert dialog.proxy.rowCount()==0 and not dialog.board.view.model.get("layers")
        dialog.search.clear();app.processEvents()
        wait(app,lambda:not dialog.tasks.pending)
        assert dialog.tree.currentIndex().isValid() and dialog.board.view.model.get("layers")
        dialog.reject();app.processEvents()
        assert not dialog.isVisible()
    finally:dialog.close();app.processEvents()


def test_close_cancels_and_automatically_exits_after_worker_cleanup(app):
    from src.ui.qt_workbench import QtWorkbench
    started=threading.Event();release=threading.Event()
    window=QtWorkbench();window._error=lambda text:None;window.show();app.processEvents()
    def work(progress):started.set();release.wait(5);return None
    try:
        window.tasks.submit("slow",work,lambda _:None,lambda _:None)
        assert started.wait(2)
        window.close();assert window.close_requested
        release.set();wait(app,lambda:not window.tasks.pending and not window.isVisible())
    finally:release.set();window.close();app.processEvents()


def test_export_uses_snapshot_taken_before_modal_dialogs(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from PySide6.QtWidgets import QDialog
    w=QtWorkbench();errors=[];w._error=errors.append
    snapshot={"items":[],"verdict":"original","analyzed_design":{"board_name":"A"}}
    w.result=snapshot
    captured=[]
    def choose(_dialog):
        w.invalidate()
        return QDialog.DialogCode.Accepted
    def export(kind,path,pcb,smt,meta):
        captured.append(pcb)
        return [path]
    try:
        with patch("src.ui.qt_workbench.QDialog.exec",choose),\
             patch("src.ui.qt_workbench.QFileDialog.getSaveFileName",return_value=(str(tmp_path/"r.xlsx"),"")),\
             patch("src.application.reports.export_report",side_effect=export):
            w.export_report();wait(app,lambda:not w.tasks.pending)
        assert not errors and captured==[snapshot] and w.result is None
        assert "快照" in w.report_state.toPlainText()
    finally:w.close();app.processEvents()


def test_report_option_lists_support_all_none_and_shift_range(app):
    from src.ui.qt_workbench import QtWorkbench
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QTabWidget
    from tools.test_review_report import priority_fixture
    w=QtWorkbench();options=w._report_options(priority_fixture(),None)
    dialog=options["dialog"];dialog.show();app.processEvents()
    try:
        content,low=options["content"],options["low"]
        assert content.count()==9 and low.count()==2
        labels=[content.item(i).text() for i in range(content.count())]
        low_index=labels.index("低优先级问题点（低 / Info）")
        assert all(content.is_checked(i) for i in (0,1,2))
        assert not content.is_checked(low_index)
        content.set_all(False);assert not any(content.checked_states())
        content.set_all(True);assert all(content.checked_states())
        QTest.mouseClick(content.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                         content.visualItemRect(content.item(1)).center())
        QTest.mouseClick(content.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ShiftModifier,
                         content.visualItemRect(content.item(3)).center())
        assert content.checked_states()==[True,False,False,False,True,True,True,True,True]
        QTest.mouseClick(content.viewport(),Qt.MouseButton.RightButton,Qt.KeyboardModifier.NoModifier,
                         content.visualItemRect(content.item(2)).center())
        assert content.is_checked(2)
        content.set_all(False);content.invert();assert all(content.checked_states())
        content.invert();assert not any(content.checked_states())
        tabs=next(view for view in dialog.findChildren(QTabWidget))
        content.item(low_index).setCheckState(Qt.CheckState.Checked)
        assert not tabs.isTabEnabled(2)
        content.item(low_index).setCheckState(Qt.CheckState.Unchecked)
        assert tabs.isTabEnabled(2)
        low.set_all(True);assert all(low.checked_states())
        low.set_all(False);assert not any(low.checked_states())
        QTest.mouseClick(low.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                         low.visualItemRect(low.item(0)).center())
        QTest.mouseClick(low.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ShiftModifier,
                         low.visualItemRect(low.item(1)).center())
        assert low.checked_states()==[True,True]
    finally:
        dialog.close();w.close();app.processEvents()


def test_network_worker_stale_completion_and_parent_wait_for_child(app):
    from src.ui.qt_workbench import QtWorkbench,NetworkDialog
    from src.application.import_first_fixture import network_view_fixture
    started=threading.Event();release=threading.Event()
    parent=QtWorkbench();parent._error=lambda _:None
    def render(inv,name):
        started.set();release.wait(5)
        return dict(layers=[],issues=[],bounds=None,notes=[name])
    try:
        with patch("src.ui.qt_workbench.network_view_model",side_effect=render):
            network=NetworkDialog(network_view_fixture(),parent)
            parent.network_windows.append(network)
            network.destroyed.connect(lambda *_:parent.network_windows.remove(network) if network in parent.network_windows else None)
            network.tasks.changed.connect(parent._availability)
            parent.show();network.show();app.processEvents()
            assert started.wait(2)
            parent.invalidate()
            assert network in parent.network_windows and network.tasks.pending
            parent.close();assert parent.close_requested
            release.set();wait(app,lambda:not parent.isVisible())
    finally:release.set();parent.close();app.processEvents()


def test_toolbar_zoom_ignores_external_cursor_and_fullscreen_restores_center(app):
    from src.ui.qt_viewer import BoardWidget
    from src.domain.geometry_view import build_view_model
    from PySide6.QtGui import QCursor
    from PySide6.QtCore import QPoint,QPointF
    widget=BoardWidget();widget.resize(1000,650);widget.show();app.processEvents()
    widget.set_model(build_view_model([dict(name="TOP",role="copper",geometry=box(0,0,20,8))]));app.processEvents()
    view=widget.view
    view.fit();app.processEvents()
    start=view.mapToScene(view.viewport().rect().center());scale=view.transform().m11()
    try:
        for _ in range(12):
            QCursor.setPos(widget.mapToGlobal(QPoint(2,2)))
            view.zoom(1.25);view.zoom(.8)
            widget.toggle_fullscreen();app.processEvents();widget.exit_fullscreen();app.processEvents()
        end=view.mapToScene(view.viewport().rect().center())
        assert (end-start).manhattanLength()*scale<12
        assert view.transform().m11()==pytest.approx(scale)
        anchor=QPointF(125,100)
        before=view.mapToScene(anchor.toPoint())
        view.zoom(1.25,anchor)
        after=view.mapToScene(anchor.toPoint())
        assert (after-before).manhattanLength()*view.transform().m11()<4
        view.fit();app.processEvents()
        visible=view.mapToScene(view.viewport().rect()).boundingRect()
        assert visible.contains(view._extent.adjusted(.01,.01,-.01,-.01))
    finally:widget.close();app.processEvents()


def test_small_window_keeps_primary_controls_and_results_visible(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    window=QtWorkbench();window._error=lambda text:pytest.fail(text)
    p=ipc_fixture(tmp_path/"small.xml")
    window.load_source(str(p),"ipc2581");wait(app,lambda:not window.tasks.pending)
    window.run_analysis();wait(app,lambda:not window.tasks.pending)
    window.resize(960,640);window.show();app.processEvents()
    try:
        window.pages.setCurrentIndex(1);app.processEvents()
        assert window.check_table.viewport().height()>100
        assert not window.summary.isVisible()
        assert "本轮分析已完成" in window.source_label.text()
        window.pages.setCurrentIndex(0);app.processEvents()
        assert not window.options_toggle.isChecked()
        assert window.parameter_table.viewport().height()>140
        window.options_toggle.setChecked(True);app.processEvents()
        assert window.parameter_table.viewport().height()>60
        window.options_toggle.setChecked(False);app.processEvents()
        for b in window.nav_buttons+[window.run_button,window.cancel_button]:
            point=b.mapTo(window,b.rect().bottomRight())
            assert point.x()<=window.width() and point.y()<=window.height()
        window.pages.setCurrentIndex(3);app.processEvents()
        assert window.board.view.viewport().width()>400 and window.board.view.viewport().height()>180
        for b in window.board.view_buttons.values():
            point=b.mapTo(window,b.rect().bottomRight())
            assert point.x()<=window.width() and point.y()<=window.height()
    finally:window.close();app.processEvents()


def test_selected_width_column_routes_to_its_measurement_not_neck(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    window=QtWorkbench();p=ipc_fixture(tmp_path/"width.xml")
    window.load_source(str(p),"ipc2581");wait(app,lambda:not window.tasks.pending)
    window.run_analysis();wait(app,lambda:not window.tasks.pending)
    try:
        row=window.width_model.rows[0]
        row["measurement_points"]["spacing"]=dict(x_mm=99,y_mm=88,witness_mm=[[98,88],[100,88]])
        column=next(i for i,c in enumerate(window.width_model.columns) if c[0]=="spacing")
        with patch.object(window,"_verified_focus") as focus:
            window._locate_width(window.width_table.model().index(0,column))
            focus.assert_called_once_with(99,88,[[98,88],[100,88]])
    finally:window.close();app.processEvents()


def test_report_contains_network_ledger_and_measured_spacing(tmp_path):
    from src.application.deep_manufacturing import DeepRequest,import_deep_source,analyze_deep_source
    from src.application.reports import export_report
    from openpyxl import load_workbook
    p=ipc_fixture(tmp_path/"ledger.xml")
    result=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))["result"]
    report=tmp_path/"ledger.xlsx";export_report("pcb",report,pcb=result)
    book=load_workbook(report,read_only=True)
    try:
        values=list(book["网络连通检查"].values)
        assert any(row[0]=="网络" and row[1]=="逻辑端子数" for row in values)
        assert any(row[0]=="GND" and row[1]==2 and row[2]==2 for row in values)
        sheet=book["逐层线宽与颈宽"]
        assert sheet.cell(1,11).value=="独立铜最小间距mm"
        assert sheet.cell(2,11).value is not None
    finally:book.close()


def test_ipc_network_trace_lengths_are_declared_transformed_and_not_fill(tmp_path):
    from src.application.deep_manufacturing import DeepRequest,import_deep_source,analyze_deep_source
    p=ipc_fixture(tmp_path/"lengths.xml")
    text=p.read_text().replace('<Features><Line startX="0"',
        '<Features><Xform scale="2" rotation="90"/><Location x="1" y="2"/><Line startX="0"')
    p.write_text(text,encoding="utf-8")
    layout=parse_ipc2581(p)
    stroke=layout["films"][0]["records"][1]["strokes"][0]
    assert stroke["centerline_mm"][0]==pytest.approx([1,2])
    assert stroke["centerline_mm"][-1]==pytest.approx([1,12])
    result=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))["result"]
    net=result["net_inventory"]["nets"][0]
    assert net["traces"]==2 and net["trace_length_mm"]==pytest.approx(20)
    assert net["width_min_mm"]==pytest.approx(.24) and net["via_count_known"] is False
    assert "不是网络电气总长证明" in net["trace_scope"]


def test_cleared_trace_is_not_counted_as_intact_network_length(tmp_path):
    from src.application.deep_manufacturing import DeepRequest,import_deep_source,analyze_deep_source
    extra='''<LayerFeature layerRef="TOP"><Set polarity="NEGATIVE"><Features>
      <Location x="2.5" y="0"/><RectCenter width="0.5" height="1"/>
      </Features></Set></LayerFeature>'''
    p=ipc_fixture(tmp_path/"cut-length.xml",extra=extra)
    result=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))["result"]
    net=result["net_inventory"]["nets"][0]
    assert net["traces"]==1 and net["trace_length_mm"]==pytest.approx(5)
    assert net["unclassified_copper_shapes"]>=1


def test_task_double_callback_failure_is_recorded_and_cleans_pending(app):
    from src.ui.qt_tasks import QtTasks
    tasks=QtTasks()
    def broken_done(_):raise ValueError("done rejected")
    def broken_failed(_):raise ValueError("failure UI rejected")
    tasks.submit("callbacks",lambda _:1,broken_done,broken_failed)
    wait(app,lambda:not tasks.pending)
    assert tasks.callback_errors==["done rejected","failure UI rejected"]


def test_union_roundoff_does_not_hide_declared_network_strokes(tmp_path):
    from src.application.qt_deep_fixture import create_qt_fixture
    from src.application.deep_manufacturing import DeepRequest,import_deep_source,analyze_deep_source
    from math import hypot
    p=create_qt_fixture(tmp_path)
    result=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))["result"]
    net=result["net_inventory"]["nets"][0]
    assert net["traces"]==3 and net["unclassified_copper_shapes"]==0
    assert net["trace_length_mm"]==pytest.approx(6+hypot(4,5)+hypot(10,5))


def test_located_witness_is_screen_fixed_and_scene_survives_visibility_zoom(app):
    from src.ui.qt_viewer import BoardWidget
    from src.domain.geometry_view import build_view_model
    from PySide6.QtWidgets import QGraphicsItem
    widget=BoardWidget();widget.resize(1000,650);widget.show();app.processEvents()
    model=build_view_model([dict(name="TOP",role="copper",geometry=box(0,0,2,2)),
                            dict(name="BOTTOM",role="copper",geometry=box(3,0,5,2))])
    widget.set_model(model);app.processEvents()
    try:
        view=widget.view;scene=view.scene()
        view.focus_point(1,1,[[0,1],[2,1]])
        assert view.highlight_center==(1,1)
        assert view.highlight_item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
        assert view.witness_item.line().x2()==2 and view.witness_item.line().y1()==-1
        pixel_width=view.highlight_item.boundingRect().width()
        count=len(scene.items());view.zoom(1.25);view.zoom(.8)
        assert view.scene() is scene and len(scene.items())==count
        assert view.highlight_item.boundingRect().width()==pixel_width
        assert view.layer_items["TOP"].pen().color()!=view.layer_items["BOTTOM"].pen().color()
        widget.layer_mode.setCurrentIndex(2)
        assert all(not item.isVisible() for item in view.layer_items.values())
        widget.layer_mode.setCurrentIndex(0)
        assert all(item.isVisible() for item in view.layer_items.values())
        widget.set_model(model)
        assert widget.layer_mode.currentIndex()==0 and view.highlight_item is None and view.witness_item is None
    finally:widget.close();app.processEvents()


def test_layer_row_click_hides_geometry_and_its_issue_markers(app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from src.ui.qt_viewer import BoardWidget
    widget=BoardWidget();widget.resize(900,600);widget.show();app.processEvents()
    from src.domain.geometry_view import build_view_model
    model=build_view_model([
        dict(name="TOP",role="copper",visible=True,geometry=box(0,0,10,10)),
        dict(name="BOTTOM",role="copper",visible=True,geometry=box(20,0,30,10))])
    model["issues"]=[dict(x_mm=5,y_mm=5,layer="TOP",label="top"),
                     dict(x_mm=25,y_mm=5,layer="BOTTOM",label="bottom")]
    widget.set_model(model);app.processEvents()
    try:
        view=widget.view
        item=widget.layers.item(0)
        rect=widget.layers.visualItemRect(item)
        QTest.mouseClick(widget.layers.viewport(),Qt.MouseButton.LeftButton,
                         pos=QPoint(rect.right()-8,rect.center().y()))
        app.processEvents()
        assert item.checkState()==Qt.CheckState.Unchecked
        assert not view.layer_items["TOP"].isVisible()
        assert not view.marker_items[0][1].isVisible()
        assert view.marker_items[1][1].isVisible()
        # A checkbox click must toggle once, not be undone by the row handler.
        from PySide6.QtWidgets import QStyle,QStyleOptionViewItem
        option=QStyleOptionViewItem();option.rect=rect
        option.features=QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        option.checkState=item.checkState()
        indicator=widget.layers.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator,option,widget.layers)
        QTest.mouseClick(widget.layers.viewport(),Qt.MouseButton.LeftButton,pos=indicator.center())
        app.processEvents()
        assert item.checkState()==Qt.CheckState.Checked and view.layer_items["TOP"].isVisible()
        # Choosing the already-current “全部图层” still restores manually hidden rows.
        widget.layers.item(0).setCheckState(Qt.CheckState.Unchecked);app.processEvents()
        assert not view.layer_items["TOP"].isVisible()
        widget.layer_mode.activated.emit(0);app.processEvents()
        assert all(layer.isVisible() for layer in view.layer_items.values())
        assert all(marker.isVisible() for _layer,marker in view.marker_items)
        # The user's hidden rows survive a view refresh with the same layer names.
        widget.layers.item(0).setCheckState(Qt.CheckState.Unchecked);app.processEvents()
        widget.set_model(model);app.processEvents()
        assert not view.layer_items["TOP"].isVisible() and view.layer_items["BOTTOM"].isVisible()
    finally:widget.close();app.processEvents()


def test_third_party_licenses_live_under_display_about_menu(app):
    from src.ui.qt_workbench import QtWorkbench
    window=QtWorkbench()
    try:
        action=window.notices_action
        assert "第三方许可" in action.text() and action.isEnabled()
        about=action.parent()
        assert about.title()=="关于"
        display=window.menuBar().actions()[0].menu()
        assert display.title()=="显示"
        about_action=display.actions()[0]
        assert about_action.text()=="关于" and about_action.menu() is about
        assert action in about.actions()
        # The report page stays focused on exporting; license text is on demand.
        assert not hasattr(window,"notices_text")
        text=window._notices_text()
        for token in ("PySide6","OpenPyXL","cryptography","LGPL-3.0","Apache-2.0"):
            assert token in text
    finally:window.close();app.processEvents()


def test_cross_layer_witness_is_not_drawn_as_same_plane_line(app):
    from src.ui.qt_workbench import QtWorkbench
    window=QtWorkbench();window.model={"coordinate_frame_id":"fixture-A"}
    window.issue_model.replace([dict(x_mm=1,y_mm=2,coordinate_frame_id="fixture-A",
        witness_mm=[[1,2],[3,4]],witness_layers=["TOP","BOTTOM"])])
    try:
        with patch.object(window,"_verified_focus") as focus:
            window._locate_issue(window.issue_proxy.index(0,0))
            focus.assert_called_once_with(1,2,[])
        window.issue_model.rows[0]["coordinate_frame_id"]="fixture-B"
        with patch.object(window,"_verified_focus") as focus:
            window._locate_issue(window.issue_proxy.index(0,0))
            focus.assert_not_called()
    finally:window.close();app.processEvents()


def test_centerline_dictionary_transform_uses_local_units_and_outer_mirror():
    from defusedxml.ElementTree import fromstring
    from src.adapters.ipc2581_geometry import GeometryDecoder
    decoder=GeometryDecoder(1)
    inch=GeometryDecoder(25.4)
    entry=fromstring('<EntryUser><UserSpecial><Line startX="0" startY="0" endX="1" endY="0"><LineDesc lineWidth="0.01"/></Line></UserSpecial></EntryUser>')
    decoder.user["inch-line"]=(inch,entry)
    node=fromstring('<Features><Xform mirror="true" rotation="90" scale="2"/><Location x="5" y="3"/><UserPrimitiveRef id="inch-line"/></Features>')
    centerline=decoder.centerlines(node)[0]
    assert list(centerline.coords)[0]==pytest.approx([5,3])
    assert list(centerline.coords)[-1]==pytest.approx([5,53.8])
    assert centerline.length==pytest.approx(50.8)
    assert decoder.strokes(node)[0][1]==pytest.approx(.508)


def test_tiny_explicit_clear_is_not_hidden_by_network_roundoff_allowance(tmp_path):
    from src.application.deep_manufacturing import DeepRequest,import_deep_source,analyze_deep_source
    extra='''<LayerFeature layerRef="TOP"><Set polarity="NEGATIVE"><Features>
      <Location x="2.5" y="0"/><RectCenter width="0.000000001" height="1"/>
      </Features></Set></LayerFeature>'''
    p=ipc_fixture(tmp_path/"tiny-clear.xml",extra=extra)
    result=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))["result"]
    net=result["net_inventory"]["nets"][0]
    assert net["traces"]==1 and net["trace_length_mm"]==pytest.approx(5)
