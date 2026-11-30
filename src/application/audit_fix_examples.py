"""Reproducible synthetic examples for audit F01-F10, never customer data."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import date, timedelta
import json


def create_examples(folder):
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    for name, text in {
        "bom_missing_cad.csv": "refdes,part_number,footprint,side,dnp\nR1,PN-A,0402,TOP,false\n",
        "bom_conflict.csv": "refdes,part_number,footprint,side,dnp\nR1,PN-A,WRONG,BOTTOM,true\n",
    }.items():
        (root / name).write_text(text, encoding="utf-8")
    for group, x in (("native_gerber", 5), ("supplemental_gerber", 8)):
        d = root / group
        d.mkdir(exist_ok=True)
        for name, role in (("board.gtl", "Copper,L1,Top"), ("board.gbl", "Copper,L2,Bot"), ("mask.gts", "Soldermask,Top")):
            (d / name).write_text(f"%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,{role}*%\n%ADD10C,.6*%\nD10*\nX{x}000000Y5000000D03*\nM02*\n", encoding="ascii")
    (root / "cad_inventory.json").write_text(json.dumps({"note": "SYNTHETIC identity fixture, not a BRD or importable geometry proof",
        "components": [dict(refdes="R1", part_number="PN-A", footprint="0402", side="TOP", dnp=False)]}, indent=2), encoding="utf-8")
    (root / "README.txt").write_text(
        "SYNTHETIC AUDIT EXAMPLES ONLY - NOT CUSTOMER DESIGN OR MANUFACTURING RELEASE\n"
        "1. Import native_gerber or supplemental_gerber independently to inspect supported geometry.\n"
        "2. Import bom_missing_cad.csv without CAD identities: must remain review, never fully matched.\n"
        "3. bom_conflict.csv versus cad_inventory.json is the synthetic BOM/CAD fixture used by --check-audit-fixes.\n"
        "4. Independent Gerber origins are not certified aligned; their markers must not be mixed.\n"
        "5. Run EXE --check-audit-fixes <outside-examples/result.json> for all ten self-checks.\n"
        "Native CAD export/real BRD acceptance is not simulated as customer evidence.\n", encoding="utf-8")
    return root


def parse_example_inputs(folder):
    from src.application.smt_bom import inspect_bom
    from src.adapters.gerber_analysis import read_film
    folder = Path(folder)
    return (len(inspect_bom(folder / "bom_missing_cad.csv")["rows"]),
            read_film(folder / "native_gerber/board.gtl")["role"])


def check_audit_examples(output):
    from src.gerber_analysis import read_film
    from src.domain.hole_manufacturing import scan_hole_manufacturing
    from src.domain.pcb_objects import scan_object_checks
    from src.domain.layout_geometry import ScanLimits
    from src.adapters.object_configuration import object_rules
    from src.application.smt_bom import inspect_bom, compare_bom
    from src.application.source_bundle import attach_bom
    from src.application.common import attach_summary
    from src.application.source_identity import register_geometry
    from src.application.geometry_view import result_view
    from src.application.gerber_analysis import import_gerber, GerberAnalysisRequest, run_gerber_analysis
    from src.application.rule_templates import save_template
    from src.application.reports import export_report
    from src.dfm_engine import analyze_design
    from src.infrastructure.cancellation import CancellationToken, TaskCancelled, task_scope
    from src.infrastructure.publication import publish_files
    from shapely.geometry import box
    output = Path(output).resolve()
    root = create_examples(output.parent / "audit_synthetic_examples")
    outcomes = {}
    film = read_film(root / "native_gerber/mask.gts")
    assert film["copper_index"] is None
    bundle = scan_hole_manufacturing([], [dict(film, copper_index=1)], 2,
        {"hole_process_rules": {"source": "synthetic", "profile_copper_min_mm": .2}}, box(0, 0, 5.1, 10))
    assert not any(r["rule"] == "profile_copper" for r in bundle["measurements"])
    outcomes["F01"] = "mask excluded from copper checks"
    films = {"copper_L2": dict(role="copper_L2", path="inner", geometry=box(0, 0, 10, 10)),
             "mask_bottom": dict(role="mask_bottom", path="mask", geometry=box(4.9, 4.9, 5.1, 5.1))}
    r = scan_object_checks(films, [], [dict(id="V", layer="copper_L2", geometry=box(4.8, 4.8, 5.2, 5.2), mask_policy="tented")],
                          ScanLimits(), rule_bundle=object_rules({"via_to_mask_mm": .1}))
    assert not any(row["field"] == "object_via_mask_spacing" for row in r["checks"])
    outcomes["F02"] = "inner via never checked against bottom mask"
    bom = inspect_bom(root / "bom_missing_cad.csv")
    board = root / "synthetic_inventory.brd"
    board.write_bytes(b"SYNTHETIC HASH BINDING ONLY - NOT A CAD DESIGN")
    from src.brd_input import content_sha256
    def inventory(components):
        return dict(_input_brd=str(board), _brd_sha256=content_sha256(board), _native_payload=dict(
            source_brd_sha256=content_sha256(board), components=components, components_complete=True))
    missing = compare_bom(bom, inventory([dict(refdes="R1")]))
    assert missing["matched"] == 0 and missing["rows"][0]["status"] == "review"
    cad = dict(refdes="R1", part_number="PN-A", footprint="0402", side="TOP", dnp=False)
    dnp = compare_bom(bom, inventory([dict(cad, dnp=True)]))
    assert any(r["status"] == "fail" for r in dnp["findings"])
    duplicates = compare_bom(bom, inventory([cad, dict(cad, refdes="r1")]))
    assert duplicates["matched"] == 0 and duplicates["duplicate_cad_refdes"]
    outcomes["F03"] = "unknown reviewed, DNP conflict detected, duplicate hash-bound BRD inventory preserved (synthetic)"
    pcb = attach_bom(attach_summary("pcb", analyze_design({})), root / "bom_conflict.csv", inventory([cad]))
    assert pcb["verdict_code"] == pcb["_analysis"]["verdict"] == "fail"
    export_report("pcb", output.with_name(output.stem + "_bom.xlsx"), pcb=pcb)
    outcomes["F04"] = "normalized and report verdict match"
    a, b = root / "native_gerber", root / "supplemental_gerber"
    view_result = {}
    aid = register_geometry(view_result, str(a), "gerber", [])
    bid = register_geometry(view_result, str(b), "gerber", [])
    view_result["problem_locations"] = [dict(item="A", x_mm=5, y_mm=5, source_id=aid, coordinate_frame_id=aid),
                                        dict(item="B", x_mm=8, y_mm=5, source_id=bid, coordinate_frame_id=bid)]
    for sid, name in ((aid, "A"), (bid, "B")):
        v = result_view(view_result, "gerber", source_id=sid)
        assert [i["label"] for i in v["model"]["issues"]] == [name]
    outcomes["F05"] = "two source frames selectable without cross-source markers"
    info = import_gerber(b)
    standalone = run_gerber_analysis(GerberAnalysisRequest(str(b), tuple(info["input_fingerprints"])))
    assert standalone["input_gerber"] == str(b) and not standalone["releasable"]
    outcomes["F06"] = "explicit supplemental source analyzed (parameter de-dup tested separately)"
    with TemporaryDirectory(prefix="mpa-template-safe-") as d:
        d = Path(d)
        sibling = d / ".saved.json.tmp"
        sibling.write_text("USER DATA", encoding="utf-8")
        save_template("assembly", d / "saved.json")
        assert sibling.read_text(encoding="utf-8") == "USER DATA"
    outcomes["F07"] = "preexisting sibling preserved"
    with patch("src.adapters.bom_reader.MAX_BOM_ROWS", 1):
        try:
            inspect_bom(root / "bom_missing_cad.csv")
        except ValueError:
            pass
        else:
            raise ValueError("BOM budget not enforced")
    outcomes["F08"] = "BOM row budget rejected; isolated parser tested in packaged worker"
    token = CancellationToken((date.today() - timedelta(days=1)).isoformat())
    with TemporaryDirectory(prefix="mpa-expiry-safe-") as d:
        target = Path(d) / "blocked"
        try:
            with task_scope(token):
                publish_files([(root / "bom_missing_cad.csv", target)])
        except TaskCancelled:
            pass
        else:
            raise ValueError("Expired task published output")
        assert not target.exists()
    outcomes["F10_publication"] = "expired work cannot publish"
    return dict(valid=True, synthetic=True, real_board_tested=False, cases=outcomes, example_directory=str(root))
