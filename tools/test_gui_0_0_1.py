"""0.0.1: no duplicate settings shell, elastic evidence and complete small views."""
import time
from unittest.mock import patch

import pytest


@pytest.fixture
def ui():
    from tools.test_workbench_ui import WorkbenchUI
    test = WorkbenchUI()
    test.setUp()
    dialog = test.dialog
    dialog.win.deiconify()
    try:
        yield dialog
        assert not test.errors, test.errors
    finally:
        test.tearDown()


def settle(dialog):
    until = time.monotonic() + .2
    while time.monotonic() < until:
        dialog.win.update()
        time.sleep(.005)


def test_no_settings_button_window_or_native_menu(ui):
    assert not hasattr(ui, "settings_button")
    assert not hasattr(ui, "settings_win")
    assert not ui.win.cget("menu")
    assert not ui.advanced_frame.winfo_manager()
    assert list(ui.workbench.buttons) == ["sources", "checks", "issues", "board", "report"]
    ui._show_tools(1)  # compatibility route must go to owned controls, not a duplicate popup
    assert ui.workbench.select() == str(ui.data_page)
    assert ui.source_details.select() == str(ui.cad_options)
    ui._show_tools(3)
    assert ui.workbench.select() == str(ui.layout_page)
    assert ui.location_options.winfo_manager() == "pack"
    ui._toggle_location_options()
    assert not ui.location_options.winfo_manager()


def test_evidence_cards_expand_and_small_pages_remain_scrollable(ui):
    sizes = []
    for width, height in ((960, 640), (1440, 900), (1920, 1080)):
        ui.win.geometry(f"{width}x{height}+0+0")
        for section in ("sources", "checks", "issues", "board", "report"):
            ui.workbench.navigate(section)
            settle(ui)
            for control in [*ui.workbench.buttons.values(), ui.run_button, ui.execution_scope_combo]:
                assert control.winfo_viewable()
                assert control.winfo_rootx() + control.winfo_width() <= ui.win.winfo_rootx() + ui.win.winfo_width() + 1
            assert not ui.pcb_run_button.winfo_viewable()
            assert not ui.smt.run_button.winfo_viewable()
            if section == "sources":
                assert ui.source_scroll.winfo_height() >= ui.source_scroll.master.winfo_height() - 2
                sizes.append(ui.conditions_card.winfo_height())
                # Every lower control remains reachable in a small window,
                # not removed or placed outside an unscrollable fixed panel.
                if height == 640:
                    canvas = ui.source_scroll.scroll_canvas
                    canvas.yview_moveto(1)
                    settle(ui)
                    assert canvas.yview()[1] >= .99
                    assert ui.input_state_tree.winfo_viewable()
                    canvas.yview_moveto(0)
                if height >= 900:
                    assert ui.conditions_card.winfo_rooty() + ui.conditions_card.winfo_height() >= ui.workbench.winfo_rooty() + ui.workbench.winfo_height() - 30
            elif section == "checks" and height >= 900:
                assert ui.stage_tree.winfo_height() > (330 if height >= 1080 else 150)
                assert ui.stage_card.winfo_rooty() + ui.stage_card.winfo_height() >= ui.workbench.winfo_rooty() + ui.workbench.winfo_height() - 30
    assert sizes[-1] > sizes[0] + 150


def test_stage_table_reports_actual_completion_and_keeps_skipped_stages(ui):
    from src.ui.compact_workspace import refresh_details
    ui._progress_start("gerber")
    ui._progress_stage("gerber_analysis")
    ui._progress_finish("partial")
    refresh_details(ui)
    rows = [ui.stage_tree.item(i, "values") for i in ui.stage_tree.get_children()]
    assert len(rows) == 3
    assert rows[0][-1] == rows[1][-1] == "已完成阶段（非判定）"
    assert rows[2][-1] == "未执行 / 资料缺口"
    ui._progress_finish("idle")
    assert all("未执行" in ui.stage_tree.item(i, "values")[-1] for i in ui.stage_tree.get_children())
    assert not ui.last_result


def test_renamed_release_stem_is_filename_only():
    import argparse
    from tools.build_release import build_name
    assert build_name("MPA-DFM.0.0.1") == "MPA-DFM.0.0.1"
    for name in ("../bad", "C:\\bad", "bad.exe", "", "bad/name", "bad name"):
        with pytest.raises(argparse.ArgumentTypeError):
            build_name(name)


def test_template_action_retains_inert_bundled_templates(ui):
    with patch("src.ui.rule_templates_dialog.open_rule_templates") as opened:
        ui.template_button.invoke()
        opened.assert_called_once_with(ui.win)
    assert ui.smt.assembly_rules_path.get() == ""
