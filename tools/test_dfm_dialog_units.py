"""DFM dialog presentation helpers: previews, editor lifecycle, problem routing.

These tests do not run a PCB analysis.  They drive the window with fake workers
so the branch behaviour (stale revisions, missing inputs, editor state) is
covered without a licensed Cadence install.
"""
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ui.dfm_dialog import DFMDialog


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

    def close(self):
        pass


def capture_box(monkeypatch):
    calls = []
    box = SimpleNamespace(
        showwarning=lambda *a, **k: calls.append(("warning", a)),
        showerror=lambda *a, **k: calls.append(("error", a)),
        showinfo=lambda *a, **k: calls.append(("info", a)),
    )
    monkeypatch.setattr("src.ui.dfm_dialog.messagebox", box)
    return calls


@pytest.fixture
def dialog(root, tmp_path, monkeypatch):
    monkeypatch.setattr("src.ui.prefs.load_prefs", lambda: {})
    monkeypatch.setattr("src.ui.prefs.save_prefs", lambda *a, **k: None)
    monkeypatch.setattr("src.ui.paths.default_output_dir", lambda: str(tmp_path / "out"))
    view = DFMDialog(root, standalone=False)
    view.tasks = FakeTasks()
    view.sync_editor.set(False)
    try:
        yield view
    finally:
        view._alive = False
        try:
            view.win.destroy()
        except tk.TclError:
            pass


def test_preview_routes_to_gerber_when_no_brd(dialog, monkeypatch):
    dialog.brd_path.set("")
    called = []
    app = SimpleNamespace(export=lambda **kwargs: called.append(kwargs))
    monkeypatch.setattr(dialog, "gerber_panel", app, raising=False)
    dialog._preview_report()
    assert called and called[0]["preview"] is True


def test_preview_requires_board_and_result(dialog, monkeypatch):
    calls = capture_box(monkeypatch)
    dialog.brd_path.set("board.brd")
    monkeypatch.setattr(dialog, "_require_imported_board", lambda: False)
    dialog._preview_report()
    assert not calls

    monkeypatch.setattr(dialog, "_require_imported_board", lambda: True)
    dialog.last_result = None
    dialog._preview_report()
    assert calls and calls[-1][0] == "info"


def test_preview_pcb_submits_and_checks_revision(dialog, monkeypatch):
    capture_box(monkeypatch)
    dialog.brd_path.set("board.brd")
    dialog.last_result = {"x": 1}
    dialog._require_imported_board = lambda: True
    dialog.smt.check_source_changes = lambda: None
    dialog.smt.last_result = None
    exports = []
    monkeypatch.setattr("src.ui.dfm_dialog.export_report",
                        lambda kind, path, pcb, smt, meta: exports.append((kind, smt)) or [path])
    opened = []
    monkeypatch.setattr("src.ui.dfm_dialog.os.startfile",
                        lambda path: opened.append(path), raising=False)
    dialog._preview_report()
    submitted = dialog.tasks.submitted["report-preview"]
    submitted["work"]()
    submitted["done"]([])
    assert opened and opened[0].endswith("报告预览.xlsx")
    assert exports[0][0] == "pcb"

    dialog._input_revision += 1
    submitted["done"]([])
    assert "已丢弃旧预览" in dialog.status_var.get()


def test_preview_uses_dfm_kind_when_smt_result_exists(dialog, monkeypatch):
    capture_box(monkeypatch)
    dialog.brd_path.set("board.brd")
    dialog.last_result = {"x": 1}
    dialog._require_imported_board = lambda: True
    dialog.smt.check_source_changes = lambda: None
    dialog.smt.last_result = {"s": 1}
    exports = []
    monkeypatch.setattr("src.ui.dfm_dialog.export_report",
                        lambda kind, path, pcb, smt, meta: exports.append(kind) or [path])
    dialog._preview_report()
    dialog.tasks.submitted["report-preview"]["work"]()
    assert exports == ["dfm"]


def test_toggle_advanced_in_top_layout_delegates(dialog, monkeypatch):
    dialog._top_layout = True
    shown = []
    monkeypatch.setattr(dialog, "_show_tools", lambda index: shown.append(index))
    dialog._toggle_advanced()
    assert shown == [1]


def test_toggle_and_hide_advanced_classic_layout(dialog):
    dialog._top_layout = False
    events = []
    dialog.advanced_frame = SimpleNamespace(
        pack=lambda **kwargs: events.append("pack"),
        pack_forget=lambda: events.append("forget"))
    dialog.settings_win = SimpleNamespace(
        update_idletasks=lambda: events.append("update"),
        deiconify=lambda: events.append("deiconify"),
        lift=lambda: events.append("lift"),
        withdraw=lambda: events.append("withdraw"))
    dialog._advanced_visible = False
    dialog._toggle_advanced()
    assert dialog._advanced_visible is True
    assert events[:4] == ["pack", "update", "deiconify", "lift"]
    dialog._toggle_advanced()
    assert dialog._advanced_visible is False and "withdraw" in events and "forget" in events
    dialog._hide_settings()


def test_gerber_active_follows_imported_source(dialog):
    dialog.brd_path.set("")
    assert dialog._gerber_active() is True
    dialog.brd_path.set("board.brd")
    assert dialog._gerber_active() is False


def test_start_editor_validates_board_and_point(dialog, monkeypatch):
    calls = capture_box(monkeypatch)
    dialog.brd_path.set("missing.brd")
    dialog._start_editor()
    assert calls[-1][0] == "warning"

    board = Path(dialog.win.winfo_toplevel().winfo_id() and ".").resolve() / "never.brd"
    dialog.brd_path.set(str(board))
    monkeypatch.setattr("src.ui.dfm_dialog.os.path.isfile", lambda value: True)
    dialog._start_editor(point={"brd_alignment": False})
    assert calls[-1][0] == "info"
    dialog._start_editor(point={"x_mm": 1})
    assert calls[-1][0] == "info"


def test_start_editor_reuses_running_session(dialog, monkeypatch):
    board = Path.cwd() / "board.brd"
    dialog.brd_path.set(str(board))
    monkeypatch.setattr("src.ui.dfm_dialog.os.path.isfile", lambda value: True)
    located = []
    session = SimpleNamespace(locate=lambda point: located.append(point))
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: session)
    dialog._schedule_editor_poll = lambda: None
    assert dialog._start_editor(point={"x_mm": 1, "y_mm": 2}) is True
    assert located == [{"x_mm": 1, "y_mm": 2}]
    assert dialog._editor_layout_requested is True


def test_start_editor_waits_for_pending_export(dialog, monkeypatch):
    board = Path.cwd() / "board.brd"
    dialog.brd_path.set(str(board))
    monkeypatch.setattr("src.ui.dfm_dialog.os.path.isfile", lambda value: True)
    session = SimpleNamespace()
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: session)
    dialog._editor_export_pending = True
    assert dialog._start_editor(export=True) is True
    assert "正在提取" in dialog.editor_status.get()


def test_start_editor_creates_new_session(dialog, monkeypatch):
    board = Path.cwd() / "board.brd"
    dialog.brd_path.set(str(board))
    monkeypatch.setattr("src.ui.dfm_dialog.os.path.isfile", lambda value: True)
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: None)
    monkeypatch.setattr(dialog, "_resolve_editor", lambda: "allegro.exe")
    dialog._schedule_editor_poll = lambda: None
    created = {}

    class FakeSession:
        def __init__(self, path, editor):
            self.folder = Path.cwd() / "bridge"
            self.brd_path = path
            self.export_dir = ""
            created["session"] = self

        def prepare(self, export_dir=""):
            self.export_dir = export_dir
            created["export_dir"] = export_dir

        def locate(self, point):
            created["point"] = point

        def launch(self):
            created["launched"] = True

    monkeypatch.setattr("src.ui.dfm_dialog.AllegroSession", FakeSession)
    assert dialog._start_editor(point={"x_mm": 1, "y_mm": 1}) is True
    assert created["launched"] is True
    assert created["point"] == {"x_mm": 1, "y_mm": 1}
    assert dialog._editor_session is created["session"]


def test_open_export_editor_respects_busy(dialog, monkeypatch):
    calls = capture_box(monkeypatch)
    dialog.tasks.pending = {"pcb-analysis"}
    dialog._open_export_editor()
    assert calls and calls[-1][0] == "info"
    dialog.tasks.pending = set()
    seen = []
    monkeypatch.setattr(dialog, "_start_editor", lambda **kwargs: seen.append(kwargs))
    dialog._open_export_editor()
    assert seen == [{"export": True}]
    dialog._open_brd_editor()
    assert seen[-1] == {"export": True}


def fake_session(running=True, sequence=1, state="READY", export_dir="out"):
    return SimpleNamespace(
        running=lambda: running,
        status=lambda: (sequence, state),
        folder=Path.cwd() / "bridge",
        export_dir=export_dir,
        script="setup.scr",
        process=SimpleNamespace(pid=123),
        sequence=sequence,
        request_time=0,
        validate_export=lambda: export_dir,
    )


def test_poll_editor_reports_exited_process(dialog, monkeypatch):
    capture_box(monkeypatch)
    dialog._alive = True
    session = fake_session(running=False)
    dialog._editor_session = session
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: None)
    failed = []
    monkeypatch.setattr(dialog, "_fail_editor_analysis", lambda message: failed.append(message))
    dialog._poll_editor()
    assert failed and "已退出" in failed[0]


def test_poll_editor_updates_status_and_runs_analysis(dialog, monkeypatch):
    capture_box(monkeypatch)
    dialog._alive = True
    session = fake_session(state="READY")
    dialog._editor_session = session
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: session)
    monkeypatch.setattr(dialog, "_schedule_editor_poll", lambda: None)
    monkeypatch.setattr(dialog, "_refresh_component_coordinates", lambda **kwargs: kwargs)
    monkeypatch.setattr(dialog, "_tasks_changed", lambda pending: None)
    dialog._editor_export_pending = True
    dialog.brd_path.set("board.brd")
    dialog._editor_analysis_request = ("board.brd", dialog._input_revision)
    ran = []
    monkeypatch.setattr(dialog, "_run", lambda **kwargs: ran.append(kwargs))
    dialog._poll_editor()
    assert "已连接" in dialog.editor_status.get()
    assert ran == [{"editor_ready": True}]


def test_poll_editor_reports_incomplete_export(dialog, monkeypatch):
    capture_box(monkeypatch)
    dialog._alive = True
    session = fake_session()
    session.validate_export = lambda: (_ for _ in ()).throw(ValueError("missing csv"))
    dialog._editor_session = session
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: session)
    monkeypatch.setattr(dialog, "_schedule_editor_poll", lambda: None)
    failed = []
    monkeypatch.setattr(dialog, "_fail_editor_analysis", lambda message: failed.append(message))
    dialog._editor_export_pending = True
    dialog._editor_analysis_request = ("board.brd", 0)
    dialog._poll_editor()
    assert failed == ["missing csv"]
    assert dialog._editor_export_pending is False


def test_poll_editor_warn_when_board_switched_and_waiting(dialog, monkeypatch):
    capture_box(monkeypatch)
    dialog._alive = True
    session = fake_session(state="WAITING")
    dialog._editor_session = session
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: None)
    monkeypatch.setattr(dialog, "_schedule_editor_poll", lambda: None)
    dialog._poll_editor()
    assert "BRD 已切换" in dialog.editor_status.get()


def test_fail_editor_analysis_requires_request(dialog, monkeypatch):
    calls = capture_box(monkeypatch)
    dialog._editor_analysis_request = None
    dialog._fail_editor_analysis("ignored")
    assert not calls

    dialog._editor_analysis_request = ("board.brd", 0)
    monkeypatch.setattr(dialog, "_tasks_changed", lambda pending: None)
    dialog._fail_editor_analysis("editor exploded")
    assert dialog._pcb_state == "error"
    assert "editor exploded" in dialog.status_var.get()
    assert calls and calls[-1][0] == "error"


def test_refresh_component_coordinates_applies_payload(dialog, monkeypatch):
    dialog.brd_path.set("board.brd")
    dialog.coordinate_dir.set("coords")
    dialog.brd_info = {"units": "mm"}
    monkeypatch.setattr(dialog, "_brd_block_reason", lambda: "")
    monkeypatch.setattr("src.application.locations.refresh_component_coordinates",
                        lambda path, directory, unit: ([{"refdes": "R1"}], True))
    shown = []
    dialog.results.show_components = lambda rows, message: shown.append((rows, message))
    dialog._refresh_component_coordinates(auto_analyze=False, select_tab=False)
    submitted = dialog.tasks.submitted[f"component-coordinates-{dialog._coordinate_load_token}"]
    submitted["done"](submitted["work"]())
    assert dialog._component_coordinates == [{"refdes": "R1"}]
    assert shown and "未读到" not in shown[0][1]
    assert dialog._component_brd_path


def test_refresh_component_coordinates_skips_stale_and_blocked(dialog, monkeypatch):
    dialog.brd_path.set("board.brd")
    dialog.coordinate_dir.set("coords")
    dialog.brd_info = {"units": "mm"}
    monkeypatch.setattr(dialog, "_brd_block_reason", lambda: "")
    monkeypatch.setattr("src.application.locations.refresh_component_coordinates",
                        lambda path, directory, unit: ([], False))
    dialog._refresh_component_coordinates()
    submitted = dialog.tasks.submitted[f"component-coordinates-{dialog._coordinate_load_token}"]
    dialog.coordinate_dir.set("changed")
    submitted["done"](([{"refdes": "stale"}], True))
    assert dialog._component_coordinates == []

    dialog._refresh_component_coordinates()
    submitted = dialog.tasks.submitted[f"component-coordinates-{dialog._coordinate_load_token}"]
    submitted["failed"]("read error")
    assert "读取失败" in dialog.editor_status.get()


def test_refresh_component_coordinates_honours_block_reason(dialog, monkeypatch):
    monkeypatch.setattr(dialog, "_brd_block_reason", lambda: "not ready")
    dialog._refresh_component_coordinates()
    assert not dialog.tasks.submitted


def test_open_problem_point_routes_manufacturing_source(dialog, monkeypatch):
    dialog.brd_path.set("")
    dialog.last_result = {"geometry_sources": {"g1": {"kind": "gerber",
                                                     "coordinate_frame_id": "f1"}}}
    dialog.layout_source_choices = {"Gerber A": "g1"}
    opened = []
    monkeypatch.setattr(dialog, "_open_viewer", lambda kind, analysis=False: opened.append((kind, analysis)))
    point = {"source_id": "g1", "brd_alignment": False, "coordinate_frame_id": "f1"}
    dialog._open_problem_point(point)
    assert dialog.layout_source_id.get() == "Gerber A"
    assert dialog._pending_layout_point == point
    assert opened == [("gerber", True)]


def test_open_problem_point_requires_identity_in_gerber_mode(dialog, monkeypatch):
    dialog.brd_path.set("")
    dialog.last_result = {"geometry_sources": {"other": {}}}
    opened = []
    monkeypatch.setattr(dialog, "_open_viewer", lambda kind, analysis=False: opened.append((kind, analysis)))
    dialog._open_problem_point({"source_id": "missing"})
    assert "未定位" in dialog.status_var.get()
    assert opened == []


def test_open_problem_point_without_registry_opens_gerber(dialog, monkeypatch):
    dialog.brd_path.set("")
    dialog.last_result = None
    opened = []
    monkeypatch.setattr(dialog, "_open_viewer", lambda kind, analysis=False: opened.append((kind, analysis)))
    dialog._open_problem_point({"x_mm": 1})
    assert opened == [("gerber", True)]


def test_open_problem_point_rejects_unaligned_and_delegates(dialog, monkeypatch):
    dialog.brd_path.set("board.brd")
    dialog.last_result = None
    dialog._open_problem_point({"brd_alignment": False})
    assert "未验证" in dialog.status_var.get()

    started = []
    monkeypatch.setattr(dialog, "_start_editor", lambda point=None: started.append(point))
    point = {"x_mm": 1, "y_mm": 2}
    dialog._open_problem_point(point)
    assert started == [point]


def test_sync_problem_point_guards_and_reports_failure(dialog, monkeypatch):
    dialog.brd_path.set("")
    dialog._sync_problem_point({"x_mm": 1})
    dialog.brd_path.set("board.brd")
    dialog._sync_problem_point({"brd_alignment": False})
    dialog.sync_editor.set(False)
    dialog._sync_problem_point({"x_mm": 1})
    assert "同步" not in dialog.editor_status.get()

    dialog.sync_editor.set(True)
    session = SimpleNamespace(locate=lambda point: (_ for _ in ()).throw(ValueError("no session")))
    monkeypatch.setattr(dialog, "_editor_for_current_board", lambda: session)
    dialog._sync_problem_point({"x_mm": 1})
    assert "同步失败" in dialog.editor_status.get()

    located = []
    session.locate = lambda point: located.append(point)
    dialog._sync_problem_point({"x_mm": 1})
    assert located == [{"x_mm": 1}]
    assert "正在同步" in dialog.editor_status.get()
