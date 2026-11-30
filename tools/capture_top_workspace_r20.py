"""Capture the actual five-section white GUI; synthetic process data only."""
import json
import argparse
from pathlib import Path
import sys
import time
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from src.application.hole_process_diagnostic import check_hole_process
from src.ui.dfm_dialog import DFMDialog
from tools.capture_gerber_ui import capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("output/r20_ui/final"))
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    source_output = out/"synthetic.json"
    if not (out/"synthetic_report.xlsx").exists():
        check_hole_process(source_output)
    root = tk.Tk(); root.withdraw()
    errors = []
    root.report_callback_exception = lambda *info: errors.append(str(info[1]))
    frames = []

    def wait(condition=lambda: True):
        deadline, earliest = time.monotonic()+30, time.monotonic()+.25
        while time.monotonic() < deadline:
            root.update()
            if time.monotonic() >= earliest and condition():
                return
            time.sleep(.01)
        raise TimeoutError("R20 GUI did not settle")

    def snap(name):
        bmp = out/(name+".bmp")
        capture(root, bmp)
        with Image.open(bmp) as image:
            image.convert("RGB").save(bmp.with_suffix(".png"))
            frames.append(image.convert("RGB").copy())
        bmp.unlink()

    with patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"):
        ui = DFMDialog(root, standalone=True)
        try:
            root.geometry("1440x900+10+10"); root.deiconify(); wait()
            snap("sources")
            ui._load_gerber_source(str(out/"synthetic_films")); wait(lambda: not ui.tasks.pending)
            ui.entries["layer_count"].set("4"); ui.params.copper_um.set("35")
            ui.execution_scope.set("仅 PCB")
            ui.run_button.invoke(); wait(lambda: not ui.tasks.pending)
            assert ui.last_result and not ui.last_result["releasable"]
            ui.workbench.navigate("checks"); wait(); snap("checks")
            ui.workbench.navigate("issues"); wait(); snap("issues")
            ui.results.nb.select(ui.results.hole_tab); wait(); snap("hole_measurements")
            ui._open_viewer("gerber", analysis=True)
            wait(lambda: not ui.tasks.pending and ui.viewer._photo is not None)
            snap("board")
            ui.workbench.navigate("report"); wait(); snap("report")
            frames[0].save(out/"navigation.gif", save_all=True, append_images=frames[1:], duration=1700, loop=0)
            ui.workbench.navigate("sources")
            root.geometry("960x640"); wait(); snap("sources_960")
            for section in ("checks", "issues", "board", "report"):
                ui.workbench.navigate(section); wait(); snap(section+"_960")
            root.geometry("1920x1080+0+0")
            for section in ("sources", "checks"):
                ui.workbench.navigate(section); wait(); snap(section+"_1920")
            assert not errors, errors
            (out/"observations.json").write_text(json.dumps(dict(
                primary_sections=list(ui.workbench.buttons), execution_widgets_visible=1,
                scope=ui.execution_scope.get(), synthetic=True, real_board=False,
                releasable=ui.last_result["releasable"], callback_errors=errors), ensure_ascii=False, indent=2), encoding="utf-8")
            print(out)
        finally:
            ui._finish_close()


if __name__ == "__main__":
    main()
