"""Qt workbench callbacks: option lists, source supplements, run/export flows.

These are widget-level contracts only.  Import/analysis application services are
stubbed; the assertions focus on stale-result guards, source isolation and the
rule that a partial run never presents itself as a pass.
"""
import threading
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import pytest


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class FakeTasks:
    def __init__(self, fail=False, pending=None):
        self.pending = dict(pending or {})
        self.fail = fail
        self.calls = []
        self.changed = SimpleNamespace(connect=lambda fn: None)

    def cancel(self):
        self.pending.clear()

    def submit(self, key, work, done=None, failed=None, final=None):
        self.calls.append(key)
        self.pending[key] = True
        try:
            result = work(lambda *_a: None)
        except Exception as exc:  # noqa: BLE001
            self.pending.pop(key, None)
            if failed:
                failed(str(exc))
            return
        finally:
            self.pending.pop(key, None)
        if done:
            done(result)
        if final:
            final()


def workbench(app):
    from src.ui.qt_workbench import QtWorkbench

    w = QtWorkbench()
    w.tasks = FakeTasks()
    return w


def inventory(nets=None, alternatives=None, warnings=None):
    nets = [dict(name="GND", pins=1, vias=0, traces=0, trace_length_mm=0.0,
                 bbox={"x_min": 0, "y_min": 0, "x_max": 1, "y_max": 1,
                       "w_mm": 1, "h_mm": 1},
                 center={"x": 0.5, "y": 0.5}, items=[
                     dict(kind="TRACE", layer="TOP", x1_mm=0, y1_mm=0,
                          x2_mm=1, y2_mm=1, width_mm=0.2, length_mm=1.4)],
                 warnings=[])]
    base = {"ok": True, "nets": nets if nets is not None else nets,
            "name_source": "BRD", "warnings": warnings or []}
    if alternatives is not None:
        base["alternatives"] = alternatives
    return base


# --------------------------------------------------------------------------
# CheckListWidget
# --------------------------------------------------------------------------
def test_check_list_options_all_invert_and_range(app):
    from src.ui.qt_workbench import CheckListWidget

    widget = CheckListWidget()
    changes = []
    widget.checkedChanged.connect(lambda: changes.append(1))
    widget.add_option("A", True)
    widget.add_option("B", False)
    widget.add_option("C", False)
    assert widget.is_checked(0) is True
    assert widget.is_checked(99) is False
    assert widget.checked_states() == [True, False, False]

    widget.set_all(True)
    assert widget.checked_states() == [True, True, True]
    assert changes

    widget.invert()
    assert widget.checked_states() == [False, False, False]

    widget.toggle_range(0, True)
    widget.toggle_range(2, True)
    assert widget.checked_states() == [True, True, True]

    widget._anchor = None
    widget.toggle_range(1, False)
    assert widget.checked_states() == [True, False, True]


def test_check_list_mouse_press_toggle_and_shift_range(app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    from src.ui.qt_workbench import CheckListWidget

    widget = CheckListWidget()
    widget.resize(300, 200)
    for text in ("A", "B", "C"):
        widget.add_option(text)
    widget.show()
    QApplication.processEvents()

    def click(row, modifiers=Qt.KeyboardModifier.NoModifier, button=Qt.MouseButton.LeftButton):
        rect = widget.visualItemRect(widget.item(row))
        event = QMouseEvent(QMouseEvent.Type.MouseButtonPress,
                            rect.center(), rect.center(),
                            button, button, modifiers)
        widget.mousePressEvent(event)

    click(0)
    assert widget.checked_states() == [True, False, False]
    click(2, Qt.KeyboardModifier.ShiftModifier)
    assert widget.checked_states() == [True, True, True]
    click(1, Qt.KeyboardModifier.ShiftModifier,
          Qt.MouseButton.RightButton)
    assert widget.checked_states() == [True, False, False]

    # A click outside any row falls through to the base implementation.
    event = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPoint(299, 199),
                        QPoint(299, 199), Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.mousePressEvent(event)
    widget.close()


def test_check_list_context_menu(app):
    from PySide6.QtCore import QPoint
    from src.ui.qt_workbench import CheckListWidget

    class FakeMenu:
        def __init__(self, parent):
            self.actions = []
            self.exec_pos = None

        def addAction(self, text, callback):
            self.actions.append((text, callback))

        def exec(self, pos):
            self.exec_pos = pos

    widget = CheckListWidget()
    widget.add_option("A")
    accepted = []
    event = SimpleNamespace(globalPos=lambda: QPoint(0, 0),
                            accept=lambda: accepted.append(1))
    with patch("src.ui.qt_workbench.QMenu", FakeMenu):
        widget.contextMenuEvent(event)
    assert accepted == [1]
    widget.close()


# --------------------------------------------------------------------------
# NetworkDialog
# --------------------------------------------------------------------------
def test_network_dialog_source_select_filter_and_close(app):
    from PySide6.QtGui import QCloseEvent

    from src.ui.qt_workbench import NetworkDialog

    alt = inventory(nets=[dict(name="ALT", pins=1, vias=0, traces=0,
                                trace_length_mm=0.0, bbox=None, center=None,
                                items=[])])
    alt["name_source"] = "ALT_SRC"
    main = inventory(nets=[dict(name="GND", pins=1, vias=0, traces=0,
                                trace_length_mm=0.0, bbox=None, center=None,
                                items=[])])
    main["alternatives"] = [alt, main]
    dlg = NetworkDialog(main)
    dlg.tasks = FakeTasks()
    try:
        assert dlg.source.count() == 2
        dlg._source(99)
        assert dlg.inventory is alt

        dlg._source(0)
        assert dlg.inventory is alt
        dlg._source(1)
        assert dlg.inventory is main

        dlg.search.setText("NO_MATCH")
        dlg._filtered()
        assert "没有匹配网络" in dlg.net_summary.text()

        dlg.search.setText("")
        dlg._select(SimpleNamespace(isValid=lambda: False), None)
        assert dlg.proxy.rowCount() >= 1

        # Pending tasks defer close until idle.
        dlg.tasks = SimpleNamespace(
            pending={"x": True}, cancel=lambda: None,
            changed=SimpleNamespace(connect=lambda fn: None))
        event = QCloseEvent()
        dlg.closeEvent(event)
        assert dlg.close_waiting is True
        dlg.close = lambda: setattr(dlg, "_closed", True)
        dlg.tasks.pending.clear()
        dlg._close_when_idle()
        assert dlg._closed is True

        dlg.reject()
    finally:
        dlg.close()


def test_network_dialog_select_runs_deferred_view(app):
    from src.ui.qt_workbench import NetworkDialog

    alt = inventory(nets=[dict(name="ALT", pins=1, vias=0, traces=0,
                                trace_length_mm=0.0, bbox=None, center=None,
                                items=[])])
    alt["name_source"] = "ALT_SRC"
    dlg = NetworkDialog(inventory(nets=[dict(
        name="GND", pins=1, vias=0, traces=0, trace_length_mm=0.0,
        bbox=None, center=None, items=[])]))
    dlg.tasks = FakeTasks()
    try:
        dlg._source(-1)
        assert dlg.inventory.get("name_source") == "BRD"

        dlg.tasks.pending["x"] = True
        dlg._start_latest_view()
        dlg.tasks.pending.clear()
        dlg._select(dlg.tree.currentIndex(), None)
        assert dlg._next_view is not None or dlg.selection_revision >= 1

        dlg._next_view = (dlg.selection_revision, dlg.inventory, "GND")
        with patch("src.ui.qt_workbench.network_view_model",
                   return_value=dict(layers=[], issues=[], bounds=None)) as builder:
            dlg._start_latest_view()
            assert builder.call_count >= 1
    finally:
        dlg.close()


# --------------------------------------------------------------------------
# workbench: supplements / notices / settings
# --------------------------------------------------------------------------
def test_clear_supplements_guards_and_success(app):
    w = workbench(app)
    try:
        w.tasks.pending["x"] = True
        before = w.supplements
        w.clear_supplements()
        assert w.supplements is before

        w.tasks.pending.clear()
        w.close_requested = True
        w.clear_supplements()
        w.close_requested = False

        w.supplements = [{"kind": "ipc356"}]
        w.clear_supplements()
        assert w.supplements == []
        assert "已清除" in w.supplement_label.text()
    finally:
        w.close()


def test_browse_supplement_cancel_mapping_and_path(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        w.tasks.pending["x"] = True
        with patch.object(mod.QInputDialog, "getItem") as pick:
            w.browse_supplement()
            pick.assert_not_called()
        w.tasks.pending.clear()

        with patch.object(mod.QInputDialog, "getItem", return_value=("IPC-D-356 网表", False)):
            with patch.object(mod.QFileDialog, "getOpenFileName") as picker:
                w.browse_supplement()
                picker.assert_not_called()

        with patch.object(mod.QInputDialog, "getItem",
                          return_value=("IPC-D-356 网表", True)):
            with patch.object(mod.QFileDialog, "getOpenFileName",
                              return_value=("C:/x.ipc", "")):
                with patch.object(w, "load_supplement") as load:
                    w.browse_supplement()
                    load.assert_called_once_with("C:/x.ipc", "ipc356")

        with patch.object(mod.QInputDialog, "getItem",
                          return_value=("ODB++ Job压缩包", True)):
            with patch.object(mod.QFileDialog, "getOpenFileName",
                              return_value=("", "")):
                with patch.object(w, "load_supplement") as load:
                    w.browse_supplement()
                    load.assert_not_called()
    finally:
        w.close()


def test_load_supplement_guards_and_success(app, tmp_path):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        errors = []
        w._error = errors.append

        w.tasks.pending["x"] = True
        w.load_supplement("x", "ipc356")
        assert errors == []
        w.tasks.pending.clear()

        w.load_supplement("x", "ipc356")
        assert "请先导入" in errors[-1]

        w.imported = {"kind": "brd", "source": str(tmp_path / "b.brd")}
        w.supplements = [{"source": "a"}] * 8
        w.load_supplement("x", "ipc356")
        assert "最多8个" in errors[-1]

        w.supplements = [{"source": str((tmp_path / "b.brd").resolve())}]
        w.load_supplement(str(tmp_path / "b.brd"), "ipc356")
        assert "已导入" in errors[-1]

        w.supplements = []
        record = {"kind": "ipc356", "source": "C:/x.ipc"}
        with patch("src.application.pcb_materials.import_supplement",
                   return_value=record):
            w.load_supplement("C:/x.ipc", "ipc356")
        assert w.supplements == [record]
        assert "补充资料…（1）" in w.supplement_button.text()

        # A stale generation must drop the record.
        w.supplements = []
        w.source_generation += 1
        generation = w.source_generation

        def stale_submit(key, work, done=None, failed=None, final=None):
            w.source_generation = generation + 1
            done(work(None))

        w.tasks.submit = stale_submit
        with patch("src.application.pcb_materials.import_supplement",
                   return_value=record):
            w.load_supplement("other.ipc", "ipc356")
        assert w.supplements == []

        # needs_step asks for an explicit step.
        w.source_generation = 0
        w.tasks = FakeTasks()
        original_load = w.load_supplement
        with patch("src.application.pcb_materials.import_supplement",
                   return_value={"status": "needs_step", "steps": ["S1", "S2"]}):
            with patch.object(mod.QInputDialog, "getItem",
                              return_value=("S2", True)) as ask:
                with patch.object(w, "load_supplement") as load:
                    original_load("gerber.zip", "gerber")
                    ask.assert_called_once()
                    load.assert_called_once_with("gerber.zip", "gerber", "S2")

        with patch("src.application.pcb_materials.import_supplement",
                   return_value={"status": "needs_step", "steps": ["S1"]}):
            with patch.object(mod.QInputDialog, "getItem",
                              return_value=("S1", False)):
                before = list(w.supplements)
                w.load_supplement("gerber.zip", "gerber")
                assert w.supplements == before
    finally:
        w.close()


def test_browse_output_guards_and_cancel(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        with patch.object(mod.QFileDialog, "getExistingDirectory",
                          return_value="C:/out") as picker:
            w.browse_output()
            assert w.output.text() == "C:/out"

        with patch.object(mod.QFileDialog, "getExistingDirectory",
                          return_value="") as picker:
            w.browse_output()

        w.close_requested = True
        with patch.object(mod.QFileDialog, "getExistingDirectory") as picker:
            w.browse_output()
            picker.assert_not_called()
    finally:
        w.close()


def test_notices_text_failure_and_show(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        with patch("src.application.qt_settings.third_party_notices",
                   side_effect=OSError("missing")):
            assert "无法读取" in w._notices_text()

        with patch.object(mod.QDialog, "exec", return_value=0) as exec_:
            w.show_notices()
            exec_.assert_called_once()
    finally:
        w.close()


def test_load_smt_failure(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        with patch.object(mod, "smt_profiles", side_effect=ValueError("bad")):
            w._load_smt()
        assert w.smt_doc is None and w.smt_baseline is None
        assert "SMT能力未加载" in w.statusBar().currentMessage()
    finally:
        w.close()


# --------------------------------------------------------------------------
# workbench: source import
# --------------------------------------------------------------------------
def test_browse_source_pending_directory_and_multi(app, tmp_path):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        w.tasks.pending["x"] = True
        with patch.object(mod.QFileDialog, "getOpenFileNames") as picker:
            w.browse_source()
            picker.assert_not_called()
        w.tasks.pending.clear()

        with patch.object(mod.QFileDialog, "getExistingDirectory",
                          return_value="C:/dir"):
            with patch.object(w, "load_source") as load:
                with patch("src.application.pcb_materials.detect_primary_kind",
                           return_value="gerber"):
                    w.browse_source(True)
                    load.assert_called_once_with("C:/dir", "gerber")

        with patch.object(mod.QFileDialog, "getOpenFileNames",
                          return_value=(["a.gtl", "b.gbl"], "")):
            with patch.object(w, "load_gerber_set") as load:
                w.browse_source()
                load.assert_called_once_with(["a.gtl", "b.gbl"])

        with patch.object(mod.QFileDialog, "getOpenFileNames", return_value=([], "")):
            with patch.object(w, "load_source") as load:
                w.browse_source()
                load.assert_not_called()
    finally:
        w.close()


def test_browse_source_detect_error_and_unknown_kind(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        errors = []
        w._error = errors.append
        with patch.object(mod.QFileDialog, "getOpenFileNames",
                          return_value=(["x.bin"], "")):
            with patch("src.application.pcb_materials.detect_primary_kind",
                       side_effect=ValueError("unknown")):
                w.browse_source()
                assert errors == ["unknown"]

        with patch.object(mod.QFileDialog, "getOpenFileNames",
                          return_value=(["x.bin"], "")):
            with patch("src.application.pcb_materials.detect_primary_kind",
                       return_value=None):
                with patch.object(mod.QInputDialog, "getItem",
                                  return_value=("ODB++", True)):
                    with patch.object(w, "load_source") as load:
                        w.browse_source()
                        load.assert_called_once_with("x.bin", "odb")

        with patch.object(mod.QFileDialog, "getOpenFileNames",
                          return_value=(["x.bin"], "")):
            with patch("src.application.pcb_materials.detect_primary_kind",
                       return_value=None):
                with patch.object(mod.QInputDialog, "getItem",
                                  return_value=("Gerber", False)):
                    with patch.object(w, "load_source") as load:
                        w.browse_source()
                        load.assert_not_called()
    finally:
        w.close()


def test_load_gerber_set_success_stale_and_guard(app):
    w = workbench(app)
    try:
        w.close_requested = True
        w.load_gerber_set(["a"])
        w.close_requested = False

        record = {"kind": "gerber", "source": "a"}
        with patch("src.application.pcb_materials.import_gerber_set",
                   return_value=record):
            w.load_gerber_set(["a.gtl", "a.gbl"])
        assert w.imported == record
        assert "已选择2个文件" in w.source_label.text()

        def stale_submit(key, work, done=None, failed=None, final=None):
            w.source_generation += 1
            done(work(None))

        w.tasks.submit = stale_submit
        with patch("src.application.pcb_materials.import_gerber_set",
                   return_value=record):
            w.load_gerber_set(["b.gtl"])
        assert w.imported is None
    finally:
        w.close()


def test_load_source_previous_cleanup_success_and_failure(app):
    w = workbench(app)
    try:
        w.imported = {"kind": "brd", "source": "old"}
        w.bom = {"path": "old.csv"}
        w.bom_model.replace([{"refdes": "R1"}])
        payload = {"kind": "brd", "source": "new.brd"}
        with patch("src.ui.qt_workbench.import_source",
                   return_value=payload):
            w.load_source("new.brd", "brd")
        assert w.imported == payload
        assert w.bom is None and w.bom_model.rowCount() == 0
        assert "已导入" in w.source_label.text()

        with patch("src.ui.qt_workbench.import_source",
                   side_effect=ValueError("bad")):
            errors = []
            w._error = errors.append
            w.load_source("bad.brd", "brd")
        assert errors == ["bad"]
        assert "资料导入未完成" in w.source_label.text()
    finally:
        w.close()


def test_load_source_needs_step_ok_and_cancel(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        payload = {"status": "needs_step", "steps": ["S1", "S2"]}
        imported = {"kind": "odb", "source": "job.zip", "data": {"selected_step": "S1"}}
        with patch("src.ui.qt_workbench.import_source",
                   side_effect=[payload, imported]) as importer:
            with patch.object(mod.QInputDialog, "getItem",
                              return_value=("S1", True)):
                w.load_source("job.zip", "odb")
        assert importer.call_count == 2
        assert w.imported is not None

        w.imported = None
        w.tasks = FakeTasks()
        with patch("src.ui.qt_workbench.import_source",
                   return_value=payload):
            with patch.object(mod.QInputDialog, "getItem",
                              return_value=("S1", False)):
                w.load_source("job.zip", "odb")
        assert w.imported is None
        assert "未选择Step" in w.source_label.text()
    finally:
        w.close()


def test_load_source_stale_generation(app):
    w = workbench(app)
    try:
        def stale_submit(key, work, done=None, failed=None, final=None):
            w.source_generation += 1
            done(work(None))

        w.tasks.submit = stale_submit
        with patch("src.ui.qt_workbench.import_source",
                   return_value={"kind": "brd", "source": "x"}):
            w.load_source("x.brd", "brd")
        assert w.imported is None
    finally:
        w.close()


def test_browse_bom_cancel_success_stale_and_error(app, tmp_path):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        with patch.object(mod.QFileDialog, "getOpenFileName",
                          return_value=("", "")):
            w.browse_bom()
        assert w.bom is None

        with patch.object(mod.QFileDialog, "getOpenFileName",
                          return_value=("bom.csv", "")):
            with patch("src.application.smt_bom.inspect_bom",
                       return_value={"rows": [{"refdes": "R1"}],
                                     "input_fingerprints": []}):
                w.browse_bom()
        assert w.bom["path"] == "bom.csv"
        assert w.bom_model.rowCount() == 1

        def stale_submit(key, work, done=None, failed=None, final=None):
            w.source_generation += 1
            done(work(None))

        w.tasks.submit = stale_submit
        with patch.object(mod.QFileDialog, "getOpenFileName",
                          return_value=("bom2.csv", "")):
            with patch("src.application.smt_bom.inspect_bom",
                       return_value={"rows": [], "input_fingerprints": []}):
                w.browse_bom()
        assert w.bom is None
        assert w.bom_model.rowCount() == 0
    finally:
        w.close()


def test_browse_stackup_guards_cancel_and_success(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        w.tasks.pending["x"] = True
        with patch.object(mod.QFileDialog, "getOpenFileName") as picker:
            w.browse_stackup()
            picker.assert_not_called()
        w.tasks.pending.clear()

        with patch.object(mod.QFileDialog, "getOpenFileName",
                          return_value=("", "")):
            w.browse_stackup()

        payload = {"rows": [{"index": 1}], "material_stackup": [],
                   "count": 1, "board_thickness_mm": 1.6,
                   "input_fingerprints": []}
        with patch.object(mod.QFileDialog, "getOpenFileName",
                          return_value=("s.json", "")):
            with patch("src.ui.qt_workbench.import_stackup",
                       return_value=payload):
                w.browse_stackup()
        assert w.stackup == payload
        assert w.stack_model.rowCount() == 1
    finally:
        w.close()


def test_browse_options_guards_cancel_and_success(app):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        w.close_requested = True
        with patch.object(mod.QFileDialog, "getOpenFileName") as picker:
            w.browse_options()
            picker.assert_not_called()
        w.close_requested = False

        with patch.object(mod.QFileDialog, "getOpenFileName",
                          return_value=("", "")):
            w.browse_options()

        with patch.object(mod.QFileDialog, "getOpenFileName",
                          return_value=("o.json", "")):
            with patch("src.application.qt_settings.read_options",
                       return_value={"k": 1}):
                w.browse_options()
        assert w.options == {"k": 1}
    finally:
        w.close()


# --------------------------------------------------------------------------
# workbench: BRD settings
# --------------------------------------------------------------------------
def test_configure_brd_guards_cancel_and_commit(app):
    from PySide6.QtWidgets import QLineEdit as RealLineEdit

    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        w.tasks.pending["x"] = True
        with patch.object(mod.QDialog, "exec") as exec_:
            w.configure_brd()
            exec_.assert_not_called()
        w.tasks.pending.clear()

        w.imported = {"kind": "odb", "source": "x"}
        with patch.object(mod.QDialog, "exec") as exec_:
            w.configure_brd()
            exec_.assert_not_called()

        w.imported = None
        with patch.object(mod.QDialog, "exec", return_value=0) as exec_:
            w.configure_brd()
            exec_.assert_called_once()

        class Line(RealLineEdit):
            def text(self):
                return "C:/tools/allegro.exe"

        with patch("src.ui.qt_workbench.QLineEdit", Line):
            with patch.object(mod.QDialog, "exec", return_value=1):
                w.configure_brd()
        assert w.brd_settings["editor_path"] == "C:/tools/allegro.exe"
        assert "BRD分析设置已更新" in w.statusBar().currentMessage()
    finally:
        w.close()


# --------------------------------------------------------------------------
# workbench: SMT snapshot / run / accept
# --------------------------------------------------------------------------
def test_smt_snapshot_validation_errors(app):
    w = workbench(app)
    try:
        w.smt_doc = None
        with pytest.raises(ValueError, match="SMT能力未加载"):
            w._smt_snapshot()

        w.smt_doc = {"profiles": {"p": {"rules": [
            {"scope": "process", "field": "f"}]}}}
        w.smt_profile.clear()
        w.smt_profile.addItem("p", "p")
        w.smt_fields.setPlainText("[{\"scope\":\"process\",\"field\":\"f\",\"value\":1,"
                                  "\"unit\":\"mm\",\"source\":\"x\"}]")
        assert w._smt_snapshot()["key"] == "p"

        w.smt_fields.setPlainText("[{\"scope\":\"process\",\"field\":\"unknown\","
                                  "\"value\":1,\"unit\":\"mm\",\"source\":\"x\"}]")
        with pytest.raises(ValueError, match="未定义字段"):
            w._smt_snapshot()

        w.smt_fields.setPlainText("")
        w.smt_profile.clear()
        w.smt_profile.addItem("bad", "bad")
        w.smt_profile.setCurrentIndex(0)
        with pytest.raises(ValueError, match="有效的SMT产线"):
            w._smt_snapshot()
    finally:
        w.close()


def test_run_analysis_guards(app):
    w = workbench(app)
    try:
        w.imported = None
        w.run_analysis()
        assert w.tasks.calls == []

        w.imported = {"kind": "brd", "source": "b"}
        w.tasks.pending["x"] = True
        w.run_analysis()
        w.tasks.pending.clear()

        w.close_requested = True
        w.run_analysis()
        w.close_requested = False

        w.tasks = FakeTasks()
        errors = []
        w._error = errors.append
        w.scope.setCurrentIndex(1)
        w.run_analysis()
        assert "仅开放PCB" in errors[-1]
    finally:
        w.close()


def test_run_analysis_success_stale_and_failure(app):
    w = workbench(app)
    try:
        w.imported = {"kind": "brd", "source": "b"}
        w.scope.setCurrentIndex(0)
        accepted = []
        w.accept_payload = accepted.append
        payload = {"result": {"verdict": "pass"}}
        with patch("src.ui.qt_workbench.analyze_source",
                   return_value=payload):
            w.run_analysis()
        assert accepted == [payload]
        assert w.pages.currentIndex() == 1

        # Stale completion is dropped.
        def stale_submit(key, work, done=None, failed=None, final=None):
            w.revision += 1
            done(work(None))

        w.tasks.submit = stale_submit
        accepted.clear()
        with patch("src.ui.qt_workbench.analyze_source",
                   return_value=payload):
            w.run_analysis()
        assert accepted == []
        assert "未采用过期结果" in w.statusBar().currentMessage()

        # Failure reports and marks incomplete.
        w.tasks = FakeTasks()
        w.revision = 0
        with patch("src.ui.qt_workbench.analyze_source",
                   side_effect=RuntimeError("boom")):
            with patch.object(w, "_error") as error:
                w.run_analysis()
                error.assert_called_once()
        assert "分析未完成" in w.summary.toPlainText()
    finally:
        w.close()


def test_run_analysis_accept_payload_failure_invalidates(app):
    w = workbench(app)
    try:
        w.imported = {"kind": "brd", "source": "b"}
        w.scope.setCurrentIndex(0)
        w.accept_payload = lambda payload: (_ for _ in ()).throw(ValueError("bad"))
        w.invalidate = lambda *a: setattr(w, "_invalidated", True)
        with patch("src.ui.qt_workbench.analyze_source",
                   return_value={"result": {}}):
            with pytest.raises(ValueError):
                w.run_analysis()
        assert w._invalidated is True
    finally:
        w.close()


def test_accept_payload_full_result(app):
    w = workbench(app)
    try:
        w.imported = {"kind": "brd", "source": "b"}
        result = {
            "items": [{"item": "x"}],
            "problem_locations": [{"item": "p"}],
            "geometry_coverage": [{"rule": "g"}],
            "connectivity": {"gaps": ["gap"], "net_summaries": [{"net": "GND"}]},
            "layer_measurements": [{
                "layer": "TOP", "scope": "outer",
                "min_declared_width": {"width_mm": 0.1, "x_mm": 1, "y_mm": 2},
                "min_boundary_width": {"measured": 0.11},
                "min_neck_width": {"measured": 0.09},
                "min_component_spacing": {"measured": 0.2},
            }],
            "manufacturing_export": {"stages": {
                "gerber": {"status": "ok", "count": 2, "path": "out"},
                "drill": {"status": "warn", "files": ["a"], "warnings": ["w"]},
                "route": {"status": "fail", "error": "e"},
            }},
            "brd_auxiliary_export": {"stages": {
                "ipc": {"status": "ok", "directory": "d", "note": "n"}}},
            "parameter_snapshot": {"fields": {"layer_count": {
                "value": 4, "unit": "层", "source": "s", "reason": ""}}},
            "manufacturing_bom_analysis": {"rows": [{"refdes": "R1"}]},
            "placement_comparison": [{"item": "cmp"}],
            "ipc_terminal_comparison": [{"item": "ipc"}],
            "pcb_material_ledger": [{"status": "ok", "kind": "BOM",
                                     "path": "b.csv", "note": "n"}],
            "verdict": "需复核", "verdict_reasons": ["r"], "verdict_code": "review",
            "error_count": 1, "warning_count": 2,
        }
        model = {"coordinate_frame_id": "frame", "layers": [], "issues": [],
                 "bounds": None}
        payload = {"result": result, "model": model,
                   "models": [{"label": "A", "model": model}],
                   "smt": {"verdict": "pass", "items": [
                       {"status": "fail"}, {"status": "missing"}]},
                   "smt_design": {}, "smt_error": "smt note"}
        with patch("src.application.qt_workbench.stackup_model",
                   return_value={"bands": [], "notes": []}):
            with patch("src.application.overall_analysis.combined_summary",
                       return_value={"verdict": "组合"}):
                w.accept_payload(payload)
        assert w.result is result
        assert w.view_source.count() == 1
        assert w.check_model.rowCount() == 1
        assert w.gap_model.rowCount() == 2
        assert w.width_model.rowCount() == 1
        width = w.width_model.rows[0]
        assert width["coordinate_frame_id"] == "frame"
        assert width["declared"] == 0.1
        assert w.export_model.rowCount() == 4
        assert w.net_check_model.rowCount() == 1
        assert w.material_check_model.rowCount() == 3
        assert "SMT未完成" in w.metric_labels["verdict"].text()
        assert "不符合：2" in w.metric_labels["fail"].text()
        assert "候选 / 待复核：3" in w.metric_labels["review"].text()
        assert w.report_state.toPlainText()

        payload_no_error = dict(payload)
        payload_no_error.pop("smt_error", None)
        with patch("src.application.overall_analysis.combined_summary",
                   return_value="组合"):
            w.accept_payload(payload_no_error)
        assert "组合" in w.metric_labels["verdict"].text()
    finally:
        w.close()


def test_accept_payload_rejects_empty_and_sets_verdict_codes(app):
    w = workbench(app)
    try:
        with pytest.raises(ValueError, match="没有返回有效"):
            w.accept_payload({})
        with pytest.raises(ValueError, match="没有返回有效"):
            w.accept_payload("nope")

        w.imported = None
        for code, text in (("fail", "不通过"), ("review", "需复核"),
                           ("pass", "满足当前条件")):
            with patch("src.application.overall_analysis.combined_summary"):
                w.accept_payload({"result": {"verdict": "x", "verdict_code": code}})
            assert text in w.metric_labels["verdict"].text()
    finally:
        w.close()


# --------------------------------------------------------------------------
# workbench: locate / network
# --------------------------------------------------------------------------
def test_locate_issue_frame_isolation_and_focus(app):
    from PySide6.QtCore import QModelIndex

    w = workbench(app)
    try:
        w.issue_model.replace([{"x_mm": 1, "y_mm": 2,
                                "coordinate_frame_id": "A",
                                "witness_layers": ["L1"]}])
        w.model = {"coordinate_frame_id": "B"}
        with patch.object(w, "_verified_focus") as focus:
            w._locate_issue(w.issue_proxy.index(0, 0))
            focus.assert_not_called()
        assert "另一制造来源" in w.statusBar().currentMessage()

        w.model = {"coordinate_frame_id": "A"}
        with patch.object(w, "_verified_focus") as focus:
            w._locate_issue(w.issue_proxy.index(0, 0))
            focus.assert_called_once()

        with patch.object(w, "_verified_focus") as focus:
            w._locate_issue(QModelIndex())
            focus.assert_not_called()

        w.issue_model.replace([{"x_mm": None, "y_mm": None}])
        with patch.object(w, "_verified_focus") as focus:
            w._locate_issue(w.issue_proxy.index(0, 0))
            focus.assert_not_called()
    finally:
        w.close()


def test_locate_width_frame_and_measurement_points(app):
    from PySide6.QtCore import QModelIndex

    w = workbench(app)
    try:
        w.model = {"coordinate_frame_id": "A"}
        w.width_model.replace([{
            "layer": "TOP", "coordinate_frame_id": "B",
            "measurement_points": {}}])
        with patch.object(w, "_verified_focus") as focus:
            w._locate_width(w.width_table.model().index(0, 0))
            focus.assert_not_called()
        assert "另一来源" in w.statusBar().currentMessage()

        w.width_model.replace([{
            "layer": "TOP", "coordinate_frame_id": "A",
            "measurement_points": {"layer": {"x_mm": 1, "y_mm": 2,
                                             "witness_mm": [1]}}}])
        with patch.object(w, "_verified_focus") as focus:
            w._locate_width(w.width_table.model().index(0, 0))
            focus.assert_called_once_with(1, 2, [1])

        with patch.object(w, "_verified_focus") as focus:
            w._locate_width(QModelIndex())
            focus.assert_not_called()
    finally:
        w.close()


def test_verified_focus_done_stale_and_failed(app):
    w = workbench(app)
    try:
        w.result = None
        with patch.object(w.tasks, "submit") as submit:
            w._verified_focus(1, 2)
            submit.assert_not_called()

        w.result = {"verdict": "pass"}
        with patch("src.application.pcb_workflow.verify_analysis_sources",
                   return_value=[]):
            with patch.object(w.board.view, "focus_point") as focus:
                w._verified_focus(1, 2, [1])
                focus.assert_called_once()
        assert w.pages.currentIndex() == 3

        # Stale callback does nothing.
        w.model = {"a": 1}
        snapshot = w.result
        with patch("src.application.pcb_workflow.verify_analysis_sources",
                   return_value=[]):
            with patch.object(w.board.view, "focus_point") as focus:
                w.tasks.submit = lambda key, work, done=None, failed=None: (
                    setattr(w, "revision", w.revision + 1), done(None))
                w._verified_focus(1, 2)
                focus.assert_not_called()

        w.tasks = FakeTasks()
        w.revision = 0
        with patch("src.application.pcb_workflow.verify_analysis_sources",
                   side_effect=ValueError("changed")):
            with patch.object(w, "_error") as error:
                with patch.object(w, "invalidate") as invalidate:
                    w._verified_focus(1, 2)
                    invalidate.assert_called_once()
                    error.assert_called_once()
    finally:
        w.close()


def test_open_network_no_inventory_and_success(app):
    w = workbench(app)
    try:
        w.result = {}
        with patch.object(w.tasks, "submit") as submit:
            w.open_network()
            submit.assert_not_called()

        inv = inventory()
        w.result = {"net_inventory": inv}
        with patch("src.application.pcb_workflow.verify_analysis_sources",
                   return_value=[]):
            with patch("src.ui.qt_workbench.NetworkDialog") as dialog_cls:
                dialog = dialog_cls.return_value
                dialog.tasks = FakeTasks()
                w.open_network()
                dialog_cls.assert_called_once()
                dialog.show.assert_called_once()
                assert dialog in w.network_windows
    finally:
        w.close()


def test_open_network_stale_result_dropped(app):
    w = workbench(app)
    try:
        w.result = {"net_inventory": inventory()}

        def stale_submit(key, work, done=None, failed=None, final=None):
            w.revision += 1
            done(work(None))

        w.tasks.submit = stale_submit
        with patch("src.application.pcb_workflow.verify_analysis_sources",
                   return_value=[]):
            with patch("src.ui.qt_workbench.NetworkDialog") as dialog_cls:
                w.open_network()
                dialog_cls.assert_not_called()
    finally:
        w.close()


def test_open_network_failed_invalidates(app):
    w = workbench(app)
    try:
        w.result = {"net_inventory": inventory()}
        with patch("src.application.pcb_workflow.verify_analysis_sources",
                   side_effect=ValueError("changed")):
            with patch.object(w, "_error") as error:
                with patch.object(w, "invalidate") as invalidate:
                    w.open_network()
                    invalidate.assert_called_once()
                    error.assert_called_once()
    finally:
        w.close()


def test_run_analysis_with_stackup_and_bom(app):
    w = workbench(app)
    try:
        w.imported = {"kind": "brd", "source": "b"}
        w.scope.setCurrentIndex(0)
        w.stackup = {"rows": [{"index": 1}], "material_stackup": [],
                     "count": 2, "board_thickness_mm": 1.6,
                     "input_fingerprints": ["fp"]}
        w.bom = {"path": "bom.csv", "input_fingerprints": ["bomfp"]}
        captured = {}

        def fake(imported, settings, bom_path, smt, progress):
            captured.update(settings=settings, bom_path=bom_path)
            return {"result": {"verdict": "pass"}}

        with patch("src.ui.qt_workbench.analyze_source", side_effect=fake):
            w.run_analysis()
        design = captured["settings"]["design"]
        assert design["layer_count"] == 2
        assert design["board_thickness"] == 1.6
        assert design["_stackup_manual"] is True
        assert design["stackup"] == [{"index": 1}]
        assert captured["settings"]["stackup_sources"] == ["fp"]
        assert captured["settings"]["bom_sources"] == ["bomfp"]
        assert captured["bom_path"] == "bom.csv"
    finally:
        w.close()


def test_invalidate_closes_network_windows(app):
    w = workbench(app)
    try:
        closed = []
        w.network_windows = [SimpleNamespace(close=lambda: closed.append(1))]
        w.invalidate()
        assert closed == [1]
        assert w.network_windows
    finally:
        w.network_windows = []
        w.close()


# --------------------------------------------------------------------------
# workbench: report export
# --------------------------------------------------------------------------
def test_report_options_widgets_and_sync(app):
    w = workbench(app)
    try:
        options = w._report_options({"verdict": "pass"}, None)
        assert options["kind"].count() == 1
        assert options["content_keys"]
        assert options["sheet_titles"]
        options["dialog"].close()

        # Engineering layout enables the optional sheet tab.
        options2 = w._report_options({"verdict": "pass"},
                                     {"verdict": "pass"})
        options2["layout"].setCurrentIndex(2)
        options2["dialog"].close()

        # Toggle content low-priority and low list.
        options3 = w._report_options({"verdict": "pass"}, None)
        options3["content"].set_all(False)
        options3["low"].set_all(True)
        options3["dialog"].close()
    finally:
        w.close()


def test_export_report_guards_cancel_and_success(app, tmp_path):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        w.tasks.pending["x"] = True
        w.export_report()
        w.tasks.pending.clear()

        w.result = None
        w.smt_result = None
        w.export_report()

        w.result = {"verdict": "pass"}
        opts = {
            "dialog": SimpleNamespace(exec=lambda: False),
            "content": SimpleNamespace(is_checked=lambda i: True),
            "content_keys": ["low_priority"],
            "sheets": SimpleNamespace(is_checked=lambda i: True),
            "sheet_titles": ["s"],
            "low_keys": ["k"],
            "low": SimpleNamespace(is_checked=lambda i: True),
            "layout": SimpleNamespace(currentData=lambda: "concise"),
            "kind": SimpleNamespace(currentData=lambda: "pcb"),
        }
        with patch.object(w, "_report_options", return_value=opts):
            w.export_report()
        assert w.tasks.calls == []

        opts["dialog"].exec = lambda: True
        with patch.object(w, "_report_options", return_value=opts):
            with patch.object(mod.QFileDialog, "getSaveFileName",
                              return_value=("", "")):
                w.export_report()
        assert w.tasks.calls == []

        target = str(tmp_path / "r.xlsx")
        with patch.object(w, "_report_options", return_value=opts):
            with patch.object(mod.QFileDialog, "getSaveFileName",
                              return_value=(target, "")):
                with patch("src.application.reports.export_report",
                           return_value=[target]) as export:
                    w.export_report()
                    export.assert_called_once()
        assert "已导出当前结果" in w.report_state.toPlainText()
    finally:
        w.close()


def test_export_report_stale_snapshot_message(app, tmp_path):
    from src.ui import qt_workbench as mod

    w = workbench(app)
    try:
        w.result = {"verdict": "pass"}
        opts = {
            "dialog": SimpleNamespace(exec=lambda: True),
            "content": SimpleNamespace(is_checked=lambda i: True),
            "content_keys": ["low_priority"],
            "sheets": SimpleNamespace(is_checked=lambda i: True),
            "sheet_titles": ["s"],
            "low_keys": [],
            "low": SimpleNamespace(is_checked=lambda i: False),
            "layout": SimpleNamespace(currentData=lambda: "engineering"),
            "kind": SimpleNamespace(currentData=lambda: "pcb"),
        }

        def stale_submit(key, work, done=None, failed=None, final=None):
            w.revision += 1
            done(work(None))

        w.tasks.submit = stale_submit
        target = str(tmp_path / "r.xlsx")
        with patch.object(w, "_report_options", return_value=opts):
            with patch.object(mod.QFileDialog, "getSaveFileName",
                              return_value=(target, "")):
                with patch("src.application.reports.export_report",
                           return_value=[target]):
                    w.export_report()
        assert "选择时的结果快照" in w.report_state.toPlainText()
    finally:
        w.close()


# --------------------------------------------------------------------------
# workbench: misc
# --------------------------------------------------------------------------
def test_navigation_view_source_progress_and_summary(app):
    w = workbench(app)
    try:
        w._navigation(2)
        assert w.nav_buttons[2].isChecked()
        assert not w.nav_buttons[0].isChecked()

        w.view_models = [{"label": "A", "model": {"a": 1}}]
        w._select_view_source(99)
        w._select_view_source(0)
        assert w.model == {"a": 1}

        w.analysis_revision = w.revision
        w._progress("analysis", "verdict")
        assert "verdict" in w.execution_log.toPlainText()
        w.analysis_revision = w.revision + 1
        before = w.execution_log.toPlainText()
        w._progress("analysis", "snapshot")
        assert w.execution_log.toPlainText() == before
        w._progress("other", "hello")
        assert w.statusBar().currentMessage() == "hello"

        w._settings_summary()
        assert "当前条件" in w.settings_summary.text()
    finally:
        w.close()


def test_availability_states_and_close_request(app):
    w = workbench(app)
    try:
        w.imported = {"kind": "brd", "source": "b"}
        w.license_valid = True
        w.result = {"verdict": "pass", "net_inventory": inventory()}
        w.smt_result = None
        w._availability()
        assert w.run_button.isEnabled()
        assert w.export_button.isEnabled()
        assert w.network_button.isEnabled()

        w.tasks.pending["network-verify"] = True
        w._availability()
        assert not w.network_button.isEnabled()

        w.tasks.pending.clear()
        w.imported = {"kind": "ipc2581", "source": "x"}
        w._availability()
        assert not w.brd_settings_button.isEnabled()

        w.close_requested = True
        w._availability()
        assert not w.run_button.isEnabled()
        w.close_requested = False
    finally:
        w.close()


def test_check_license_no_context_success_and_failure(app):
    w = workbench(app)
    try:
        assert w._check_license() is True

        w.context = SimpleNamespace(deployment={"license": {}})
        with patch("src.infrastructure.runtime_license.require_current_license"):
            assert w._check_license() is True

        with patch("src.infrastructure.runtime_license.require_current_license",
                   side_effect=ValueError("expired")):
            with patch.object(w, "invalidate") as invalidate:
                assert w._check_license() is False
                invalidate.assert_called_once()
        assert w.license_valid is False
        assert "授权不可用" in w.statusBar().currentMessage()
        assert w._check_license() is False
    finally:
        w.close()


def test_close_event_accepts_when_idle_and_defers_when_busy(app):
    from PySide6.QtGui import QCloseEvent

    w = workbench(app)
    try:
        event = QCloseEvent()
        w.closeEvent(event)
        assert event.isAccepted()

        w.tasks.pending["x"] = True
        event = QCloseEvent()
        w.closeEvent(event)
        assert not event.isAccepted()
        assert w.close_requested is True
    finally:
        w.tasks.pending.clear()
        w.close()
