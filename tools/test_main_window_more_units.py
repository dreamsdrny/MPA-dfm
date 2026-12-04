"""Additional main-window branches: dialogs, lifecycle and worker callbacks.

Only presentation behaviour is asserted.  No analysis runs; task runners and
external dialogs are replaced so a failure points at the shell code.
"""
import os
import sys
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def root():
    try:
        window = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover
        pytest.skip(str(exc))
    window.withdraw()
    yield window
    window.destroy()


@pytest.fixture
def window(root, monkeypatch, tmp_path):
    monkeypatch.setattr("src.ui.main_window.load_prefs", lambda: {})
    monkeypatch.setattr("src.ui.main_window.save_prefs", lambda prefs: None)
    monkeypatch.setattr("src.infrastructure.ui_log.initialize",
                        lambda path: str(tmp_path / "ui.log"))
    win = MainWindow(root)
    win.output_dir.set(str(tmp_path / "out"))
    win._ui_log_path = str(tmp_path / "ui.log")
    try:
        yield win
    finally:
        getattr(win.tasks, "close", lambda: None)()
        win.root.destroy()


def capture_box(monkeypatch):
    calls = []
    box = SimpleNamespace(
        showwarning=lambda *a, **k: calls.append(("warning", a)),
        showerror=lambda *a, **k: calls.append(("error", a)),
        showinfo=lambda *a, **k: calls.append(("info", a)),
    )
    monkeypatch.setattr("src.ui.main_window.messagebox", box)
    return calls


def test_restore_and_remember_roundtrip(window, monkeypatch):
    monkeypatch.setattr("src.ui.main_window.load_prefs", lambda: {
        "brd": "a.brd", "checklist": "c.xlsx", "output": "out",
        "net_list": "n.json", "factory": "sihui", "board_type": "flex",
        "level": "extreme", "copper_um": "50", "checker": "QA", "autofill": False})
    window._restore()
    assert window.brd_path.get() == "a.brd"
    assert window.factory.get() == "sihui"
    assert window.autofill_var.get() is False

    saved = {}
    monkeypatch.setattr("src.ui.main_window.save_prefs", lambda data: saved.update(data))
    window._remember()
    assert saved["brd"] == "a.brd" and saved["level"] == "extreme"


def test_close_respects_pending_task_and_cleans_dialog(window, monkeypatch):
    calls = capture_box(monkeypatch)
    monkeypatch.setattr(window, "tasks", SimpleNamespace(pending=True, close=lambda: None))
    window._close()
    assert calls and calls[-1][0] == "info"

    closed = []
    monkeypatch.setattr(window, "tasks", SimpleNamespace(pending=False, close=lambda: None))
    monkeypatch.setattr(window, "_finish_close", lambda: closed.append(True))
    monkeypatch.setattr(window, "_impedance_window",
                        SimpleNamespace(winfo_exists=lambda: True, destroy=lambda: closed.append("dialog")),
                        raising=False)
    window._close()
    assert "dialog" in closed and True in closed


def test_set_busy_toggles_buttons_and_progress(window):
    window._set_busy(True)
    assert str(window.run_btn.cget("state")) == "disabled"
    window._set_busy(False)
    assert str(window.run_btn.cget("state")) == "normal"


def test_callback_error_logs_and_reaches_diagnostics(window, monkeypatch):
    logged, diagnostics = [], []
    monkeypatch.setattr(window, "_log", lambda text, tag=None: logged.append(text))
    monkeypatch.setattr("src.infrastructure.diagnostics.log_exception",
                        lambda *args: diagnostics.append(args))
    error = RuntimeError("callback boom")
    window._on_callback_error(RuntimeError, error, None)
    assert any("callback boom" in text for text in logged)
    assert diagnostics and diagnostics[0][0] == "tk-callback"


def test_open_analyze_validates_input_and_handles_dialog_error(window, monkeypatch):
    calls = capture_box(monkeypatch)
    window.brd_path.set("")
    window._open_analyze()
    assert calls and calls[-1][0] == "warning"

    window.brd_path.set("missing.brd")
    window._open_analyze()
    assert calls[-1][0] == "error"

    opened, logged = [], []
    board = Path(window.output_dir.get()).parent / "board.brd"
    board.write_text("x", encoding="utf-8")
    window.brd_path.set(str(board))
    monkeypatch.setattr(window, "_log", lambda text, tag=None: logged.append(text))
    monkeypatch.setattr("src.ui.analyze_dialog.open_analyze",
                        lambda *args, **kwargs: opened.append(kwargs))
    window._open_analyze()
    assert opened and opened[0]["brd_path"] == str(board)

    monkeypatch.setattr("src.ui.analyze_dialog.open_analyze",
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("no dialog")))
    window._open_analyze()
    assert any("no dialog" in text for text in logged)


def test_open_store_and_manufacturing_delegate(window, monkeypatch):
    calls = capture_box(monkeypatch)
    logged = []
    monkeypatch.setattr(window, "_log", lambda text, tag=None: logged.append(text))
    monkeypatch.setattr("src.ui.store_dialog.open_store_check",
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("store boom")))
    window._open_store_check()
    assert calls and calls[-1][0] == "error"
    assert any("store boom" in text for text in logged)

    seen = []
    monkeypatch.setattr("src.ui.manufacturing_dialog.open_manufacturing",
                        lambda parent, out: seen.append(out))
    window._open_manufacturing()
    assert seen == [window.output_dir.get()]


def test_run_checklist_requires_inputs(window, monkeypatch):
    calls = capture_box(monkeypatch)
    window.checklist_path.set("")
    window._run_checklist()
    assert calls[-1][0] == "warning"

    window.checklist_path.set("template.xlsx")
    window.brd_path.set("")
    window.net_list_var.set("")
    window._run_checklist()
    assert calls[-1][0] == "warning"


def test_run_checklist_discards_stale_result(window, monkeypatch):
    monkeypatch.setattr(window, "_set_busy", lambda busy: None)
    tokens = iter(["old", "new"])
    monkeypatch.setattr(window, "_checklist_input_token", lambda: next(tokens))
    captured = {}

    def submit(name, work, done, failed, finish):
        captured["done"] = done
        captured["failed"] = failed
        captured["finish"] = finish

    monkeypatch.setattr(window, "tasks", SimpleNamespace(submit=submit, close=lambda: None))
    window._run_checklist(use_demo=True)
    captured["done"]({"stats": {}})
    assert window._last_result is None
    assert "过期" in window.status_var.get()


def test_checklist_done_and_failed_status(window):
    window._checklist_done({"stats": {"auto_pass": 1, "auto_verify": 2, "auto_fail": 3,
                                      "manual": 4, "na": 5}})
    assert window.status_var.get().startswith("Checklist 完成")
    window._checklist_failed("boom")
    assert window.status_var.get() == "Checklist 生成失败"


def test_inspect_template_branches(window, monkeypatch):
    calls = capture_box(monkeypatch)
    window.checklist_path.set("")
    window._inspect_template()
    assert calls[-1][0] == "warning"

    window.checklist_path.set("missing.xlsx")
    monkeypatch.setattr("src.ui.main_window.os.path.exists", lambda path: False)
    window._inspect_template()
    assert calls[-1][0] == "error"

    info = {"sheet": "Checklist", "header_row": 2, "method": "header",
            "columns": {"no": 1, "items": 2}, "count": 3, "rule_count": 4,
            "config_path": None, "warnings": ["示例警告"]}
    monkeypatch.setattr("src.ui.main_window.os.path.exists", lambda path: True)
    monkeypatch.setattr("src.ui.main_window.read_template", lambda path: info)
    window._inspect_template()
    assert calls[-1][0] == "info"
    assert "示例警告" in calls[-1][1][1]

    info["warnings"] = []
    window._inspect_template()
    assert "模板结构正常" in calls[-1][1][1]


def test_inspect_template_error_is_reported(window, monkeypatch):
    calls = capture_box(monkeypatch)
    window.checklist_path.set("template.xlsx")
    monkeypatch.setattr("src.ui.main_window.os.path.exists", lambda path: True)
    monkeypatch.setattr("src.ui.main_window.read_template",
                        lambda path: (_ for _ in ()).throw(RuntimeError("bad template")))
    window._inspect_template()
    assert calls and calls[-1][0] == "error"
    assert "bad template" in calls[-1][1][1]


def test_open_output_existing_directory(window, monkeypatch):
    calls = capture_box(monkeypatch)
    opened = []
    monkeypatch.setattr(os, "startfile", lambda path: opened.append(path), raising=False)
    directory = Path(window.output_dir.get())
    directory.mkdir(parents=True)
    window._open_output()
    assert opened == [str(directory)]

    window.output_dir.set("missing-dir")
    monkeypatch.setattr("src.ui.main_window.os.path.exists", lambda path: False)
    window._open_output()
    assert calls and calls[-1][0] == "warning"


def test_open_trace_filter_creates_then_reuses_dialog(window, monkeypatch):
    created = []

    class FakeWin:
        def winfo_exists(self):
            return True

        def lift(self):
            created.append("lift")

    class FakeDialog:
        def __init__(self, parent, brd_path=""):
            self.win = FakeWin()
            self.brd = brd_path
            created.append("new")

        def _open_trace_filter(self):
            created.append("filter")

    monkeypatch.setattr("src.ui.dfm_dialog.DFMDialog", FakeDialog)
    window.brd_path.set("board.brd")
    window._open_trace_filter()
    window._open_trace_filter()
    assert created.count("new") == 1
    assert created.count("filter") == 2
    assert created.count("lift") == 2

    window._trace_workbench.win.winfo_exists = lambda: False
    window._open_trace_filter()
    assert created.count("new") == 2


def test_poll_logs_drains_queue(window):
    window.logview.clear()
    window._logs.put(("queued-a", "info"))
    window._logs.put(("queued-b", "warn"))
    window._poll_logs()
    text = window.logview.text.get("1.0", "end")
    assert "queued-a" in text and "queued-b" in text


def test_copy_log_reports_status(window):
    window.logview.clear()
    window.logview.append("copy me", "info")
    window._copy_log()
    assert window.status_var.get() == "日志已复制到剪贴板"


def test_finish_ui_reenables_buttons(window):
    window._finish_ui()
    assert str(window.demo_btn.cget("state")) == "normal"
