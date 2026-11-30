"""Actual white MPA comparison/measurement screenshots using synthetic files only."""
import json
from pathlib import Path
import sys
import time
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from PIL import Image
from src.application.hole_process_diagnostic import check_hole_process
from src.ui.dfm_dialog import DFMDialog
from tools.capture_gerber_ui import capture


def main():
    out=Path("output/r19_validation/gui_final").resolve();out.mkdir(parents=True,exist_ok=True)
    acceptance=check_hole_process(out/"synthetic.json")
    folder=out/"synthetic_films"
    root=tk.Tk();root.withdraw();errors=[]
    root.report_callback_exception=lambda *info:errors.append(str(info[1]))
    def wait(condition):
        end=time.monotonic()+30
        while time.monotonic()<end:
            root.update()
            if condition():return
            time.sleep(.01)
        raise TimeoutError("R19 UI timed out")
    def snap(name):
        root.update_idletasks()
        file=out/(name+".bmp");capture(root,file)
        with Image.open(file) as image:image.save(file.with_suffix(".png"))
        file.unlink()
    with patch("src.ui.prefs.load_prefs",return_value={}),patch("src.ui.prefs.save_prefs"):
        ui=DFMDialog(root,standalone=True)
        try:
            root.geometry("1440x900+10+10");root.deiconify();root.update()
            snap("white_original_layout")
            ui._load_gerber_source(str(folder));wait(lambda:not ui.tasks.pending)
            ui.entries["layer_count"].set("4");ui.params.copper_um.set("35")
            ui._run();wait(lambda:not ui.tasks.pending)
            assert ui.last_result and not ui.last_result["releasable"]
            ui.results.result_filter.set("不符合 / 待复核");root.update()
            snap("original_noncompliance")
            ui.results.nb.select(ui.results.hole_tab);root.update()
            snap("hole_extraction_inner_copper")
            ui._open_viewer("gerber",analysis=True)
            wait(lambda:not ui.tasks.pending and ui.viewer._photo is not None)
            snap("manufacturing_view")
            assert not errors,errors
            (out/"observations.json").write_text(json.dumps(dict(classic=True,white=True,synthetic=True,
                real_board_tested=False,measurements=ui.last_result["hole_measurements"],
                error_count=ui.last_result["error_count"],releasable=ui.last_result["releasable"],errors=errors,
                acceptance=acceptance["valid"]),ensure_ascii=False,indent=2),encoding="utf-8")
            print(out)
        finally:ui._finish_close()


if __name__=="__main__":main()
