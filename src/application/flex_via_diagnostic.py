"""0.0.2 synthetic regression through the real NC fallback and report pipeline.

Only native file export is simulated; no CAD tool is launched and no customer
board is read. Geometry checks, manufacturing merge and report writer are real.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from unittest.mock import patch


def synthetic_nc_manifest(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    board = root / "synthetic.brd"
    board.write_bytes(b"0.0.2 SYNTHETIC ACCEPTANCE ONLY")
    nc = root / "drill"
    nc.mkdir(exist_ok=True)
    drill = nc / "drill-1-2.drl"
    drill.write_text("M48\nMETRIC\nT02C.3\n"
        ";T02 Holesize 1. = 0.300000 Tolerance = +0/-0 PLATED MM Quantity = 1\n"
        "%\nG90\nT02\nX00500000Y00500000\nM30\n", encoding="ascii")
    (nc / "nc_param.txt").write_text("SYNTHETIC native NC acceptance\n", encoding="ascii")
    digest = hashlib.sha256(board.read_bytes()).hexdigest()
    stages = {}
    for kind in ("gerber", "drill", "route", "odb"):
        stages[kind] = dict(status="exported" if kind == "drill" else "unavailable", source_brd_sha256=digest,
            files=[str(drill)] if kind == "drill" else [], directory=str(nc) if kind == "drill" else "",
            error="" if kind == "drill" else "Synthetic export unavailable; not a successful geometry check")
    manifest = dict(brd=str(board), brd_sha256=digest, source_unchanged=True, directory=str(root), stages=stages,
        artifacts=[dict(path=str(p), sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in (drill, nc / "nc_param.txt")],
        manifest_path=str(root / "manufacturing_manifest.json"))
    Path(manifest["manifest_path"]).write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def check_flex_vias(output):
    from src.adapters.extracta_objects import pcb_geometry_options
    from src.application.manufacturing_workflow import analyze_brd_manufacturing
    from src.application.reports import export_report
    from src.adapters.gerber_analysis import analyze_gerbers
    from src.dfm_engine import analyze_design
    from src.adapters.gerber_analysis import attach_gerber_result
    from openpyxl import load_workbook
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    root = output.parent / (output.stem + "_synthetic")
    root.mkdir(exist_ok=True)
    outline = [[4.8, 4.8], [5.2, 4.8], [5.2, 5.2], [4.8, 5.2]]
    payload = dict(objects=dict(pads=[dict(object_kind="via", side="TOP", layer_index=1,
        outline=outline, net="GND")], complete=dict(pads=False)))
    options = pcb_geometry_options(payload, 2, aligned=True)
    original = deepcopy(options)
    outcomes = []
    for board_type in ("flex", "rigid"):
        manifest = synthetic_nc_manifest(root / board_type)
        with patch("src.application.manufacturing_workflow.export_brd_manufacturing", return_value=manifest):
            result = analyze_brd_manufacturing(manifest["brd"], dict(layer_count=2, copper_um=35),
                board_type=board_type, geometry_options=options, out_dir=str(root / board_type))
        assert result["geometry_executed"] and not result["releasable"]
        assert any(r["rule"] == "drill_tool_diameter" for r in result["geometry_coverage"])
        gap = next(r for r in result["geometry_coverage"] if r["rule"] == "via_copper_layer")
        assert gap["status"] == "missing" and gap["missing"] == 1
        assert not any(r.get("field", "").startswith("object_via") for r in result["problem_locations"])
        report = output.with_name(output.stem + "_" + board_type + ".xlsx")
        export_report("pcb", report, pcb=result)
        wb = load_workbook(report, read_only=True)
        assert "几何覆盖与缺数据" in wb.sheetnames
        wb.close()
        outcomes.append(dict(board_type=board_type, branch="native_nc_without_copper", via_gap=gap["status"],
                             drill_checked=True, releasable=False, report=str(report)))
        # Also exercise the same original crash condition on a partial Gerber
        # set, with alignment true but no copper on the referenced layer.
        films = root / (board_type + "_partial_films")
        films.mkdir(exist_ok=True)
        (films / "mask.gts").write_text("%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,Soldermask,Top*%\n"
            "%ADD10C,1.0*%\nD10*\nX5000000Y5000000D03*\nM02*\n", encoding="ascii")
        bundle = analyze_gerbers(films, board_type=board_type, layer_count=2, geometry_options=options)
        partial = attach_gerber_result(analyze_design({}, board_type=board_type), bundle)
        gap = next(r for r in bundle["geometry_coverage"] if r["rule"] == "via_copper_layer")
        assert gap["status"] == "missing" and "L1" in gap["note"] and not partial["releasable"]
        outcomes.append(dict(board_type=board_type, branch="partial_gerber_missing_via_layer", via_gap="missing", releasable=False))
    assert options == original
    return dict(valid=True, synthetic=True, native_export_simulated=True, real_customer_board_tested=False,
                fix="missing copper layer no longer treated as malformed via id/layer", cases=outcomes,
                inputs_unchanged=True)
