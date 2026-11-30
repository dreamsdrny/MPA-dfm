"""Capture our actual stackup tab with clearly synthetic Rigid/Flex data."""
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
    from tools.test_flex_stackup import copper, materials
    from src.adapters.stackup_picture import render_stackup_png
    from src.application.reports import export_report
    from src.dfm_engine import analyze_design
    out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
    root=tk.Tk();root.withdraw()
    errors=[];root.report_callback_exception=lambda *a:errors.append(str(a[1]))
    ui=None;cases=[]
    try:
        with patch("src.ui.prefs.load_prefs",return_value={}),patch("src.ui.prefs.save_prefs"):
            ui=DFMDialog(root,standalone=True,auto_process_brd=False)
            root.geometry("1440x900+0+0");root.deiconify()
            root.title("MPA-DFM · 合成叠构显示验证（非客户BRD）")
            ui.params.stackup=copper()
            ui.params.entries["layer_count"].set("2")
            ui.workbench.navigate("issues")
            ui.results.nb.select(1)
            for kind,explicit in (("rigid",True),("flex",False),("flex",True)):
                layers=materials() if kind=="flex" and explicit else [dict(kind="dielectric",after_layer=1,material="FR4",thickness_um=1200,source="SYNTHETIC rigid stack table")] if kind=="rigid" else []
                ui.params.material_stackup=layers
                ui.params.board_type.set(kind)
                ui.params.entries["board_thickness"].set("0.116" if kind=="flex" else "1.6")
                ui.params._refresh_stackup()
                name=kind+("_explicit" if explicit else "_unknown")
                for _ in range(8):root.update_idletasks();root.update()
                bmp=out/(name+".bmp");capture(root,bmp)
                with Image.open(bmp) as image:image.convert("RGB").save(bmp.with_suffix(".png"))
                bmp.unlink()
                thickness=.116 if kind=="flex" else 1.6
                render_stackup_png(copper(),board_type=kind,board_thickness_mm=thickness,material_stackup=layers,path=out/(name+"_report.png"))
                result=analyze_design(dict(layer_count=2,board_thickness=thickness,stackup=copper(),material_stackup=layers),board_type=kind)
                export_report("pcb",out/(name+".xlsx"),pcb=result)
                cases.append(dict(name=name,board_type=ui.results.stackup_view.visual["board_type"],
                    bands=[dict(kind=b["kind"],label=b["label"],thickness_um=b["thickness_um"],scope=b.get("scope")) for b in ui.results.stackup_view.visual["bands"]]))
            root.geometry("960x640")
            for _ in range(8):root.update_idletasks();root.update()
            bmp=out/"flex_960.bmp";capture(root,bmp)
            with Image.open(bmp) as image:image.convert("RGB").save(bmp.with_suffix(".png"))
            bmp.unlink()
            assert not errors,errors
            (out/"observations.json").write_text(json.dumps(dict(synthetic=True,real_board=False,cases=cases,callback_errors=errors),ensure_ascii=False,indent=2),encoding="utf-8")
            (out/"index.html").write_text('<meta charset="utf-8"><h1>硬板/软板合成叠构验证（非客户设计）</h1>'+''.join(
                f'<h2>{name}</h2><img style="max-width:100%" src="{name}.png">' for name in ("rigid_explicit","flex_unknown","flex_explicit","flex_960")),encoding="utf-8")
            print(json.dumps(dict(synthetic=True,cases=len(cases),callback_errors=errors)))
    finally:
        if ui:ui._finish_close()
        else:root.destroy()


if __name__=="__main__":main()
