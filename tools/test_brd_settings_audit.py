"""BRD settings and audit regressions; synthetic fixtures, not customer approval."""
import threading
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch,call

import pytest

from tools.test_deep_manufacturing_qt import ipc_fixture,wait


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_brd_settings_dialog_cancel_commit_and_source_availability(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from PySide6.QtWidgets import QDialog,QLineEdit,QLabel
    w=QtWorkbench();w.show();app.processEvents()
    try:
        assert w.brd_settings_button.text()=="BRD 分析设置…"
        assert w.options_toggle.text()=="分析条件"
        assert not any("原生 CAD" in label.text() for label in w.findChildren(QLabel))
        revision=w.revision
        def cancel(dialog):
            assert dialog.windowTitle()=="BRD 分析设置"
            dialog.findChildren(QLineEdit)[0].setText("discard.exe")
            return QDialog.DialogCode.Rejected
        with patch("src.ui.qt_workbench.QDialog.exec",cancel):w.configure_brd()
        assert w.revision==revision and w.brd_settings["editor_path"]==""
        def accept(dialog):
            fields=dialog.findChildren(QLineEdit)
            fields[0].setText("  C:/tools/allegro.exe  ");fields[1].setText("C:/tools/brd2odb.exe")
            return QDialog.DialogCode.Accepted
        with patch("src.ui.qt_workbench.QDialog.exec",accept):w.configure_brd()
        assert w.brd_settings==dict(editor_path="C:/tools/allegro.exe",odb_exporter="C:/tools/brd2odb.exe")
        assert w.revision==revision+1 and not w.tasks.pending
        w.load_source(str(ipc_fixture(tmp_path/"source.xml")),"ipc2581");wait(app,lambda:not w.tasks.pending)
        assert not w.brd_settings_button.isEnabled()
        with patch("src.ui.qt_workbench.QDialog.exec") as modal:w.configure_brd()
        modal.assert_not_called()
    finally:w.close();app.processEvents()


def test_bom_replacement_invalidates_old_result_before_read_and_failure(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    start=threading.Event();release=threading.Event()
    w=QtWorkbench();errors=[];w._error=errors.append
    w.result={"verdict":"old"};w.bom={"path":"old.csv"};w.bom_model.replace([{"refdes":"OLD"}])
    def read(_):
        start.set();release.wait(5)
        raise ValueError("bad new BOM")
    try:
        with patch("src.ui.qt_workbench.QFileDialog.getOpenFileName",return_value=(str(tmp_path/"new.csv"),"")),\
             patch("src.application.smt_bom.inspect_bom",side_effect=read):
            w.browse_bom();assert start.wait(2)
            assert w.result is None and w.bom is None and w.bom_model.rowCount()==0
            assert not w.export_button.isEnabled()
            release.set();wait(app,lambda:not w.tasks.pending)
        assert w.bom is None and errors==["bad new BOM"]
    finally:release.set();w.close();app.processEvents()


def test_bom_changed_after_gui_import_is_rejected_before_analysis(tmp_path):
    from src.application.qt_workbench import import_source,analyze_source
    from src.infrastructure.snapshots import capture_sources
    source=ipc_fixture(tmp_path/"board.xml");bom=tmp_path/"bom.csv";bom.write_text("old")
    imported=import_source(source,"ipc2581")
    settings=dict(bom_sources=capture_sources([bom]));bom.write_text("new")
    with patch("src.application.qt_workbench.analyze_deep_source") as compute:
        with pytest.raises(ValueError,match="变化"):analyze_source(imported,settings,str(bom))
    compute.assert_not_called()


def test_rapid_network_selection_keeps_only_latest_pending_request(app):
    from src.ui.qt_workbench import NetworkDialog
    from src.application.import_first_fixture import network_view_fixture
    inv=network_view_fixture();sample=deepcopy(inv["nets"][0]);inv["nets"]=[]
    for i in range(30):
        row=deepcopy(sample);row["name"]=f"NET_{i:02}";inv["nets"].append(row)
    start=threading.Event();release=threading.Event();calls=[]
    def render(_inv,name):
        calls.append(name);start.set();release.wait(5)
        return dict(layers=[],issues=[],bounds=None,notes=[name])
    dialog=None
    try:
        with patch("src.ui.qt_workbench.network_view_model",side_effect=render):
            dialog=NetworkDialog(inv);dialog.show();app.processEvents();assert start.wait(2)
            for i in range(1,30):dialog.tree.selectRow(i)
            assert len(dialog.tasks.pending)==1
            release.set();wait(app,lambda:not dialog.tasks.pending and dialog._next_view is None)
            assert calls==["NET_00","NET_29"]
            assert dialog.board.view.model["notes"]==["NET_29"]
    finally:
        release.set()
        if dialog:dialog.close();app.processEvents()


def test_summary_includes_smt_failure_not_only_pcb(app):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench()
    try:
        w.accept_payload(dict(result=dict(items=[],verdict_code="pass"),
                              smt=dict(items=[dict(status="fail")],coverage=1,verdict="不符合")))
        assert "不符合" in w.metric_labels["verdict"].text()
        w.accept_payload(dict(result=dict(items=[],verdict_code="pass"),smt_error="SMT failed"))
        assert "SMT未完成" in w.metric_labels["verdict"].text()
    finally:w.close();app.processEvents()


@pytest.mark.parametrize("body",[
    '{"limits":{"x":1,"x":2}}','{"limits":{"x":NaN}}','{"limits":{"x":Infinity}}',
    '{"limits":{"x":1e999}}','{"geometry_options":{"brd_sha256":"bound"}}'])
def test_process_json_rejects_ambiguous_and_nonfinite_inputs(tmp_path,body):
    from src.application.qt_settings import read_options
    p=tmp_path/"options.json";p.write_text(body)
    with pytest.raises(ValueError):read_options(p)


def test_process_json_preserves_real_zero(tmp_path):
    from src.application.qt_settings import read_options
    p=tmp_path/"options.json";p.write_text('{"geometry_options":{"limits":{"npth_to_copper_mm":0}}}')
    assert read_options(p)["limits"]["npth_to_copper_mm"]==0


@pytest.mark.parametrize("field,source",[([],"meter"),("x",{}),("x"," ")])
def test_smt_override_requires_text_identity(field,source):
    import json
    from src.application.qt_settings import parse_smt_overrides
    with pytest.raises(ValueError):parse_smt_overrides(json.dumps([dict(scope="process",field=field,source=source,value=0,unit="mm")]))


def test_invalid_locate_index_does_not_use_last_row(app):
    from src.ui.qt_workbench import QtWorkbench
    from PySide6.QtCore import QModelIndex
    w=QtWorkbench()
    try:
        w.issue_model.replace([dict(x_mm=1,y_mm=2)]);w.model={"coordinate_frame_id":"A"}
        with patch.object(w,"_verified_focus") as focus:
            w._locate_issue(QModelIndex());w._locate_width(QModelIndex())
        focus.assert_not_called()
    finally:w.close();app.processEvents()


@pytest.mark.parametrize("kind",["smt","pcb"])
def test_single_report_uses_only_selected_result_for_validation_and_verdict(tmp_path,kind):
    import json
    from src.adapters.workbench_report import export_report
    pcb=dict(verdict="PCB verdict");smt=dict(verdict="SMT verdict")
    path=tmp_path/(kind+".json")
    with patch("src.adapters.workbench_report._verify_report_sources") as verify:
        export_report(kind,path,pcb,smt)
    expected=(pcb,None) if kind=="pcb" else (None,smt)
    assert verify.call_args_list==[call(*expected)]*2
    data=json.loads(path.read_text(encoding="utf-8"))
    assert data["verdict"]==("PCB verdict" if kind=="pcb" else "SMT verdict")
    assert data["pcb" if kind=="smt" else "smt"] is None


def test_smt_only_rejects_native_payload_from_other_board(tmp_path):
    from src.application.qt_settings import run_smt_only
    imported=dict(kind="brd",source="fixture.brd",sources=[],data={"_import_signature":{},"_import_sha256":"CURRENT"})
    settings=dict(output_dir=str(tmp_path))
    payload=dict(result=dict(input_brd_sha256='CURRENT',native_extraction=dict(source_brd_sha256='OTHER')))
    with patch("src.application.qt_workbench._analyze_source",return_value=payload),\
         patch("src.application.pcb_joint_analysis.attach_joint_analysis",side_effect=lambda value,*a,**kw:value),\
         patch("src.application.overall_analysis.compute_smt_snapshot") as compute:
         with pytest.raises(ValueError,match="不一致"):run_smt_only(imported,settings,{},lambda _:None)
    compute.assert_not_called()


def test_brd_settings_are_sent_to_run_but_never_trigger_import_analysis(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    root=Path(__file__).resolve().parents[1]
    w=QtWorkbench();w._error=lambda message:pytest.fail(message)
    board=tmp_path/"board.brd";board.write_bytes((root/"demo/DEMO_BOARD.brd").read_bytes())
    captured=[]
    try:
        with patch("src.ui.qt_workbench.analyze_source") as analysis:
            w.load_source(str(board),"brd");wait(app,lambda:not w.tasks.pending)
            analysis.assert_not_called()
        assert w.brd_settings_button.isEnabled()
        w.brd_settings=dict(editor_path="explicit-allegro.exe",odb_exporter="explicit-odb.exe")
        def run(imported,settings,*args):
            captured.append(settings)
            return dict(result={"items":[],"verdict_code":"review"},model=None)
        with patch("src.ui.qt_workbench.analyze_source",side_effect=run):
            w.run_analysis();wait(app,lambda:not w.tasks.pending)
        assert captured[0]["editor_path"]=="explicit-allegro.exe"
        assert captured[0]["odb_exporter"]=="explicit-odb.exe"
    finally:w.close();app.processEvents()


def test_accepted_settings_after_close_request_are_not_committed(app):
    from src.ui.qt_workbench import QtWorkbench
    from PySide6.QtWidgets import QDialog,QLineEdit
    w=QtWorkbench();before=deepcopy(w.brd_settings)
    def accept(dialog):
        dialog.findChildren(QLineEdit)[0].setText("late.exe")
        w.close_requested=True
        return QDialog.DialogCode.Accepted
    try:
        with patch("src.ui.qt_workbench.QDialog.exec",accept):w.configure_brd()
        assert w.brd_settings==before and not w.tasks.pending
    finally:w.close();app.processEvents()


def test_changed_bom_during_non_brd_merge_is_rejected(tmp_path):
    from src.application.qt_workbench import import_source,analyze_source
    from src.infrastructure.snapshots import capture_sources
    p=ipc_fixture(tmp_path/"board.xml");bom=tmp_path/"bom.csv";bom.write_text("old")
    imported=import_source(p,"ipc2581")
    settings=dict(factory="hongban",board_type="rigid",level="standard",bom_sources=capture_sources([bom]))
    def merge(result,bom_data,manufacturing):
        bom.write_text("new")
        return result
    with patch("src.application.qt_workbench.analyze_deep_source",return_value={"result":{"verdict":"test"}}),\
         patch("src.application.smt_bom.inspect_bom",return_value={"rows":[],"input_fingerprints":capture_sources([bom])}),\
         patch("src.application.pcb_materials._bom_manufacturing",side_effect=merge):
        with pytest.raises(ValueError,match="变化"):analyze_source(imported,settings,str(bom))


def test_network_view_honors_cancellation_before_geometry_work():
    from src.application.qt_workbench import network_view_model
    from src.application.import_first_fixture import network_view_fixture
    from src.infrastructure.cancellation import task_scope,CancellationToken,TaskCancelled
    token=CancellationToken();inv=network_view_fixture()
    with pytest.raises(TaskCancelled):
        with task_scope(token):
            token.cancel();network_view_model(inv,inv["nets"][0]["name"])


def test_cancel_bom_picker_keeps_existing_result_and_bom(app):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench();old_bom={"path":"old.csv"};old_result={"verdict":"old"}
    w.bom=old_bom;w.result=old_result;revision=w.revision
    try:
        with patch("src.ui.qt_workbench.QFileDialog.getOpenFileName",return_value=("","")):
            w.browse_bom()
        assert w.bom is old_bom and w.result is old_result and w.revision==revision
    finally:w.close();app.processEvents()


def test_brd_import_does_not_block_bom_background_read(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    started=threading.Event();release=threading.Event()
    w=QtWorkbench();errors=[];w._error=errors.append
    def import_board(*args):
        started.set();release.wait(5)
        return dict(kind="brd",source="fixture.brd",data={},sources=[])
    try:
        with patch("src.ui.qt_workbench.import_source",side_effect=import_board),\
             patch("src.ui.qt_workbench.QFileDialog.getOpenFileName",return_value=(str(tmp_path/"bom.csv"),"")),\
             patch("src.application.smt_bom.inspect_bom",return_value={"rows":[{"refdes":"R1"}],"input_fingerprints":[]}):
            w.load_source("fixture.brd","brd");assert started.wait(2)
            assert w.bom_button.isEnabled()
            w.browse_bom();wait(app,lambda:"bom" not in w.tasks.pending)
            assert w.bom and w.bom_model.rowCount()==1 and "import" in w.tasks.pending
            release.set();wait(app,lambda:not w.tasks.pending)
        assert not errors and w.imported and w.bom and w.result is None
    finally:release.set();w.close();app.processEvents()


def test_smt_override_unknown_profile_field_is_not_silently_ignored(app):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench()
    try:
        w.smt_fields.setPlainText('[{"scope":"process","field":"not_a_profile_field","value":0,"unit":"mm","source":"fixture"}]')
        with pytest.raises(ValueError,match="未定义"):w._smt_snapshot()
    finally:w.close();app.processEvents()


def test_multistep_selection_can_continue_while_bom_is_reading(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench();errors=[];w._error=errors.append
    start=threading.Event();release=threading.Event();calls=[]
    def bom_work(_):start.set();release.wait(5);return None
    def source(path,kind,step=None):
        calls.append(step)
        if step is None:return dict(status="needs_step",steps=["A","B"])
        return dict(kind=kind,source=str(path),data={"selected_step":step},sources=[])
    def choose(*args):
        w.tasks.submit("bom",bom_work,lambda _:None,errors.append)
        assert start.wait(2)
        return "B",True
    try:
        with patch("src.ui.qt_workbench.import_source",side_effect=source),\
             patch("src.ui.qt_workbench.QInputDialog.getItem",side_effect=choose):
            w.load_source(str(tmp_path/"steps.xml"),"ipc2581")
            wait(app,lambda:w.imported is not None)
            assert w.imported["data"]["selected_step"]=="B" and calls==[None,"B"]
            assert "bom" in w.tasks.pending
            release.set();wait(app,lambda:not w.tasks.pending)
        assert not errors
    finally:release.set();w.close();app.processEvents()
