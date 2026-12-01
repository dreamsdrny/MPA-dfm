"""Packaged real-parser + real-Tk acceptance using synthetic fixtures only."""
from pathlib import Path
from tempfile import TemporaryDirectory


def check_auto_parameters(output):
    import tkinter as tk
    from src.application.auto_parameters_fixture import prepare_automatic_fixture
    from src.ui.dfm_dialog import DFMDialog
    from src.ui.net_locate_dialog import open_net_locate

    root = None
    output = Path(output)
    checks = {}
    try:
        with TemporaryDirectory(prefix="mpa-auto-params-") as temp:
            folder = Path(temp)
            result, native, odb = prepare_automatic_fixture(folder)
            checks["x2_network_auto_extracted"] = result["net_inventory"]["nets"][0]["name"] == "AUTO_GND"
            checks["width_auto_computed"] = abs(result["parameter_snapshot"]["fields"]["min_line_width"]["value"] - .12) < 1e-8
            checks["native_network_no_csv"] = native["nets"][0]["name"] == "BRD_AUTO"
            checks["odb_eda_network_auto_extracted"] = odb["nets"][0]["name"] == "ODB_AUTO" and odb["has_geometry"]
            root = tk.Tk()
            root.withdraw()
            dialog = DFMDialog(root, standalone=True, auto_process_brd=False)
            revision = dialog._input_revision
            before = dialog.params.read_design()
            dialog._render_pcb(result, {})
            checks["form_all_rows_visible"] = all(dialog.params._visible(k) for k in dialog.params.entries)
            checks["form_backfilled"] = dialog.params.display_entries["min_line_width"].get() == "0.12"
            checks["unknown_not_fabricated"] = dialog.params.display_entries["resin_plug_depth_percent"].get() == "未获取"
            checks["backfill_does_not_invalidate"] = dialog._input_revision == revision
            checks["observations_not_next_run_input"] = dialog.params.read_design() == before
            network = open_net_locate(dialog.win, inventory=result["net_inventory"])
            root.update_idletasks()
            checks["network_visible"] = "AUTO_GND" in network.tree.get_children()
            def labels(widget):
                values = [str(widget.cget("text"))] if "text" in widget.keys() else []
                return values + [value for child in widget.winfo_children() for value in labels(child)]
            text = labels(network.win)
            checks["legacy_buttons_removed"] = "导入坐标文件" not in text and "生成 SKILL 脚本" not in text
            # Capture only our own windows, not the desktop or customer windows.
            from src.infrastructure.window_capture import capture_owned_window
            dialog.win.deiconify()
            dialog.workbench.navigate("sources")
            dialog.params.sections.select(3)
            root.update()
            def capture(window, name):
                window.update()
                capture_owned_window(window.winfo_id()).save(output.with_name(name))
            network.win.withdraw()
            capture(dialog.win, "automatic_parameters.png")
            network.win.deiconify()
            capture(network.win, "automatic_networks.png")
            network._close()
            dialog._invalidate_results()
            checks["invalidation_clears_observations"] = dialog.params.display_entries["min_line_width"].get() == "未获取"
            dialog._finish_close()
            root = None
        return dict(valid=all(checks.values()), checks=checks, synthetic_data=True,
                    customer_board_tested=False, native_exporters_simulated=False)
    finally:
        if root is not None:
            root.destroy()
