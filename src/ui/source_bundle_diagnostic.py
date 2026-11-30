"""Licensed EXE acceptance through real ODB/Gerber/BOM GUI workers, synthetic only."""
from pathlib import Path
import time
import tkinter as tk
from unittest.mock import patch


def check_source_bundle(output):
    from tempfile import TemporaryDirectory
    from src.ui.dfm_dialog import DFMDialog
    from src.application.reports import export_report
    from src.application.pcb_workflow import verify_analysis_sources
    output = Path(output)
    errors = []
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda *args: errors.append(str(args[1]))
    dialog = None
    outcomes = []
    try:
        with TemporaryDirectory(prefix="mpa-source-bundle-") as folder, \
                patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"), \
                patch("src.ui.dfm_dialog.messagebox.showerror", side_effect=lambda *a, **kw: errors.append(str(a))), \
                patch("src.ui.dfm_dialog.messagebox.showwarning", side_effect=lambda *a, **kw: errors.append(str(a))):
            from src.application.source_bundle_fixture import create_source_bundle_fixture
            odb, bom, films = create_source_bundle_fixture(folder)
            dialog = DFMDialog(root, standalone=True)
            def wait():
                deadline = time.monotonic() + 90
                while dialog.tasks.pending and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.01)
                root.update()
                if errors or dialog.tasks.pending:
                    raise ValueError("多资料GUI验收失败：" + str(errors))
            dialog._load_odb_source(str(odb))
            wait()
            dialog.execution_scope.set("仅 PCB")
            dialog.run_button.invoke()
            wait()
            result = dialog.last_result
            if not result or result["analysis_mode"] != "odb_only" or result["releasable"]:
                raise ValueError("ODB++单独检查未产生保守结果")
            verify_analysis_sources(result)
            outcomes.append(dict(mode="odb_only", findings=result["error_count"], releasable=False))
            dialog._load_gerber_source(str(films))
            wait()
            with patch("src.ui.smt_panel.filedialog.askopenfilename", return_value=str(bom)):
                dialog.bom_import_button.invoke()
            wait()
            dialog.run_button.invoke()
            wait()
            result = dialog.last_result
            if not result or result["analysis_mode"] != "gerber_odb" or result["bom_analysis"]["total"] != 2:
                raise ValueError("Gerber/ODB++/BOM没有同时参与分析")
            if result["releasable"] or result["bom_analysis"]["brd_total"] != 0 or result["bom_analysis"]["matched"]:
                raise ValueError("无BRD时错误采用其他来源器件或出现错误放行")
            verify_analysis_sources(result)
            export_report("pcb", output.with_suffix(".xlsx"), pcb=result)
            outcomes.append(dict(mode="gerber_odb_bom", bom_total=2, brd_inventory_unavailable=True, bom_match_count=0, releasable=False))
    finally:
        if dialog:
            dialog._finish_close()
        else:
            root.destroy()
    return dict(valid=True, synthetic=True, real_board_tested=False, cases=outcomes, callback_errors=errors)
