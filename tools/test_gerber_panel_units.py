"""Gerber panel: import lifecycle, invalid revision handling and report export.

Workers are replaced by fakes.  The assertions are about state transitions and
what the operator sees, not about Gerber geometry.
"""
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace

import pytest

from src.ui.gerber_panel import GerberPanel


@pytest.fixture(scope="module")
def root():
    try:
        window = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - no display
        pytest.skip(str(exc))
    window.withdraw()
    yield window
    window.destroy()


class FakeTasks:
    def __init__(self):
        self.pending = set()
        self.submitted = {}

    def submit(self, name, work, done, failed):
        self.submitted[name] = {"work": work, "done": done, "failed": failed}


def make_panel(root, tasks):
    changes = []
    panel = GerberPanel(root, tasks, lambda: changes.append(True))
    panel.results.clear = lambda: changes.append("clear")
    panel.results.render_capability = lambda result: changes.append("render")
    return panel, changes


def capture_box(monkeypatch):
    calls = []
    box = SimpleNamespace(
        showwarning=lambda *a, **k: calls.append(("warning", a)),
        showerror=lambda *a, **k: calls.append(("error", a)),
        showinfo=lambda *a, **k: calls.append(("info", a)),
    )
    monkeypatch.setattr("src.ui.gerber_panel.messagebox", box)
    return calls


def test_sync_levels_updates_choices_and_invalid_value(root):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        panel.board_type.set("flex")
        panel.sync_levels()
        assert panel.level.get() in panel.level_box.cget("values")
        panel.level.set("not-a-level")
        panel.sync_levels()
        assert panel.level.get() != "not-a-level"
    finally:
        panel.destroy()


def test_invalidate_and_source_changed_reset_state(root):
    tasks = FakeTasks()
    panel, changes = make_panel(root, tasks)
    try:
        panel.info = {"layers": []}
        panel.last_result = {"x": 1}
        panel.stackup = [{"layer": 1}]
        panel.stackup_sources = ["fp"]
        panel.layers.insert("", tk.END, values=("old",))
        panel.invalidate()
        assert panel.revision == 1 and panel.last_result is None
        assert panel.state == "idle" and "clear" in changes

        panel.source_changed()
        assert panel.info is None and panel.stackup == [] and panel.stackup_sources == []
        assert panel.layer_count.get() == ""
        assert "路径已变化" in panel.status.get()
        assert not panel.layers.get_children()
    finally:
        panel.destroy()


def test_browse_actions_feed_paths(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        loaded = []
        monkeypatch.setattr(panel, "load", lambda path, **kwargs: loaded.append(path))
        monkeypatch.setattr("src.ui.gerber_panel.filedialog.askopenfilename",
                            lambda **kwargs: "part.gbr")
        panel.browse_file()
        assert loaded == ["part.gbr"]

        monkeypatch.setattr("src.ui.gerber_panel.filedialog.askdirectory",
                            lambda **kwargs: "gerber-dir")
        panel.browse_folder()
        assert loaded == ["part.gbr", "gerber-dir"]

        monkeypatch.setattr("src.ui.gerber_panel.filedialog.askopenfilename",
                            lambda **kwargs: "geom.json")
        panel.browse_geometry()
        assert panel.geometry_data.get() == "geom.json"
    finally:
        panel.destroy()


def test_load_ignores_pending_job_and_imports_gerber(root, monkeypatch):
    tasks = FakeTasks()
    panel, changes = make_panel(root, tasks)
    try:
        tasks.pending = {"gerber-import"}
        panel.load("x.gbr")
        assert "gerber-import" not in tasks.submitted

        tasks.pending = set()
        monkeypatch.setattr("src.ui.gerber_panel.import_gerber",
                            lambda path: {"layers": [{"name": "TOP", "role": "copper"}],
                                          "input_fingerprints": ["fp"], "errors": []})
        panel.load(' "board.gbr" ')
        assert panel.source.get() == "board.gbr"
        submitted = tasks.submitted["gerber-import"]
        info = submitted["work"]()
        assert info["layers"]
        submitted["done"](info)
        assert panel.info is info
        assert panel.layers.get_children()
        assert "已导入 1 个图层" in panel.status.get()
        assert "render" not in changes
    finally:
        panel.destroy()


def test_load_rejects_stale_done_and_reports_failure(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        monkeypatch.setattr("src.ui.gerber_panel.import_gerber", lambda path: {"layers": []})
        panel.load("a.gbr")
        submitted = tasks.submitted["gerber-import"]

        calls = capture_box(monkeypatch)
        submitted["failed"]("boom")
        assert panel.state == "error" and "boom" in panel.status.get()
        assert calls and calls[-1][0] == "error"

        panel.revision += 1
        submitted["done"]({"layers": [{"name": "X"}]})
        assert panel.info is None
    finally:
        panel.destroy()


def test_load_odb_uses_source_bundle(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        monkeypatch.setattr("src.application.source_bundle.import_odb",
                            lambda path, step: {"layers": [], "input_fingerprints": [],
                                                "errors": ["bad"]})
        panel.load("board.tgz", kind="odb")
        assert "ODB++" in panel.status.get()
        result = tasks.submitted["gerber-import"]["work"]()
        assert result["errors"] == ["bad"]
    finally:
        panel.destroy()


def test_show_layers_handles_missing_names(root):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        panel.show_layers([{"path": "dir/TOP.gbr", "role": "copper", "objects": 3,
                            "bounds_mm": [0.0, 1.5]}])
        values = panel.layers.item(panel.layers.get_children()[0], "values")
        assert values[0] == "TOP.gbr"
        assert values[2] == "3"
        assert values[3] == "0.000, 1.500"
    finally:
        panel.destroy()


def test_browse_stackup_success_and_failure(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        monkeypatch.setattr("src.ui.gerber_panel.filedialog.askopenfilename",
                            lambda **kwargs: "")
        panel.browse_stackup()  # cancelled
        assert panel.stackup == []

        monkeypatch.setattr("src.ui.gerber_panel.filedialog.askopenfilename",
                            lambda **kwargs: "stack.json")
        monkeypatch.setattr("src.ui.gerber_panel.import_stackup",
                            lambda path, count, copper: {"rows": [{"layer": 1}],
                                                         "input_fingerprints": ["f"],
                                                         "count": 4})
        panel.browse_stackup()
        assert panel.stackup and panel.layer_count.get() == "4"
        assert "已导入 4 铜层" in panel.stack_status.get()

        calls = capture_box(monkeypatch)

        def broken(path, count, copper):
            raise ValueError("bad stack")

        monkeypatch.setattr("src.ui.gerber_panel.import_stackup", broken)
        panel.browse_stackup()
        assert calls and calls[-1][0] == "warning"
    finally:
        panel.destroy()


def test_ready_reflects_info_and_pending(root):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        assert panel.ready is False
        panel.info = {"layers": []}
        assert panel.ready is True
        tasks.pending = {"gerber-analysis"}
        assert panel.ready is False
    finally:
        panel.destroy()


def test_run_requires_ready_and_valid_parameters(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        calls = capture_box(monkeypatch)
        panel.run()
        assert "gerber-analysis" not in tasks.submitted

        panel.info = {"layers": [], "input_fingerprints": ["fp"]}
        panel.layer_count.set("2.5")
        panel.run()
        assert calls and calls[-1][0] == "warning"
        assert "正整数" in calls[-1][1][1]

        panel.layer_count.set("0")
        panel.run()
        assert "正整数" in calls[-1][1][1]

        panel.layer_count.set("")
        monkeypatch.setattr("src.ui.gerber_panel.normalize_copper_um",
                            lambda value: (_ for _ in ()).throw(ValueError("铜厚非法")))
        panel.copper.set("bad")
        panel.run()
        assert "铜厚非法" in calls[-1][1][1]
    finally:
        panel.destroy()


def test_run_submits_and_applies_result(root, monkeypatch):
    tasks = FakeTasks()
    panel, changes = make_panel(root, tasks)
    try:
        capture_box(monkeypatch)
        panel.source.set("board.gbr")
        panel.layer_count.set("4")
        panel.info = {"layers": [], "input_fingerprints": ["fp"]}
        requests = []
        monkeypatch.setattr("src.ui.gerber_panel.run_gerber_analysis",
                            lambda request: requests.append(request) or {
                                "gerber_layers": [{"name": "TOP", "role": "copper"}],
                                "error_count": 1, "warning_count": 2, "verdict": "需关注"})
        monkeypatch.setattr("src.ui.gerber_panel.normalize_copper_um", lambda value: 35)
        panel.run()
        submitted = tasks.submitted["gerber-analysis"]
        result = submitted["work"]()
        assert requests and requests[0].design["layer_count"] == 4
        submitted["done"](result)
        assert panel.last_result is result and panel.state == "complete"
        assert "render" in changes
        assert "分析完成" in panel.status.get()

        panel.revision += 1
        submitted["done"](result)
        assert panel.state == "idle"
        assert "旧结果已丢弃" in panel.status.get()
    finally:
        panel.destroy()


def test_run_odb_with_extras_uses_independent_path(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        capture_box(monkeypatch)
        panel.bundle_inputs = lambda: {"bom": "bom.csv"}
        panel.load("board.tgz", kind="odb")
        tasks.submitted.clear()
        panel.info = {"layers": [], "input_fingerprints": ["fp"]}
        monkeypatch.setattr("src.application.source_bundle.run_independent",
                            lambda request, kind, **extras: {"kind": kind, "extras": extras})
        panel.run()
        result = tasks.submitted["gerber-analysis"]["work"]()
        assert result == {"kind": "odb", "extras": {"bom": "bom.csv"}}
    finally:
        panel.destroy()


def test_preview_only_opens_existing_file(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        opened = []
        monkeypatch.setattr("webbrowser.open", lambda uri: opened.append(uri))
        panel.preview()
        assert opened == []
        panel.last_result = {"gerber_preview": "missing.html"}
        panel.preview()
        assert opened == []
    finally:
        panel.destroy()


def test_export_without_result_is_noop(root):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        panel.export()
        assert not tasks.submitted
    finally:
        panel.destroy()


def test_export_refuses_to_overwrite_inputs(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        calls = capture_box(monkeypatch)
        target_dir = Path.cwd() / "gerber_inputs"
        panel.last_result = {"input_gerber": str(target_dir / "x.gbr"),
                             "input_fingerprints": [{"path": str(target_dir / "x.gbr")}]}
        monkeypatch.setattr("src.ui.report_dialog.choose_report",
                            lambda *a, **k: ("pcb", str(target_dir / "x.gbr")))
        panel.export()
        assert calls and calls[-1][0] == "warning"
        assert "不能覆盖输入文件" in calls[-1][1][1]
    finally:
        panel.destroy()


def test_export_submits_and_reports_revision_changes(root, monkeypatch, tmp_path):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        calls = capture_box(monkeypatch)
        source = tmp_path / "board.gbr"
        source.write_text("x", encoding="utf-8")
        panel.last_result = {"input_gerber": str(source),
                             "input_fingerprints": [{"path": str(source)}]}
        target = tmp_path / "report.xlsx"
        monkeypatch.setattr("src.ui.report_dialog.choose_report",
                            lambda *a, **k: ("pcb", str(target)))
        monkeypatch.setattr("src.ui.gerber_panel.export_report",
                            lambda *a, **k: [str(target)])
        panel.export()
        submitted = tasks.submitted["report-export"]
        submitted["done"]([str(target)])
        assert calls[-1][0] == "info"
        assert "snapshot" not in str(calls[-1][1])

        panel.revision += 1
        submitted["done"]([str(target)])
        assert "导出期间输入已变化" in calls[-1][1][1]

        submitted["failed"]("disk full")
        assert calls[-1][0] == "error"
    finally:
        panel.destroy()


def test_export_preview_opens_file_or_warns(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        source = Path.cwd() / "board.gbr"
        panel.last_result = {"input_gerber": str(source),
                             "input_fingerprints": [{"path": str(source)}]}
        monkeypatch.setattr("src.ui.gerber_panel.export_report",
                            lambda *a, **k: ["preview.xlsx"])
        opened = []
        monkeypatch.setattr("src.ui.gerber_panel.os.startfile",
                            lambda path: opened.append(path), raising=False)
        panel.export(preview=True)
        submitted = tasks.submitted["report-preview"]
        submitted["done"](["preview.xlsx"])
        assert len(opened) == 1 and opened[0].endswith("Gerber报告预览.xlsx")

        panel.revision += 1
        submitted["done"](["preview.xlsx"])
        assert "未打开旧报告" in panel.status.get()
    finally:
        panel.destroy()


def test_export_cancelled_chooser_does_nothing(root, monkeypatch):
    tasks = FakeTasks()
    panel, _ = make_panel(root, tasks)
    try:
        panel.last_result = {"input_gerber": "board.gbr", "input_fingerprints": []}
        monkeypatch.setattr("src.ui.report_dialog.choose_report", lambda *a, **k: None)
        panel.export()
        assert not tasks.submitted
    finally:
        panel.destroy()


def test_shared_params_mode_uses_shared_state(root, monkeypatch):
    tasks = FakeTasks()
    notebook = ttk.Notebook(root)
    shared = SimpleNamespace(
        factory=tk.StringVar(value="sihui"), board_type=tk.StringVar(value="flex"),
        level=tk.StringVar(value="extreme"), copper_um=tk.StringVar(value="50"),
        entries={"layer_count": tk.StringVar(value="6")},
        stackup_var=tk.StringVar(value="stack"),
        board_name=tk.StringVar(value=""),
        stackup_sources=["fp"],
        reset_design=lambda: None,
        read_design=lambda: {"layer_count": 8},
    )
    results = SimpleNamespace(clear=lambda: None, render_capability=lambda result: None)
    results.nb = notebook
    shared.nb = notebook
    panel = GerberPanel(root, tasks, lambda: None, shared_params=shared, shared_results=results)
    try:
        assert panel.factory.get() == "sihui"
        assert panel.layer_count.get() == "6"
        panel.source_changed()
        assert "路径已变化" in panel.status.get()
        assert panel.status.get() != ""
        panel.info = {"layers": [], "input_fingerprints": []}
        panel.run()
        assert panel.shared_params is shared
    finally:
        notebook.destroy()
        panel.destroy()
