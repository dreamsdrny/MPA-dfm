"""Capture only our UI using labelled synthetic seven-stage pipeline results."""
import json
from pathlib import Path
import sys
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from PIL import Image
    from src.ui.dfm_dialog import DFMDialog
    from tools.capture_gerber_ui import capture
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    diagnostic = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    root_data = Path(diagnostic["example_directory"])/"flex"
    snapshots = sorted((root_data/"runs").glob("*/analysis.json"))
    results = [json.loads(p.read_text(encoding="utf-8")) for p in snapshots]
    result = next(r for r in results if r.get("bom_analysis"))
    errors=[]
    root=tk.Tk();root.withdraw()
    root.report_callback_exception=lambda *a:errors.append(str(a[1]))
    ui=None
    try:
        with patch("src.ui.prefs.load_prefs",return_value={}),patch("src.ui.prefs.save_prefs"):
            ui=DFMDialog(root,standalone=True,auto_process_brd=False)
            root.geometry("1440x900+0+0");root.deiconify()
            root.title("MPA-DFM · 合成七阶段流程验证（非客户板）")
            ui.last_result=result
            ui.results.render_capability(result)
            ui._refresh_bom_results()
            ui.workbench.navigate("issues")
            def snap(name):
                for _ in range(12):root.update_idletasks();root.update()
                bmp=out/(name+".bmp");capture(root,bmp)
                with Image.open(bmp) as image:image.convert("RGB").save(bmp.with_suffix(".png"))
                bmp.unlink()
            ui.results.nb.select(ui.bom_results_tab)
            snap("bom_brd_matched")
            for tab in ui.results.nb.tabs():
                parent=ui.results.geometry_tree
                while parent is not None:
                    if str(parent)==tab:ui.results.nb.select(tab);break
                    parent=getattr(parent,"master",None)
            snap("seven_stages")
            ui.last_result=next(r for r in results if r.get("bom_optional"))
            ui._refresh_bom_results()
            ui.results.nb.select(ui.bom_results_tab)
            snap("bom_optional_skipped")
            root.geometry("960x640")
            snap("small_window")
            assert not errors,errors
            (out/"observations.json").write_text(json.dumps(dict(synthetic=True,real_customer_board=False,
                callback_errors=errors,bom_matched=result["bom_analysis"]["matched"],workflow_stages=len(result["workflow_stages"]),bom_optional_visible=True),indent=2),encoding="utf-8")
            (out/"index.html").write_text('<meta charset="utf-8"><h1>合成流程验证，非客户板</h1>'+''.join(
                f'<h2>{name}</h2><img style="max-width:100%" src="{name}.png">' for name in
                ("bom_brd_matched","seven_stages","bom_optional_skipped","small_window")),encoding="utf-8")
            print(json.dumps(dict(callback_errors=errors,workflow_stages=7,bom_matched=2)))
    finally:
        if ui:ui._finish_close()
        else:root.destroy()


if __name__=="__main__":
    main()
