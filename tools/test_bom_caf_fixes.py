"""No-IPN/library-name false positives and constraint-vs-CAF evidence regressions."""
from copy import deepcopy

import pytest

from src.domain.bom_association import associate_material, material_identifier
from src.domain.brd_bom_rules import compare_brd_bom
from src.domain.capability_inspection import evaluate_capabilities
from src.dfm_engine import analyze_design, load_capability


def comparison(rows, components):
    return compare_brd_bom(dict(rows=rows, input_fingerprints=[dict(path="synthetic-bom", sha256="synthetic")]),
        dict(components=components), inventory_complete=True)


@pytest.mark.parametrize("marker", ["不需要IPN", "无需 IPN", "N/A", "NA", "--", "TBD", ""])
def test_placeholder_never_groups_different_devices_or_confirms_identity(marker):
    rows = [dict(refdes="LD1", part_number=marker, footprint="VCSEL_12_INDEPENDENT_2LIST"),
            dict(refdes="MH1", part_number=marker, footprint="MH-TC350_700PS10-8VIA")]
    result = comparison(rows, rows)
    assert not any("多封装" in r["rule"] for r in result["findings"])
    assert len(result["association_graph"]["materials"]) == 2
    assert all(r["verification"]["material"] == "unverified" for r in result["rows"])
    assert result["rows"][0]["brd_records"][0]["part_number"] == marker


def test_true_identifiers_preserve_punctuation_and_conflicts():
    assert material_identifier("P-1") != material_identifier("P1")
    link = associate_material(dict(part_number="P1", footprint="VCSEL_A"),
        dict(part_number="P2", footprint="VCSEL_B"))
    assert link["field_states"]["part_number"] == "conflict"
    assert link["field_states"]["footprint"] == "conflict"
    assert len(link["conflicts"]) == 2
    # No VCSEL-prefix whitelist may hide a real per-instance contradiction.
    result = comparison([dict(refdes="LD1", footprint="VCSEL_A")],
        [dict(refdes="LD1", footprint="VCSEL_B")])
    assert any(r["status"] == "fail" for r in result["findings"])


def test_same_real_ipn_package_names_are_review_not_proven_incompatibility():
    rows = [dict(refdes="LD1", part_number="P1", footprint="VCSEL_MODEL_A"),
            dict(refdes="LD2", part_number="P1", footprint="VCSEL_MODEL_B")]
    result = comparison(rows, rows)
    names = [r for r in result["findings"] if "多封装" in r["rule"]]
    assert len(names) == 2 and all(r["status"] == "review" for r in names)
    assert not any(r["status"] == "fail" for r in result["findings"])
    assert all(r["physical_model"]["compatibility"] == "unverified" for r in result["rows"])


@pytest.mark.parametrize("level", ["standard", "automotive", "extreme"])
@pytest.mark.parametrize("constraint", [.01, .2032, 1.0])
def test_caf_never_treats_constraint_as_measurement(level, constraint):
    cap = load_capability(level=level)
    path = "material/caf_spacing"
    assert cap["inspection_rules"][path]["design_fields"] == {}
    # Defend against old/external supplier mappings as well as current YAML.
    cap["inspection_rules"][path]["design_fields"] = dict(value="pth_to_pth_spacing")
    row = next(r for r in evaluate_capabilities(cap, dict(pth_to_pth_spacing=constraint))
        if r["capability_path"] == path)
    assert row["design"] is None and row["measurements"] == {}
    assert row["status"] == "info" and row["coverage_state"] == "缺数据"
    assert "约束不是孔壁实测" in row["message"]


def native_pair(gap, partial=False):
    holes = [dict(id="a", x_mm=0., y_mm=0., drill_mm=.3, net="A", plated=True,
                  start_layer="TOP", end_layer="BOTTOM"),
             dict(id="b", x_mm=.3+gap, y_mm=0., drill_mm=.3, net="B", plated=True,
                  start_layer="TOP", end_layer="BOTTOM")]
    if partial:
        holes.append(dict(id="unknown", x_mm=3., y_mm=3., drill_mm=.3))
    return dict(source_brd="synthetic.brd", source_brd_sha256="hash",
        updates=dict(layers=["TOP", "BOTTOM"]), objects=dict(holes=holes, complete=dict(pads=True)))


@pytest.mark.parametrize("gap,level,expected", [(.363536, "standard", "info"),
    (.2, "standard", "warn_limit"), (.363536, "automotive", "warn_limit")])
def test_caf_actual_native_geometry_uses_own_limit_and_keeps_partial_scope(gap, level, expected):
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.domain.inspection_state import reconcile_inspections
    native = native_pair(gap, partial=True)
    before = deepcopy(native)
    result = analyze_design(dict(pth_to_pth_spacing=.2032), capability_level=level)
    result.update(input_brd_sha256="hash", input_brd="synthetic.brd")
    attach_native_hole_spacing(result, native, {})
    reconcile_inspections(result)
    row = next(r for r in result["items"] if r.get("capability_path") == "material/caf_spacing")
    assert row["measured"] == pytest.approx(gap)
    assert row["status"] == expected and row["coverage_state"] == "部分检查"
    assert row["measurement_basis"] == "round_hole_wall"
    assert not row["full_board_complete"] and not result["releasable"]
    assert "可靠性仍需核查" in row["message"]
    assert native == before
    snapshot = deepcopy(result["capability_coverage"])
    reconcile_inspections(result)
    assert result["capability_coverage"] == snapshot


def test_missing_native_data_never_closes_caf_or_accepts_wrong_board():
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    native = native_pair(.4)
    native["objects"]["holes"] = []
    result = analyze_design(dict(pth_to_pth_spacing=.2032))
    attach_native_hole_spacing(result, native, {})
    row = next(r for r in result["items"] if r.get("capability_path") == "material/caf_spacing")
    assert row["design"] is None and row["status"] == "info"
    result["input_brd_sha256"] = "another-board"
    with pytest.raises(ValueError, match="哈希不一致"):
        attach_native_hole_spacing(result, native, {})


def test_joint_ledger_has_real_caf_path_not_rule_metadata():
    from src.domain.pcb_capability_evidence import capability_specs
    from src.application.pcb_joint_analysis import capability_ledger
    cap = load_capability()
    specs = capability_specs(cap)
    assert "material/caf_spacing" in specs
    assert not any(p.startswith("inspection_rules/") for p in specs)
    result = analyze_design(dict(pth_to_pth_spacing=.2032))
    ledger = capability_ledger(result, dict(status="partial"), cap)
    caf = [r for r in ledger["rows"] if "material/caf_spacing" in r["capability_paths"]]
    assert len(caf) == 1 and caf[0]["measured"] is None and not caf[0]["complete"]


def test_bom_caf_source_and_frozen_diagnostic(tmp_path):
    from src.application.bom_caf_diagnostic import check_bom_caf
    result = check_bom_caf(output_dir=tmp_path)
    assert result["valid"] and all(result["checks"].values())
