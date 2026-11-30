"""Sidebar/page contracts and faithful geometry, not screenshot-only assertions."""
import time
from unittest.mock import patch

import pytest
from shapely.geometry import Polygon, box


@pytest.fixture
def ui():
    import tkinter as tk
    from src.ui.dfm_dialog import DFMDialog
    from tools.tk_env import tk_unavailable
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        if tk_unavailable(exc):
            pytest.skip(str(exc))
        raise
    errors = []
    root.report_callback_exception = lambda *args: errors.append(str(args[1]))
    root.withdraw()
    with patch("src.ui.prefs.load_prefs", return_value={"ui_layout": "sidebar"}), patch("src.ui.prefs.save_prefs"):
        dialog = DFMDialog(root, standalone=True, auto_process_brd=False)
        root.geometry("1440x900+10+10")
        root.deiconify()
        root.update()
        yield dialog
        dialog._finish_close()
    assert not errors, errors


def pump(ui, condition, timeout=12):
    end = time.monotonic()+timeout
    while time.monotonic() < end:
        ui.win.update()
        if condition():
            return
        time.sleep(.01)
    assert condition()


def test_sidebar_is_only_page_selector_after_theme_changes(ui):
    from tkinter import ttk
    assert set(ui.workbench.pages) == {"home", "sources", "checks", "issues", "board", "smt", "rules", "traces", "report"}
    for theme in ("Light", "Dark"):
        ui.color_mode.set(theme)
        ui._apply_color_mode()
        for key in ("sources", "issues", "board", "report"):
            ui.workbench.navigate(key)
            ui.win.update()
            assert ui.workbench.select() == str(ui.workbench.pages[key])
            assert ui.workbench.buttons[key].cget("style") == "Active.Nav.TButton"
        assert ttk.Style(ui.win).layout("Workspace.TNotebook.Tab") in ([], [("null", {"sticky": "nswe"})])


def test_actions_are_owned_once_and_visible_on_correct_page(ui):
    ui.workbench.navigate("sources");ui.win.update()
    assert ui.import_gerber_button.winfo_viewable()
    assert ui.clear_source_button.winfo_viewable()
    assert ui.import_gerber_button.master is ui.source_action_host
    assert not ui.results.winfo_viewable()
    ui.workbench.navigate("issues");ui.win.update()
    assert ui.results.winfo_viewable() and not ui.params.winfo_viewable()
    ui.workbench.navigate("report");ui.win.update()
    assert ui.analysis_export_button.winfo_viewable()
    assert not ui.report_buttons["pcb"].winfo_viewable()
    assert ui.run_button.winfo_viewable()


def test_demo_is_explicit_and_cannot_become_an_analysis_result(ui):
    source = (ui.brd_path.get(), ui.gerber_panel.source.get(), ui.odb_path.get())
    ui._show_layout_demo()
    pump(ui, lambda: ui.viewer._photo is not None)
    assert ui.last_result is None and ui.smt.last_result is None
    assert source == (ui.brd_path.get(), ui.gerber_panel.source.get(), ui.odb_path.get())
    assert ui.viewer.model["layers"] and "演示数据" in ui.viewer.status_var.get()
    assert ui.analysis_export_button.instate(("disabled",))
    assert len(ui.viewer.model["issues"]) == 3
    before = ui.viewer.area[:]
    ui.viewer.step_issue(1);ui.win.update()
    assert ui.viewer.area != before
    ui.viewer.set_layer_mode("none")
    assert not ui.viewer.visible_layer_names()
    ui.viewer.set_layer_mode("copper")
    assert ui.viewer.visible_layer_names() == ["TOP_COPPER", "BOTTOM_COPPER"]


def test_analysis_invalidation_clears_visible_old_frame(ui):
    from src.ui.viewer_demo import demo_model
    payload = dict(model=demo_model(), source="synthetic test", fingerprints=[])
    ui.viewer_models["gerber"].update(loaded=payload, analysis_bound=True)
    ui._show_viewer("gerber", payload)
    pump(ui, lambda: ui.viewer._photo is not None)
    ui._invalidate_results()
    assert ui.viewer.model is None and ui.viewer._photo is None
    assert not ui.viewer.canvas.itemcget(ui.viewer._image, "image")
    assert "变化" in ui.viewer.status_var.get()


def test_source_failure_rejects_visible_cache_and_detach_uses_loaded_kind(ui):
    from src.ui.viewer_demo import demo_model
    payload = dict(model=demo_model(), source="synthetic test", fingerprints=[])
    ui.viewer_models["odb"].update(loaded=payload, analysis_bound=False)
    ui._show_viewer("odb", payload)
    ui.layout_kind.set("Gerber")  # next-load choice cannot relabel the open ODB
    with patch.object(ui, "_verify_viewer") as verify:
        ui._detach_layout()
        assert verify.call_args.args[:2] == ("odb", payload)
    with patch("src.application.geometry_view.verify_view_sources", side_effect=ValueError("changed")):
        ui._verify_viewer("odb", payload, lambda: pytest.fail("changed source opened"))
        pump(ui, lambda: not ui.tasks.pending)
    assert ui.viewer.model is None and ui.viewer_models["odb"]["loaded"] is None


def test_kind_switch_preserves_purpose_and_exposes_odb_step(ui):
    ui.workbench.navigate("sources")
    ui.viewer_models["gerber"]["purpose"].set("参与本轮分析")
    ui.viewer_kind.set("ODB++");ui._viewer_source_changed();ui.win.update()
    assert ui.viewer_purpose_combo.get() == "仅查看"
    assert ui.viewer_step_row.winfo_viewable()
    ui.viewer_models["odb"]["status"].set("ODB test")
    ui._apply_language()
    assert ui.viewer_status_label.cget("text") == "ODB test"
    ui.viewer_kind.set("Gerber");ui._viewer_source_changed();ui.win.update()
    assert ui.viewer_purpose_combo.get() == "参与本轮分析"
    assert not ui.viewer_step_row.winfo_viewable()


def test_embedded_fullscreen_keyboard_restores_main_window(ui):
    ui._show_layout_demo();ui.win.update()
    geometry = ui.win.geometry()
    ui._layout_fullscreen();ui.win.update()
    assert ui.viewer._fullscreen
    assert ui._layout_escape() == "break"
    ui.win.update()
    assert not ui.viewer._fullscreen and ui.win.winfo_exists()
    assert ui.win.geometry() == geometry
    ui.workbench.navigate("sources");ui.win.update()
    assert ui._layout_fullscreen() is None
    assert not ui.viewer._fullscreen


@pytest.mark.parametrize("width", [10, 100, 500])
def test_rectangles_and_holes_survive_display_conversion(width):
    from src.domain.geometry_view import build_view_model
    original = box(0, 0, width, width/2).difference(box(width*.4, width*.1, width*.6, width*.3))
    layer = build_view_model([dict(name="TOP", role="copper", geometry=original)])["layers"][0]
    rings = layer["polygons"][0]
    displayed = Polygon(rings[0], rings[1:])
    assert displayed.is_valid and displayed.equals(original)
    assert len(rings[0]) == 5 and len(rings[1]) == 5


def test_viewport_fits_small_and_fullsize_and_keeps_one_image(ui):
    ui._show_layout_demo()
    for width, height in ((960, 640), (1440, 900)):
        ui.win.geometry(f"{width}x{height}")
        ui.win.update()
        ui.viewer.fit()
        pump(ui, lambda: ui.viewer._photo is not None and ui.viewer._photo.width() == ui.viewer.canvas.winfo_width())
        assert ui.viewer.canvas.winfo_width() > 300
        assert ui.viewer.canvas.winfo_height() > 300
        assert ui.viewer.issues.winfo_viewable() and ui.viewer.issues.winfo_height() > 65
        assert ui.run_button.winfo_rootx()+ui.run_button.winfo_width() <= ui.win.winfo_rootx()+ui.win.winfo_width()
        assert ui.settings_button.winfo_height() > 10
        for button in ui.workbench.buttons.values():
            assert button.winfo_height() > 10
            assert button.winfo_rooty()+button.winfo_height() <= ui.settings_button.winfo_rooty()
        assert [ui.viewer.canvas.type(item) for item in ui.viewer.canvas.find_all()] == ["image"]
