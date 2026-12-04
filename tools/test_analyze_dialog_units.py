"""Analyze dialog: selection, running guard, bundle rendering and export.

The dialog is opened on an offscreen Tk root.  Analysis and report writers are
replaced, so these tests never touch a real BRD or write a customer report.
"""
import os
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ui.analyze_dialog import AnalyzeDialog


@pytest.fixture(scope="module")
def root():
    try:
        window = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - no display
        pytest.skip(str(exc))
    window.withdraw()
    yield window
    window.destroy()


@pytest.fixture
def dialog(root, tmp_path):
    view = AnalyzeDialog(root, out_dir=str(tmp_path / "out"))
    try:
        yield view
    finally:
        # Never let a half-finished fake export raise the real modal dialog.
        view._busy = False
        view.close()


def capture_box(monkeypatch):
    calls = []
    box = SimpleNamespace(
        showwarning=lambda *a, **k: calls.append(("warning", a)),
        showerror=lambda *a, **k: calls.append(("error", a)),
        showinfo=lambda *a, **k: calls.append(("info", a)),
        askyesno=lambda *a, **k: calls.append(("ask", a)) or True,
    )
    monkeypatch.setattr("src.ui.analyze_dialog.messagebox", box)
    return calls


def test_catalog_populates_all_rows_and_export_paths(root, tmp_path):
    view = AnalyzeDialog(root, out_dir=str(tmp_path / "out"),
                         export_files=[str(tmp_path / "drc.rpt"), ""])
    try:
        assert view.rows
        assert len(view._selected) == len(view.rows)
        assert view.tree.exists(view.rows[0]["id"])
        assert view.export_list.get(0, tk.END) == (str(tmp_path / "drc.rpt"),)
    finally:
        view.close()


def test_toggle_helpers_ignore_missing_rows(dialog):
    first = dialog.rows[0]["id"]
    assert first in dialog._selected
    dialog._toggle_id(first)
    assert first not in dialog._selected
    assert dialog.tree.item(first, "text") in ("☐",)
    dialog._toggle_id(first)
    assert first in dialog._selected

    dialog._toggle_row()
    assert first in dialog._selected

    dialog._toggle_id("no.such.capability")
    dialog._select_all(False)
    assert not dialog._selected
    assert dialog.tree.item(first, "text") == "☐"
    dialog._select_all(True)
    assert first in dialog._selected


def test_select_problems_requires_bundle_then_filters(dialog, monkeypatch):
    calls = capture_box(monkeypatch)
    dialog._select_problems()
    assert calls and calls[-1][0] == "info"

    keep = dialog.rows[0]["id"]
    dialog.bundle = {"results": [
        {"id": keep, "status": "fail"},
        {"id": dialog.rows[1]["id"], "status": "pass"},
        {"id": "gone.capability", "status": "warn"},
    ]}
    dialog._select_problems()
    assert dialog._selected == {keep, "gone.capability"}
    assert dialog.tree.item(keep, "text") == "☑"


def test_show_detail_renders_metrics_and_missing(dialog):
    cap_id = dialog.rows[0]["id"]
    dialog.tree.selection_set(cap_id)
    dialog._show_detail()
    text = dialog.detail.get("1.0", "end")
    assert dialog.rows[0]["name_cn"] in text
    assert "需要的数据" in text

    dialog.bundle = {"results": [{
        "id": cap_id, "status_label": "不符合", "summary": "存在违规",
        "metrics": [{"label": "违规", "value": 3, "unit": "处", "source": "drc"},
                    {"label": "总项", "value": 5}],
        "missing": ["DRC 报告"], "howto": ["导出 rpt"], 
        "artifacts": [{"path": "out.xlsx"}],
    }]}
    dialog._show_detail()
    text = dialog.detail.get("1.0", "end")
    assert "不符合" in text and "存在违规" in text
    assert "违规: 3 处" in text and "dr" in text
    assert "缺数据: DRC 报告" in text and "导出 rpt" in text and "out.xlsx" in text

    dialog.tree.selection_remove(cap_id)
    dialog._show_detail()


def test_poll_logs_swallows_callback_errors(root):
    seen = []

    def log(text, tag=None):
        seen.append((text, tag))
        raise RuntimeError("logger down")

    view = AnalyzeDialog(root, log=log)
    try:
        view._logs.put(("hello", "info"))
        view._poll_logs()
        assert seen == [("hello", "info")]
        assert view._log_poll_id is not None
    finally:
        view.close()


def test_browse_and_add_exports_deduplicate(dialog, monkeypatch):
    monkeypatch.setattr("src.ui.analyze_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "picked.brd")
    dialog._browse_brd()
    assert dialog.brd_path.get() == "picked.brd"

    monkeypatch.setattr("src.ui.analyze_dialog.filedialog.askdirectory",
                        lambda **kwargs: "picked-out")
    dialog._browse_out()
    assert dialog.out_dir.get() == "picked-out"

    monkeypatch.setattr("src.ui.analyze_dialog.filedialog.askopenfilenames",
                        lambda **kwargs: ("a.rpt", "a.rpt", "b.drl"))
    dialog._add_exports()
    dialog._add_exports()
    assert dialog.export_list.get(0, tk.END) == ("a.rpt", "b.drl")


def test_set_busy_toggles_controls(dialog):
    dialog._set_busy(True)
    assert str(dialog.run_btn.cget("state")) == "disabled"
    assert dialog._busy is True
    dialog._set_busy(False)
    assert str(dialog.run_btn.cget("state")) == "normal"


def test_run_requires_existing_board(dialog, monkeypatch):
    calls = capture_box(monkeypatch)
    dialog.brd_path.set("")
    dialog._run()
    assert calls and calls[-1][0] == "warning"

    dialog.brd_path.set("missing.brd")
    monkeypatch.setattr("src.ui.analyze_dialog.os.path.exists", lambda path: False)
    dialog._run()
    assert calls[-1][0] == "warning"


def test_run_submits_and_applies_result(dialog, monkeypatch, tmp_path):
    capture_box(monkeypatch)
    board = tmp_path / "board.brd"
    board.write_text("x", encoding="utf-8")
    dialog.brd_path.set(str(board))
    dialog.out_dir.set("")
    captured = {}
    requests = []

    def fake_submit(name, work, done, failed, finish):
        captured.update(name=name, work=work, done=done, failed=failed, finish=finish)

    monkeypatch.setattr(dialog, "tasks", SimpleNamespace(submit=fake_submit, close=lambda: None))
    monkeypatch.setattr("src.ui.analyze_dialog.run_brd_analysis",
                        lambda request, log=None: requests.append(request) or {"results": []})
    dialog._run()
    assert captured["name"] == "brd"
    assert dialog.out_dir.get() == str(tmp_path / "output")
    # Worker is executed explicitly so the request object can be inspected.
    captured["work"]()
    assert requests and requests[0].brd_path == str(board)

    bundle = {
        "results": [{"id": dialog.rows[0]["id"], "name_cn": dialog.rows[0]["name_cn"],
                     "status": "fail", "summary": "有问题"},
                    {"id": "missing.capability", "name_cn": "x", "status": "pass",
                     "summary": "skip"}],
        "stats": {"pass": 1, "fail": 1, "warn": 0, "info": 0,
                  "unavailable": 0, "total": 2},
    }
    captured["done"](bundle)
    assert dialog.bundle is bundle
    assert dialog.tree.item(dialog.rows[0]["id"], "tags") == ("fail",)
    assert "不符合 1" in dialog.status_var.get()
    assert str(dialog.report_btn.cget("state")) == "normal"


def test_run_discards_result_when_inputs_changed(dialog, monkeypatch, tmp_path):
    capture_box(monkeypatch)
    board = tmp_path / "board.brd"
    board.write_text("x", encoding="utf-8")
    dialog.brd_path.set(str(board))
    captured = {}
    monkeypatch.setattr(dialog, "tasks", SimpleNamespace(
        submit=lambda name, work, done, failed, finish: captured.update(done=done),
        close=lambda: None))
    monkeypatch.setattr("src.ui.analyze_dialog.run_brd_analysis", lambda request, log=None: {})
    dialog._run()
    dialog.brd_path.set(str(tmp_path / "other.brd"))
    captured["done"]({"results": []})
    assert dialog.bundle is None
    assert "过期" in dialog.status_var.get()


def test_export_guards_and_report_done(dialog, monkeypatch, tmp_path):
    calls = capture_box(monkeypatch)
    dialog._export()  # no bundle -> no-op
    assert not calls

    dialog.bundle = {"board": {"board_name": "demo"}}
    dialog._bundle_token = ("stale",)
    dialog._export()
    assert "输入已变化" in dialog.status_var.get()

    submitted = {}
    monkeypatch.setattr(dialog, "tasks", SimpleNamespace(
        submit=lambda name, work, done, failed, finish: submitted.update(
            name=name, work=work, done=done),
        close=lambda: None))
    dialog._bundle_token = dialog._input_snapshot()
    dialog._export()
    assert submitted["name"] == "report"

    files = {"xlsx": "a.xlsx", "html": "a.html", "csv_files": ["c1.csv", "c2.csv"]}
    dialog._report_done(files)
    assert dialog._report_files is files
    assert calls[-1][0] == "info"
    assert "CSV: 2" in calls[-1][1][1]


def test_open_out_reports_missing_directory(dialog, monkeypatch, tmp_path):
    calls = capture_box(monkeypatch)
    dialog.out_dir.set("")
    dialog._open_out()
    assert calls and calls[-1][0] == "warning"

    opened = []
    monkeypatch.setattr("src.ui.analyze_dialog.os.path.exists", lambda path: True)
    monkeypatch.setattr("src.ui.analyze_dialog.os.startfile",
                        lambda path: opened.append(path), raising=False)
    dialog.out_dir.set(str(tmp_path))
    dialog._open_out()
    assert opened == [str(tmp_path)]


def test_callback_error_is_logged(dialog):
    logged = []
    dialog.log = lambda text, tag=None: logged.append((text, tag))
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        import sys
        dialog._on_callback_error(*sys.exc_info())
    assert any("boom" in text for text, _ in logged)


def test_close_respects_running_analysis(root, monkeypatch):
    calls = capture_box(monkeypatch)
    view = AnalyzeDialog(root)
    view._busy = True
    monkeypatch.setattr("src.ui.analyze_dialog.messagebox.askyesno",
                        lambda *a, **k: calls.append(("ask", a)) or False)
    closed = []
    monkeypatch.setattr(view, "tasks", SimpleNamespace(close=lambda: closed.append("tasks")))
    view.close()
    assert closed == []
    assert view.top.winfo_exists()

    monkeypatch.setattr("src.ui.analyze_dialog.messagebox.askyesno",
                        lambda *a, **k: True)
    view.close()
    assert closed == ["tasks"]
