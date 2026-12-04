"""Manufacturing workbench: import, filtering, object DFM and report actions.

The dialog is built on an offscreen Tk root.  Heavy import/export functions are
replaced so no customer archive is parsed.
"""
import tkinter as tk
from types import SimpleNamespace

import pytest

from src.ui.manufacturing_dialog import ManufacturingDialog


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


def make_dialog(root, tmp_path):
    dialog = ManufacturingDialog(root, out_dir=str(tmp_path))
    dialog.tasks = FakeTasks()
    dialog.tasks.pending = set()
    return dialog


def capture_box(monkeypatch):
    calls = []
    box = SimpleNamespace(
        showwarning=lambda *a, **k: calls.append(("warning", a)),
        showerror=lambda *a, **k: calls.append(("error", a)),
        showinfo=lambda *a, **k: calls.append(("info", a)),
    )
    monkeypatch.setattr("src.ui.manufacturing_dialog.messagebox", box)
    return calls


def component(**values):
    row = {"refdes": "R1", "status": "matched", "part_number": "P1",
           "manufacturer_part_number": "MPN1", "value": "10k", "package": "0402",
           "side": "TOP", "dnp": False, "x_mm": 1.25, "y_mm": None,
           "coordinate_kind": "placement", "spatial_verified": True}
    row.update(values)
    return row


def project(**values):
    data = {
        "kind": "gerber", "status": "ok",
        "components": [component()],
        "reconciliation": {"summary": {"matched_count": 1, "missing_in_bom_count": 0,
                                       "missing_in_layout_count": 0, "conflict_count": 0}},
        "layout": {"steps": ["step1"], "films": [
            {"name": "TOP", "role": "copper", "feature_count": 4, "status": "ok", "source": "x"}]},
        "warnings": ["w1"], "sources": [{"path": "a.gbr", "sha256": "abc"}],
    }
    data.update(values)
    return data


def test_browse_actions_clear_step_and_set_paths(root, tmp_path, monkeypatch):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog.step.set("old")
        monkeypatch.setattr("src.ui.manufacturing_dialog.filedialog.askopenfilename",
                            lambda **kwargs: "layout.gbr")
        dialog._browse_layout()
        assert dialog.layout_path.get() == "layout.gbr" and dialog.step.get() == ""

        monkeypatch.setattr("src.ui.manufacturing_dialog.filedialog.askdirectory",
                            lambda **kwargs: "layout-dir")
        dialog._browse_folder()
        assert dialog.layout_path.get() == "layout-dir"

        monkeypatch.setattr("src.ui.manufacturing_dialog.filedialog.askopenfilename",
                            lambda **kwargs: "bom.csv")
        dialog._browse_bom()
        assert dialog.bom_path.get() == "bom.csv"

        monkeypatch.setattr("src.ui.manufacturing_dialog.filedialog.askopenfilename",
                            lambda **kwargs: "place.csv")
        dialog._browse_placement()
        assert dialog.placement_path.get() == "place.csv"
    finally:
        dialog.win.destroy()


def test_changed_resets_project_and_renders_state(root, tmp_path):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog.project = project()
        dialog.rows = {"0": component()}
        dialog.tree.insert("", "end", iid="0", values=("R1",))
        dialog.layers.insert("", "end", values=("TOP",))
        dialog._changed()
        assert dialog.revision == 1 and dialog.project is None and dialog.rows == {}
        assert not dialog.tree.get_children() and not dialog.layers.get_children()
        assert "输入已变化" in dialog.status.get()
    finally:
        dialog.win.destroy()


def test_busy_enables_buttons_only_with_valid_project(root, tmp_path):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog._busy(())
        assert str(dialog.export_button.cget("state")) == "disabled"

        dialog.project = project(status="needs_step")
        dialog._busy(())
        assert str(dialog.export_button.cget("state")) == "disabled"
        assert str(dialog.dfm_button.cget("state")) == "disabled"

        dialog.project = project(kind="odb", status="ok")
        dialog._busy(())
        assert str(dialog.export_button.cget("state")) == "normal"
        assert str(dialog.dfm_button.cget("state")) == "normal"

        dialog._busy(("import",))
        assert str(dialog.load_button.cget("state")) == "disabled"
    finally:
        dialog.win.destroy()


def test_run_requires_layout_and_applies_project(root, tmp_path, monkeypatch):
    dialog = make_dialog(root, tmp_path)
    try:
        calls = capture_box(monkeypatch)
        dialog.run()
        assert calls and calls[-1][0] == "warning"

        dialog.layout_path.set("layout.gbr")
        dialog.bom_path.set("bom.csv")
        dialog.placement_path.set("place.csv")
        dialog.kind.set("gerber")
        dialog.step.set("")
        seen = {}

        def fake_load(**kwargs):
            seen.update(kwargs)
            return project()

        monkeypatch.setattr("src.ui.manufacturing_dialog.load_manufacturing_project", fake_load)
        dialog.run()
        submitted = dialog.tasks.submitted["import"]
        submitted["done"](submitted["work"]())
        assert seen["layout_path"] == "layout.gbr"
        assert seen["object_checks_only"] is True and seen["step"] is None
        assert dialog.project is not None
        assert "GERBER" in dialog.status.get()
        assert dialog.layers.get_children()
        assert "w1" in dialog.notes.get("1.0", "end")
        assert dialog.step_combo.cget("values") == ("step1",)

        dialog.revision += 1
        submitted["done"](project())
        assert "过期结果" in dialog.status.get()
    finally:
        dialog.win.destroy()


def test_run_failure_shows_error_only_for_current_revision(root, tmp_path, monkeypatch):
    dialog = make_dialog(root, tmp_path)
    try:
        calls = capture_box(monkeypatch)
        dialog.layout_path.set("layout.gbr")
        dialog.run()
        failed = dialog.tasks.submitted["import"]["failed"]
        failed("bad archive")
        assert calls and calls[-1][0] == "error"
        assert "资料导入/报告失败" in dialog.status.get()

        dialog.revision += 1
        before = len(calls)
        failed("stale error")
        assert len(calls) == before
    finally:
        dialog.win.destroy()


def test_render_components_filters_and_formats_coordinates(root, tmp_path):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog.project = project(components=[
            component(),
            component(refdes="U2", value="", package="QFN"),
            component(refdes="U3", value="", package="BGA"),
        ])
        dialog.search.set("U2")
        dialog._render_components()
        assert list(dialog.rows) == ["1"]
        values = dialog.tree.item("1", "values")
        assert values[0] == "U2" and values[8] == "1.250000" and values[9] == ""
        assert values[10] == "placement" and values[11] == "已确认"

        dialog.search.set("")
        dialog._render_components()
        assert len(dialog.rows) == 3
    finally:
        dialog.win.destroy()


def test_detail_shows_json_for_selected_component(root, tmp_path):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog.project = project()
        dialog._render_components()
        dialog.tree.selection_set("0")
        dialog._detail()
        text = dialog.notes.get("1.0", "end")
        assert '"refdes": "R1"' in text
    finally:
        dialog.win.destroy()


def test_run_dfm_requires_odb_and_applies_result(root, tmp_path, monkeypatch):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog.run_dfm()
        assert not dialog.tasks.submitted

        dialog.project = project(kind="odb")
        monkeypatch.setattr("src.ui.manufacturing_dialog.run_object_dfm",
                            lambda proj: {"verdict": "通过", "checks": [
                                {"item": "环宽", "layer": "TOP", "object_id": "p1",
                                 "other_object_id": "h1", "measured": "0.1", "unit": "mm",
                                 "x_mm": 1, "y_mm": 2}],
                                "object_counts": {"verified_pads": 5}, "errors": ["e1"]})
        dialog.run_dfm()
        submitted = dialog.tasks.submitted["object-dfm"]
        submitted["done"](submitted["work"]())
        assert dialog.project["object_dfm"]
        assert "对象 DFM：通过" in dialog.status.get()
        assert "环宽" in dialog.notes.get("1.0", "end")

        dialog.revision += 1
        submitted["done"]({"verdict": "x", "checks": [], "object_counts": {}, "errors": []})
        assert "对象 DFM：x" not in dialog.status.get()
    finally:
        dialog.win.destroy()


def test_export_guards_and_runs_worker(root, tmp_path, monkeypatch):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog.export()  # no project
        assert not dialog.tasks.submitted

        dialog.project = project()
        monkeypatch.setattr("src.ui.manufacturing_dialog.filedialog.asksaveasfilename",
                            lambda **kwargs: "")
        dialog.export()
        assert not dialog.tasks.submitted

        monkeypatch.setattr("src.ui.manufacturing_dialog.filedialog.asksaveasfilename",
                            lambda **kwargs: "report.xlsx")
        required = []
        monkeypatch.setattr("src.ui.manufacturing_dialog.require_project_sources",
                            lambda proj: required.append(proj))
        monkeypatch.setattr("src.ui.manufacturing_dialog.export_coordination",
                            lambda proj, path: "saved.xlsx")
        dialog.export()
        submitted = dialog.tasks.submitted["export"]
        assert submitted["work"]() == "saved.xlsx"
        assert required
        submitted["done"]("saved.xlsx")
        assert "关联报告已导出" in dialog.status.get()
    finally:
        dialog.win.destroy()


def test_preview_uses_selected_refdes_and_revision(root, tmp_path, monkeypatch):
    dialog = make_dialog(root, tmp_path)
    try:
        dialog.preview()  # no project
        assert not dialog.tasks.submitted

        dialog.project = project()
        dialog._render_components()
        dialog.tree.selection_set("0")
        seen = []
        monkeypatch.setattr("src.ui.manufacturing_dialog.preview_coordination",
                            lambda proj, ref: seen.append(ref) or "preview.html")
        opened = []
        monkeypatch.setattr("src.ui.manufacturing_dialog.os.startfile",
                            lambda path: opened.append(path), raising=False)
        dialog.preview()
        submitted = dialog.tasks.submitted["preview"]
        assert submitted["work"]() == "preview.html"
        assert seen == ["R1"]
        submitted["done"]("preview.html")
        assert opened == ["preview.html"]

        dialog.revision += 1
        submitted["done"]("preview.html")
        assert opened == ["preview.html"]
    finally:
        dialog.win.destroy()
