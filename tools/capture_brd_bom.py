"""Capture our five-section UI with explicitly synthetic BRD/BOM check results."""
import json
from pathlib import Path
import sys
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from PIL import Image
    from src.application.brd_bom_diagnostic import check_brd_bom
    from src.application.smt_bom import inspect_bom, compare_bom
    from src.gerber_analysis import analyze_gerbers, attach_gerber_result
    from src.dfm_engine import analyze_design
    from src.ui.dfm_dialog import DFMDialog
    from tools.capture_gerber_ui import capture
    out = Path("output/brd_bom_coverage/screens").resolve()
    out.mkdir(parents=True, exist_ok=True)
    diagnostic = check_brd_bom(out / "diagnostic.json")
    example = Path(diagnostic["example_directory"])
    bundle = analyze_gerbers(example / "films", board_type="flex", layer_count=2)
    result = attach_gerber_result(analyze_design({}, board_type="flex"), bundle)
    # There is deliberately no real BRD parse here. Show the truthful no-BRD
    # reconciliation view rather than implying the synthetic file is a CAD board.
    result["bom_analysis"] = compare_bom(inspect_bom(example / "bom.csv"), {})
    errors = []
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda *a: errors.append(str(a[1]))
    ui = None
    try:
        with patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"):
            ui = DFMDialog(root, standalone=True, auto_process_brd=False)
            root.geometry("1440x900+0+0")
            root.deiconify()
            ui.last_result = result
            ui.results.render_capability(result)
            ui._refresh_bom_results()
            ui.workbench.navigate("issues")
            def snap(name):
                for _ in range(8):
                    root.update_idletasks()
                    root.update()
                bmp = out / (name+".bmp")
                capture(root, bmp)
                with Image.open(bmp) as image:
                    image.convert("RGB").save(bmp.with_suffix(".png"))
                bmp.unlink()
            ui.results.nb.select(ui.bom_results_tab)
            snap("bom_current_brd_required")
            geometry_tab = ui.results.geometry_tree
            # Select the notebook child containing the geometry evidence tree.
            for tab in ui.results.nb.tabs():
                parent = geometry_tab
                while parent is not None:
                    if str(parent) == tab:
                        ui.results.nb.select(tab)
                        break
                    parent = getattr(parent, "master", None)
            snap("manufacturing_evidence")
            root.geometry("960x640")
            snap("manufacturing_evidence_960")
            assert not errors, errors
            observations = dict(synthetic=True, real_board_tested=False, callback_errors=errors,
                bom_total=result["bom_analysis"]["total"], brd_total=0, matched=0,
                inspection_rows=len(result["inspection_states"]),
                geometry_rows=len(ui.results.geometry_tree.get_children()), releasable=result["releasable"])
            (out / "observations.json").write_text(json.dumps(observations, ensure_ascii=False, indent=2), encoding="utf-8")
            (out / "index.html").write_text('<meta charset="utf-8"><h1>合成数据界面验证（非客户板验收）</h1>'+
                ''.join(f'<h2>{name}</h2><img style="max-width:100%" src="{name}.png">' for name in
                    ("bom_current_brd_required", "manufacturing_evidence", "manufacturing_evidence_960")), encoding="utf-8")
            print(json.dumps(observations, ensure_ascii=False))
    finally:
        if ui:
            ui._finish_close()
        else:
            root.destroy()


if __name__ == "__main__":
    main()
