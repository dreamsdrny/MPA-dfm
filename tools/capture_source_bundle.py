"""Actual GUI screenshots with synthetic ODB++/Gerber/BOM inputs only."""
from pathlib import Path
import sys
import time
import tkinter as tk
from unittest.mock import patch
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from src.application.source_bundle_fixture import create_source_bundle_fixture
from src.ui.dfm_dialog import DFMDialog
from tools.capture_gerber_ui import capture


def main():
    from tempfile import TemporaryDirectory
    out = Path("output/multi_source_embedded/screens").resolve()
    out.mkdir(parents=True, exist_ok=True)
    errors = []
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda *a: errors.append(str(a[1]))
    dialog = None
    frames = []
    try:
        with TemporaryDirectory(prefix="mpa-bom-screens-") as folder, \
                patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"):
            odb, bom, films = create_source_bundle_fixture(folder)
            dialog = DFMDialog(root, standalone=True)
            root.geometry("1440x900+0+0")
            root.deiconify()
            def wait():
                end = time.monotonic() + 40
                earliest = time.monotonic() + .25
                while time.monotonic() < end:
                    root.update()
                    if not dialog.tasks.pending and time.monotonic() > earliest:
                        return
                    time.sleep(.01)
                raise TimeoutError("source bundle screenshot did not settle")
            def snap(name):
                wait()
                bmp = out / (name + ".bmp")
                capture(root, bmp)
                with Image.open(bmp) as image:
                    image.convert("RGB").save(bmp.with_suffix(".png"))
                    frames.append(image.convert("RGB").copy())
                bmp.unlink()
            dialog._load_gerber_source(str(films))
            wait()
            dialog._load_odb_source(str(odb))
            wait()
            with patch("src.ui.smt_panel.filedialog.askopenfilename", return_value=str(bom)):
                dialog.bom_import_button.invoke()
            wait()
            snap("sources_all")
            dialog.execution_scope.set("仅 PCB")
            dialog.run_button.invoke()
            wait()
            assert dialog.last_result["analysis_mode"] == "gerber_odb" and not dialog.last_result["releasable"]
            dialog.workbench.navigate("issues")
            dialog.results.nb.select(dialog.bom_results_tab)
            snap("bom_results")
            root.geometry("960x640")
            snap("bom_results_960")
            assert not errors, errors
            frames[0].save(out/"source_bundle.gif", save_all=True, append_images=frames[1:], duration=1800, loop=0)
            (out/"bundle_observations.json").write_text(json.dumps(dict(synthetic=True, real_board=False,
                callback_errors=errors, analysis_mode=dialog.last_result["analysis_mode"],
                bom_rows=len(dialog.bom_result_tree.get_children()), releasable=False), indent=2), encoding="utf-8")
    finally:
        if dialog:
            dialog._finish_close()
        else:
            root.destroy()


if __name__ == "__main__":
    main()
