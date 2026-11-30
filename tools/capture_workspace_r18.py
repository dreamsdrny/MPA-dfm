"""Capture actual Tk pages + synthetic interaction GIF. No customer/CAD inputs."""
import argparse
import json
from pathlib import Path
import sys
import time
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from src.ui.dfm_dialog import DFMDialog
from tools.capture_gerber_ui import capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("output/r18_ui/demo"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    root.withdraw()
    frames = []
    observations = []
    errors = []
    root.report_callback_exception = lambda *info: errors.append(str(info[1]))

    def settle(condition=lambda: True):
        deadline = time.monotonic()+15
        earliest = time.monotonic()+.4
        while time.monotonic() < deadline:
            root.update()
            if time.monotonic() >= earliest and condition():
                return
            time.sleep(.01)
        raise TimeoutError("workspace did not settle")

    def snap(name):
        bmp = args.output/(name+".bmp")
        capture(root, bmp)
        with Image.open(bmp) as image:
            rgb = image.convert("RGB")
            rgb.save(args.output/(name+".png"))
            frames.append(rgb.copy())
        bmp.unlink()  # owned intermediate only

    with patch("src.ui.prefs.load_prefs", return_value={"ui_layout": "sidebar"}), patch("src.ui.prefs.save_prefs"):
        ui = DFMDialog(root, standalone=True)
        try:
            root.geometry("1440x900+10+10");root.deiconify()
            for key in ("sources", "home", "checks", "issues", "smt", "report"):
                ui.workbench.navigate(key);settle();snap(key)
            ui._show_layout_demo()
            settle(lambda: ui.viewer._photo is not None and ui.viewer._photo.width() == ui.viewer.canvas.winfo_width())
            snap("board_demo")
            ui.viewer.step_issue(1);settle();snap("board_issue")
            ui.viewer.set_layer_mode("copper");settle();snap("board_copper")
            ui.viewer.set_layer_mode("all");ui.viewer.fit();settle();snap("board_fit")
            observations.append(dict(size=[root.winfo_width(),root.winfo_height()],
                canvas=[ui.viewer.canvas.winfo_width(),ui.viewer.canvas.winfo_height()],
                photo=[ui.viewer._photo.width(),ui.viewer._photo.height()],
                queue_maxsize=ui.viewer._requests.maxsize, real_board=False, analysis_result=ui.last_result))
            frames[0].save(args.output/"workspace_demo.gif", save_all=True, append_images=frames[1:],
                           duration=1600, loop=0, optimize=False)
            for width, height in ((960, 640),):
                root.geometry(f"{width}x{height}");ui.viewer.fit()
                settle(lambda: ui.viewer._photo.width() == ui.viewer.canvas.winfo_width())
                snap(f"board_{width}x{height}")
            ui.color_mode.set("Light");ui._apply_color_mode();settle();snap("board_light")
            assert not errors, errors
            (args.output/"observations.json").write_text(json.dumps(observations, ensure_ascii=False, indent=2), encoding="utf-8")
            print(args.output.resolve())
        finally:
            ui._finish_close()


if __name__ == "__main__":
    main()
