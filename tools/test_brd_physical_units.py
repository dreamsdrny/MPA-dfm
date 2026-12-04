"""Unit coverage for the physical capability rules.

`src.domain.brd_physical` was only reached through the full BRD pipeline, so
most of its "data missing" branches never ran.  These tests drive each
capability with an explicit fake evidence context: the point is to prove that
missing evidence becomes `unavailable` with an actionable howto, while measured
evidence produces the documented INFO/PASS/WARN statement.
"""
from types import SimpleNamespace

import pytest

from src.domain import brd_physical as physical
from src.domain.brd_model import INFO, PASS, UNAVAILABLE, WARN


def _seg(kind, layer="TOP", width=0.0, has_width=False, length=1.0, arc=False,
         pts=None):
    return {"kind": kind, "layer": layer, "width_mm": width,
            "has_width": has_width, "length_mm": length, "arc": arc,
            "pts": pts or [(0.0, 0.0), (1.0, 0.0)]}


def fake_ctx(design=None, segs=None, exports=None, etch_layers=None,
             scale_confident=True, has_snapshot=True, has_scale=True, scale=1.0):
    design = design or {}
    segs = list(segs or [])
    ctx = SimpleNamespace(
        design=design,
        exports=exports or {},
        snapshot=None,
        shared={},
        scale_confident=scale_confident,
        has_snapshot=has_snapshot,
        has_scale=has_scale,
        scale_mm_per_unit=scale,
        raw_entries=[],
        layers=list(design.get("layers") or []),
        layer_count=design.get("layer_count"),
        etch_layers=list(etch_layers or []),
        howto_stackup=lambda: "提供叠层报告",
        howto_components_xy=lambda: "导出 Placement",
        howto_holes_xy=lambda: "导出 NC Drill",
    )
    ctx.segments = lambda kinds=(): [s for s in segs if not kinds or s["kind"] in kinds]
    ctx.segments_by_layer = lambda kinds: _by_layer(ctx.segments(kinds))
    ctx.xml_nodes = lambda _entry: []
    ctx.note = lambda _text: None
    return ctx


def _by_layer(segs):
    out = {}
    for seg in segs:
        out.setdefault(seg["layer"], []).append(seg)
    return out


def metric(result, label):
    return next(row for row in result.metrics if row["label"] == label)


# ---------------------------------------------------------- board geometry
def _outline_segs():
    pts = [(0, 0), (10, 0), (10, 8), (0, 8), (0, 0)]
    return [_seg("outline", "OUTLINE", pts=[pts[i], pts[i + 1]]) for i in range(4)]


def test_board_geometry_reports_size_and_closed_ring(monkeypatch):
    monkeypatch.setattr(physical.facts, "region_areas", lambda _ctx: {
        "ok": True, "width_mm": 10.0, "height_mm": 8.0,
        "bbox_area_mm2": 80.0, "polygon_area_mm2": 78.5, "outline_count": 1})
    got = physical.cap_board_geometry(fake_ctx(segs=_outline_segs()))
    assert got.status == PASS
    assert metric(got, "板宽")["value"] == 10.0
    assert metric(got, "闭合环数量")["value"] == 1
    assert "板尺寸 10.0 × 8.0 mm" in got.summary


def test_board_geometry_without_outline_is_unavailable(monkeypatch):
    monkeypatch.setattr(physical.facts, "region_areas",
                        lambda _ctx: {"ok": False, "reason": "没有板框"})
    got = physical.cap_board_geometry(fake_ctx())
    assert got.status == UNAVAILABLE and got.missing
    assert "板框" in got.missing[0]


def test_board_geometry_carries_scale_warning(monkeypatch):
    monkeypatch.setattr(physical.facts, "region_areas", lambda _ctx: {
        "ok": True, "width_mm": 10.0, "height_mm": 8.0,
        "bbox_area_mm2": 80.0, "outline_count": 1})
    got = physical.cap_board_geometry(
        fake_ctx(segs=_outline_segs(), scale_confident=False))
    assert any("经验系数" in text for text in got.warnings)


def test_closed_loop_counter_ignores_zero_length_and_open_paths():
    zero = {"pts": [(0, 0), (0, 0)]}
    open_path = {"pts": [(1, 1), (2, 1), (3, 1)]}
    square = {"pts": [(0, 0), (5, 0), (5, 5), (0, 5), (0, 0)]}
    assert physical._count_closed_loops([zero, open_path, square]) == 1


# ----------------------------------------------------------------- stackup
def test_stackup_counts_signal_and_plane_layers_and_warns_missing_copper():
    design = {"layers": ["TOP", "GND", "BOTTOM"], "layer_count": 3}
    ctx = fake_ctx(design=design, etch_layers=["TOP", "BOTTOM"])
    got = physical.cap_stackup(ctx)
    assert got.status == PASS
    assert metric(got, "层数")["value"] == 3
    assert metric(got, "信号层")["value"] == 2
    assert metric(got, "平面层")["value"] == 1
    assert any("GND" in text for text in got.warnings)


def test_stackup_without_layers_is_unavailable():
    got = physical.cap_stackup(fake_ctx(design={}))
    assert got.status == UNAVAILABLE


def test_stackup_can_infer_names_from_layer_count_only():
    got = physical.cap_stackup(fake_ctx(design={"layer_count": 4}))
    assert got.status == PASS
    assert [row["层名"] for row in got.items] == ["TOP", "L2", "L3", "BOTTOM"]


def test_stackup_carries_explicit_layer_note():
    design = {"layer_count": 2, "layer_note": "叠层信息来自旧版预览"}
    got = physical.cap_stackup(fake_ctx(design=design))
    assert "叠层信息来自旧版预览" in got.warnings


# ----------------------------------------------------------- cross section
def test_cross_section_without_thickness_is_unavailable():
    got = physical.cap_cross_section(fake_ctx(design={"layer_count": 4}))
    assert got.status == UNAVAILABLE
    assert metric(got, "层数")["value"] == 4


def test_cross_section_reports_low_confidence_metadata_and_need():
    design = {"layer_count": 6, "board_thickness_mm": 1.6,
              "surface_finishes": ["ENIG"],
              "raw_note": {"notes": {"copper_oz": 1.0}}}
    got = physical.cap_cross_section(fake_ctx(design=design))
    assert got.status == INFO
    assert metric(got, "板厚")["value"] == 1.6
    assert metric(got, "成品铜厚")["value"] == 1.0
    assert metric(got, "表面处理")["value"] == "ENIG"
    assert got.missing and "介质厚度" in got.missing[0]
    assert any("置信度低" in text for text in got.warnings)


# --------------------------------------------------------------- copper
def test_copper_without_etch_is_unavailable():
    got = physical.cap_copper(fake_ctx())
    assert got.status == UNAVAILABLE


def test_copper_reports_layer_totals_and_width_distribution():
    segs = [
        _seg("etch", "TOP", 0.1, True, 10.0),
        _seg("etch", "TOP", 0.2, True, 5.0),
        _seg("etch", "BOTTOM", 0.0, False, 7.0),
    ]
    got = physical.cap_copper(fake_ctx(segs=segs))
    assert got.status == INFO
    assert metric(got, "铜箔层数")["value"] == 2
    assert metric(got, "铜箔图形总数")["value"] == 3
    assert metric(got, "最小线宽")["value"] == 0.1
    assert metric(got, "不同线宽种类")["value"] == 2


def test_copper_warns_when_widths_are_missing_or_scale_is_weak():
    segs = [_seg("etch", "TOP", 0.0, False, 3.0)]
    got = physical.cap_copper(fake_ctx(segs=segs, scale_confident=False))
    assert got.status == INFO
    assert any("没有线宽字段" in text for text in got.warnings)
    assert any("经验系数" in text for text in got.warnings)


# ----------------------------------------------------------- via structure
def _via_ctx():
    design = {
        "layer_count": 4,
        "via_padstacks": [
            {"name": "VIA60", "drill_mm": 0.3, "pad_mm": 0.6,
             "antipad_mm": 0.8, "annular_ring_mm": 0.15, "kind": "through",
             "kind_reason": "isThrough", "span": [1, 4]},
            {"name": "BBVIA", "drill_mm": 0.2, "pad_mm": 0.4,
             "kind": "blind", "kind_reason": "BBVia", "span": [1, 2]},
        ],
        "drill_rows": [
            {"size_mm": 0.3, "plating": "PTH", "qty": 10, "span": "1-4"},
            {"size_mm": 0.3, "plating": "PTH", "qty": 2, "span": "1-2"},
            {"size_mm": 0.2, "plating": "NPTH", "qty": 1},
        ],
        "hole_count": 13,
        "npth_holes": 1,
        "via_kind_unknown": ["MYSTERY"],
    }
    return fake_ctx(design=design)


def test_via_structure_reports_both_evidence_sources():
    got = physical.cap_via_structure(_via_ctx())
    assert got.status == INFO
    assert metric(got, "焊盘栈种类")["value"] == 2
    assert metric(got, "最小通孔（非工艺确认）")["value"] == 0.3
    assert metric(got, "最小盲/埋孔")["value"] == 0.2
    assert metric(got, "钻孔表孔径种类")["value"] == 2
    assert metric(got, "钻孔总数")["value"] == 13
    assert len(got.extra["drill_rows"]) == 2
    assert any("证据不足" in text for text in got.warnings)


def test_via_structure_without_data_is_unavailable():
    got = physical.cap_via_structure(fake_ctx())
    assert got.status == UNAVAILABLE


def test_via_structure_without_drills_asks_for_coordinates():
    design = {"via_padstacks": [{"name": "VIA", "drill_mm": 0.3,
                                 "pad_mm": 0.6, "kind": "through"}]}
    got = physical.cap_via_structure(fake_ctx(design=design))
    assert got.status == INFO
    assert any("坐标" in text for text in got.missing)


# ------------------------------------------------------------------ shape
def test_shape_without_copper_is_unavailable():
    got = physical.cap_shape(fake_ctx())
    assert got.status == UNAVAILABLE


def test_shape_reports_wide_and_arc_features_per_layer():
    segs = [
        _seg("etch", "TOP", 0.6, True, 4.0),
        _seg("etch", "TOP", 0.1, True, 2.0, arc=True),
        _seg("etch", "BOTTOM", 0.8, True, 6.0),
    ]
    got = physical.cap_shape(fake_ctx(segs=segs))
    assert got.status == INFO
    assert metric(got, "铜箔图形总数")["value"] == 3
    assert metric(got, "粗图形 (线宽 ≥0.5mm)")["value"] == 2
    assert metric(got, "圆弧图形")["value"] == 1
    assert got.missing and "填充" in got.missing[0]


# -------------------------------------------------------------- placement
def test_placement_without_coordinates_is_unavailable():
    design = {"components": {"ok": False, "reason": "无 Part.xml"}}
    got = physical.cap_placement(fake_ctx(design=design, exports={}))
    assert got.status == UNAVAILABLE
    assert any("XY" in text for text in got.missing)


def test_placement_without_coordinates_but_with_parts_is_info():
    design = {"components": {"ok": True, "count": 2, "by_category": {"电阻": 2}}}
    got = physical.cap_placement(fake_ctx(design=design, exports={}))
    assert got.status == INFO
    assert metric(got, "器件数")["value"] == 2


def test_placement_reports_range_sides_rotations_and_mismatch():
    design = {"components": {"ok": True, "count": 4,
                             "by_category": {"电阻": 2, "电容": 1}}}
    exports = {"components": [
        {"x_mm": 0.0, "y_mm": 0.0, "side": "TOP", "rotation": 90},
        {"x_mm": 10.0, "y_mm": 5.0, "side": "BOTTOM", "rotation": "bad"},
        {"x_mm": 5.0, "y_mm": 2.0, "side": "TOP", "rotation": 180},
    ]}
    got = physical.cap_placement(fake_ctx(design=design, exports=exports))
    assert got.status == PASS
    assert metric(got, "有坐标的器件")["value"] == 3
    assert metric(got, "布局跨度")["value"] == "10.00 × 5.00"
    assert any("不一致" in text for text in got.warnings)


def test_placement_handles_non_numeric_and_blank_rotation():
    exports = {"components": [
        {"x_mm": 1.0, "y_mm": 1.0, "side": "TOP", "rotation": "  "},
        {"x_mm": 2.0, "y_mm": 2.0, "side": "TOP", "rotation": "n/a"},
    ]}
    got = physical.cap_placement(fake_ctx(exports=exports))
    assert got.status == PASS
    rotations = {row["旋转角"] for row in got.items}
    assert "未知角度" in rotations


# ----------------------------------------------------------- pad geometry
def test_pad_geometry_unavailable_carries_reasons(monkeypatch):
    monkeypatch.setattr(physical, "_pad_analysis",
                        lambda _ctx: {"ok": False, "reason": "没有焊盘",
                                      "reasons": ["导出缺失", ""]})
    got = physical.cap_pad_geometry(fake_ctx())
    assert got.status == UNAVAILABLE
    assert "没有焊盘" in got.missing[0]
    assert "导出缺失" in got.warnings


def _pad_result(named=2, pitch=0.5):
    return {
        "ok": True,
        "pads": {"count": 4, "named": named},
        "grouped": 1,
        "sources": ["导出焊盘"],
        "reasons": ["快照缺失"],
        "rows": [{
            "器件": "U1", "焊盘数": 4, "最小焊盘mm": 0.2, "最大焊盘mm": 0.3,
            "引脚间距mm": pitch, "主间距mm": pitch, "焊盘间距mm": 0.1,
        }],
    }


def test_pad_geometry_warns_below_assembly_pitch_screen(monkeypatch):
    monkeypatch.setattr(physical, "_pad_analysis", lambda _ctx: _pad_result(pitch=0.1))
    got = physical.cap_pad_geometry(fake_ctx())
    assert got.status == WARN
    assert metric(got, "最小引脚间距")["value"] == 0.1
    assert any("专项制造符合性分析" in text for text in [got.summary])
    assert any("聚类" in text for text in got.warnings)


def test_pad_geometry_passes_above_screen_and_keeps_export_confidence(monkeypatch):
    monkeypatch.setattr(physical, "_pad_analysis",
                        lambda _ctx: _pad_result(named=4, pitch=0.5))
    got = physical.cap_pad_geometry(fake_ctx())
    assert got.status == INFO
    assert metric(got, "带位号的焊盘")["value"] == 4
    assert "不低于筛查线" in got.summary
    assert got.extra["pad_geometry"]["ok"] is True


def test_pad_geometry_without_pitch_uses_generic_summary(monkeypatch):
    monkeypatch.setattr(physical, "_pad_analysis",
                        lambda _ctx: {
                            "ok": True, "pads": {"count": 1, "named": 0},
                            "grouped": 1, "sources": [], "reasons": [],
                            "rows": [{"器件": "簇#1", "焊盘数": 1}],
                        })
    got = physical.cap_pad_geometry(fake_ctx())
    assert got.status == INFO
    assert "明细见下表" in got.summary


def test_pad_analysis_caches_and_converts_geometry_errors(monkeypatch):
    calls = []

    def fake_analyze(*args, **kwargs):
        calls.append((args, kwargs))
        return {"ok": True, "marker": "once"}

    monkeypatch.setattr("src.domain.pad_geometry.analyze", fake_analyze)
    ctx = fake_ctx(design={"raw_note": {"quickview": {"found": False}}})
    first = physical._pad_analysis(ctx)
    second = physical._pad_analysis(ctx)
    assert first is second and first["marker"] == "once"
    assert len(calls) == 1
    assert calls[0][1]["quickview"] is None

    def broken(*_args, **_kwargs):
        raise ValueError("bad snapshot")

    monkeypatch.setattr("src.domain.pad_geometry.analyze", broken)
    ctx = fake_ctx()
    got = physical._pad_analysis(ctx)
    assert got["ok"] is False and "焊盘几何解析失败" in got["reason"]
