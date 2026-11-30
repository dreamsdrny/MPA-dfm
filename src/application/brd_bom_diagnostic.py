"""Executable acceptance of BRD-only BOM and sourced manufacturing checks.

All inputs are synthetic; this validates software contracts, not customer CAD.
"""
import json
from pathlib import Path
from tempfile import mkdtemp


def check_brd_bom(output):
    from src.application.smt_bom import inspect_bom, compare_bom
    from src.application.source_bundle import attach_bom
    from src.application.reports import export_report
    from src.brd_input import content_sha256
    from src.gerber_analysis import analyze_gerbers, attach_gerber_result
    from src.dfm_engine import analyze_design
    parent = Path(output).resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(mkdtemp(prefix="brd_bom_synthetic_", dir=parent))
    board = root / "synthetic.brd"
    board.write_bytes(b"SYNTHETIC HASH BINDING ONLY - NOT A CAD DESIGN")
    bom_path = root / "bom.csv"
    bom_path.write_text("refdes,part_number,footprint,side,dnp\nR1,A,0402,TOP,false\n", encoding="utf-8")
    obj = dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False)
    native = dict(source="synthetic unit inventory, not real extraction", source_brd=str(board),
                  source_brd_sha256=content_sha256(board), components_complete=True, components=[obj])
    design = dict(_input_brd=str(board), _brd_sha256=content_sha256(board), _native_payload=native)
    bom = inspect_bom(bom_path)
    matched = compare_bom(bom, design)
    assert matched["matched"] == 1 and matched["inventory_complete"]
    absent = compare_bom(bom, {}, dict(components=[obj]))
    assert absent["brd_total"] == 0 and absent["matched"] == 0
    partial = compare_bom(bom, dict(design, _native_payload=dict(native, components_complete=False)))
    assert partial["matched"] == 0
    board.write_bytes(b"CHANGED SYNTHETIC VERSION")
    stale = compare_bom(bom, design)
    assert stale["brd_total"] == 0 and stale["matched"] == 0
    board.write_bytes(b"SYNTHETIC HASH BINDING ONLY - NOT A CAD DESIGN")

    films = root / "films"
    films.mkdir(exist_ok=True)
    for name, role, aperture, coords in (
        ("top.gtl", "Copper,L1,Top", "C,1", "X5000000Y5000000D03*"),
        ("bottom.gbl", "Copper,L2,Bot", "C,1", "X5000000Y5000000D03*"),
        ("mask.gts", "Soldermask,Top", "R,.1X.2", "X5000000Y5000000D03*"),
        ("coverlay.gbr", "Coverlay,Top", "R,.4X.4", "X5000000Y5000000D03*"),
        ("silk.gto", "Legend,Top", "R,.3X.3", "X7000000Y5000000D03*\nX7350000Y5000000D03*"),
    ):
        (films / name).write_text("%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,"+role+"*%\n%ADD10"+aperture+"*%\nD10*\n"+coords+"\nM02*\n", encoding="ascii")
    (films / "holes.drl").write_text("M48\nMETRIC\nT01C.3\n%\nT01\nX5.0Y5.0\nM30\n", encoding="ascii")
    options = dict(drills={"holes.drl": dict(plated=True, process="mechanical", start_layer=1, end_layer=2, alignment_confirmed=True)},
        manufacturing_measurements=[dict(capability_path="plug_hole/resin_plug_depth", value=90, unit="percent",
            confirmed=True, source="SYNTHETIC microsection sample", scope="sample V1")])
    (films / "dfm_geometry.json").write_text(json.dumps(options, indent=2), encoding="utf-8")
    bundle = analyze_gerbers(films, board_type="flex", layer_count=2)
    result = attach_bom(attach_gerber_result(analyze_design({}, board_type="flex"), bundle), bom_path, design)
    states = {row["check_key"]: row for row in result["inspection_states"]}
    assert states["min_mech_drill"]["phase"] in ("partial", "checked")
    assert states["min_annular_ring"]["phase"] == "partial"
    for key in ("solder_mask_opening", "silkscreen_clearance", "coverlay_window", "resin_plug_depth_percent"):
        assert states[key]["verdict"] == "fail", (key, states[key])
    assert states["layer_registration"]["phase"] == "unavailable"
    assert not result["releasable"]
    assert all(p.get("item") != "树脂塞孔深度" for p in result.get("problem_locations", []))
    report = root / "inspection_report.xlsx"
    export_report("pcb", report, pcb=result)
    from openpyxl import load_workbook
    wb = load_workbook(report, read_only=True)
    assert {"BOM与BRD器件核对", "制造检查实测", "统一检查状态"} <= set(wb.sheetnames)
    sheets = wb.sheetnames
    wb.close()
    (root / "README.txt").write_text("SYNTHETIC SOFTWARE ACCEPTANCE ONLY. No real BRD parsing, customer design or physical measurements.\n"
        "synthetic.brd only tests file/hash identity; do NOT import it as a valid Cadence design.\n"
        "films contains real parseable synthetic Gerber/NC plus explicitly labelled synthetic measurement values.\n", encoding="utf-8")
    return dict(valid=True, synthetic=True, real_board_tested=False, example_directory=str(root), report=str(report),
        cases=dict(brd_only_match=True, object_inventory_rejected=True, stale_brd_rejected=True, partial_inventory_review=True,
            clean_drill_and_ring_evidence=True, mask_silk_coverlay_defects=True, physical_sample_without_fake_coordinates=True,
            missing_physical_evidence_blocks_release=True), sheets=sheets)
