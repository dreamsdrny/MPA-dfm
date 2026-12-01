"""Real auto-start GUI regression with explicitly simulated native export only."""
from pathlib import Path
import time
import tkinter as tk
from unittest.mock import patch


def check_brd_auto(output):
    from src.application.brd_auto_fixture import create_fixture, simulated_artwork, simulated_nc, simulated_extracta
    from src.application.reports import export_report
    from src.application.pcb_workflow import verify_analysis_sources
    from src.ui.dfm_dialog import DFMDialog
    output = Path(output).resolve()
    root_dir = output.parent / (output.stem + "_synthetic")
    cases = []
    for board_type in ("rigid", "flex"):
        board, editor = create_fixture(root_dir / board_type)
        root = tk.Tk()
        root.withdraw()
        errors = []
        root.report_callback_exception = lambda *args: errors.append(str(args[1]))
        dialog = None
        try:
            with patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"), \
                    patch("src.ui.dfm_dialog.extract_brd_design", return_value=dict(ok=True, layers=["TOP", "BOTTOM"], layer_count=2)), \
                    patch("src.application.brd_extraction.prepare_brd_data", side_effect=simulated_extracta), \
                    patch("src.gerber_export.export_brd_gerbers", side_effect=simulated_artwork) as exporter, \
                    patch("src.manufacturing_export._run", side_effect=simulated_nc), \
                    patch("src.manufacturing_export.discover_odb_exporter", return_value=""), \
                    patch("src.ui.dfm_dialog.messagebox.showerror", side_effect=lambda *a, **kw: errors.append(str(a))):
                dialog = DFMDialog(root, standalone=True, auto_process_brd=True)
                dialog.execution_scope.set("仅 PCB")
                dialog.params.board_type.set(board_type)
                dialog.editor_path.set(str(editor))
                dialog._pcb_output_dir = lambda: str(root_dir / board_type / "out")
                dialog.brd_path.set(str(board))
                dialog._load_from_brd()
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    root.update()
                    if errors or (dialog.last_result is not None and not dialog.tasks.pending):
                        break
                    time.sleep(.01)
                if errors or dialog.last_result is None or dialog.tasks.pending:
                    raise ValueError("BRD自动处理验收失败：" + str(errors))
                result = dialog.last_result
                stage = result["manufacturing_export"]["stages"]["gerber"]
                assert exporter.call_count == 1 and stage["status"] == "exported"
                assert stage["files"] and all(Path(p).is_file() for p in stage["files"])
                assert result["geometry_executed"] and result["analysis_mode"] == "native"
                assert not result["releasable"]
                verify_analysis_sources(result)
                report = output.with_name(output.stem + "_" + board_type + ".xlsx")
                export_report("pcb", report, pcb=result)
                cases.append(dict(board_type=board_type, auto_start=True, manual_run_invoked=False,
                    gerber_files=len(stage["files"]), gerber_directory=stage["directory"],
                    geometry_executed=True, source_unchanged=True, releasable=False, report=str(report), callback_errors=errors))
        finally:
            if dialog:
                dialog._finish_close()
            else:
                root.destroy()
    return dict(valid=True, synthetic=True, native_export_simulated=True, real_customer_board_tested=False, cases=cases)
