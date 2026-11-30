"""Successful BRD reads automatically start fresh native export + real checks."""
from pathlib import Path
import threading
import time
from unittest.mock import patch

import pytest


@pytest.fixture
def ui():
    from tools.test_workbench_ui import WorkbenchUI
    case = WorkbenchUI()
    case.setUp()
    case.dialog.auto_process_brd = True
    case.dialog.execution_scope.set("仅 PCB")
    try:
        yield case.dialog, case
        assert not case.errors, case.errors
    finally:
        case.tearDown()


def load_board(dialog, case, board):
    dialog.brd_path.set(str(board))
    with patch("src.ui.dfm_dialog.extract_brd_design", return_value=dict(ok=True, layers=["TOP", "BOTTOM"], layer_count=2)):
        dialog._load_from_brd()
        case.wait(lambda: bool(dialog._loaded_path), timeout=10)


@pytest.mark.parametrize("board_type", ["rigid", "flex"])
def test_brd_read_auto_exports_native_files_and_compares_once(ui, tmp_path, board_type):
    from tools.test_manufacturing_pipeline import native_fixture, fake_run, fake_gerber
    dialog, case = ui
    board, editor = native_fixture(tmp_path)
    original = board.read_bytes()
    dialog.params.board_type.set(board_type)
    dialog.editor_path.set(str(editor))
    dialog.odb_exporter.set(str(tmp_path / "brd2odb.exe"))
    dialog._pcb_output_dir = lambda: str(tmp_path / "out")
    workers = []
    def export(*args):
        workers.append(threading.get_ident())
        return fake_gerber(*args)
    with patch("src.gerber_export.export_brd_gerbers", side_effect=export) as artwork, \
            patch("src.manufacturing_export._run", side_effect=fake_run):
        load_board(dialog, case, board)
        assert dialog.last_result is not None or dialog.run_button.instate(("disabled",))  # queued/running or already finished
        case.wait(lambda: dialog.last_result is not None and not dialog.tasks.pending, timeout=20)
        assert artwork.call_count == 1
    result = dialog.last_result
    assert result["analysis_mode"] == "native" and result["geometry_executed"]
    assert result["board_type"] == board_type
    stage = result["manufacturing_export"]["stages"]["gerber"]
    assert stage["status"] == "exported" and all(Path(p).is_file() for p in stage["files"])
    assert stage["directory"] in dialog.native_gerber_status.get()
    assert result["gerber_layers"] and result["geometry_coverage"]
    assert not result["releasable"]
    assert workers and all(t != threading.get_ident() for t in workers)
    assert board.read_bytes() == original


def test_export_failure_reports_gap_and_does_not_reuse_old_files(ui, tmp_path):
    from tools.test_manufacturing_pipeline import native_fixture
    dialog, case = ui
    board, _editor = native_fixture(tmp_path)
    dialog._pcb_output_dir = lambda: str(tmp_path / "out")
    with patch("src.gerber_export.export_brd_gerbers", side_effect=ValueError("synthetic Artwork unavailable")), \
            patch("src.manufacturing_export.discover_editor", return_value=""), \
            patch("src.manufacturing_export.discover_odb_exporter", return_value=""):
        load_board(dialog, case, board)
        case.wait(lambda: dialog.last_result is not None and not dialog.tasks.pending, timeout=20)
    result = dialog.last_result
    assert not result["releasable"] and not result["geometry_executed"]
    assert "synthetic Artwork unavailable" in dialog.native_gerber_status.get()
    assert result["manufacturing_export"]["stages"]["gerber"]["status"] == "unavailable"


def test_input_change_cancels_queued_auto_run(ui, tmp_path):
    dialog, case = ui
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic board")
    dialog.auto_process_brd = False
    load_board(dialog, case, board)
    dialog.auto_process_brd = True
    with patch.object(dialog, "_run") as run:
        dialog._queue_brd_auto(dialog._load_token)
        dialog.params.level.set("automotive")
        until = time.monotonic() + .25
        while time.monotonic() < until:
            dialog.win.update()
            time.sleep(.005)
        run.assert_not_called()
    assert "输入已变化" in dialog.brd_auto_status.get()


def test_invalid_brd_never_exports(ui, tmp_path):
    dialog, case = ui
    board = tmp_path / "bad.brd"
    board.write_bytes(b"synthetic invalid board")
    with patch("src.ui.dfm_dialog.extract_brd_design", return_value=dict(ok=False)), patch.object(dialog, "_run") as run:
        dialog.brd_path.set(str(board))
        dialog._load_from_brd()
        case.wait(lambda: not dialog._loading, timeout=10)
        run.assert_not_called()
    assert dialog.last_result is None and dialog._brd_auto_job is None


def test_adding_brd_preserves_supplements_but_forces_fresh_native_export(ui, tmp_path):
    dialog, case = ui
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic board")
    with patch.object(dialog, "_run") as run:
        dialog.brd_path.set(str(board))
        dialog.gerber_dir.set(str(tmp_path / "external"))
        dialog.auto_manufacturing.set(False)
        dialog.auto_gerber.set(False)
        with patch("src.ui.dfm_dialog.extract_brd_design", return_value=dict(ok=True, layers=["TOP", "BOTTOM"], layer_count=2)):
            dialog._load_from_brd()
            case.wait(lambda: run.called, timeout=10)
        assert dialog.gerber_dir.get() == str(tmp_path / "external")
        assert dialog.auto_manufacturing.get() and dialog.auto_gerber.get()
        run.assert_called_once_with(overall=False)


def test_overall_scope_auto_route_runs_once_and_does_not_add_execution_button(ui, tmp_path):
    dialog, case = ui
    dialog.execution_scope.set("PCB + SMT")
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic board")
    with patch.object(dialog, "_run") as run:
        load_board(dialog, case, board)
        case.wait(lambda: run.called, timeout=10)
        run.assert_called_once_with(overall=True)
        assert dialog._brd_auto_job is None
    assert not dialog.pcb_run_button.winfo_manager()


def test_board_path_clear_cancels_queued_automatic_run(ui, tmp_path):
    dialog, case = ui
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic board")
    dialog.auto_process_brd = False
    load_board(dialog, case, board)
    dialog.auto_process_brd = True
    with patch.object(dialog, "_run") as run:
        dialog._queue_brd_auto(dialog._load_token)
        dialog.brd_path.set("")
        assert dialog._brd_auto_job is None
        run.assert_not_called()
    assert dialog.last_result is None


def test_default_overall_flow_reuses_export_for_real_smt_snapshot(ui, tmp_path):
    from tools.test_manufacturing_pipeline import native_fixture, fake_run, fake_gerber
    dialog, case = ui
    board, editor = native_fixture(tmp_path)
    dialog.execution_scope.set("PCB + SMT")
    dialog.editor_path.set(str(editor))
    dialog.odb_exporter.set(str(tmp_path / "brd2odb.exe"))
    dialog._pcb_output_dir = lambda: str(tmp_path / "out")
    with patch("src.gerber_export.export_brd_gerbers", side_effect=fake_gerber) as artwork, \
            patch("src.manufacturing_export._run", side_effect=fake_run):
        load_board(dialog, case, board)
        case.wait(lambda: dialog.last_result is not None and dialog.smt.last_result is not None
                  and not dialog.tasks.pending, timeout=25)
        assert artwork.call_count == 1
    assert dialog.last_result["overall_run_id"] == dialog.smt.last_result["overall_run_id"]
    assert dialog._overall_state == "complete" and not dialog._overall_error
    assert not dialog.last_result["releasable"]
