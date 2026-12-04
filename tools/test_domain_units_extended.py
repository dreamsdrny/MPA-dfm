"""Extended unit coverage for pure domain/infrastructure helpers.

These modules carry manufacturing judgement rules but had no direct tests of
their own.  The cases below pin the documented contracts: unknown data stays
unknown, display filters never invent values, and structural errors are raised
instead of silently producing a PASS.
"""
import io
import sys

import pytest

from src.csv_safety import SafeCSVWriter, SafeDictWriter, spreadsheet_cell
from src.domain.bom_rules import reconcile_bom
from src.domain.components import component_summary_line
from src.domain.hole_types import (
    cadence_hole_kind,
    classify_hole,
    is_through_span,
    padstack_kind,
    unverified_hole_inputs,
)
from src.domain.manufacturing_rules import merge_placements, reconcile_layout
from src.domain.stackup import copper_layers, layer_number, match_layer
from src.domain.text import normalize
from src.infrastructure.paths import app_base_dir, default_output_dir, resource_dir
from src.infrastructure.resource_limits import InputBudgetExceeded, read_bounded


# ---------------------------------------------------------------- csv safety
@pytest.mark.parametrize("raw,expected", [
    ("=1+1", "'=1+1"),
    ("+SUM(A1)", "'+SUM(A1)"),
    ("-1", "'-1"),
    ("@cmd", "'@cmd"),
    ("\tabc", "'\tabc"),
    ("\r\nabc", "'\r\nabc"),
    ("   =1+1", "'   =1+1"),
    ("plain", "plain"),
    ("", ""),
])
def test_spreadsheet_cell_quotes_formula_like_values(raw, expected):
    assert spreadsheet_cell(raw) == expected


def test_spreadsheet_cell_preserves_non_string_values():
    assert spreadsheet_cell(12) == 12
    assert spreadsheet_cell(None) is None
    assert spreadsheet_cell(True) is True


def test_safe_csv_writer_sanitizes_rows():
    stream = io.StringIO()
    writer = SafeCSVWriter(stream)
    writer.writerow(["refdes", "=evil"])
    writer.writerows([["R1", "@bad"]])
    assert stream.getvalue().splitlines() == ["refdes,'=evil", "R1,'@bad"]


def test_safe_dict_writer_sanitizes_selected_fields():
    stream = io.StringIO()
    writer = SafeDictWriter(stream, fieldnames=["refdes", "note"])
    writer.writeheader()
    writer.writerow({"refdes": "R1", "note": "=2"})
    writer.writerows([{"refdes": "R2", "note": "ok"}])
    text = stream.getvalue().splitlines()
    assert text[0] == "refdes,note"
    assert text[1] == "R1,'=2"
    assert text[2] == "R2,ok"


# --------------------------------------------------------------------- text
def test_normalize_none_and_fullwidth_and_whitespace():
    assert normalize(None) == ""
    assert normalize("ＡＢＣ") == "abc"
    assert normalize("a b\tc\u3000d") == "abcd"
    assert normalize(123) == "123"


# ------------------------------------------------------------------ stackup
def test_layer_number_recognizes_top_bottom_and_inner_names():
    assert layer_number("TOP") == 1
    assert layer_number("copper_top") == 1
    assert layer_number("BOTTOM", 8) == 8
    assert layer_number("BOT", 8) == 8
    assert layer_number("L3_GND") == 3
    assert layer_number("IN_2") == 2
    assert layer_number("INNER_2") is None  # only L/LAYER/IN prefixes are contractual
    assert layer_number("SILK_TOP") is None
    assert layer_number("", 4) is None


def test_copper_layers_fills_outer_copper_but_never_invents_inner():
    design = {
        "layer_count": 4,
        "stackup": [
            {"index": 1, "name": "TOP", "copper_um": 35},
            {"index": 2, "name": "L2", "copper_um": 18},
            {"index": 3, "name": "L3"},
            {"index": 4, "name": "BOTTOM"},
        ],
    }
    rows = copper_layers(design, outer_copper_um=40)
    assert [row["index"] for row in rows] == [1, 2, 3, 4]
    assert rows[0]["copper_um"] == 35 and rows[0]["outer"] is True
    assert rows[1]["copper_um"] == 18 and rows[1]["outer"] is False
    # inner layer without an explicit value stays unknown
    assert rows[2]["copper_um"] is None and rows[2]["outer"] is False
    assert rows[3]["copper_um"] == 40 and rows[3]["outer"] is True


def test_copper_layers_completes_rows_from_layer_names():
    rows = copper_layers({"layer_count": 2, "layers": ["TOP", "BOTTOM"]}, 35)
    assert [row["name"] for row in rows] == ["TOP", "BOTTOM"]
    assert all(row["copper_um"] == 35 for row in rows)


@pytest.mark.parametrize("design,message", [
    ({"layer_count": 2.5}, "layer_count"),
    ({"layer_count": 2, "stackup": [{"index": 0}]}, "index"),
    ({"layer_count": 2, "stackup": [{"index": 1}, {"index": 1}]}, "index"),
    ({"layer_count": 2, "stackup": [{"index": 3}]}, "layer_count"),
    ({"layer_count": 2, "stackup": ["L1"]}, "stackup"),
])
def test_copper_layers_rejects_structural_errors(design, message):
    with pytest.raises(ValueError, match=message):
        copper_layers(design)


def test_copper_layers_accepts_dict_stackup_and_infers_count():
    design = {"stackup": {"layers": [{"index": 1, "name": "TOP"},
                                     {"index": 2, "name": "BOTTOM"}]}}
    rows = copper_layers(design, 35)
    assert [row["index"] for row in rows] == [1, 2]
    assert [row["copper_um"] for row in rows] == [35, 35]


def test_copper_layers_rejects_fractional_index():
    with pytest.raises(ValueError, match="整数"):
        copper_layers({"layer_count": 2, "stackup": [{"index": 1.5}]})


def test_copper_layers_without_layer_count_uses_stackup_length():
    rows = copper_layers({"stackup": [{"index": 1, "name": "TOP"}]}, 40)
    assert len(rows) == 1 and rows[0]["outer"] is True


def test_match_layer_by_index_or_name():
    rows = copper_layers({"layer_count": 2}, 35)
    # layer_count without names yields the neutral L1/L2 placeholders
    assert match_layer(rows, index=2)["name"] == "L2"
    named = copper_layers({"layer_count": 2, "layers": ["TOP", "BOTTOM"]}, 35)
    assert match_layer(named, index=2)["name"] == "BOTTOM"
    assert match_layer(named, name="top")["index"] == 1
    assert match_layer(named, name="missing") is None


# ---------------------------------------------------------------- components
def test_component_summary_line_handles_missing_and_ok_data():
    assert component_summary_line({}) == "未读取器件信息"
    assert component_summary_line({"ok": False, "reason": "无 Part.xml"}) == "无 Part.xml"
    line = component_summary_line(
        {"ok": True, "count": 5, "by_category": {"电阻": 2, "电容": 2, "连接器": 1}}, limit=2)
    assert "器件 5 个" in line and "电阻 2" in line and "其它 1 类" in line


# --------------------------------------------------------------- hole types
@pytest.mark.parametrize("value,kind", [
    ("Thru Pin", "through"),
    ("THRU_VIA", "through"),
    ("BBVia", "blind"),
    ("Microvia", "blind"),
    ("uVia", "blind"),
    ("something", "unknown"),
    (None, "unknown"),
])
def test_cadence_hole_kind_mapping(value, kind):
    assert cadence_hole_kind(value) == kind


@pytest.mark.parametrize("name,kind", [
    ("THRU_PIN_60", "through"),
    ("BBVIA_1-2", "blind"),
    ("MICROVIA", "blind"),
    ("VIA60", "unknown"),
    ("PAD60X30", "unknown"),
    ("", "unknown"),
])
def test_padstack_kind_is_only_a_hint(name, kind):
    assert padstack_kind(name) == kind


@pytest.mark.parametrize("span,expected", [
    ("TOP to BOTTOM", True),
    ("top TO bottom", True),
    ("L1 to L2", False),
    ("TOP", False),
    (None, False),
])
def test_is_through_span(span, expected):
    assert is_through_span(span) is expected


def test_classify_hole_uses_explicit_attributes_only():
    assert classify_hole(name="BBVIA_1-2")["kind"] == "unknown"
    assert classify_hole(name="BBVIA_1-2", cadence_type="Thru Pin")["kind"] == "through"
    assert classify_hole(cadence_type="BBVia")["kind"] == "blind"
    assert classify_hole(cadence_type="VIA", is_through=False)["kind"] == "blind"
    assert classify_hole(span=(2, 3), layer_count=4)["kind"] == "blind"
    assert classify_hole(span=(1, 4), layer_count=4)["kind"] == "through"


def test_classify_hole_reports_conflicts_and_unresolved_spans():
    conflict = classify_hole(cadence_type="Thru Pin", is_through=False)
    assert conflict["kind"] == "unknown" and "冲突" in conflict["reason"]
    unresolved = classify_hole(span=(1, 9), layer_count=4)
    assert unresolved["kind"] == "unknown" and "需确认" in unresolved["reason"]
    missing = classify_hole()
    assert missing["kind"] == "unknown" and "不证明孔型" in missing["reason"]


def test_classify_hole_prefers_explicit_through_attribute():
    got = classify_hole(cadence_type="VIA", is_through=True)
    assert got["kind"] == "through" and "isThrough" in got["reason"]


def test_classify_hole_rejects_span_without_layer_count_and_contradictory_types():
    unresolved = classify_hole(span=(1, 4))
    assert unresolved["kind"] == "unknown" and "总层数未知" in unresolved["reason"]
    conflict = classify_hole(cadence_type="BBVia", is_through=True, span=(1, 4), layer_count=4)
    assert conflict["kind"] == "unknown" and "冲突" in conflict["reason"]


def test_unverified_hole_inputs_rejects_heuristic_sources_only():
    design = {"min_mech_drill": 0.2, "min_laser_via": 0.1}
    sources = {"min_mech_drill": {"source": "焊盘栈命名推算"},
               "min_laser_via": {"source": "实测孔径"}}
    rejected = unverified_hole_inputs(design, sources)
    assert list(rejected) == ["min_mech_drill"]


# ------------------------------------------------------------------ BOM rules
def test_reconcile_bom_matches_normalized_refdes_and_attributes():
    result = reconcile_bom(
        [{"refdes": "r1", "package": "0603", "value": "10k"}],
        [{"refdes": "R1", "footprint": "0603", "value": "10K"}])
    assert result["status"] == "verified" and result["consistent"] is True
    assert result["summary"]["matched_count"] == 1
    assert result["rows"][0]["status"] == "matched"


def test_reconcile_bom_missing_on_each_side_and_conflicts_are_review():
    brd = [{"refdes": "R1", "package": "0603", "value": "10k"},
           {"refdes": "C1", "package": "0603", "value": "1u"}]
    bom = [{"refdes": "R1", "footprint": "0805", "value": "10k"},
           {"refdes": "C2", "footprint": "0603"}]
    result = reconcile_bom(brd, bom)
    # A BOM-side gap is "incomplete" (a missing row is stronger than a review),
    # while the per-row status still distinguishes conflicts from gaps.
    assert result["status"] == "incomplete"
    assert [row["refdes"] for row in result["missing_in_bom"]] == ["C1"]
    assert [row["refdes"] for row in result["missing_in_brd"]] == ["C2"]
    assert result["conflicts"][0]["field"] == "footprint"
    assert result["conflicts"][0]["severity"] == "review"
    statuses = {row["refdes"]: row["status"] for row in result["rows"]}
    assert statuses == {"R1": "conflict", "C1": "missing_in_bom", "C2": "missing_in_brd"}


def test_reconcile_bom_duplicates_make_result_incomplete():
    result = reconcile_bom(
        [{"refdes": "R1"}, {"refdes": " R1 "}],
        [{"refdes": "R1"}])
    assert result["status"] == "incomplete"
    assert result["summary"]["duplicate_count"] == 1
    assert result["duplicates"]["brd"][0]["refdes"] == " R1 "


def test_reconcile_bom_skips_blank_refdes_on_both_sides():
    result = reconcile_bom([{"refdes": "  "}, {"refdes": "R1"}],
                           [{"refdes": ""}, {"refdes": "R1"}])
    assert result["summary"]["brd_count"] == 1
    assert result["summary"]["bom_count"] == 1
    assert result["status"] == "verified"


def test_reconcile_bom_duplicate_bom_rows_make_result_incomplete():
    result = reconcile_bom([{"refdes": "R1"}],
                           [{"refdes": "R1"}, {"refdes": "r1"}])
    assert result["status"] == "incomplete"
    assert result["duplicates"]["bom"][0]["refdes"] == "r1"


def test_reconcile_bom_bom_only_extra_is_review_not_incomplete():
    result = reconcile_bom([{"refdes": "R1"}],
                           [{"refdes": "R1"}, {"refdes": "C9", "dnp": True}])
    assert result["status"] == "review"
    assert result["consistent"] is False
    assert result["missing_in_brd"][0]["dnp"] is True


def test_reconcile_bom_attribute_conflict_alone_is_review():
    result = reconcile_bom([{"refdes": "R1", "value": "10k"}],
                           [{"refdes": "R1", "value": "22k"}])
    assert result["status"] == "review"
    assert result["conflicts"][0]["field"] == "value"


def test_reconcile_bom_without_brd_never_claims_missing_in_brd():
    result = reconcile_bom([], [{"refdes": "R1", "footprint": "0603"}])
    assert result["status"] == "unavailable"
    assert result["brd_available"] is False
    assert result["missing_in_brd"] == []
    assert result["rows"][0]["status"] == "unverified"
    assert any("不能判定缺漏" in text for text in result["warnings"])


# ------------------------------------------------------- manufacturing layout
def _placement(refdes="R1", x=1.0, y=2.0, **extra):
    row = dict(refdes=refdes, x_mm=x, y_mm=y, rotation=0.0,
               rotation_convention="degrees_ccw",
               coordinate_kind="component_origin", source="coord.csv",
               side="TOP", package="0603")
    row.update(extra)
    return row


def test_merge_placements_attaches_evidence_without_overwriting_origin():
    records = [{"refdes": "R1", "package": "0603", "coordinate_kind": "component_origin",
                "x_mm": 1.0, "y_mm": 2.0}]
    warnings = []
    merged = merge_placements(records, [_placement()], confirmed=True, warnings=warnings)
    assert merged[0]["placement_evidence"]["refdes"] == "R1"
    assert warnings == []


def test_merge_placements_reports_duplicates_and_origin_differences():
    records = [{"refdes": "R1"}, {"refdes": "R1"}]
    warnings = []
    merged = merge_placements(records, [_placement()], confirmed=True, warnings=warnings)
    assert len(merged) == 2
    assert any("重复" in text for text in warnings)

    records = [{"refdes": "R1", "coordinate_kind": "component_origin", "x_mm": 5.0, "y_mm": 5.0}]
    warnings = []
    merge_placements(records, [_placement(x=1.0, y=2.0)], confirmed=True, warnings=warnings)
    assert any("原点差" in text for text in warnings)


def test_merge_placements_appends_unknown_refdes():
    merged = merge_placements([], [_placement("C9")], confirmed=False, warnings=[])
    assert merged[0]["refdes"] == "C9"
    assert merged[0]["alignment_confirmed"] is False


def test_merge_placements_warns_on_package_and_side_mismatch():
    records = [{"refdes": "R1", "package": "0805", "side": "BOTTOM"}]
    warnings = []
    merge_placements(records, [_placement(package="0603", side="TOP")],
                     confirmed=True, warnings=warnings)
    assert any("package" in text for text in warnings)
    assert any("side" in text for text in warnings)


def test_merge_placements_updates_rows_without_component_origin():
    records = [{"refdes": "R1", "position_source": "layout"}]
    merged = merge_placements(records, [_placement(x=7.0, y=8.0)], confirmed=False,
                              warnings=[])
    assert merged[0]["x_mm"] == 7.0 and merged[0]["y_mm"] == 8.0
    assert merged[0]["position_source"] == "coord.csv"
    assert merged[0]["alignment_confirmed"] is False


def test_reconcile_layout_translates_layout_only_wording():
    layout = [{"refdes": "R1"}]
    bom = []
    result = reconcile_layout(layout, bom)
    assert result["status"] == "incomplete"
    assert result["rows"][0]["status"] == "missing_in_bom"
    assert any("BOM" in text for text in result["warnings"])

    layout = [{"refdes": "R1"}]
    bom = [{"refdes": "C9"}]
    result = reconcile_layout(layout, bom)
    statuses = {row["refdes"]: row["status"] for row in result["rows"]}
    assert statuses["C9"] == "missing_in_layout"
    assert "版图" in result["missing_in_layout"][0]["note"]


def test_reconcile_layout_translates_brd_to_layout_and_flags_side_conflict():
    layout = [{"refdes": "R1", "package": "0603", "side": "TOP"}]
    bom = [{"refdes": "R1", "footprint": "0603", "side": "BOTTOM"}]
    result = reconcile_layout(layout, bom)
    assert result["status"] == "review"
    assert result["summary"]["layout_count"] == 1
    assert result["layout_available"] is True
    assert result["rows"][0]["status"] == "conflict"
    assert any(conflict["field"] == "side" for conflict in result["conflicts"])


def test_reconcile_layout_flags_dnp_disagreement():
    layout = [{"refdes": "R1", "dnp_known": True, "dnp": True}]
    bom = [{"refdes": "R1", "dnp_known": True, "dnp": False}]
    result = reconcile_layout(layout, bom)
    assert result["status"] == "review"
    assert any(conflict["field"] == "dnp" for conflict in result["conflicts"])


# --------------------------------------------------------------------- paths
def test_paths_source_mode_uses_repository_root(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    base = app_base_dir()
    assert base.endswith("MPA-DFM") or base.endswith("MPA-DFM\\MPA-DFM") or "MPA-DFM" in base
    assert default_output_dir() == base + "\\output" or default_output_dir().endswith("output")
    assert resource_dir() == base


def test_paths_frozen_mode_uses_executable_and_meipass(monkeypatch, tmp_path):
    exe = tmp_path / "app.exe"
    exe.write_bytes(b"x")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    assert app_base_dir() == str(tmp_path)
    assert default_output_dir() == str(tmp_path / "output")
    assert resource_dir() == str(tmp_path / "bundle")


# ------------------------------------------------------------ resource limits
def test_read_bounded_accepts_small_file(tmp_path):
    path = tmp_path / "ok.bin"
    path.write_bytes(b"abc")
    assert read_bounded(path, limit=3) == b"abc"


def test_read_bounded_rejects_oversized_file(tmp_path):
    path = tmp_path / "big.bin"
    path.write_bytes(b"abcd")
    with pytest.raises(InputBudgetExceeded, match="安全上限"):
        read_bounded(path, limit=3)
