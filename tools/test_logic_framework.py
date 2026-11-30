"""Contracts of the incremental BOM/rule/evidence responsibility split."""
from copy import deepcopy
from unittest.mock import Mock, patch

import pytest
from shapely.geometry import GeometryCollection, Point

from src.domain.brd_bom_rules import compare_brd_bom
from src.domain.layout_geometry import ScanBudgetExceeded, ScanLimits
from src.domain.manufacturing_evidence import ManufacturingEvidence
from tools.brd_bom_fixtures import bound_design


def bom_doc():
    return dict(rows=[dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False, dnp_explicit=True)],
                warnings=[], input_fingerprints=[dict(path="not-opened.csv", sha256="synthetic")])


def component():
    return dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False)


def test_pure_brd_comparison_neither_reads_files_nor_mutates_inputs():
    bom = bom_doc()
    native = dict(components=[component()], objects=dict(properties=[dict(refdes="R1", part_number="A")]))
    originals = deepcopy((bom, native))
    with patch("builtins.open", side_effect=AssertionError("Domain must not open files")):
        result = compare_brd_bom(bom, native, inventory_complete=True)
    assert result["matched"] == 1
    assert (bom, native) == originals
    result["rows"][0]["brd_records"][0]["footprint"] = "CHANGED"
    assert (bom, native) == originals


@pytest.mark.parametrize("complete", [True, False])
def test_application_wraps_the_same_pure_comparison_after_brd_binding(tmp_path, complete):
    from src.application.smt_bom import _brd_inventory, compare_bom
    design = bound_design(tmp_path, [component()], components_complete=complete)
    native, sources, accepted, reason = _brd_inventory(design)
    expected = compare_brd_bom(bom_doc(), native, inventory_complete=accepted, inventory_reason=reason,
                               input_brd=design["_input_brd"], brd_sources=sources)
    actual = compare_bom(bom_doc(), design, dict(components=[dict(component(), footprint="IGNORED")]))
    assert actual == expected
    assert actual["brd_total"] == actual["cad_total"] == 1


def test_brd_version_is_reverified_after_domain_comparison(tmp_path):
    from pathlib import Path
    from src.application.smt_bom import compare_bom
    design = bound_design(tmp_path, [component()])
    def compare_then_change(*args, **kwargs):
        result = compare_brd_bom(*args, **kwargs)
        Path(design["_input_brd"]).write_bytes(b"CHANGED DURING COMPARISON")
        return result
    with patch("src.application.smt_bom.compare_brd_bom", side_effect=compare_then_change):
        with pytest.raises(ValueError, match="变化"):
            compare_bom(bom_doc(), design)


def test_duplicate_property_conflicts_remain_review_and_keep_original_records():
    native = dict(components=[component()], objects=dict(properties=[dict(refdes="R1", part_number="B")]))
    result = compare_brd_bom(bom_doc(), native, inventory_complete=True)
    assert result["matched"] == 0 and result["duplicate_brd_refdes"] == ["R1"]
    assert result["rows"][0]["brd_records"][0]["part_number"] == "A"
    assert result["rows"][0]["brd_property_records"][0]["part_number"] == "B"


def test_manufacturing_stages_share_one_collector_and_preserve_execution_order():
    from src.domain import manufacturing_inspections as inspections
    stages = ("_scan_drill_features", "_scan_test_pads", "_scan_mask_and_silkscreen",
              "_scan_coverlay", "_scan_profile", "_scan_document_measurements")
    calls, collectors = [], []
    def stage(name):
        def run(*args):
            calls.append(name)
            collectors.append(args[-1])
        return run
    mocks = {name: stage(name) for name in stages}
    with patch.multiple(inspections, **mocks):
        result = inspections.scan_manufacturing_features({}, [], GeometryCollection(), {}, [], {}, ScanLimits(), Mock())
    assert calls == list(stages)
    assert all(c is collectors[0] for c in collectors)
    assert result == collectors[0].result()
    assert {r["check_key"] for r in result["evidence"]} == {"solder_mask_opening", "silkscreen_clearance"}


@pytest.mark.parametrize("geometry,expected", [(False, "fail"), (True, "warn_limit")])
def test_geometry_tolerance_never_relaxes_a_document_measurement(geometry, expected):
    emit = Mock()
    collector = ManufacturingEvidence(ScanLimits(), emit)
    collector.record("copper", "Synthetic thickness", None, .009, .01, point=Point(2, 3) if geometry else None)
    row = collector.measurements[0]
    assert row["status"] == expected
    assert row["x_mm"] == (2 if geometry else None)
    assert emit.call_count == int(geometry)


def test_missing_rule_is_available_evidence_but_not_inspected_or_positioned():
    emit = Mock()
    collector = ManufacturingEvidence(ScanLimits(), emit)
    collector.record("unknown_rule", "Synthetic sample", None, .1, None, complete=True)
    assert collector.measurements[0]["status"] == "review"
    assert collector.evidence[0]["available"]
    assert not collector.evidence[0]["inspected"] and not collector.evidence[0]["complete"]
    emit.assert_not_called()


def test_manufacturing_measurements_and_evidence_remain_bounded():
    collector = ManufacturingEvidence(ScanLimits(max_findings=1), Mock())
    collector.record("sample", "sample", None, 1, 2)
    with pytest.raises(ScanBudgetExceeded, match="量测记录"):
        collector.record("sample2", "sample2", None, 1, 2)
    collector.absent("missing", "missing", "explicit source required")
    with pytest.raises(ScanBudgetExceeded, match="证据数量"):
        collector.absent("missing2", "missing2", "explicit source required")
