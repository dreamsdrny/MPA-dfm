"""Licensed audit acceptance: application examples plus real UI paging/cancel."""
import threading
import time
import tkinter as tk
from unittest.mock import patch


def check_audit_fixes(output):
    from src.application.audit_fix_examples import check_audit_examples
    from src.infrastructure.cancellation import checkpoint
    from src.ui.dfm_dialog import DFMDialog
    result = check_audit_examples(output)
    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *a: errors.append(str(a[1]))
    ui = None
    try:
        with patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"):
            ui = DFMDialog(root, standalone=True, auto_process_brd=False)
            ui.last_result = dict(bom_analysis=dict(total=501, brd_total=501, cad_total=501, matched=0, findings=[],
                rows=[dict(refdes=f"R{i}", side="TOP", status="review", issues=["synthetic missing BRD properties"]) for i in range(501)]))
            ui._refresh_bom_results()
            assert len(ui.bom_result_tree.get_children()) == 100
            for _ in range(5):
                ui._turn_bom_page(1)
            assert len(ui.bom_result_tree.get_children()) == 1
            result["cases"]["F09"] = "501 retained records paged 100 at a time"
            from src.application.audit_fix_examples import parse_example_inputs
            folder = result["example_directory"]
            parser_results = []
            failures = []
            ui.tasks.submit("audit-isolated-parse", lambda: parse_example_inputs(folder), parser_results.append, failures.append)
            deadline = time.monotonic() + 90
            while ui.tasks.pending and time.monotonic() < deadline:
                root.update()
                time.sleep(.01)
            assert not failures and not ui.tasks.pending and parser_results == [(1, "copper_top")], failures
            result["cases"]["F08_worker"] = "BOM and Gerber parsed in bounded packaged child processes"
            entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
            committed = []
            def work():
                entered.set()
                release.wait(5)
                try:
                    checkpoint()
                    committed.append(True)
                finally:
                    stopped.set()
            ui.tasks.submit("audit-cancel", work, lambda _: None, lambda _: None)
            assert entered.wait(3)
            ui.tasks.close()
            release.set()
            assert stopped.wait(3) and not committed
            result["cases"]["F10"] = "running task cancelled on close before commit"
            assert not errors
            result["callback_errors"] = errors
    finally:
        if ui:
            ui._finish_close()
        else:
            root.destroy()
    return result
