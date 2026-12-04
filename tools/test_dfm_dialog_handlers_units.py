"""DFM dialog file pickers and manufacture-export handlers.

The dialogs are driven with synthetic paths; every handler is exercised both on
cancel/guard paths and on the success path so that no export is silently
presented as complete when the user cancelled or the board changed.
"""
import tkinter as tk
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


def test_browse_coordinates_and_gerber(monkeypatch, dialog):
    refreshed = []
    monkeypatch.setattr(dialog, "_refresh_component_coordinates",
                        lambda select_tab=False: refreshed.append(select_tab))

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askdirectory",
                        lambda **kwargs: "")
    dialog._browse_coordinates()
    assert refreshed == []

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askdirectory",
                        lambda **kwargs: "C:/coords")
    dialog._browse_coordinates()
    assert dialog.coordinate_dir.get() == "C:/coords"
    assert refreshed == [True]

    dialog.auto_gerber.set(True)
    dialog.auto_manufacturing.set(True)
    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askdirectory",
                        lambda **kwargs: "C:/gerber")
    dialog._browse_gerber()
    assert dialog.gerber_dir.get() == "C:/gerber"
    assert not dialog.auto_gerber.get()
    assert not dialog.auto_manufacturing.get()


def test_browse_geometry_and_odb(monkeypatch, dialog):
    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "")
    dialog._browse_geometry_data()
    assert dialog.geometry_data.get() == ""

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "C:/g.json")
    dialog._browse_geometry_data()
    assert dialog.geometry_data.get() == "C:/g.json"

    dialog.auto_manufacturing.set(True)
    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "C:/job.zip")
    dialog._browse_odb()
    assert dialog.odb_path.get() == "C:/job.zip"
    assert not dialog.auto_manufacturing.get()


def test_configure_odb_exporter(monkeypatch, dialog):
    saved = []
    monkeypatch.setattr("src.ui.prefs.load_prefs", lambda: {"other": 1})
    monkeypatch.setattr("src.ui.prefs.save_prefs",
                        lambda prefs: saved.append(dict(prefs)))

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "")
    dialog._configure_odb_exporter()
    assert saved == []

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "C:/brd2odb.exe")
    dialog._configure_odb_exporter()
    assert dialog.odb_exporter.get() == "C:/brd2odb.exe"
    assert saved == [{"other": 1, "odb_exporter": "C:/brd2odb.exe"}]


def test_create_geometry_template_guards_and_errors(monkeypatch, dialog):
    calls = capture_box(monkeypatch)
    dialog._require_imported_board = lambda: False
    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.asksaveasfilename",
                        lambda **kwargs: "C:/t.json")
    dialog._create_geometry_template()
    assert not calls

    dialog._require_imported_board = lambda: True
    dialog.brd_path.set("")
    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.asksaveasfilename",
                        lambda **kwargs: "")
    dialog._create_geometry_template()
    assert not calls

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.asksaveasfilename",
                        lambda **kwargs: "C:/t.json")

    def boom(*args, **kwargs):
        raise ValueError("bad board")

    monkeypatch.setattr("src.application.reports.write_geometry_template", boom)
    dialog._create_geometry_template()
    assert calls[-1][0] == "error"

    monkeypatch.setattr("src.application.reports.write_geometry_template",
                        lambda *args: None)
    dialog._create_geometry_template()
    assert dialog.geometry_data.get() == "C:/t.json"
    assert calls[-1][0] == "info"


def test_export_gerber_only_guards_cancel_and_stale(monkeypatch, dialog, tmp_path):
    calls = capture_box(monkeypatch)
    dialog._require_imported_board = lambda: False
    dialog._export_gerber_only()
    assert not dialog.tasks.submitted

    dialog._require_imported_board = lambda: True
    dialog.brd_path.set(str(tmp_path / "missing.brd"))
    dialog._export_gerber_only()
    assert calls[-1][0] == "warning"

    board = tmp_path / "board.brd"
    board.write_text("x", encoding="utf-8")
    dialog.brd_path.set(str(board))
    dialog._loaded_signature = "sig"
    monkeypatch.setattr(dialog, "_brd_block_reason", lambda: "")
    bundle = {"directory": "C:/gerber", "files": ["a.gtl", "b.gbl"]}
    monkeypatch.setattr("src.application.cad_tools.export_brd_gerbers",
                        lambda path, output, editor: bundle)
    dialog._export_gerber_only()
    job = dialog.tasks.submitted["gerber-export"]
    assert job["work"]() == bundle
    dialog.auto_gerber.set(True)
    job["done"](bundle)
    assert dialog.gerber_dir.get() == "C:/gerber"
    assert not dialog.auto_gerber.get()
    assert "Gerber 已导出" in dialog.status_var.get()

    dialog._loaded_signature = "old"
    dialog.status_var.set("")
    job["done"](bundle)
    assert "已丢弃过期" in dialog.status_var.get()

    job["failed"]("boom")
    assert calls[-1] == ("error", ("Gerber 导出失败", "boom"))


def test_preview_gerber_routes(monkeypatch, dialog):
    calls = capture_box(monkeypatch)
    opened = []
    monkeypatch.setattr(dialog, "_open_viewer",
                        lambda kind, analysis=False: opened.append((kind, analysis)))
    monkeypatch.setattr(dialog, "_gerber_active", lambda: False)

    dialog.last_result = {"gerber_preview": "C:/p.html"}
    dialog._preview_gerber()
    assert opened == [("gerber", True)]

    opened.clear()
    dialog.last_result = {"odb_preview": "C:/o.html"}
    dialog._preview_gerber("odb_preview")
    assert opened == [("odb", True)]

    opened.clear()
    monkeypatch.setattr(dialog, "_gerber_active", lambda: True)
    dialog._preview_gerber()
    assert opened == [("gerber", True)]

    opened.clear()
    monkeypatch.setattr(dialog, "_gerber_active", lambda: False)
    dialog.last_result = {}
    dialog._preview_gerber()
    assert calls[-1][0] == "info"


def test_import_comp_xy_guards_errors_and_success(monkeypatch, dialog, tmp_path):
    calls = capture_box(monkeypatch)
    ran = []
    monkeypatch.setattr(dialog, "_run", lambda: ran.append(1))

    dialog._require_imported_board = lambda: False
    dialog._import_comp_xy()
    assert calls == []

    dialog._require_imported_board = lambda: True
    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "")
    dialog._import_comp_xy()
    assert calls == []

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askopenfilename",
                        lambda **kwargs: "C:/comp.txt")

    def boom(*args):
        raise OSError("bad xy")

    monkeypatch.setattr("src.application.locations.import_component_coordinates", boom)
    dialog._import_comp_xy()
    assert calls[-1][0] == "error"

    monkeypatch.setattr("src.application.locations.import_component_coordinates",
                        lambda path, units: [{"refdes": "R1"}])
    board = tmp_path / "b.brd"
    board.write_text("x", encoding="utf-8")
    dialog.brd_path.set(str(board))
    dialog._loading = False
    dialog._top_layout = False
    selected = []
    monkeypatch.setattr(dialog.results.nb, "select",
                        lambda tab: selected.append(tab))
    shown = []
    monkeypatch.setattr(dialog.results, "show_components",
                        lambda rows, note: shown.append((rows, note)))
    dialog._import_comp_xy()
    assert dialog._component_coordinates == [{"refdes": "R1"}]
    assert dialog.coordinate_dir.get().replace("\\", "/") == "C:/"
    assert shown and shown[-1][0] == [{"refdes": "R1"}]
    assert selected
    assert "已导入 COMP_XY" in dialog.editor_status.get()
    assert ran == [1]


def test_generate_coordinates_guards_errors_and_success(monkeypatch, dialog):
    calls = capture_box(monkeypatch)
    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askdirectory",
                        lambda **kwargs: "")
    dialog._generate_coordinates()
    assert calls == []

    monkeypatch.setattr("src.ui.dfm_dialog.filedialog.askdirectory",
                        lambda **kwargs: "C:/coords")

    def boom(*args):
        raise OSError("cannot write")

    monkeypatch.setattr("src.application.cad_tools.write_bundle", boom)
    dialog._generate_coordinates()
    assert calls[-1][0] == "error"

    monkeypatch.setattr("src.application.cad_tools.write_bundle",
                        lambda folder: {"il": "a.il", "geometry_il": "b.il"})
    dialog.win.clipboard_clear = lambda: None
    copied = []
    dialog.win.clipboard_append = lambda text: copied.append(text)
    dialog._generate_coordinates()
    assert dialog.coordinate_dir.get() == "C:/coords"
    assert copied and "evan_geometry_all" in copied[0]
    assert calls[-1][0] == "info"
