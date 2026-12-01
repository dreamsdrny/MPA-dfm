"""0.0.3s packaged acceptance: real import + explicit Run + network controls."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch


def check_import_first_network(output):
    import tkinter as tk
    from src.infrastructure.window_capture import capture_owned_window
    from src.application.import_first_fixture import create_import_fixture, network_view_fixture
    from src.application.brd_auto_fixture import simulated_extracta, simulated_artwork
    from src.ui.dfm_dialog import DFMDialog
    from src.ui.net_locate_dialog import open_net_locate

    output = Path(output).resolve()
    checks, errors = {}, []
    root = None
    try:
        with TemporaryDirectory(prefix="mpa-import-first-") as temp:
            folder = Path(temp)
            board, bom = create_import_fixture(folder)
            root = tk.Tk()
            root.withdraw()
            root.report_callback_exception = lambda *args: errors.append(str(args[1]))
            with patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"), \
                    patch("src.application.brd_extraction.prepare_brd_data", side_effect=simulated_extracta) as extract, \
                    patch("src.gerber_export.export_brd_gerbers", side_effect=simulated_artwork) as export, \
                    patch("src.manufacturing_export.discover_editor", return_value=""), \
                    patch("src.manufacturing_export.discover_odb_exporter", return_value=""), \
                    patch("src.ui.dfm_dialog.messagebox.showerror", side_effect=lambda *a, **kw: errors.append(str(a))), \
                    patch("src.ui.dfm_dialog.messagebox.showwarning", side_effect=lambda *a, **kw: errors.append(str(a))), \
                    patch("src.ui.smt_panel.messagebox.showerror", side_effect=lambda *a, **kw: errors.append(str(a))):
                dialog = DFMDialog(root, standalone=True)
                dialog._pcb_output_dir = lambda: str(folder / "out")
                def wait(predicate, timeout=90):
                    deadline = time.monotonic()+timeout
                    while not predicate() and time.monotonic() < deadline and not errors:
                        root.update()
                        time.sleep(.01)
                    root.update()
                    if errors or not predicate():
                        raise ValueError("0.0.3s 验收未完成："+str(errors))
                dialog.brd_path.set(str(board))
                dialog._load_from_brd()
                wait(lambda: not dialog.tasks.pending and not dialog._loading)
                checks["brd_import_is_lightweight"] = bool(dialog.brd_info and dialog.brd_info.get("geometry_deferred"))
                checks["import_does_not_analyze_or_export"] = (not dialog.auto_process_brd and dialog.last_result is None
                    and dialog._brd_auto_job is None and extract.call_count == export.call_count == 0)
                checks["bom_available_before_analysis"] = not dialog.bom_import_button.instate(("disabled",))
                with patch("src.ui.smt_panel.filedialog.askopenfilename", return_value=str(bom)):
                    dialog.bom_import_button.invoke()
                wait(lambda: not dialog.tasks.pending)
                checks["bom_imported_before_run"] = dialog.smt.bom_path.get() == str(bom) and extract.call_count == export.call_count == 0
                dialog.execution_scope.set("仅 PCB")
                dialog.run_button.invoke()
                wait(lambda: not dialog.tasks.pending)
                checks["explicit_run_executes_native_and_bom"] = bool(dialog.last_result and extract.call_count == export.call_count == 1
                    and dialog.last_result.get("bom_analysis", {}).get("total") == 1)
                checks["partial_data_not_released"] = bool(dialog.last_result and not dialog.last_result.get("releasable"))
                dialog.win.deiconify()
                dialog.workbench.navigate("board")
                root.update()
                checks["network_entry_on_layout_toolbar"] = bool(dialog.network_locate_button.winfo_ismapped())
                def capture(window, filename):
                    window.update()
                    capture_owned_window(window.winfo_id()).save(output.with_name(filename))
                capture(dialog.win, "import_first_layout.png")
                inv = network_view_fixture()
                original = deepcopy(inv)
                network = open_net_locate(dialog.win, inventory=inv)
                root.update()
                for w, h in ((1000, 700), (1260, 800)):
                    network.win.geometry(f"{w}x{h}+0+0")
                    root.update()
                    network.win.update_idletasks()
                    wait(lambda: network.selected is not None and network.viewport.width == network.canvas.winfo_width()
                         and network.viewport.height == network.canvas.winfo_height())
                    network.fit_button.invoke()
                    controls = (network.fullscreen_button, network.zoom_in_button, network.zoom_out_button, network.fit_button)
                    checks[f"controls_visible_{w}"] = all(button.winfo_ismapped() and
                        button.winfo_rootx()+button.winfo_width() <= network.win.winfo_rootx()+network.win.winfo_width()
                        for button in controls) and network.canvas.winfo_height() >= 200
                    bounds = network.canvas.coords("net-bounds")
                    checks[f"network_fits_canvas_{w}"] = bool(len(bounds) == 4 and min(bounds) >= 0
                        and max(bounds[0], bounds[2]) <= network.canvas.winfo_width()
                        and max(bounds[1], bounds[3]) <= network.canvas.winfo_height())
                    capture(network.win, f"network_view_{w}.png")
                network.zoom_in_button.invoke()
                checks["zoom_in"] = abs(network.viewport.zoom-1.25) < 1e-8
                network.zoom_out_button.invoke()
                checks["zoom_out"] = abs(network.viewport.zoom-1) < 1e-8
                network.viewport.pan_by(20, 30)
                network.fit_button.invoke()
                checks["fit_resets_zoom_and_pan"] = network.viewport.pan_x == network.viewport.pan_y == 0 and network.viewport.zoom == 1
                network.fullscreen_button.invoke()
                root.update()
                wait(lambda: network.viewport.width == network.canvas.winfo_width()
                     and network.viewport.height == network.canvas.winfo_height())
                checks["fullscreen"] = network._fullscreen and bool(network.win.attributes("-fullscreen"))
                capture(network.win, "network_view_fullscreen.png")
                network._exit_fullscreen()
                checks["escape_restores_window"] = not network._fullscreen
                checks["source_coordinates_unchanged"] = inv == original
                network.detail_tabs.select(network.coordinates_tab)
                root.update()
                checks["coordinates_tab_accessible"] = bool(network.items_tree.get_children())
                capture(network.win, "network_coordinates.png")
                network._close()
                dialog._finish_close()
                root = None
        checks["no_callback_errors"] = not errors
        return dict(valid=all(checks.values()), checks=checks, synthetic_data=True,
                    customer_board_tested=False, native_exporters_simulated=True,
                    screenshot_method="current-process HWND only; no desktop fallback")
    finally:
        if root is not None:
            root.destroy()
