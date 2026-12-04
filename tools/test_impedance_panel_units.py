"""Impedance trace-search panel: validation, launch and polling branches.

A real Tk frame is used, but the CAD session, dialogs and scheduler are faked.
No PCB Editor is launched and no licence is required.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ui.impedance_panel import ImpedancePanel


class Session:
    def __init__(self):
        self.brd_path = str(Path("board.brd").resolve())
        self.folder = "session-folder"
        self.script = "session-script"
        self.running_value = True
        self.current = ("", "WAITING")
        self.prepared = None
        self.launched = False

    def prepare_trace(self, layer, width, spacing):
        self.prepared = (layer, width, spacing)

    def launch(self):
        self.launched = True

    def running(self):
        return self.running_value

    def status(self):
        return self.current

    def match_count(self):
        return 2


@pytest.fixture(scope="module")
def root():
    import tkinter as tk
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    window.withdraw()
    try:
        yield window
    finally:
        window.destroy()


@pytest.fixture
def panel(root, monkeypatch):
    errors = []
    monkeypatch.setattr("src.ui.impedance_panel.messagebox.showerror",
                        lambda title, message, **kwargs: errors.append((title, message)))
    board = {"path": "board.brd"}
    editor = {"path": "editor.exe"}
    widget = ImpedancePanel(root, get_board=lambda: board["path"],
                            get_editor=lambda: editor["path"])
    widget.set_layers(["TOP", "BOTTOM"])
    widget._errors = errors
    widget._board = board
    widget._editor = editor
    widget._scheduled = []
    widget._cancelled = []
    widget.after = lambda delay, callback: widget._scheduled.append(callback) or "poll-1"
    widget.after_cancel = lambda token: widget._cancelled.append(token)
    try:
        yield widget
    finally:
        widget.tasks.close()
        widget.destroy()


def test_apply_requires_board_editor_and_current_layer(panel):
    panel.get_board = None
    panel.get_editor = None
    panel._apply()
    assert "导入 BRD" in panel.status.get()

    panel.get_board = lambda: "board.brd"
    panel.get_editor = lambda: "editor.exe"
    panel.layer.set("L9")
    panel._apply()
    assert "铜层" in panel.status.get()

    panel.layer.set("TOP")
    panel.width.set("not-a-number")
    panel._apply()
    assert panel._errors


def test_apply_refuses_running_session(panel):
    panel.session = SimpleNamespace(running=lambda: True)
    panel._apply()
    assert "关闭上一次查找" in panel.status.get()


def test_apply_returns_when_editor_is_missing(panel):
    panel.get_editor = lambda: ""
    panel._apply()
    assert panel.session is None
    assert panel._errors == []


def test_apply_launches_session_and_schedules_poll(panel, monkeypatch):
    session = Session()
    monkeypatch.setattr("src.ui.impedance_panel.AllegroTraceSession",
                        lambda board, editor: session)
    panel._apply()
    assert session.prepared == ("TOP", "5", "")
    assert session.launched is True
    assert panel.session is session
    assert panel.status.get().startswith("正在打开当前 BRD")
    assert len(panel._scheduled) == 1


def test_apply_reports_session_errors(panel, monkeypatch):
    class Broken(Session):
        def prepare_trace(self, layer, width, spacing):
            raise OSError("editor rejected")

    monkeypatch.setattr("src.ui.impedance_panel.AllegroTraceSession",
                        lambda board, editor: Broken())
    panel._apply()
    assert "editor rejected" in panel.status.get()
    assert panel._errors


def test_poll_without_session_returns(panel):
    panel.session = None
    panel._poll()
    assert panel._poll_id is None


def test_poll_reports_board_change_and_unreadable_input(panel):
    session = Session()
    panel.session = session
    panel._board["path"] = "other.brd"
    panel._poll()
    assert "工作台已换板" in panel.status.get()

    def broken():
        raise ValueError("analyzing")

    panel.get_board = broken
    panel._poll()
    assert "已变化" in panel.status.get()


@pytest.mark.parametrize("state,running,fragment", [
    ("HIGHLIGHTED", True, "已高亮"),
    ("NO_MATCH", True, "没有匹配走线"),
    ("SEARCHING", True, "正在测量"),
    ("CLEARED", False, "已清除临时高亮"),
    ("FAILED", False, "原生查找失败"),
])
def test_poll_maps_session_states(panel, state, running, fragment):
    session = Session()
    session.current = ("", state)
    session.running_value = running
    panel.session = session
    panel._poll()
    assert fragment in panel.status.get()


def test_poll_stops_after_unexpected_exit(panel):
    session = Session()
    session.current = ("", "HIGHLIGHTED")
    session.running_value = False
    panel.session = session
    panel._poll()
    assert "已退出或启动失败" in panel.status.get()
    assert panel._scheduled == []


def test_poll_waiting_timeout_and_reschedule(panel, monkeypatch):
    session = Session()
    panel.session = session
    now = {"value": 0.0}
    monkeypatch.setattr("time.monotonic", lambda: now["value"])
    panel._started = 0.0
    panel._poll()
    assert len(panel._scheduled) == 1

    panel._poll_id = None
    now["value"] = 1000.0
    panel._started = 0.0
    panel._poll()
    assert "未收到 PCB Editor 执行回执" in panel.status.get()
    assert len(panel._scheduled) == 1


def test_destroyed_cancels_pending_poll(panel):
    panel._poll_id = "poll-9"
    panel._destroyed(SimpleNamespace(widget=panel))
    assert panel._cancelled == ["poll-9"]
    assert panel._poll_id is None

    panel._destroyed(SimpleNamespace(widget=object()))
    assert panel._cancelled == ["poll-9"]
