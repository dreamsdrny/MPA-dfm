"""December UI requests and actual native output contracts (fixtures for CI)."""
from pathlib import Path
from unittest.mock import patch
import threading

import pytest

from tools.test_deep_manufacturing_qt import wait,ipc_fixture


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_titles_fixed_settings_and_output_folder_picker(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from PySide6.QtWidgets import QScrollArea
    w=QtWorkbench();w.resize(960,640);w.show();w.options_toggle.setChecked(True);app.processEvents()
    try:
        assert w.windowTitle()=="MPA · PCB/SMT工作台" and w.title_label.text()=="MPA PCB 制作分析"
        assert not w.settings_body.findChildren(QScrollArea)
        for field in (w.factory,w.level,w.board_type,w.smt_supplier,w.smt_profile,w.output_button):
            assert field.isVisible() and field.mapTo(w,field.rect().bottomRight()).y()<w.height()
        with patch("src.ui.qt_workbench.QFileDialog.getExistingDirectory",return_value=str(tmp_path)):
            w.browse_output()
        assert w.output.text()==str(tmp_path)
        previous=w.output.text()
        with patch("src.ui.qt_workbench.QFileDialog.getExistingDirectory",return_value=""):w.browse_output()
        assert w.output.text()==previous
    finally:w.close();app.processEvents()


def test_indicator_running_complete_and_failure_states(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench();errors=[];w._error=errors.append
    p=ipc_fixture(tmp_path/"board.xml");w.load_source(str(p),"ipc2581");wait(app,lambda:not w.tasks.pending)
    start=threading.Event();release=threading.Event()
    def compute(*args):
        start.set();release.wait(5)
        return dict(result={"items":[],"verdict_code":"review"})
    try:
        assert w.analysis_indicator.state=="idle"
        with patch("src.ui.qt_workbench.analyze_source",side_effect=compute):
            w.run_analysis();assert start.wait(2)
            assert w.analysis_indicator.state=="running" and w.analysis_indicator.timer.isActive()
            release.set();wait(app,lambda:not w.tasks.pending)
        assert w.analysis_indicator.state=="complete" and not w.analysis_indicator.timer.isActive()
        with patch("src.ui.qt_workbench.analyze_source",side_effect=ValueError("failure")):
            w.run_analysis();wait(app,lambda:not w.tasks.pending)
        assert w.analysis_indicator.state=="incomplete" and errors==["failure"]
    finally:release.set();w.close();app.processEvents()


def test_empty_view_is_viewport_label_and_wheel_does_not_zoom(app):
    from src.ui.qt_viewer import BoardWidget
    from src.domain.geometry_view import build_view_model
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtCore import QPointF,QPoint,Qt
    from shapely.geometry import box
    widget=BoardWidget();widget.resize(900,620);widget.show();widget.set_model({"layers":[],"bounds":None});app.processEvents()
    try:
        view=widget.view
        assert view.empty_label.isVisible() and "请导入资料并执行分析" in view.empty_label.text()
        assert view.empty_label.width()>300
        assert not any(hasattr(item,"toPlainText") for item in view.scene().items())
        widget.set_model(build_view_model([dict(name="TOP",role="copper",geometry=box(0,0,20,8))]));app.processEvents()
        before=view.transform().m11()
        event=QWheelEvent(QPointF(100,100),QPointF(100,100),QPoint(),QPoint(0,120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
        view.wheelEvent(event);assert view.transform().m11()==before
        widget.resize(1100,700);app.processEvents()
        assert view.mapToScene(view.viewport().rect()).boundingRect().contains(view._extent.adjusted(.01,.01,-.01,-.01))
    finally:widget.close();app.processEvents()


def test_native_ipc_export_accepts_warning_file_and_checks_original(tmp_path):
    from src.adapters.native_ipc_export import export_native_ipc
    from src.infrastructure.snapshots import verify_sources
    board=tmp_path/"input.brd";board.write_bytes(b"native-source")
    exe=tmp_path/"allegro.exe";exe.write_bytes(b"fixture")
    for name in ("ipc356_out.exe","ipc2581_out.exe"):(tmp_path/name).write_bytes(b"fixture")
    def producer(command,work,timeout,environment=None):
        assert (work/"board.brd").read_bytes()==b"native-source"
        if Path(command[0]).name=="ipc356_out.exe":
            (work/"netlist.ipc").write_text("P  UNITS CUST 0\n317NET             R1    -1\n999\n")
            return 1,"Warnings encountered"
        assert "-n" in command and "-f" in command
        (work/"board.xml").write_text('<IPC-2581 revision="C"/>')
        return 0,"complete"
    with patch("src.adapters.manufacturing_export._run",side_effect=producer):
        bundle=export_native_ipc(board,tmp_path/"out",str(exe))
    assert all(e["status"]=="exported" for e in bundle["stages"].values())
    assert bundle["stages"]["ipc356"]["warnings"] and board.read_bytes()==b"native-source"
    verify_sources(bundle["artifacts"])


def test_native_ipc_empty_output_is_not_success(tmp_path):
    from src.adapters.native_ipc_export import export_native_ipc
    board=tmp_path/"input.brd";board.write_bytes(b"native-source")
    exe=tmp_path/"allegro.exe";exe.write_bytes(b"fixture")
    for name in ("ipc356_out.exe","ipc2581_out.exe"):(tmp_path/name).write_bytes(b"fixture")
    with patch("src.adapters.manufacturing_export._run",return_value=(0,"no output")):
        bundle=export_native_ipc(board,tmp_path/"out",str(exe))
    assert all(e["status"]=="unavailable" and not e["files"] for e in bundle["stages"].values())


def test_identical_native_outlines_do_not_hide_board_edge(tmp_path):
    from src.adapters.extracta import OBJECT_VIEWS
    from src.adapters.extracta_objects import parse_objects
    for name,(_,fields) in OBJECT_VIEWS.items():
        lines=["A!"+"!".join(fields)+"!","J!board!date!0!0!1!1!0.01!mils!"]
        if name=="geometry":
            for number,layer in enumerate(("OUTLINE","DESIGN_OUTLINE"),1):
                for index,(a,b) in enumerate([((0,0),(100,0)),((100,0),(100,50)),((100,50),(0,50)),((0,50),(0,0))],1):
                    row=dict(CLASS="BOARD GEOMETRY",SUBCLASS=layer,RECORD_TAG=f"{number} {index} 0",GRAPHIC_DATA_NAME="LINE",
                        GRAPHIC_DATA_1=str(a[0]),GRAPHIC_DATA_2=str(a[1]),GRAPHIC_DATA_3=str(b[0]),GRAPHIC_DATA_4=str(b[1]),GRAPHIC_DATA_5="0")
                    lines.append("S!"+"!".join(row.get(field,"") for field in fields)+"!")
        (tmp_path/(name+".out")).write_text("\n".join(lines)+"\n")
    r=parse_objects(tmp_path,"mils",[])
    assert r["board_outline"] and r["complete"]["board_outline"]


def test_auxiliary_coordinates_are_explicit_mm_with_native_hash(tmp_path):
    from src.application.brd_auxiliary import export_brd_auxiliary
    from src.infrastructure.snapshots import fingerprint,verify_sources
    board=tmp_path/"input.brd";board.write_bytes(b"source")
    native=dict(source_brd_sha256=fingerprint(board)["sha256"],components_complete=True,components=[
        dict(refdes="R1",x_mm=0,y_mm=2,rotation=0,side="TOP",footprint="CHIP")])
    def ipc_export(path,folder,*args):
        (folder/"ipc_manifest.json").write_text("{}")
        return dict(stages={},artifacts=[])
    with patch("src.adapters.native_ipc_export.export_native_ipc",side_effect=ipc_export):
        bundle=export_brd_auxiliary(board,tmp_path,native)
    p=Path(bundle["stages"]["component_coordinates"]["path"])
    assert "X_mm" in p.read_text(encoding="utf-8-sig") and "R1,0,2,0,TOP" in p.read_text(encoding="utf-8-sig")
    verify_sources(bundle["artifacts"])


def test_ipc_direct_cutout_ring_is_parsed_not_filled(tmp_path):
    from src.adapters.ipc2581_geometry import GeometryDecoder
    from defusedxml.ElementTree import fromstring
    node=fromstring('<Profile><Polygon><PolyBegin x="0" y="0"/><PolyStepSegment x="5" y="0"/><PolyStepSegment x="5" y="5"/><PolyStepSegment x="0" y="5"/><PolyStepSegment x="0" y="0"/></Polygon><Cutout><PolyBegin x="1" y="1"/><PolyStepSegment x="2" y="1"/><PolyStepSegment x="2" y="2"/><PolyStepSegment x="1" y="2"/><PolyStepSegment x="1" y="1"/></Cutout></Profile>')
    shape,_=GeometryDecoder(1).decode(node)
    assert shape.area==24 and len(shape.interiors)==1


def test_unclassified_fab_drawing_is_not_parsed_as_deep_copper(tmp_path):
    from src.application.deep_manufacturing import _gerber_layout
    from tools.test_pcb_geometry_checks import region,rectangle
    (tmp_path/"TOP.gtl").write_text(region(rectangle(0,0,1,1),"Copper,L1,Top"))
    (tmp_path/"FAB_DRAWING.art").write_text("G04 unrelated fabrication drawing*\nM02*\n")
    from src.adapters.gerber_analysis import read_film
    called=[]
    def read(path):called.append(Path(path).name);return read_film(path)
    with patch("src.adapters.gerber_analysis.read_film",side_effect=read):layout=_gerber_layout(tmp_path)
    assert called==["TOP.gtl"] and len(layout["films"])==1


def test_late_analysis_progress_does_not_restart_completed_indicator(app):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench()
    try:
        w.analysis_revision=w.revision
        w.invalidate()
        w._progress("analysis","old task progress")
        assert w.analysis_indicator.state=="idle" and not w.analysis_indicator.timer.isActive()
    finally:w.close();app.processEvents()


def test_native_ipc_rejects_exporter_modifying_private_board_copy(tmp_path):
    from src.adapters.native_ipc_export import export_native_ipc
    board=tmp_path/"input.brd";board.write_bytes(b"source")
    exe=tmp_path/"allegro.exe";exe.write_bytes(b"fixture")
    for name in ("ipc356_out.exe","ipc2581_out.exe"):(tmp_path/name).write_bytes(b"fixture")
    def producer(command,work,timeout,environment=None):
        (work/"board.brd").write_bytes(b"changed")
        (work/"netlist.ipc").write_text("317NET\n999\n")
        (work/"board.xml").write_text('<IPC-2581 revision="C"/>')
        return 0,"complete"
    with patch("src.adapters.manufacturing_export._run",side_effect=producer):bundle=export_native_ipc(board,tmp_path/"out",str(exe))
    assert not bundle["artifacts"] and all(row["status"]=="unavailable" for row in bundle["stages"].values())
    assert board.read_bytes()==b"source"


def test_native_board_thickness_primary_field_and_outline_enrichment(tmp_path):
    from src.adapters.extracta import extract_brd_data
    from src.application.brd_extraction import enrich_design
    from tools.test_extracta import view_file
    board=tmp_path/"source.brd";board.write_bytes(b"source")
    def producer(command,work,timeout,env):
        if Path(command[2]).name!="views.txt":return 1,"object views not supplied"
        view_file(Path(command[3]),"components",[])
        view_file(Path(command[4]),"layers",[dict(LAYER_SORT="1",LAYER_SUBCLASS="TOP",LAYER_CONDUCTOR="YES",LAYER_MATERIAL="COPPER",LAYER_THICKNESS="35 um")])
        view_file(Path(command[5]),"board",[dict(BOARD_UNITS="mils",BOARD_LAYERS="1",BOARD_THICKNESS="63 mil")])
        return 0,"complete"
    with patch("src.adapters.extracta.discover_extracta",return_value="C:/tools/extracta.exe"),patch("src.adapters.extracta._run",side_effect=producer):
        native=extract_brd_data(board,tmp_path/"out")
    assert native["updates"]["board_thickness"]==pytest.approx(1.6002)
    native["objects"]=dict(board_outline=[[10,2],[30,2],[30,12],[10,12],[10,2]],complete={"board_outline":True})
    design=enrich_design(dict(board_size=[999,999]),native)
    assert design["board_size"]==[20,10] and "原生板框" in design["_sources"]["board_size"]["source"]


def test_empty_overlay_remains_inside_small_and_large_viewport(app):
    from src.ui.qt_viewer import BoardWidget
    widget=BoardWidget();widget.set_model({"layers":[],"bounds":None});widget.show();app.processEvents()
    try:
        for width,height in [(720,480),(1400,900),(960,640)]:
            widget.resize(width,height);app.processEvents()
            view=widget.view
            assert view.empty_label.isVisible()
            assert view.viewport().rect().contains(view.empty_label.geometry())
            assert view.empty_label.width()>=250
    finally:widget.close();app.processEvents()


def test_auxiliary_manifest_change_is_detected(tmp_path):
    from src.application.brd_auxiliary import export_brd_auxiliary
    from src.infrastructure.snapshots import fingerprint,verify_sources
    board=tmp_path/"source.brd";board.write_bytes(b"source")
    native=dict(source_brd_sha256=fingerprint(board)["sha256"],components_complete=False,components=[])
    def ipc_export(path,folder,*args):
        (folder/"ipc_manifest.json").write_text("{}")
        return dict(stages={},artifacts=[])
    with patch("src.adapters.native_ipc_export.export_native_ipc",side_effect=ipc_export):
        bundle=export_brd_auxiliary(board,tmp_path,native)
    assert bundle["stages"]["component_coordinates"]["status"]=="partial"
    Path(bundle["directory"],"auxiliary_manifest.json").write_text("changed")
    with pytest.raises(ValueError,match="变化"):verify_sources(bundle["artifacts"])
