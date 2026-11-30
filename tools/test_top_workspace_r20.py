"""Five primary sections, one execution action, original result contracts intact."""
import time
from unittest.mock import patch

import pytest


@pytest.fixture
def ui():
    from tools.test_workbench_ui import WorkbenchUI
    test = WorkbenchUI()
    test.setUp()
    dialog = test.dialog
    dialog.win.geometry("1440x900+10+10")
    dialog.win.deiconify()
    dialog.win.update()
    try:
        yield dialog, test
        assert not test.errors, test.errors
    finally:
        test.tearDown()


def settle(ui, seconds=.15):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        ui.win.update()
        time.sleep(.005)


def test_white_top_navigation_owns_five_sections_not_sidebar(ui):
    dialog, _ = ui
    from src.ui.theme import COLORS
    assert dialog._top_layout and not dialog._classic_layout
    assert not hasattr(dialog, "nav_host")
    assert COLORS["card"] == "#FFFFFF"
    assert list(dialog.workbench.buttons) == ["sources", "checks", "issues", "board", "report"]
    assert dialog.workbench.pages["checks"] is dialog.overview
    assert dialog.workbench.pages["sources"] is not dialog.workbench.pages["issues"]
    assert dialog.workbench.select() == str(dialog.data_page)


def test_only_one_visible_execution_button_on_every_page(ui):
    dialog, _ = ui
    for key in ("sources", "checks", "issues", "board", "report", "smt", "rules", "traces"):
        dialog.workbench.navigate(key)
        settle(dialog)
        assert dialog.run_button.winfo_viewable()
        assert not dialog.pcb_run_button.winfo_viewable()
        assert not dialog.smt.run_button.winfo_viewable()
        assert not dialog.report_buttons["pcb"].winfo_viewable()
        assert not dialog.progress.winfo_viewable()
        assert dialog.workbench.check_nav.winfo_viewable() == (key in ("checks", "smt", "rules", "traces"))


def test_source_and_original_issues_are_independent_with_hole_details(ui):
    dialog, _ = ui
    dialog.workbench.navigate("sources");settle(dialog)
    assert dialog.params.winfo_viewable() and not dialog.results.winfo_viewable()
    dialog.workbench.navigate("issues");settle(dialog)
    assert dialog.results.winfo_viewable() and not dialog.params.winfo_viewable()
    assert dialog.results.result_filter.get() == "不符合 / 待复核"
    assert dialog.results.hole_tab in [dialog.results.nametowidget(p) for p in dialog.results.nb.tabs()]
    dialog.results.show_hole_measurements([dict(item="树脂中心距",status="fail",measured=.32258,capability=.381,
        object_id="V1",layer="L2",rule_source="user 15mil",note="center, not wall")])
    assert dialog.results.hole_tree.item("0", "values")[0] == "不符合"


def test_one_control_routes_scope_not_selected_tab_and_busy_cannot_reenter(ui):
    dialog, test = ui
    test.import_board()
    for selected in ("board", "issues", "sources"):
        dialog.workbench.navigate(selected)
        with patch.object(dialog, "_run") as pcb, patch.object(dialog.smt, "run") as smt:
            dialog.execution_scope.set("PCB + SMT")
            dialog.run_button.invoke()
            pcb.assert_called_once_with(overall=True)
            smt.assert_not_called()
        with patch.object(dialog, "_run") as pcb:
            dialog.execution_scope.set("仅 PCB")
            dialog.run_button.invoke()
            pcb.assert_called_once_with(overall=False)
        with patch.object(dialog, "_run") as pcb, patch.object(dialog.smt, "run") as smt:
            dialog.execution_scope.set("仅 SMT")
            dialog.run_button.invoke()
            smt.assert_called_once_with()
            pcb.assert_not_called()
    with patch.object(dialog, "_run") as pcb, patch.object(dialog.smt, "run") as smt:
        dialog.tasks.pending["smt-analysis"] = (None, None, None)
        try:
            for scope in ("PCB + SMT", "仅 PCB", "仅 SMT"):
                dialog.execution_scope.set(scope)
                dialog._execute_selected_scope()  # also the F5 route
                assert dialog.run_button.instate(("disabled",))
        finally:
            dialog.tasks.pending.pop("smt-analysis", None)
        pcb.assert_not_called();smt.assert_not_called()


def test_scope_readiness_changes_immediately_and_no_unknown_scope(ui):
    dialog, test = ui
    from tools.test_gerber_standalone import films
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        from pathlib import Path
        films(Path(folder))
        dialog._load_gerber_source(folder)
        test.wait(lambda: not dialog.tasks.pending)
        dialog.execution_scope.set("仅 PCB")
        assert dialog.run_button.instate(("!disabled",))
        dialog.execution_scope.set("仅 SMT")
        assert dialog.run_button.instate(("disabled",))  # Gerber alone is not SMT evidence
        with patch.object(dialog, "_run") as pcb:
            dialog.execution_scope.set("invalid")
            dialog._execute_selected_scope()
            pcb.assert_not_called()
        dialog.execution_scope.set("仅 PCB")
        dialog._clear_pcb_inputs()
        assert dialog.run_button.instate(("disabled",))


def test_top_navigation_survives_theme_and_small_window(ui):
    dialog, _ = ui
    from tkinter import ttk
    for mode in ("Light", "Dark", "Light"):
        dialog.color_mode.set(mode);dialog._apply_color_mode()
        dialog.execution_scope.set("仅 PCB")
        dialog.workbench.navigate("issues")
        for width, height in ((960,640), (1440,900)):
            dialog.win.geometry(f"{width}x{height}");settle(dialog)
            assert not hasattr(dialog, "settings_button")
            for control in [*dialog.workbench.buttons.values(),dialog.run_button,dialog.execution_scope_combo]:
                assert control.winfo_viewable()
                assert control.winfo_rootx()+control.winfo_width() <= dialog.win.winfo_rootx()+dialog.win.winfo_width()+1
            assert ttk.Style(dialog.win).layout("TopWorkspace.TNotebook.Tab") in ([],[("null",{"sticky":"nswe"})])
            assert dialog.workbench.buttons["issues"].cget("style") == "Selected.SectionNav.TButton"


def test_top_button_runs_real_gerber_analysis_and_keeps_original_evidence(ui, tmp_path):
    dialog, test = ui
    from src.application.hole_process_diagnostic import check_hole_process
    check_hole_process(tmp_path/"sample.json")
    dialog._load_gerber_source(str(tmp_path/"sample_films"))
    test.wait(lambda: not dialog.tasks.pending)
    dialog.entries["layer_count"].set("4")
    dialog.params.copper_um.set("35")
    dialog.execution_scope.set("仅 PCB")
    dialog.workbench.navigate("board")
    dialog.run_button.invoke()
    test.wait(lambda: not dialog.tasks.pending, timeout=30)
    assert dialog.last_result["analysis_mode"] == "gerber_only"
    assert not dialog.last_result["releasable"]
    resin = next(r for r in dialog.last_result["hole_measurements"] if r["rule"] == "resin_center")
    assert resin["status"] == "fail" and resin["measured"] == pytest.approx(.32258)
    assert dialog.results._items and dialog.results._hole_measurements
    dialog.workbench.navigate("issues");settle(dialog)
    assert dialog.results.winfo_viewable() and not dialog.params.winfo_viewable()
    dialog.workbench.navigate("report");settle(dialog)
    assert dialog.analysis_export_button.instate(("!disabled",))


def test_bundled_templates_are_visible_only_on_request(ui):
    dialog, _ = ui
    assert dialog.template_button.winfo_viewable()
    assert dialog.smt.assembly_rules_path.get() == ""  # nothing auto-applied
    with patch("src.ui.rule_templates_dialog.open_rule_templates") as opener:
        dialog.template_button.invoke()
        opener.assert_called_once()


def test_fast_partial_run_keeps_displayed_progress_honest(ui):
    dialog, _ = ui
    dialog._progress_start("gerber")
    dialog._progress_stage("gerber_analysis")
    dialog._progress_finish("partial")
    state = dialog.progress_matrix.snapshot()
    assert state["completed"] == 2 and state["filled"] == 60
    assert state["display"] == state["target"] and dialog.progress_matrix._job is None
    assert "60" in dialog.progress_note.get()
