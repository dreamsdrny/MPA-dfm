"""Main window shell, report chooser and rule-template saver.

These are presentation-only paths: the assertions are about what the user can
see and where a file is written, not about analysis results.  The main window is
built with patched preferences so a test never reads or writes the operator's
real settings.
"""
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

import pytest

from src.ui import report_dialog, rule_templates_dialog
from src.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def root():
    try:
        window = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - no display on this host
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
        win._finish_close()
        try:
            win.root.destroy()
        except tk.TclError:
            pass


def _all_widgets(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _all_widgets(child)


def _button(container, text):
    return next(item for item in _all_widgets(container)
                if isinstance(item, tk.ttk.Button) and item.cget("text") == text)


def test_main_window_browses_inputs_and_warns_for_missing_output(window, tmp_path, monkeypatch):
    dialogs = type("Dialogs", (), {})()
    dialogs.askopenfilename = lambda **kwargs: str(tmp_path / "board.brd")
    monkeypatch.setattr("src.ui.main_window.filedialog", dialogs)
    window._browse_brd()
    assert window.brd_path.get().endswith("board.brd")

    dialogs.askopenfilename = lambda **kwargs: str(tmp_path / "check.xlsx")
    window._browse_checklist()
    assert window.checklist_path.get().endswith("check.xlsx")

    dialogs.askopenfilename = lambda **kwargs: str(tmp_path / "nets.json")
    window._browse_nets()
    assert window.net_list_var.get().endswith("nets.json")

    dialogs.askdirectory = lambda **kwargs: str(tmp_path / "chosen")
    window._browse_output()
    assert window.output_dir.get() == str(tmp_path / "chosen")

    warnings = []
    box = type("Box", (), {
        "showwarning": staticmethod(lambda *a, **k: warnings.append(a)),
        "showerror": staticmethod(lambda *a, **k: warnings.append(a))})
    monkeypatch.setattr("src.ui.main_window.messagebox", box)
    window._open_output()
    assert warnings and "does not exist" in warnings[-1][1]


def test_main_window_demo_run_reaches_done_state(window, tmp_path):
    window.output_dir.set(str(tmp_path))
    window._run_demo()
    deadline = time.monotonic() + 60
    while (window.tasks.pending or window.status_var.get() == "正在填写 Checklist…") \
            and time.monotonic() < deadline:
        window.root.update()
        time.sleep(0.01)
    window.root.update()
    assert not window.tasks.pending
    assert window._last_result is not None
    assert window.status_var.get().startswith("Checklist 完成")
    files = window._last_result["files"]
    assert Path(files["filled"]).exists()
    assert Path(files["report_xlsx"]).exists()
    assert Path(files["report_txt"]).exists()


def test_main_window_log_queue_and_file(window, tmp_path):
    window.output_dir.set(str(tmp_path))
    window._log("hello", "info")
    window._log("bad", "error")
    window._poll_logs()
    text = window.logview.text.get("1.0", "end")
    assert "hello" in text and "bad" in text
    window._clear_log()
    assert window.logview.text.get("1.0", "end").strip() == ""
    window._log_to_file("persisted", "info")
    log = Path(window._ui_log_path)
    assert "persisted" in log.read_text(encoding="utf-8")


def test_report_dialog_saves_selected_scope_and_sheets(root, tmp_path, monkeypatch):
    target = tmp_path / "report.xlsx"
    monkeypatch.setattr(report_dialog.filedialog, "asksaveasfilename",
                        lambda **kwargs: str(target))

    def click_save():
        dialog = next(item for item in root.winfo_children()
                      if isinstance(item, tk.Toplevel))
        _button(dialog, "选择保存文件…").invoke()

    root.after(120, click_save)
    result = report_dialog.choose_report(root, ["dfm", "pcb"], source="DEMO")
    assert result[0] == "dfm"
    assert result[1] == str(target)
    assert "Main" in result[2]


def test_report_dialog_cancel_returns_none(root):
    def click_cancel():
        dialog = next(item for item in root.winfo_children()
                      if isinstance(item, tk.Toplevel))
        _button(dialog, "取消").invoke()

    root.after(120, click_cancel)
    assert report_dialog.choose_report(root, ["dfm"]) is None


def test_rule_templates_dialog_saves_and_reuses_window(root, tmp_path, monkeypatch):
    target = tmp_path / "saved.json"
    monkeypatch.setattr(rule_templates_dialog.filedialog, "asksaveasfilename",
                        lambda **kwargs: str(target))
    messages = []
    monkeypatch.setattr(rule_templates_dialog.messagebox, "showinfo",
                        lambda *a, **k: messages.append(a))
    monkeypatch.setattr(rule_templates_dialog.messagebox, "showerror",
                        lambda *a, **k: messages.append(a))

    first = rule_templates_dialog.open_rule_templates(root)
    try:
        _button(first, "另存为…").invoke()
        assert target.exists() and target.stat().st_size > 0
        assert messages and "模板已保存" in messages[-1][0]
        again = rule_templates_dialog.open_rule_templates(root)
        assert again is first
    finally:
        first.destroy()
    assert getattr(root, "_rule_templates_window", None) is first


def test_rule_templates_dialog_reports_save_errors(root, tmp_path, monkeypatch):
    monkeypatch.setattr(rule_templates_dialog.filedialog, "asksaveasfilename",
                        lambda **kwargs: str(tmp_path / "bad.json"))
    errors = []
    monkeypatch.setattr(rule_templates_dialog.messagebox, "showerror",
                        lambda *a, **k: errors.append(a))
    monkeypatch.setattr(rule_templates_dialog, "save_template",
                        lambda key, path: (_ for _ in ()).throw(OSError("disk full")))

    window = rule_templates_dialog.open_rule_templates(root)
    try:
        _button(window, "另存为…").invoke()
        assert errors and "disk full" in errors[-1][1]
    finally:
        window.destroy()
