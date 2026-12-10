"""2026-12-08 regression: lifecycle, desktop routing and invalid rule values."""
from copy import deepcopy
from unittest.mock import patch

import pytest

from src.ui.qt_controller import WorkbenchController
from src.ui.qt_state import Phase


def test_invalidating_completed_result_restores_source_phase():
    controller = WorkbenchController()
    controller.commit_primary(dict(kind="brd", source="board.brd"))
    controller.accept_payload(dict(result=dict(items=[1])))
    controller.invalidate_result()
    assert controller.state.phase is Phase.IMPORTED
    assert controller.state.result is None
    controller.reset_source_set()
    assert controller.state.phase is Phase.EMPTY


def test_import_abort_and_stale_abort_do_not_overwrite_current_transaction():
    controller = WorkbenchController()
    old = controller.begin_import()
    current = controller.begin_import()
    controller.invalidate_result()
    assert controller.state.phase is Phase.IMPORTING
    assert not controller.finish_import(old)
    assert controller.state.phase is Phase.IMPORTING
    assert controller.finish_import(current)
    assert controller.state.phase is Phase.EMPTY
    controller.commit_primary(dict(kind="odb", source="job.zip"))
    current = controller.begin_import()
    assert controller.finish_import(current)
    assert controller.state.phase is Phase.IMPORTED


def test_analysis_failure_restores_phase_but_stale_failure_is_ignored():
    controller = WorkbenchController()
    controller.commit_primary(dict(kind="odb", source="job.zip"))
    controller.mark_analyzing()
    assert controller.finish_analysis(controller.state.revision)
    assert controller.state.phase is Phase.IMPORTED
    old = controller.state.revision
    controller.invalidate_result()
    controller.mark_analyzing()
    assert not controller.finish_analysis(old)
    assert controller.state.phase is Phase.ANALYZING


QT_FLAGS = (
    "--check-qt", "--check-deployment", "--check-joint", "--check-bom",
    "--check-design-rules", "--check-hongban", "--check-bom-caf",
    "--check-stackup-summary", "--check-audit15", "--check-boundary5",
    "--check-pcba-reference",
)


@pytest.mark.parametrize("flag", QT_FLAGS)
@pytest.mark.parametrize("equals", [False, True])
def test_unified_entry_routes_all_qt_diagnostics_to_authorized_qt(flag, equals):
    import mpa_dfm
    argv = [flag + "=evidence.json"] if equals else [flag, "evidence.json"]
    with patch("mpa_dfm_qt.main", return_value=7) as qt, patch("evan_dfm.main") as legacy:
        assert mpa_dfm.main(argv) == 7
    qt.assert_called_once_with(argv)
    legacy.assert_not_called()


def test_explicit_legacy_and_legacy_diagnostics_keep_compatibility():
    import mpa_dfm
    for argv, expected in [(["--legacy-tk", "--check-qt", "x"], ["--check-qt", "x"]),
                           (["--check-trace-ui", "x"], ["--check-trace-ui", "x"])]:
        with patch("evan_dfm.main", return_value=9) as legacy, patch("mpa_dfm_qt.main") as qt:
            assert mpa_dfm.main(argv) == 9
        legacy.assert_called_once_with(expected)
        qt.assert_not_called()


@pytest.mark.parametrize("value", [None, [], {}, "abc", True, float("nan"), float("inf"), -1, 10 ** 400])
def test_bad_rule_overrides_always_raise_field_value_error(value):
    from src.adapters.design_configuration import design_rules
    with pytest.raises(ValueError, match="mask_to_edge_mm.*非负有限"):
        design_rules(dict(mask_to_edge_mm=value))


@pytest.mark.parametrize("value", [None, [], {}, "abc", True, float("nan"), float("inf"), -1, 10 ** 400])
def test_bad_internal_rules_always_raise_field_value_error(value):
    from src.adapters.pcb_configuration import _load_yaml
    from src.domain.pcb_design_checks import validate_design_rules
    document = deepcopy(_load_yaml("internal/pcb/pcb_design_rules.yaml"))
    document["edge_clearance"]["mask_to_edge"]["min"] = value
    with pytest.raises(ValueError, match="edge_clearance.mask_to_edge.min.*非负有限"):
        validate_design_rules(document)


@pytest.mark.parametrize("value", [0, 0.5, "0", "0.5"])
def test_rule_numeric_compatibility_and_real_zero_preserved(value):
    from src.adapters.design_configuration import design_rules
    assert design_rules(dict(mask_to_edge_mm=value))[0]["mask_to_edge_mm"] == float(value)


def test_rule_diagnostic_application_boundary():
    from src.application.design_rules_diagnostic import check_rule_value_validation
    assert check_rule_value_validation() == dict(invalid_rule_values_have_field_errors=True,
                                                zero_rule_preserved=True)


def test_qt_diagnostic_flags_cover_the_actual_parser():
    import ast
    from pathlib import Path
    import mpa_dfm_qt
    tree = ast.parse(Path(mpa_dfm_qt.__file__).read_text(encoding="utf-8"))
    actual = {arg.value for node in ast.walk(tree) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument"
              for arg in node.args if isinstance(arg, ast.Constant)
              and isinstance(arg.value, str) and arg.value.startswith("--check-")}
    assert actual == mpa_dfm_qt.QT_DIAGNOSTICS == set(QT_FLAGS)


def test_build_environment_removes_inherited_mode_and_stamp():
    from tools.build_release import build_environment
    inherited = dict(EVAN_QT_ONLY="1", EVAN_BUILD_STAMP="OLD", EVAN_CONFIG_DIR="old",
                     EVAN_BUILD_NAME="old", PATH="kept")
    env = build_environment("new-config", "NEW", False, inherited)
    assert env == dict(EVAN_CONFIG_DIR="new-config", EVAN_BUILD_NAME="NEW", PATH="kept")
    assert build_environment("c", "n", True, inherited)["EVAN_QT_ONLY"] == "1"
    assert inherited["EVAN_BUILD_STAMP"] == "OLD"


@pytest.mark.parametrize("relationship", ["equal", "admin_inside", "delivery_inside", "config"])
def test_build_rejects_overlapping_private_and_delivery_paths(tmp_path, relationship):
    from tools.build_release import ROOT, validate_directories
    output, admin = tmp_path / "delivery", tmp_path / "private"
    if relationship == "equal":admin = output
    elif relationship == "admin_inside":admin = output / "keys"
    elif relationship == "delivery_inside":output = admin / "delivery"
    else:admin = ROOT / "config" / "private"
    with pytest.raises(ValueError):validate_directories(output, admin)


def test_build_unique_directory_preserves_existing_history(tmp_path):
    from tools.build_release import unique_output, validate_directories
    output = tmp_path / "delivery"
    output.mkdir()
    old = output / "old.exe"
    old.write_bytes(b"history")
    candidate = unique_output(output)
    assert candidate != output and not candidate.exists() and old.read_bytes() == b"history"
    validate_directories(candidate, tmp_path / "private")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("action", ["cancel", "duplicate", "failed", "step_cancel"])
def test_batch_abort_restores_phase_and_retains_original_source(app, tmp_path, action):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    window = QtWorkbench()
    window.tasks = FakeTasks()
    errors = []
    window._error = errors.append
    primary = dict(kind="odb", source="job.zip", sources=[], data={})
    window.controller.commit_primary(primary)
    plan = dict(entries=[] if action == "duplicate" else [dict(kind="odb", source="new.zip")])
    try:
        with patch("src.application.pcb_import_plan.plan_inputs", side_effect=ValueError("bad") if action == "failed" else None,
                   return_value=plan), patch("src.ui.qt_workbench.QDialog.exec", return_value=0 if action == "cancel" else 1), \
                patch("src.application.pcb_import_plan.import_plan", return_value=dict(status="needs_step", pending=[dict(key="0", source="new.zip", steps=["A", "B"])])), \
                patch("src.ui.qt_workbench.QInputDialog.getItem", return_value=("", False)):
            window.load_source_set([str(tmp_path / "new.zip")])
        assert window.state.phase is Phase.IMPORTED and window.imported is primary
        assert window.result is None
        assert bool(errors) == (action == "failed")
    finally:
        window.close()
        app.processEvents()


def test_primary_step_cancellation_and_analysis_failure_restore_phase(app):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    window = QtWorkbench()
    window.tasks = FakeTasks()
    window._error = lambda _: None
    try:
        with patch("src.ui.qt_workbench.import_source", return_value=dict(status="needs_step", steps=["A", "B"])), \
                patch("src.ui.qt_workbench.QInputDialog.getItem", return_value=("", False)):
            window.load_source("multi.xml", "ipc2581")
        assert window.state.phase is Phase.EMPTY and window.imported is None
        window.controller.commit_primary(dict(kind="ipc2581", source="board.xml", data={}))
        with patch("src.ui.qt_workbench.analyze_source", side_effect=ValueError("failed")):
            window.run_analysis()
        assert window.state.phase is Phase.IMPORTED and window.result is None
        assert window.analysis_indicator.state == "incomplete"
    finally:
        window.close()
        app.processEvents()


def test_new_source_set_clears_rendered_old_results(app):
    from PySide6.QtWidgets import QMessageBox
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    window = QtWorkbench()
    window.tasks = FakeTasks()
    window.controller.commit_primary(dict(kind="odb", source="job.zip", data={}))
    window.controller.accept_payload(dict(result=dict(verdict="stale")))
    window.check_model.replace([dict(item="old result")])
    try:
        with patch("src.ui.qt_workbench.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            window.new_source_set()
        assert window.state.phase is Phase.EMPTY and window.result is None
        assert window.check_model.rowCount() == 0 and window.issue_model.rowCount() == 0
    finally:
        window.close()
        app.processEvents()
