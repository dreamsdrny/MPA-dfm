"""Direct coverage for the snapshot geometry helpers.

`pads.py`, `silkscreen.py`, `domain.pad_metrics` and `domain.pad_geometry`
turn raw `.brd` snapshot figures into manufacturing statements.  They were only
exercised indirectly through the BRD pipeline, so this module pins their
standalone contracts: missing data stays missing, dimensions are only reported
when the source actually carries them, and pad/pour distances are edge-to-edge.
"""
import math

import pytest

from src.domain.pad_geometry import (
    _bbox_of,
    _clearance_to_item,
    _closed_loops,
    _draw_extent_mm,
    _edge_gap,
    _etch_candidates,
    _grid_index,
    _poly_len,
    align_offset,
    analyze,
    clearance_rows,
    collect_pads,
    component_rows,
    copper_features,
    group_components,
    inventory_pads,
    measure_pad_clearance,
    pad_size_from_padstack,
    side_of_layer,
    snapshot_pads,
)
from src.domain.pad_metrics import (
    _looks_like_pad,
    _point_in_poly,
    _seg_point_dist,
    _seg_seg_dist,
    extract_pad_metrics,
    pad_metrics,
    pad_outline,
    shape_gap,
)
from src.pads import detect_test_points, extract_pads
from src.silkscreen import silk_to_component, silkscreen_stats, silkscreen_to_outline


def circle_pad(center, radius, layer="PASTEMASK_TOP", group="PACKAGE GEOMETRY"):
    return {"class": group, "subclass": layer, "type": 3,
            "points": [{"x": center[0], "y": center[1]}], "radius": radius}


def rect_loop(x0, y0, x1, y1):
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return [{"class": "PAD", "subclass": "PIN", "type": 2,
             "points": [{"x": corners[i][0], "y": corners[i][1]},
                        {"x": corners[i + 1][0], "y": corners[i + 1][1]}]}
            for i in range(4)]


def segment(x0, y0, x1, y1, width=0.0, subclass="TOP", group="ETCH"):
    return {"class": group, "subclass": subclass, "type": 2, "width": width,
            "points": [{"x": x0, "y": y0}, {"x": x1, "y": y1}]}


# --------------------------------------------------------------- src/pads.py
def test_extract_pads_reports_circle_sizes_and_stencil_count():
    doc = {"design": {"comps": [
        circle_pad((100, 200), 10),
        circle_pad((200, 200), 20, layer="PASTEMASK_BOTTOM"),
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]},
    ]}}
    got = extract_pads(doc, 0.0254)
    assert got["ok"] is True
    assert got["pads"] == 2 and got["stencil_pads"] == 2
    assert got["min_d_mm"] == pytest.approx(0.508, abs=1e-4)
    assert got["max_d_mm"] == pytest.approx(1.016, abs=1e-4)
    assert len(got["layers"]) == 2


def test_extract_pads_never_uses_silkscreen_as_pad():
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 0, "y": 0}]}]}}
    got = extract_pads(doc, 1.0)
    assert got["ok"] is False and got["pads"] == 0
    assert "焊盘" in got["reason"]


def test_extract_pads_requires_snapshot_and_scale():
    assert extract_pads(None, 1.0)["ok"] is False
    assert extract_pads({"design": {"comps": []}}, 0)["ok"] is False


def test_extract_pads_skips_malformed_snapshot_entries():
    doc = {"design": {"comps": [
        {"class": "PAD", "subclass": "PAD_TOP", "type": 3, "points": [], "radius": 1},
        {"class": "PAD", "subclass": "PAD_TOP", "type": 3,
         "points": [{"x": 0, "y": 0}], "radius": 0},
        circle_pad((1, 1), 1),
    ]}}
    got = extract_pads(doc, 1.0)
    assert got["ok"] is True and got["pads"] == 1


def test_detect_test_points_only_uses_stencil_pads():
    assert detect_test_points({"ok": True, "stencil_pads": 7})["count"] == 7
    missing = detect_test_points({"ok": False, "reason": "没有焊盘"})
    assert missing["ok"] is False and "没有焊盘" in missing["reason"]


# ----------------------------------------------------------- src/silkscreen.py
def test_silkscreen_stats_reports_only_non_zero_widths():
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP", "width": 10,
         "points": [{"x": 0, "y": 0}, {"x": 10, "y": 0}]},
        {"class": "BOARD GEOMETRY", "subclass": "SILKSCREEN_BOTTOM", "width": 0,
         "points": [{"x": 0, "y": 0}, {"x": 5, "y": 0}]},
    ]}}
    got = silkscreen_stats(doc, 0.0254)
    assert got["ok"] is True and got["segments"] == 2
    assert got["has_widths"] is True
    assert got["min_width_mm"] == pytest.approx(0.254)
    assert got["max_width_mm"] == pytest.approx(0.254)


def test_silkscreen_stats_marks_zero_width_as_unknown():
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP", "width": 0,
         "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]}]}}
    got = silkscreen_stats(doc, 1.0)
    assert got["ok"] is True and got["has_widths"] is False
    assert got["min_width_mm"] is None and "0" in got["reason"]


def test_silkscreen_stats_ignores_non_silk_entries():
    doc = {"design": {"comps": [segment(0, 0, 1, 0)]}}
    assert silkscreen_stats(doc, 1.0)["ok"] is False


def test_silkscreen_to_outline_uses_geometric_distance():
    doc = {"design": {"comps": [
        {"class": "BOARD GEOMETRY", "subclass": "OUTLINE",
         "points": [{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 10},
                    {"x": 0, "y": 10}, {"x": 0, "y": 0}]},
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 5, "y": 5}, {"x": 6, "y": 5}]},
    ]}}
    got = silkscreen_to_outline(doc, 1.0)
    assert got["ok"] is True
    assert got["min_mm"] == pytest.approx(4.0)
    assert got["silk_segments"] == 1 and got["outline_segments"] == 4


def test_silkscreen_to_outline_reports_missing_inputs():
    outline = {"design": {"comps": [{"class": "BOARD GEOMETRY", "subclass": "OUTLINE",
                                     "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]}]}}
    assert silkscreen_to_outline(outline, 1.0)["ok"] is False
    assert silkscreen_to_outline(None, 1.0)["ok"] is False
    assert silkscreen_to_outline(outline, 0)["ok"] is False


def test_silk_to_component_measures_board_silk_to_body():
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "PLACE_BOUND_TOP",
         "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]},
        {"class": "BOARD GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 0, "y": 2}, {"x": 1, "y": 2}]},
    ]}}
    got = silk_to_component(doc, 1.0)
    assert got["ok"] is True and got["min_mm"] == pytest.approx(2.0)
    assert got["body_segments"] == 1 and got["silk_segments"] == 1


def test_silk_to_component_requires_body_and_board_silk():
    body = {"class": "PACKAGE GEOMETRY", "subclass": "ASSEMBLY_TOP",
            "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]}
    package_silk = {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
                    "points": [{"x": 0, "y": 2}, {"x": 1, "y": 2}]}
    assert silk_to_component({"design": {"comps": [package_silk]}}, 1.0)["ok"] is False
    assert silk_to_component({"design": {"comps": [body]}}, 1.0)["ok"] is False


def test_silkscreen_helpers_tolerate_malformed_entries():
    from src.silkscreen import _bbox_of, _pieces

    assert _bbox_of([]) is None
    assert _pieces({"points": None}) == []
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP", "points": None},
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP", "width": 5,
         "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]},
    ]}}
    got = silkscreen_stats(doc, 1.0)
    assert got["ok"] is True and got["segments"] == 2
    assert got["has_widths"] is True and got["min_width_mm"] == pytest.approx(5.0)


def test_silkscreen_stats_requires_snapshot():
    assert silkscreen_stats(None, 1.0)["ok"] is False


def test_silkscreen_to_outline_without_outline_is_explicit():
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]}]}}
    got = silkscreen_to_outline(doc, 1.0)
    assert got["ok"] is False and "OUTLINE" in got["reason"]


def test_silkscreen_to_outline_skips_far_bbox_and_keeps_near_distance():
    doc = {"design": {"comps": [
        {"class": "BOARD GEOMETRY", "subclass": "OUTLINE",
         "points": [{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 10},
                    {"x": 0, "y": 10}, {"x": 0, "y": 0}]},
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 12, "y": 5}, {"x": 12, "y": 6}]},
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 100, "y": 100}, {"x": 101, "y": 100}]},
    ]}}
    got = silkscreen_to_outline(doc, 1.0)
    assert got["ok"] is True and got["min_mm"] == pytest.approx(2.0)
    assert got["silk_segments"] == 2


def test_silkscreen_touching_outline_stops_at_zero():
    doc = {"design": {"comps": [
        {"class": "BOARD GEOMETRY", "subclass": "OUTLINE",
         "points": [{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 10},
                    {"x": 0, "y": 10}, {"x": 0, "y": 0}]},
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 10, "y": 0}, {"x": 10, "y": 1}]},
    ]}}
    got = silkscreen_to_outline(doc, 1.0)
    assert got["ok"] is True and got["min_mm"] == pytest.approx(0.0)


def test_silk_to_component_requires_snapshot_and_scale():
    assert silk_to_component(None, 1.0)["ok"] is False
    assert silk_to_component({"design": {"comps": []}}, 0)["ok"] is False


def test_silk_to_component_skips_short_bodies_and_board_outline():
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "PLACE_BOUND_TOP",
         "points": [{"x": 0, "y": 0}]},
        {"class": "PACKAGE GEOMETRY", "subclass": "PLACE_BOUND_TOP",
         "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]},
        {"class": "BOARD GEOMETRY", "subclass": "OUTLINE",
         "points": [{"x": 0, "y": 2}, {"x": 1, "y": 2}]},
        {"class": "BOARD GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 0, "y": 2}, {"x": 1, "y": 2}]},
    ]}}
    got = silk_to_component(doc, 1.0)
    assert got["ok"] is True and got["min_mm"] == pytest.approx(2.0)
    assert got["body_segments"] == 1 and got["silk_segments"] == 1


def test_silk_to_component_skips_far_silk_bbox():
    doc = {"design": {"comps": [
        {"class": "PACKAGE GEOMETRY", "subclass": "PLACE_BOUND_TOP",
         "points": [{"x": 0, "y": 0}, {"x": 1, "y": 0}]},
        {"class": "BOARD GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 0, "y": 2}, {"x": 1, "y": 2}]},
        {"class": "BOARD GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 100, "y": 100}, {"x": 101, "y": 100}]},
    ]}}
    got = silk_to_component(doc, 1.0)
    assert got["ok"] is True and got["min_mm"] == pytest.approx(2.0)
    assert got["silk_segments"] == 2


# ------------------------------------------------------- domain.pad_metrics
def test_pad_outline_circle_and_rotated_rectangle():
    assert pad_outline({"x": 0, "y": 0, "d": 2}) == {
        "kind": "circle", "c": (0.0, 0.0), "r": 1.0}
    rotated = pad_outline({"x": 0, "y": 0, "w": 2, "h": 1, "angle": 90})
    assert rotated["kind"] == "polygon" and len(rotated["poly"]) == 4
    ys = sorted(p[1] for p in rotated["poly"])
    assert ys[0] == pytest.approx(-1.0) and ys[-1] == pytest.approx(1.0)


def test_pad_outline_rejects_missing_dimensions():
    with pytest.raises(ValueError, match="焊盘尺寸缺失"):
        pad_outline({"x": 0, "y": 0})


def test_shape_gap_for_circle_circle_circle_poly_and_poly_poly():
    assert shape_gap({"x": 0, "y": 0, "d": 2}, {"x": 3, "y": 0, "d": 2}) == pytest.approx(1.0)
    assert shape_gap({"x": 0, "y": 0, "d": 2}, {"x": 0, "y": 0, "w": 10, "h": 10}) == pytest.approx(-1.0)
    assert shape_gap({"x": 0, "y": 0, "w": 2, "h": 2},
                     {"x": 5, "y": 0, "w": 2, "h": 2}) == pytest.approx(3.0)
    assert shape_gap({"x": 0, "y": 0, "w": 2, "h": 2},
                     {"x": 1, "y": 0, "w": 2, "h": 2}) == pytest.approx(0.0)


def test_pad_metrics_reports_pitch_and_edge_gap():
    pads = [{"x": 0, "y": 0, "w": 0.2, "h": 0.2, "ref": "A"},
            {"x": 0.5, "y": 0, "w": 0.2, "h": 0.2, "ref": "B"}]
    got = pad_metrics(pads)
    assert got["ok"] is True
    assert got["min_pitch_mm"] == pytest.approx(0.5)
    assert got["min_gap_mm"] == pytest.approx(0.3)
    assert got["pitch_pair"] == ("A", "B")


def test_pad_metrics_needs_at_least_two_pads():
    got = pad_metrics([{"x": 0, "y": 0, "d": 1}])
    assert got["ok"] is False and "少于 2" in got["reason"]


def test_pad_metrics_ignores_coincident_centers_for_pitch():
    pads = [{"x": 0, "y": 0, "d": 1, "ref": "A"},
            {"x": 0, "y": 0, "d": 1, "ref": "B"},
            {"x": 2, "y": 0, "d": 1, "ref": "C"}]
    got = pad_metrics(pads)
    assert got["ok"] is True
    assert got["min_pitch_mm"] == pytest.approx(2.0)
    assert got["pitch_pair"] == ("A", "C")
    assert got["min_gap_mm"] == pytest.approx(-1.0)
    assert got["outline_count"] == 3


def test_segment_helpers_cover_degenerate_and_crossing_cases():
    assert _seg_point_dist((0, 0), (0, 0), (3, 4)) == pytest.approx(5.0)
    assert _seg_seg_dist((0, 0), (10, 0), (5, -5), (5, 5)) == pytest.approx(0.0)
    assert _seg_seg_dist((0, 0), (1, 0), (0, 2), (1, 2)) == pytest.approx(2.0)
    square = [(0, 0), (2, 0), (2, 2), (0, 2)]
    assert _point_in_poly((1, 1), square) is True
    assert _point_in_poly((3, 1), square) is False


def test_shape_gap_circle_outside_polygon_and_crossing_rectangles():
    assert shape_gap({"x": 5, "y": 0, "d": 2},
                     {"x": 0, "y": 0, "w": 2, "h": 2}) == pytest.approx(3.0)
    # two long bars crossing at the middle: no corner is inside the other bar,
    # so the zero distance must come from the segment-intersection branch
    assert shape_gap({"x": 0, "y": 0, "w": 10, "h": 1},
                     {"x": 0, "y": 0, "w": 1, "h": 10}) == pytest.approx(0.0)


def test_looks_like_pad_accepts_class_or_subclass_hints_only():
    assert _looks_like_pad({"class": "PAD", "type": 3}) is True
    assert _looks_like_pad({"class": "PAD", "type": 1}) is False
    assert _looks_like_pad({"subclass": "PAD_TOP"}) is True
    assert _looks_like_pad({"class": "PACKAGE GEOMETRY", "subclass": "PIN"}) is False


def test_extract_pad_metrics_requires_snapshot_and_scale():
    assert extract_pad_metrics(None, 1.0)["ok"] is False
    assert extract_pad_metrics({"design": {"comps": []}}, 0)["ok"] is False


def test_extract_pad_metrics_uses_snapshot_grouping():
    doc = {"design": {"comps": [
        circle_pad((0, 0), 0.5, layer="PASTEMASK_TOP"),
        circle_pad((1, 0), 0.5, layer="PASTEMASK_TOP"),
        circle_pad((2, 0), 0.5, layer="PASTEMASK_TOP"),
    ]}}
    got = extract_pad_metrics(doc, 1.0)
    assert got["ok"] is True and got["count"] == 3
    assert got["min_pitch_mm"] == pytest.approx(1.0)
    assert got["min_gap_mm"] == pytest.approx(0.0)
    assert got["grouped_by"] and len(got["pads_detail"]) == 3


def test_extract_pad_metrics_falls_back_to_round_pad_entries(monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("snapshot failed")

    monkeypatch.setattr("src.domain.pad_geometry.snapshot_pads", broken)
    doc = {"design": {"comps": [
        {"class": "PAD", "type": 3, "points": [{"x": 0, "y": 0}], "radius": 10},
        {"class": "PAD", "type": 2, "points": [{"x": 100, "y": 0}], "radius": 10},
    ]}}
    got = extract_pad_metrics(doc, 0.0254)
    assert got["ok"] is True and got["count"] == 2
    assert got["min_pitch_mm"] == pytest.approx(2.54)
    assert "只认圆形焊盘" in got["source"]


def test_extract_pad_metrics_tolerates_grouping_failure(monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("grouping failed")

    monkeypatch.setattr("src.domain.pad_geometry.group_components", broken)
    doc = {"design": {"comps": [
        circle_pad((0, 0), 0.5, layer="PASTEMASK_TOP"),
        circle_pad((1, 0), 0.5, layer="PASTEMASK_TOP"),
    ]}}
    got = extract_pad_metrics(doc, 1.0)
    assert got["ok"] is True and got["count"] == 2
    assert "grouped_by" not in got
    assert got["pads_detail"][0]["ref"]


def test_extract_pad_metrics_fallback_explains_missing_pads(monkeypatch):
    monkeypatch.setattr("src.domain.pad_geometry.snapshot_pads",
                        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("x")))
    doc = {"design": {"comps": [
        {"class": "PAD", "type": 3, "points": [{"x": 0, "y": 0}], "radius": 0},
        {"class": "PAD", "type": 3, "points": [{"x": 1, "y": 0}], "radius": 10},
        {"class": "PAD", "type": 3, "points": [], "radius": 10},
        {"class": "PACKAGE GEOMETRY", "subclass": "SILKSCREEN_TOP",
         "points": [{"x": 2, "y": 0}]},
    ]}}
    got = extract_pad_metrics(doc, 1.0)
    assert got["ok"] is False and got["pads"] == 1
    assert got["snapshot_entries"] == 4
    assert "没有焊盘坐标" in got["reason"]


# ------------------------------------------------------ domain.pad_geometry
@pytest.mark.parametrize("name,expected", [
    ("PAD60X30", (1.524, 0.762)),
    ("SMD_0.6X1.05", (1.05, 0.6)),
    ("pad 10*20", (0.508, 0.254)),
    ("R0603_1", None),
    ("0X10", None),
    ("", None),
    ("PAD2000X10", None),
])
def test_pad_size_from_padstack_never_guesses(name, expected):
    assert pad_size_from_padstack(name) == expected


def test_inventory_pads_prefers_exported_pads_and_classifies_shape():
    inventory = {"pads": [
        {"x_mm": 1, "y_mm": 2, "w_mm": 0.6, "h_mm": 0.3, "refdes": "U1",
         "pin": "1", "layer": "TOP"},
        {"x_mm": 3, "y_mm": 4, "w_mm": 1.0, "h_mm": 1.0, "refdes": "U1", "pin": "2"},
    ]}
    got = inventory_pads(inventory)
    assert got["ok"] is True and got["count"] == 2
    assert [pad["shape"] for pad in got["pads"]] == ["rect", "square"]
    assert got["pads"][0]["side"] == "TOP"


def test_inventory_pads_falls_back_to_pin_holes_with_parseable_padstack():
    inventory = {"holes": [
        {"kind": "PIN", "x_mm": 1, "y_mm": 2, "padstack": "PAD60X30", "refdes": "J1"},
        {"kind": "PIN", "x_mm": 3, "y_mm": 4, "padstack": "MYSTERY", "refdes": "J1"},
        {"kind": "VIA", "x_mm": 5, "y_mm": 6, "padstack": "PAD60X30"},
    ]}
    got = inventory_pads(inventory)
    assert got["ok"] is True and got["count"] == 1
    assert got["pads"][0]["w"] == pytest.approx(1.524)


def test_inventory_pads_without_geometry_is_explicit():
    got = inventory_pads(None)
    assert got["ok"] is False and "没有导入坐标文件" in got["reason"]
    empty = inventory_pads({"pads": [], "holes": []})
    assert empty["ok"] is False and "没有焊盘几何" in empty["reason"]


def test_snapshot_pads_reads_flash_and_closed_rectangle():
    doc = {"design": {"comps": [circle_pad((10, 20), 1)] + rect_loop(0, 0, 2, 1)}}
    got = snapshot_pads(doc, 1.0)
    assert got["ok"] is True and got["count"] == 2
    shapes = sorted(pad["shape"] for pad in got["pads"])
    assert shapes == ["circle", "rect"]
    rect = next(pad for pad in got["pads"] if pad["shape"] == "rect")
    assert rect["w"] == pytest.approx(2.0) and rect["h"] == pytest.approx(1.0)
    assert rect["x"] == pytest.approx(1.0) and rect["y"] == pytest.approx(0.5)


def test_snapshot_pads_deduplicates_same_position_by_priority():
    doc = {"design": {"comps": [
        circle_pad((10, 20), 1, layer="PASTEMASK_TOP"),
        circle_pad((10, 20), 1, layer="PAD_TOP", group="PAD"),
        circle_pad((10, 20), 1, layer="SOLDERMASK_TOP", group="PACKAGE GEOMETRY"),
    ]}}
    got = snapshot_pads(doc, 1.0)
    assert got["count"] == 1
    kept = got["pads"][0]
    assert kept["kind"] == "paste"
    assert len(kept.get("also_on", [])) == 2


def test_snapshot_pads_reports_missing_geometry():
    assert snapshot_pads(None, 1.0)["ok"] is False
    assert snapshot_pads({"design": {"comps": []}}, 1.0)["ok"] is False
    got = snapshot_pads({"design": {"comps": [segment(0, 0, 1, 0)]}}, 0)
    assert got["ok"] is False and "标定" in got["reason"]


def test_collect_pads_merges_export_and_snapshot_without_double_counting():
    doc = {"design": {"comps": [circle_pad((10, 20), 1)]}}
    inventory = {"pads": [{"x_mm": 10, "y_mm": 20, "w_mm": 2, "h_mm": 2, "refdes": "R1"}]}
    got = collect_pads(doc, 1.0, inventory)
    assert got["ok"] is True and got["count"] == 1
    assert got["named"] == 1
    assert any("完全重叠" in text for text in got["sources"])


def test_collect_pads_explains_each_missing_source():
    got = collect_pads(None, 0, None)
    assert got["ok"] is False
    assert any("导出文件" in text for text in got["reasons"])
    assert any("内嵌快照" in text for text in got["reasons"])


def test_group_components_uses_refdes_then_geometry_clusters():
    pads = [
        {"refdes": "R2", "x": 100, "y": 100, "w": 1, "h": 1},
        {"refdes": "R1", "x": 0, "y": 0, "w": 1, "h": 1},
        {"refdes": "R1", "x": 1, "y": 0, "w": 1, "h": 1},
        {"x": 20, "y": 0, "w": 1, "h": 1},
        {"x": 21, "y": 0, "w": 1, "h": 1},
        {"x": 50, "y": 50, "w": 1, "h": 1},
    ]
    groups = group_components(pads, gap_mm=2)
    assert [group["name"] for group in groups] == ["R1", "R2", "簇#1", "簇#2"]
    assert groups[0]["clustered"] is False
    assert [group["clustered"] for group in groups[2:]] == [True, True]
    assert [len(group["pads"]) for group in groups] == [2, 1, 2, 1]


def test_component_rows_report_pitch_gap_and_span():
    pads = [{"x": i * 0.5, "y": 0, "w": 0.4, "h": 0.4, "layer": "PASTEMASK_TOP"}
            for i in range(4)]
    groups = group_components(pads, gap_mm=5)
    rows = component_rows(groups)
    assert len(rows) == 1
    row = rows[0]
    assert row["焊盘数"] == 4
    assert row["引脚间距mm"] == pytest.approx(0.5)
    assert row["主间距mm"] == pytest.approx(0.5)
    assert row["焊盘间距mm"] == pytest.approx(0.1)
    assert row["跨度mm"] == "1.50×0.00"


def test_copper_features_splits_trace_pour_and_flash():
    doc = {"design": {"comps": [
        segment(0, 1, 2, 1, width=0.1),
        segment(3, 0, 4, 0, width=0.8),
        circle_pad((5, 5), 0.5, layer="TOP", group="ETCH"),
    ]}}
    got = copper_features(doc, 1.0)
    assert got["ok"] is True
    assert got["counts"] == {"trace": 1, "pour": 1, "flash": 1}
    assert got["layers"] == ["TOP"]


def test_copper_features_reports_missing_inputs():
    assert copper_features(None, 1.0)["ok"] is False
    assert copper_features({"design": {"comps": []}}, 1.0)["ok"] is False
    assert copper_features({"design": {"comps": []}}, 0)["ok"] is False


def test_measure_pad_clearance_is_edge_to_edge_and_classifies_touch_and_inside():
    copper = {"ok": True, "by_layer": {"TOP": [
        {"kind": "trace", "layer": "TOP", "width_mm": 0.1, "half_mm": 0.05,
         "pts": [(0, 1), (2, 1)], "bbox": (0, 1, 2, 1), "length_mm": 2.0},
        {"kind": "pour", "layer": "TOP", "width_mm": 0.8, "half_mm": 0.4,
         "pts": [(3, 0), (4, 0)], "bbox": (3, 0, 4, 0), "length_mm": 1.0},
    ]}}
    pads = [{"x": 0, "y": 0, "w": 0.5, "h": 0.5, "layer": "PASTEMASK_TOP"},
            {"x": 1, "y": 0, "w": 0.5, "h": 0.5, "layer": "PASTEMASK_TOP"}]
    got = measure_pad_clearance(pads, copper, search_mm=5)
    assert got["ok"] is True
    assert got["min_trace_mm"] == pytest.approx(0.7)
    assert got["min_pour_mm"] == pytest.approx(1.35)

    touching = measure_pad_clearance(
        [{"x": 3.25, "y": 0, "w": 0.5, "h": 0.5, "layer": "PASTEMASK_TOP"}],
        copper, search_mm=5)
    assert touching["touching_pads"] == 1

    closed = {"ok": True, "by_layer": {"TOP": [
        {"kind": "pour", "layer": "TOP", "width_mm": 0, "half_mm": 0,
         "pts": [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)],
         "closed_pour": True, "bbox": (0, 0, 10, 10)}]}}
    inside = measure_pad_clearance(
        [{"x": 5, "y": 5, "w": 0.5, "h": 0.5, "layer": "PASTEMASK_TOP"}],
        closed, search_mm=5)
    assert inside["inside_pour_pads"] == 1


def test_measure_pad_clearance_requires_copper_geometry():
    got = measure_pad_clearance([], {"ok": False, "reason": "没有铜箔"})
    assert got["ok"] is False and "没有铜箔" in got["reason"]


def _outline_doc():
    return {"design": {"comps": [
        {"class": "BOARD GEOMETRY", "subclass": "OUTLINE",
         "points": [{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 8},
                    {"x": 0, "y": 8}, {"x": 0, "y": 0}]}]}}


def test_align_offset_verifies_pads_inside_draw_size():
    got = align_offset(_outline_doc(), 1.0,
                       {"found": True, "unit": "mm", "minx": 0, "miny": 0,
                        "maxx": 10, "maxy": 8},
                       [{"x": 5, "y": 5}])
    assert got["ok"] is True and got["verified"] is True
    assert got["offset_mm"] == [0.0, 0.0]


def test_align_offset_converts_mil_draw_size():
    got = align_offset(_outline_doc(), 1.0,
                       {"found": True, "unit": "mil", "minx": 1000, "miny": 0,
                        "maxx": 2000, "maxy": 800},
                       [{"x": 5, "y": 5}])
    assert got["ok"] is True and got["verified"] is True
    assert got["offset_mm"][0] == pytest.approx(25.4)


def test_align_offset_stops_when_origin_cannot_be_verified():
    no_draw = align_offset(_outline_doc(), 1.0, None, [{"x": 5, "y": 5}])
    assert no_draw["method"] == "no_draw_size" and no_draw["ok"] is True
    no_outline = align_offset(None, 1.0,
                              {"found": True, "unit": "mm", "minx": 0, "miny": 0,
                               "maxx": 10, "maxy": 8}, [{"x": 5, "y": 5}])
    assert no_outline["method"] == "no_outline"
    outside = align_offset(_outline_doc(), 1.0,
                           {"found": True, "unit": "mm", "minx": 0, "miny": 0,
                            "maxx": 10, "maxy": 8},
                           [{"x": 100, "y": 100}])
    assert outside["ok"] is False and "人工核对" in outside["reason"]


def test_analyze_end_to_end_without_clearance_and_with_it():
    doc = {"design": {"comps": [
        circle_pad((0, 0), 0.25, layer="PASTEMASK_TOP"),
        circle_pad((1, 0), 0.25, layer="PASTEMASK_TOP"),
        segment(0, 1, 2, 1, width=0.1),
    ]}}
    plain = analyze(doc, 1.0, with_clearance=False)
    assert plain["ok"] is True and plain["grouped"] == 1
    assert plain["clearance"] == {}
    full = analyze(doc, 1.0)
    assert full["ok"] is True
    assert full["clearance"]["min_trace_mm"] == pytest.approx(0.7)
    assert full["clearance_rows"][0]["到走线mm"] == pytest.approx(0.7)


def test_analyze_reports_no_pads_and_missing_copper():
    missing = analyze({"design": {"comps": []}}, 1.0)
    assert missing["ok"] is False and missing["reason"]
    pads_only = {"design": {"comps": [circle_pad((0, 0), 0.5), circle_pad((1, 0), 0.5)]}}
    got = analyze(pads_only, 1.0)
    assert got["ok"] is True
    assert got["clearance"]["ok"] is False
    assert any("铜箔几何" in text for text in got["reasons"])


def test_small_geometry_helpers_and_layer_side():
    assert side_of_layer("PACKAGE GEOMETRY/SOLDERMASK_BOTTOM") == "BOTTOM"
    assert side_of_layer("TOP") == "TOP"
    assert side_of_layer("") == ""
    assert _bbox_of([]) is None
    assert _poly_len([(0, 0), (3, 4)]) == pytest.approx(5.0)
    assert _closed_loops([[(0, 0), (0, 0)]]) == []
    assert _edge_gap({"x": 0, "y": 0, "w": 0, "h": 0},
                     {"x": 2, "y": 0, "w": 0, "h": 0}) == pytest.approx(2.0)
    assert _etch_candidates({"TOP": []}, "") == ["TOP"]
    assert _etch_candidates({"TOP": [], "BOTTOM": []}, "BOTTOM") == ["BOTTOM"]
    assert _etch_candidates({"TOP": []}, "BOTTOM") == ["TOP"]


def test_inventory_pads_skips_rows_without_dimensions():
    got = inventory_pads({"pads": [
        {"x_mm": 0, "y_mm": 0, "w_mm": 1},
        {"x_mm": 0, "y_mm": 0, "h_mm": 1},
        {"x_mm": 0, "y_mm": 0, "w_mm": 0, "h_mm": 1},
    ]})
    assert got["ok"] is False and got["pads"] == []


def test_snapshot_pads_skips_oversized_loop():
    doc = {"design": {"comps": rect_loop(0, 0, 100, 1)}}
    got = snapshot_pads(doc, 1.0)
    assert got["ok"] is False and got["skipped"] >= 1


def test_snapshot_pads_counts_zero_diameter_flash(monkeypatch):
    from src.domain import brd_geometry

    monkeypatch.setattr(brd_geometry, "normalize", lambda *_a, **_k: [
        {"kind": "paste", "layer": "L", "flash": True, "diameter_mm": 0,
         "pts": [(0.0, 0.0)]},
    ])
    got = snapshot_pads({"design": {"comps": []}}, 1.0)
    assert got["ok"] is False and got["skipped"] == 1


def test_snapshot_pads_reports_geometry_import_failure(monkeypatch):
    import sys

    import src.domain as domain_pkg

    monkeypatch.delattr(domain_pkg, "brd_geometry", raising=False)
    monkeypatch.setitem(sys.modules, "src.domain.brd_geometry", None)
    got = snapshot_pads({"design": {"comps": []}}, 1.0)
    assert got["ok"] is False and "几何模块不可用" in got["reason"]


def test_snapshot_pads_ignores_empty_loop(monkeypatch):
    from src.domain import brd_geometry

    monkeypatch.setattr(brd_geometry, "normalize", lambda *_a, **_k: [
        {"kind": "paste", "layer": "L", "flash": False,
         "pts": [(0.0, 0.0), (1.0, 0.0)]},
    ])
    monkeypatch.setattr("src.domain.pad_geometry._closed_loops",
                        lambda *_a, **_k: [{"poly": [], "edges": set()}])
    got = snapshot_pads({"design": {"comps": []}}, 1.0)
    assert got["ok"] is False


def test_collect_pads_reports_partial_snapshot_overlap():
    doc = {"design": {"comps": [
        circle_pad((10, 20), 1),
        circle_pad((30, 40), 1),
    ]}}
    inventory = {"pads": [{"x_mm": 10, "y_mm": 20, "w_mm": 2, "h_mm": 2,
                           "refdes": "R1"}]}
    got = collect_pads(doc, 1.0, inventory)
    assert got["ok"] is True and got["count"] == 2
    assert any("重叠 1 个" in text for text in got["sources"])


def test_component_rows_skip_empty_groups_and_single_pad_pitch():
    assert component_rows([{"name": "empty", "pads": [], "source": "x"}]) == []
    rows = component_rows([{
        "name": "one", "source": "x",
        "pads": [{"x": 0, "y": 0, "w": 1, "h": 1, "layer": "TOP",
                  "shape": "square", "refdes": ""}],
    }])
    assert rows[0]["焊盘数"] == 1
    assert rows[0]["引脚间距mm"] is None and rows[0]["主间距mm"] is None
    assert rows[0]["跨度mm"] == "0.00×0.00"


def test_copper_features_recovers_closed_pour_and_skips_zero_flash():
    doc = {"design": {"comps": [
        segment(0, 0, 10, 0, width=0.1),
        segment(10, 0, 10, 10, width=0.1),
        segment(10, 10, 0, 10, width=0.1),
        segment(0, 10, 0, 0, width=0.1),
        segment(20, 0, 25, 0, width=0.1),
        circle_pad((5, 5), 0, layer="TOP", group="ETCH"),
    ]}}
    got = copper_features(doc, 1.0)
    assert got["ok"] is True
    assert got["counts"] == {"trace": 1, "pour": 1, "flash": 0}
    pour = next(item for item in got["by_layer"]["TOP"] if item["closed_pour"])
    assert pour["width_mm"] == pytest.approx(0.1)
    assert pour["length_mm"] == pytest.approx(40.0)


def test_copper_features_reports_import_failure(monkeypatch):
    import sys

    import src.domain as domain_pkg

    monkeypatch.delattr(domain_pkg, "brd_geometry", raising=False)
    monkeypatch.setitem(sys.modules, "src.domain.brd_geometry", None)
    got = copper_features({"design": {"comps": []}}, 1.0)
    assert got["ok"] is False and "几何模块不可用" in got["reason"]


def test_copper_features_skips_zero_flash_and_empty_loop(monkeypatch):
    from src.domain import brd_geometry

    monkeypatch.setattr(brd_geometry, "normalize", lambda *_a, **_k: [
        {"kind": "trace", "layer": "TOP", "flash": True, "diameter_mm": 0,
         "pts": [(0.0, 0.0)]},
    ])
    got = copper_features({"design": {"comps": []}}, 1.0)
    assert got["ok"] is True and got["counts"]["flash"] == 0

    monkeypatch.setattr(brd_geometry, "normalize", lambda *_a, **_k: [
        {"kind": "trace", "layer": "TOP", "flash": False, "pts": [(0.0, 0.0), (1.0, 0.0)]},
    ])
    monkeypatch.setattr("src.domain.pad_geometry._closed_loops",
                        lambda *_a, **_k: [{"poly": [], "edges": set()}])
    got = copper_features({"design": {"comps": []}}, 1.0)
    assert got["ok"] is True and got["counts"]["trace"] == 1


def test_measure_pad_clearance_skips_items_outside_search_radius():
    copper = {"ok": True, "by_layer": {"TOP": [
        {"kind": "trace", "layer": "TOP", "width_mm": 0.1, "half_mm": 0.0,
         "pts": [(50.0, 50.0), (51.0, 50.0)], "bbox": (-100, -100, 100, 100),
         "length_mm": 1.0},
    ]}}
    pads = [{"x": 0, "y": 0, "w": 0.5, "h": 0.5, "layer": "PASTEMASK_TOP"}]
    got = measure_pad_clearance(pads, copper, search_mm=5)
    assert got["ok"] is True
    assert got["measured_trace"] == 0
    assert got["pads"][0]["searched"] is False


def test_clearance_helpers_cover_flash_circle_and_point_items():
    assert _grid_index([{}], 5) == {}
    flash = {"kind": "flash", "layer": "TOP", "width_mm": 0.0, "half_mm": 0.5,
             "pts": [(1.0, 0.0)], "bbox": (0.5, -0.5, 1.5, 0.5)}
    point = {"kind": "trace", "layer": "TOP", "width_mm": 0.0, "half_mm": 0.0,
             "pts": [(2.0, 0.0)], "bbox": (2.0, 0.0, 2.0, 0.0)}
    rect_pad = {"x": 0, "y": 0, "w": 0.5, "h": 0.5, "layer": "TOP"}
    assert _clearance_to_item(rect_pad, flash, ())[0] == pytest.approx(0.25)
    assert _clearance_to_item(rect_pad, point, ())[0] == pytest.approx(
        math.hypot(1.75, 0.25))

    circle_pad_row = {"x": 0, "y": 0, "w": 0.5, "h": 0.5, "d": 0.5, "layer": "TOP"}
    assert _clearance_to_item(circle_pad_row, point, ())[0] == pytest.approx(1.75)
    closed = {"kind": "pour", "layer": "TOP", "half_mm": 0.0,
              "pts": [(-5, -5), (5, -5), (5, 5), (-5, 5), (-5, -5)],
              "closed_pour": True, "bbox": (-5, -5, 5, 5)}
    gap, inside = _clearance_to_item(circle_pad_row, closed, ())
    assert inside is True and gap == pytest.approx(-0.25)


def test_clearance_rows_marks_inside_touch_missing_and_no_copper():
    groups = [
        {"name": "R1", "source": "x", "pads": [{"x": 0, "y": 0, "w": 1, "h": 1,
                                                "refdes": "R1"}]},
        {"name": "R2", "source": "x", "pads": [{"x": 50, "y": 0, "w": 1, "h": 1,
                                                "refdes": "R2"}]},
        {"name": "R3", "source": "y", "pads": [{"x": 99, "y": 0, "w": 1, "h": 1,
                                                "refdes": "R3"}]},
    ]
    clearance = {
        "ok": True, "offset_mm": [0.0, 0.0], "search_mm": 5,
        "pads": [
            {"pad": {"refdes": "R1", "x": 0, "y": 0}, "pour_mm": 0.2,
             "pour": {"layer": "TOP", "width_mm": 0.5}, "trace_mm": 0.3,
             "trace": {"layer": "TOP", "width_mm": 0.1, "length_mm": 2.0},
             "inside_pour": {"layer": "TOP"}, "touch": [{"kind": "trace"}]},
            {"pad": {"refdes": "R2", "x": 50, "y": 0}, "pour_mm": None,
             "pour": None, "trace_mm": None, "trace": None,
             "inside_pour": None, "touch": []},
        ],
    }
    rows, summary = clearance_rows(groups, clearance)
    assert [row["器件"] for row in rows] == ["R1", "R2", "R3"]
    assert summary["components"] == 3
    assert summary["inside_pour_pads"] == 1
    assert summary["touching_pads"] == 1
    assert summary["no_copper_in_range"] == 2
    assert summary["min_pour_mm"] == pytest.approx(0.2)
    assert summary["min_trace_mm"] == pytest.approx(0.3)
    assert summary["worst_pour"]["component"] == "R1"
    assert rows[2]["到铜皮mm"] == ">5"
    assert clearance_rows([], {"ok": False, "reason": "没有铜箔"})[1]["reason"] == "没有铜箔"


def test_draw_extent_rejects_malformed_quickview():
    assert _draw_extent_mm(None) is None
    assert _draw_extent_mm({"found": False}) is None
    assert _draw_extent_mm({"found": True, "unit": "mm", "minx": "bad"}) is None
    assert _draw_extent_mm({"found": True, "unit": "mil", "minx": 100, "miny": 0,
                            "maxx": 200, "maxy": 100})[0] == pytest.approx(2.54)


def test_align_offset_without_pads_and_with_broken_snapshot(monkeypatch):
    assert align_offset(None, 1.0, None, [])["method"] == "same_coords"

    def broken(*_args, **_kwargs):
        raise RuntimeError("broken outline")

    monkeypatch.setattr("src.domain.design_geometry.outline_segments", broken)
    got = align_offset(_outline_doc(), 1.0,
                       {"found": True, "unit": "mm", "minx": 0, "miny": 0,
                        "maxx": 10, "maxy": 8}, [{"x": 5, "y": 5}])
    assert got["method"] == "no_outline"


def test_align_offset_rejects_absurd_translation():
    got = align_offset(_outline_doc(), 1.0,
                       {"found": True, "unit": "mm", "minx": 5000, "miny": 0,
                        "maxx": 5010, "maxy": 8}, [{"x": 5, "y": 5}])
    assert got["ok"] is False and got["method"] == "draw_size"
    assert "明显不合理" in got["reason"]


def test_analyze_stops_when_export_pads_cannot_be_aligned():
    doc = {"design": {"comps": [
        {"class": "BOARD GEOMETRY", "subclass": "OUTLINE",
         "points": [{"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 8},
                    {"x": 0, "y": 8}, {"x": 0, "y": 0}]},
        segment(0, 1, 10, 1, width=0.1),
    ]}}
    inventory = {"pads": [{"x_mm": 100, "y_mm": 100, "w_mm": 1, "h_mm": 1,
                           "refdes": "U1"}]}
    got = analyze(doc, 1.0, inventory=inventory,
                  quickview={"found": True, "unit": "mm", "minx": 0, "miny": 0,
                             "maxx": 10, "maxy": 8})
    assert got["ok"] is True
    assert got["clearance"]["ok"] is False
    assert any("坐标对齐" in text for text in got["reasons"])
