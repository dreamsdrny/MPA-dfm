"""Actual GUI import routes: standalone ODB and BOM are not viewer-only inputs."""
import time
from unittest.mock import patch
import pytest


@pytest.fixture
def ui():
    from tools.test_workbench_ui import WorkbenchUI
    case = WorkbenchUI()
    case.setUp()
    try:
        yield case.dialog, case
        assert not case.errors
    finally:
        case.tearDown()


def wait(ui):
    deadline = time.monotonic() + 30
    while ui.tasks.pending and time.monotonic() < deadline:
        ui.win.update()
        time.sleep(.01)
    ui.win.update()
    assert not ui.tasks.pending


def test_standalone_odb_from_data_sources_runs_without_brd(ui, tmp_path):
    from tools.test_pcb_object_checks import odb_job
    dialog, _case = ui
    odb = tmp_path / "board.zip"
    odb_job(odb)
    dialog._load_odb_source(str(odb))
    wait(dialog)
    assert dialog.gerber_panel.source_kind == "odb" and dialog.gerber_panel.info
    assert dialog._odb_info and not dialog.brd_path.get()
    dialog.execution_scope.set("仅 PCB")
    assert not dialog.run_button.instate(("disabled",))
    dialog.run_button.invoke()
    wait(dialog)
    assert dialog.last_result and dialog.last_result["analysis_mode"] == "odb_only"
    assert not dialog.last_result["releasable"]
    assert not dialog.pcb_gerber_source.get()  # ODB must not masquerade as a Gerber path


def test_bom_import_at_data_sources_and_gerber_odb_combined(ui, tmp_path):
    from tools.test_pcb_object_checks import odb_job
    from tools.test_gerber_standalone import films
    dialog, _case = ui
    folder = tmp_path / "gerber"
    films(folder)
    dialog._load_gerber_source(str(folder))
    wait(dialog)
    odb = tmp_path / "board.zip"
    odb_job(odb)
    dialog._load_odb_source(str(odb))
    wait(dialog)
    assert dialog.gerber_panel.source_kind == "gerber"
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number,footprint,side,dnp\nR1,PN,WRONG,BOTTOM,false\n", encoding="utf-8")
    with patch("src.ui.smt_panel.filedialog.askopenfilename", return_value=str(bom)):
        dialog.bom_import_button.invoke()
    wait(dialog)
    assert dialog.smt.bom_path.get() == str(bom)
    dialog.execution_scope.set("仅 PCB")
    dialog.run_button.invoke()
    wait(dialog)
    assert dialog.last_result["analysis_mode"] == "gerber_odb"
    assert dialog.last_result["bom_analysis"]["total"] == 1
    assert not dialog.last_result["releasable"]
    dialog.smt.bom_path.set("")
    assert dialog.last_result is None


def test_adding_first_brd_preserves_explicit_supplements(ui, tmp_path):
    from tools.test_gerber_standalone import films
    from tools.test_pcb_object_checks import odb_job
    dialog, case = ui
    folder = tmp_path / "films"
    films(folder)
    dialog._load_gerber_source(str(folder))
    wait(dialog)
    odb = tmp_path / "job.zip"
    odb_job(odb)
    dialog._load_odb_source(str(odb))
    wait(dialog)
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number\nR1,A\n", encoding="utf-8")
    dialog.smt.bom_path.set(str(bom))
    from pathlib import Path
    board = Path(__file__).resolve().parents[1] / "demo/DEMO_BOARD.brd"
    dialog.brd_path.set(str(board))
    with patch("src.ui.dfm_dialog.extract_brd_design", return_value=dict(ok=True, layers=["TOP", "BOTTOM"], layer_count=2)), \
            patch.object(dialog, "_refresh_component_coordinates"):
        dialog._load_from_brd()
        case.wait(lambda: bool(dialog._loaded_path))
    assert dialog.brd_info
    assert dialog.gerber_dir.get() == str(folder)
    assert dialog.odb_path.get() == str(odb)
    assert dialog.smt.bom_path.get() == str(bom)


def test_brd_gerber_odb_bom_gui_executes_all_selected_sources(ui, tmp_path):
    from tools.test_pcb_object_checks import odb_job
    dialog, case = ui
    case.import_board()
    odb = tmp_path / "job.zip"
    odb_job(odb)
    dialog._load_odb_source(str(odb))
    wait(dialog)
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number,footprint,side,dnp\nR1,A,WRONG,BOTTOM,false\n", encoding="utf-8")
    with patch("src.ui.smt_panel.filedialog.askopenfilename", return_value=str(bom)):
        dialog.bom_import_button.invoke()
    wait(dialog)
    dialog.execution_scope.set("仅 PCB")
    dialog.run_button.invoke()
    wait(dialog)
    result = dialog.last_result
    assert result and result["input_brd"] == dialog.brd_path.get()
    assert result["analysis_mode"] == "external_gerber_odb"
    assert result["sources_used"]["bom"] == str(bom)
    assert result["odb_object_result"] and result["gerber_copper_layer_checks"]
    assert result["bom_analysis"]["total"] == 1
    assert not result["releasable"]


def test_open_gui_rejects_expired_startup_context(ui):
    from types import SimpleNamespace
    dialog, _ = ui
    dialog.win._startup_context = SimpleNamespace(deployment={"license": dict(starts="2020-01-01", expires="2020-02-01")})
    with patch.object(dialog, "_finish_close") as closed, patch("src.ui.source_bundle_controls.messagebox.showerror") as error:
        assert not dialog._check_license_expiry()
        error.assert_called_once()
        closed.assert_called_once()
        assert dialog.run_button.instate(("disabled",))
    del dialog.win._startup_context
