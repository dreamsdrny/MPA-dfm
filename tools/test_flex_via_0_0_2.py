"""0.0.2: missing copper is a coverage gap, not a malformed via identity."""
from copy import deepcopy
from unittest.mock import patch

import pytest

from src.adapters.extracta_objects import pcb_geometry_options
from src.dfm_engine import analyze_design
from src.gerber_analysis import analyze_gerbers, attach_gerber_result
from src.manufacturing_pipeline import analyze_brd_manufacturing
from src.workbench_report import export_report
from tools.test_manufacturing_pipeline import native_fixture, fake_run, fake_gerber
from tools.test_pcb_geometry_checks import region, rectangle


def via_options():
    return dict(via_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
        complete=True, vias=[dict(id="V1", layer=1, net="GND", mask_policy="tented",
            outline=rectangle(4.8, 4.8, 5.2, 5.2), hole_outline=rectangle(4.9, 4.9, 5.1, 5.1))]))


@pytest.mark.parametrize("board_type", ["flex", "rigid"])
@pytest.mark.parametrize("available_layer", [None, 2])
def test_valid_via_with_missing_copper_does_not_abort_or_pass(tmp_path, board_type, available_layer):
    # A mask/outline-only or bottom-only set is readable, but lacks via's L1.
    (tmp_path / "mask.gts").write_text(region(rectangle(0, 0, 10, 10), "Soldermask,Top"))
    if available_layer:
        (tmp_path / "bottom.gbl").write_text(region(rectangle(0, 0, 10, 10), "Copper,L2,Bot"))
    options = via_options()
    original = deepcopy(options)
    bundle = analyze_gerbers(tmp_path, board_type=board_type, layer_count=2, geometry_options=options)
    gap = next(r for r in bundle["geometry_coverage"] if r["rule"] == "via_copper_layer")
    assert gap["status"] == "missing" and gap["missing"] == 1
    assert "V1" in gap["note"] and "L1" in gap["note"]
    assert not any(r["field"].startswith("object_via") for r in bundle["checks"])
    result = attach_gerber_result(analyze_design({}, board_type=board_type), bundle)
    assert not result["releasable"] and result["geometry_requirements"]
    assert options == original
    export_report("pcb", tmp_path.parent / f"missing_{board_type}_{available_layer}.xlsx", pcb=result)


@pytest.mark.parametrize("board_type", ["flex", "rigid"])
def test_available_via_copper_still_checked_and_missing_layer_recorded(tmp_path, board_type):
    (tmp_path / "top.gtl").write_text(region(rectangle(0, 0, 10, 10), "Copper,L1,Top"))
    (tmp_path / "mask.gts").write_text(region(rectangle(4.8, 4.8, 5.2, 5.2), "Soldermask,Top"))
    options = via_options()
    options["object_rules"] = dict(via_to_mask_mm=.1)
    options["via_geometry"]["vias"].append(dict(options["via_geometry"]["vias"][0], id="V2", layer=2))
    bundle = analyze_gerbers(tmp_path, board_type=board_type, layer_count=2, geometry_options=options)
    assert any(r["field"] == "object_via_mask_spacing" and r["status"] == "fail" for r in bundle["checks"])
    gap = next(r for r in bundle["geometry_coverage"] if r["rule"] == "via_copper_layer")
    assert gap["status"] == "partial" and gap["missing"] == gap["checked"] == 1


@pytest.mark.parametrize("change", [dict(id=""), dict(id=123), dict(layer=True), dict(layer="1"), dict(layer=0)])
def test_invalid_via_identity_still_fails_cleanly_even_without_copper(tmp_path, change):
    (tmp_path / "mask.gts").write_text(region(rectangle(0, 0, 10, 10), "Soldermask,Top"))
    options = via_options()
    options["via_geometry"]["vias"][0].update(change)
    with pytest.raises(ValueError, match="过孔"):
        analyze_gerbers(tmp_path, board_type="flex", layer_count=2, geometry_options=options)


@pytest.mark.parametrize("board_type", ["flex", "rigid"])
@pytest.mark.parametrize("artwork", ["unavailable", "missing_via_layer"])
def test_native_nc_fallback_with_extracta_vias_returns_partial_report(tmp_path, board_type, artwork):
    board, editor = native_fixture(tmp_path)
    payload = dict(objects=dict(pads=[dict(object_kind="via", side="TOP", layer_index=1,
        outline=rectangle(4.8, 4.8, 5.2, 5.2), net="GND")], complete=dict(pads=False)))
    options = pcb_geometry_options(payload, 2, aligned=True)
    original = deepcopy(options)
    def export(*args):
        if artwork == "unavailable":
            raise ValueError("synthetic missing Artwork definition")
        bundle = fake_gerber(*args)
        from pathlib import Path
        for path in Path(bundle["directory"]).glob("*.gtl"):
            path.unlink()
        bundle["files"] = [p for p in bundle["files"] if not p.endswith(".gtl")]
        return bundle
    with patch("src.gerber_export.export_brd_gerbers", side_effect=export), \
            patch("src.manufacturing_export._run", side_effect=fake_run), \
            patch("src.manufacturing_export.discover_odb_exporter", return_value=""):
        result = analyze_brd_manufacturing(board, dict(layer_count=2, copper_um=35), board_type=board_type,
            editor_path=str(editor), geometry_options=options, out_dir=str(tmp_path / "out"))
    assert not result["releasable"] and result["geometry_complete"] is False
    assert result["manufacturing_export"]["stages"]["drill"]["status"] == "exported"
    assert result["geometry_requirements"]
    gap = next(r for r in result["geometry_coverage"] if r["rule"] == "via_copper_layer")
    assert gap["status"] == "missing" and gap["missing"] == 1
    if artwork == "unavailable":
        assert not any(r.get("field", "").startswith("object_via") for r in result["problem_locations"])
    assert options == original
    export_report("pcb", tmp_path / "result.xlsx", pcb=result)


@pytest.mark.parametrize("value", [None, "bad", [None], [[0, 0], [1, 1]], [[0, 0], [1, 0], [True, 1]],
                                  [[0, 0], [1, 0], [float("nan"), 1]]])
def test_malformed_via_outline_still_rejected_when_copper_missing(tmp_path, value):
    (tmp_path / "mask.gts").write_text(region(rectangle(0, 0, 10, 10), "Soldermask,Top"))
    options = via_options()
    options["via_geometry"]["vias"][0]["outline"] = value
    with pytest.raises(ValueError, match="过孔"):
        analyze_gerbers(tmp_path, board_type="flex", layer_count=2, geometry_options=options)


def test_duplicate_via_identity_rejected_when_copper_missing(tmp_path):
    (tmp_path / "mask.gts").write_text(region(rectangle(0, 0, 10, 10), "Soldermask,Top"))
    options = via_options()
    options["via_geometry"]["vias"] *= 2
    with pytest.raises(ValueError, match="重复"):
        analyze_gerbers(tmp_path, board_type="flex", layer_count=2, geometry_options=options)


def test_packaging_diagnostic_runs_real_nc_and_partial_gerber_paths(tmp_path):
    from src.application.flex_via_diagnostic import check_flex_vias
    result = check_flex_vias(tmp_path / "diagnostic.json")
    assert result["valid"] and result["inputs_unchanged"]
    assert {r["board_type"] for r in result["cases"]} == {"flex", "rigid"}
    assert len(result["cases"]) == 4
    assert all(not r["releasable"] and r["via_gap"] == "missing" for r in result["cases"])
