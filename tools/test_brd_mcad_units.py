"""MCAD export capabilities: DXF entities, readiness rows and evidence paths.

All geometry is synthetic.  The tests pin the documented contract that the tool
only generates DXF and never claims a CAD/MCAD export it cannot produce.
"""
import os
from types import SimpleNamespace

import pytest

from src.adapters import brd_mcad


class FakeContext:
    def __init__(self, design=None, segments=None, exports=None, objects=None,
                 raw_entries=None, has_snapshot=False, scale_confident=True,
                 out_dir="", brd_path="", board_name="board"):
        self.design = design or {}
        self._segments = segments or {}
        self.exports = exports or {}
        self.objects = objects or {}
        self.raw_entries = raw_entries or []
        self.has_snapshot = has_snapshot
        self.scale_confident = scale_confident
        self.out_dir = out_dir
        self.brd_path = brd_path
        self.board_name = board_name
        self.export_files = []
        self.extra_dirs = []

    def segments(self, kinds=None):
        if not kinds:
            return [seg for values in self._segments.values() for seg in values]
        return [seg for kind in kinds for seg in self._segments.get(kind, [])]

    @property
    def has_components_xy(self):
        return bool(self.exports.get("components"))

    def howto_components_xy(self):
        return "placement"

    def howto_holes_xy(self):
        return "drill"

    def howto_stackup(self):
        return "stackup"


def fake_facts(monkeypatch, *, area=None, components=None, drills=None,
               warning=None, lines=None):
    facts = SimpleNamespace(
        region_areas=lambda ctx: area if area is not None
        else {"ok": False, "reason": "没有板框"},
        components=lambda ctx: components if components is not None
        else {"ok": False, "reason": "无 Part.xml"},
        drill_by_size=lambda ctx: drills or [],
        geometry_warning=lambda ctx: warning,
        outline_polylines=lambda ctx: lines or [],
    )
    monkeypatch.setattr(brd_mcad, "facts", facts)
    return facts


def square_segments(size=10.0):
    corners = [(0.0, 0.0), (size, 0.0), (size, size), (0.0, size)]
    segs = []
    for index in range(4):
        a = corners[index]
        b = corners[(index + 1) % 4]
        segs.append({"kind": "outline", "layer": "BOARD GEOMETRY/OUTLINE",
                     "pts": [a, b], "length_mm": size})
    return segs, [[(0.0, 0.0), (size, 0.0), (size, size), (0.0, size)]]


def test_safe_file_and_layer_names():
    assert brd_mcad._safe_file('a<b>:c/d\\e|f?g*') == "a_b_c_d_e_f_g_"
    assert brd_mcad._safe_file("  ") == "board"
    assert brd_mcad._safe_file("ok", "x") == "ok"

    assert brd_mcad._dxf_layer_name(" silk screen/top ") == "SILK_SCREEN_TOP"
    assert brd_mcad._dxf_layer_name("", "OTHER") == "OTHER"
    assert len(brd_mcad._dxf_layer_name("x" * 60)) == brd_mcad._DXF_LAYER_MAX


def test_side_and_layer_mapping():
    assert brd_mcad._side_of("TOP") == "TOP"
    assert brd_mcad._side_of("x_B") == "BOTTOM"
    assert brd_mcad._side_of("") == ""

    assert brd_mcad._dxf_layer_of({"kind": "outline"}) == "OUTLINE"
    assert brd_mcad._dxf_layer_of({"kind": "keepin"}) == "KEEPIN"
    assert brd_mcad._dxf_layer_of({"kind": "silk", "layer": "SILKSCREEN_TOP"}) == "SILKSCREEN_TOP"
    assert brd_mcad._dxf_layer_of({"kind": "silk"}) == "SILKSCREEN"
    assert brd_mcad._dxf_layer_of({"kind": "assembly", "subclass": "BOTTOM"}) == "ASSEMBLY_BOTTOM"
    assert brd_mcad._dxf_layer_of({"kind": "assembly"}) == "ASSEMBLY"
    assert brd_mcad._dxf_layer_of({"kind": "etch", "layer": "L1/TOP"}) == "L1_TOP"
    assert brd_mcad._dxf_layer_of({}) == "OTHER"


def test_coordinate_helpers_and_pair():
    assert brd_mcad._c4(1.23456) == "1.2346"
    assert brd_mcad._a6(1.2345678) == "1.234568"
    assert brd_mcad._pair(10, "x") == ["10", "x"]


def test_closed_detection_and_circle_from_three_points():
    assert brd_mcad._is_closed([(0, 0), (1, 0)]) is False
    assert brd_mcad._is_closed([(0, 0), (1, 0), (0, 0)]) is True
    assert brd_mcad._is_closed([(0, 0), (1, 0), (1.5, 0)]) is False

    assert brd_mcad._circle_from_3pts((0, 0), (1, 0), (2, 0)) is None
    center = brd_mcad._circle_from_3pts((1, 0), (-1, 0), (0, 1))
    assert center == pytest.approx((0.0, 0.0))


def test_norm_degrees_snaps_noise():
    assert brd_mcad._norm_deg(0.0) == 0.0
    assert brd_mcad._norm_deg(2 * 3.141592653589793) == 0.0
    assert brd_mcad._norm_deg(3.141592653589793 / 2) == 90.0


def test_arc_entity_requires_three_points():
    assert brd_mcad._arc_entity("L", [(0, 0), (1, 0)], 1.0) is None


def test_arc_entity_rejects_collinear_and_zero_radius():
    assert brd_mcad._arc_entity("L", [(0, 0), (1, 0), (2, 0)], 1.0) is None
    assert brd_mcad._arc_entity("L", [(0, 0), (0, 0), (0, 0)], 1.0) is None


def test_arc_entity_builds_circle_when_endpoints_match():
    pts = [(1, 0), (0, 1), (-1, 0), (0, -1), (1, 0)]
    entity = brd_mcad._arc_entity("L", pts, 1.0)
    assert entity["type"] == "circle"
    assert entity["center"] == pytest.approx((0.0, 0.0))
    assert entity["radius"] == pytest.approx(1.0)


def test_arc_entity_builds_forward_and_reversed_arcs():
    forward = [(1, 0), (0.707, 0.707), (0, 1), (-0.707, 0.707), (-1, 0)]
    entity = brd_mcad._arc_entity("L", forward, 1.0)
    assert entity["type"] == "arc"
    assert (entity["start_deg"], entity["end_deg"]) == pytest.approx((0.0, 180.0))

    reversed_arc = [(1, 0), (0.707, 0.707), (-1, 0), (0.707, 0.707), (0, 1)]
    entity = brd_mcad._arc_entity("L", reversed_arc, 1.0)
    assert entity["type"] == "arc"
    assert (entity["start_deg"], entity["end_deg"]) == pytest.approx((90.0, 0.0))


def test_point_polyline_distance_edges():
    assert brd_mcad._point_polyline_dist((0, 0), []) == float("inf")
    assert brd_mcad._point_polyline_dist((2, 0), [(1, 0), (1, 0)]) == pytest.approx(1.0)
    assert brd_mcad._point_polyline_dist((1, 2), [(0, 0), (2, 0)]) == pytest.approx(2.0)


def test_board_edge_segments_filters_and_limits():
    assert brd_mcad._board_edge_segments([], None) == []
    assert brd_mcad._board_edge_segments([{}] * 2001, [[(0, 0), (1, 0)]]) == []

    segs = [{"pts": [(0, 0)]}, {"pts": [(0, 0), (10, 0)]},
            {"pts": [(0, 20), (10, 20)]}]
    kept = brd_mcad._board_edge_segments(segs, [[(0, 0), (10, 0)]])
    assert kept == [segs[1]]


def test_seg_length_prefers_metric_and_falls_back():
    assert brd_mcad._seg_length_mm({"length_mm": 7}) == 7.0
    assert brd_mcad._seg_length_mm({"length_mm": "bad", "pts": [(0, 0), (3, 4)]}) == 5.0
    assert brd_mcad._seg_length_mm({}) == 0.0


def test_outline_entity_variants():
    assert brd_mcad._outline_entity([("bad", 1), (0, 0)]) is None
    assert brd_mcad._outline_entity([(0, 0), (1, 1)])["type"] == "line"
    poly = brd_mcad._outline_entity([(0, 0), (1, 0), (1, 1), (0, 0)])
    assert poly["type"] == "polyline" and poly["closed"] is True


def test_polyline_entity_dedup_and_invalid_pairs():
    assert brd_mcad._polyline_entity("L", [("bad", 1), (0, 0)]) is None
    line = brd_mcad._polyline_entity("L", [(0, 0), (0, 0), (1, 0)])
    assert line["pts"] == [(0, 0), (1, 0)]
    assert line["closed"] is False


def test_dxf_entities_for_seg_all_branches():
    assert brd_mcad._dxf_entities_for_seg({"pts": [("x", 1)]}) == []
    line = brd_mcad._dxf_entities_for_seg({"layer": "L", "pts": [(0, 0), (1, 0)]})
    assert line[0]["type"] == "line"

    poly = brd_mcad._dxf_entities_for_seg({"layer": "L", "pts": [(0, 0), (1, 0), (1, 1)]})
    assert poly[0]["type"] == "polyline"

    arc = brd_mcad._dxf_entities_for_seg(
        {"layer": "L", "arc": True, "radius_mm": "bad",
         "pts": [(1, 0), (0.707, 0.707), (0, 1), (-0.707, 0.707), (-1, 0)]})
    assert arc[0]["type"] == "arc"

    fallback = brd_mcad._dxf_entities_for_seg(
        {"layer": "L", "arc": True, "pts": [(0, 0), (1, 0), (2, 0)]})
    assert fallback[0]["type"] == "polyline"


def test_entity_points_and_lengths():
    assert brd_mcad._entity_points({"type": "line", "a": (0, 0), "b": (3, 4)}) == [(0, 0), (3, 4)]
    assert brd_mcad._entity_points({"type": "polyline", "pts": [(1, 1)]}) == [(1, 1)]
    pts = brd_mcad._entity_points({"type": "arc", "center": (1, 2), "radius": 3})
    assert pts == [(-2, -1), (4, 5)]
    assert brd_mcad._entity_points({"type": "unknown"}) == []

    assert brd_mcad._entity_length_mm({"type": "line", "a": (0, 0), "b": (3, 4)}) == 5.0
    assert brd_mcad._entity_length_mm(
        {"type": "polyline", "pts": [(0, 0), (1, 0), (1, 0)], "closed": True}) == 2.0
    assert brd_mcad._entity_length_mm({"type": "circle", "radius": 1}) == pytest.approx(6.283185)
    assert brd_mcad._entity_length_mm(
        {"type": "arc", "radius": 1, "start_deg": 0, "end_deg": 90}) == pytest.approx(1.570796)
    assert brd_mcad._entity_length_mm({"type": "unknown"}) == 0.0


def test_extents_prefer_outline_then_all_then_zero():
    outline = {"type": "line", "layer": "OUTLINE", "a": (0, 0), "b": (2, 3)}
    other = {"type": "line", "layer": "SILK", "a": (10, 10), "b": (20, 20)}
    assert brd_mcad._dxf_extents([outline, other]) == (0.0, 0.0, 2.0, 3.0)
    assert brd_mcad._dxf_extents([other]) == (10.0, 10.0, 20.0, 20.0)
    assert brd_mcad._dxf_extents([]) == (0.0, 0.0, 0.0, 0.0)


def test_sort_layers_and_entity_lines():
    line = {"type": "line", "layer": "OUTLINE", "a": (1, 1), "b": (2, 2)}
    poly = {"type": "polyline", "layer": "OUTLINE", "pts": [(0, 0), (1, 0)],
            "closed": False}
    arc = {"type": "arc", "layer": "SILK", "center": (0, 0), "radius": 1,
           "start_deg": 0, "end_deg": 90}
    circle = {"type": "circle", "layer": "SILK", "center": (0, 0), "radius": 1}
    assert brd_mcad._entity_sort_key(poly) < brd_mcad._entity_sort_key(line)
    assert brd_mcad._used_layers([circle, line, arc]) == ["OUTLINE", "SILK"]

    for entity in (line, poly, arc, circle):
        assert brd_mcad._entity_lines(entity)
    assert brd_mcad._entity_lines({"type": "unknown", "layer": "L"}) == []


def test_build_dxf_without_explicit_extents():
    text = brd_mcad._build_dxf([
        {"type": "line", "layer": "OUTLINE", "a": (0, 0), "b": (1, 1)},
        {"type": "polyline", "layer": "SILKSCREEN_TOP", "pts": [(0, 0), (1, 0)],
         "closed": False},
    ])
    assert "AC1009" in text
    assert "LWPOLYLINE" not in text
    assert text.endswith("EOF\n")


def test_layer_stats_counts_each_entity_type():
    rows = brd_mcad._layer_stats([
        {"type": "line", "layer": "OUTLINE", "a": (0, 0), "b": (1, 0)},
        {"type": "arc", "layer": "OUTLINE", "center": (0, 0), "radius": 1,
         "start_deg": 0, "end_deg": 90},
        {"type": "polyline", "layer": "SILK", "pts": [(0, 0), (1, 0)], "closed": False},
        {"type": "circle", "layer": "CUSTOM", "center": (0, 0), "radius": 1},
    ])
    outline = next(row for row in rows if row["DXF 图层"] == "OUTLINE")
    assert outline["LINE 数"] == 1 and outline["ARC 数"] == 1
    assert next(row for row in rows if row["DXF 图层"] == "SILK")["POLYLINE 数"] == 1
    assert next(row for row in rows if row["DXF 图层"] == "CUSTOM")["ARC 数"] == 1


def test_count_closed_loops_ignores_degenerate_edges():
    loop = [{"pts": [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]}]
    assert brd_mcad._count_closed_loops(loop) == 1
    assert brd_mcad._count_closed_loops([{"pts": [(0, 0), (0, 0)]}]) == 0
    assert brd_mcad._count_closed_loops(
        [{"pts": [(0, 0), (1, 0)]}, {"pts": [(1, 0), (2, 0)]}]) == 0


def test_mcad_dir_prefers_out_dir_brd_dir_and_temp(tmp_path, monkeypatch):
    out = tmp_path / "out"
    ctx = FakeContext(out_dir=str(out))
    assert brd_mcad._mcad_dir(ctx) == str(out / "mcad")

    board = tmp_path / "board.brd"
    ctx = FakeContext(brd_path=str(board))
    assert brd_mcad._mcad_dir(ctx) == str(tmp_path / "mcad")

    monkeypatch.setattr(brd_mcad.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    ctx = FakeContext()
    assert brd_mcad._mcad_dir(ctx) == str(tmp_path / "tmp" / "mcad")


def test_write_csv_uses_bom_and_ignores_extra_keys(tmp_path):
    path = tmp_path / "rows.csv"
    brd_mcad._write_csv(str(path), ["a", "b"], [{"a": 1, "b": None, "c": "x"}])
    text = path.read_text(encoding="utf-8-sig")
    assert text.startswith("a,b")
    assert "\n1,\n" in text


def test_user_files_collects_explicit_and_directory_entries(tmp_path, monkeypatch):
    first = tmp_path / "a.step"
    second = tmp_path / "b.STEP"
    first.write_text("a", encoding="utf-8")
    second.write_text("b", encoding="utf-8")
    broken = tmp_path / "c.txt"
    broken.write_text("c", encoding="utf-8")

    board = tmp_path / "board.brd"
    board.write_text("x", encoding="utf-8")
    ctx = FakeContext(brd_path=str(board), out_dir=str(tmp_path),
                      exports={})
    ctx.export_files = [str(first), str(first), 5]
    ctx.extra_dirs = [str(tmp_path / "missing")]
    found = brd_mcad._user_files(ctx, (".step",))
    assert found == [os.path.abspath(str(first)), os.path.abspath(str(second))]

    def broken_listdir(directory):
        raise OSError("denied")

    monkeypatch.setattr(brd_mcad.os, "listdir", broken_listdir)
    assert brd_mcad._user_files(FakeContext(brd_path=str(board), out_dir=str(tmp_path)),
                                (".step",)) == []


def test_file_brief_handles_missing_file(tmp_path):
    text = brd_mcad._file_brief([str(tmp_path / "missing.step")])
    assert "0KB" in text


def test_board_edge_segs_requires_lines_and_enough_length(monkeypatch):
    segs, lines = square_segments()
    ctx = FakeContext(segments={"outline": segs})
    monkeypatch.setattr(brd_mcad.facts, "outline_polylines", lambda ctx: [])
    assert brd_mcad._board_edge_segs(ctx) == []

    monkeypatch.setattr(brd_mcad.facts, "outline_polylines", lambda ctx: lines)
    assert len(brd_mcad._board_edge_segs(ctx)) == 4

    short = [{"kind": "outline", "pts": [(0, 0), (1, 0)], "length_mm": 1}]
    ctx = FakeContext(segments={"outline": short})
    assert brd_mcad._board_edge_segs(ctx) == []


def test_cap_dxf_keeps_arc_segments_and_reports(tmp_path, monkeypatch):
    segs, lines = square_segments()
    fake_facts(monkeypatch, area={"ok": True, "width_mm": 10, "height_mm": 10,
                                  "outline_count": 1}, lines=lines)
    ctx = FakeContext(segments={"outline": segs,
                                 "keepin": [{"layer": "ROUTE KEEPIN", "pts": [(0, 0), (1, 0)]}],
                                 "silk": [{"layer": "SILKSCREEN_TOP", "pts": [(0, 0), (1, 0)]}],
                                 "assembly": [{"layer": "ASSEMBLY_BOTTOM", "pts": [(0, 0), (1, 0)]}]},
                      out_dir=str(tmp_path))
    ctx.brd_path = str(tmp_path / "board.brd")
    result = brd_mcad.cap_dxf(ctx)
    assert result.status == "pass"
    assert result.extra["entity_count"] == 7
    assert os.path.isfile(result.extra["dxf_path"])
    assert "R12" in result.summary


def test_cap_dxf_falls_back_to_polylines_and_warns(tmp_path, monkeypatch):
    _, lines = square_segments()
    fake_facts(monkeypatch, area={"ok": False, "reason": "no"}, lines=lines,
               warning="快照坐标不可靠")
    ctx = FakeContext(segments={}, out_dir=str(tmp_path), scale_confident=False)
    result = brd_mcad.cap_dxf(ctx)
    assert result.status == "warn"
    assert result.extra["entity_count"] == 1
    assert "DXF 尺寸可能不准" in result.summary


def test_cap_dxf_uses_raw_segments_when_no_outline_lines(tmp_path, monkeypatch):
    segs, _ = square_segments()
    fake_facts(monkeypatch, area={"ok": True, "width_mm": 10, "height_mm": 10,
                                  "outline_count": 1}, lines=[])
    ctx = FakeContext(segments={"outline": segs}, out_dir=str(tmp_path))
    result = brd_mcad.cap_dxf(ctx)
    assert result.status == "pass"
    assert result.extra["entity_count"] == 4


def test_cap_dxf_unavailable_without_geometry(tmp_path, monkeypatch):
    fake_facts(monkeypatch, area={"ok": False, "reason": "no"}, lines=[],
               warning="warn")
    ctx = FakeContext(segments={}, out_dir=str(tmp_path))
    result = brd_mcad.cap_dxf(ctx)
    assert result.status == "unavailable"
    assert result.warnings == ["warn"]


def build_idf_facts(monkeypatch, *, area, components, drills, lines):
    fake_facts(monkeypatch, area=area, components=components, drills=drills,
               lines=lines)


def test_idf_readiness_rows_all_present(monkeypatch):
    build_idf_facts(
        monkeypatch,
        area={"ok": True, "width_mm": 10, "height_mm": 20, "outline_count": 1},
        components={"ok": True, "count": 2},
        drills=[{"diameter_mm": 1.0}],
        lines=[[(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]])
    segs, _ = square_segments()
    ctx = FakeContext(
        design={"board_thickness_mm": 1.6},
        segments={"assembly": [{"pts": [(0, 0), (1, 0)]}],
                  "keepin": [{"pts": [(0, 0), (1, 0)]}],
                  "outline": segs},
        exports={"components": [{"refdes": "R1", "rotation": 0}],
                 "holes": [{"x": 1, "y": 2}]},
        objects={"IDF/board.idf": b""})
    monkeypatch.setattr(brd_mcad, "_board_edge_segs", lambda ctx: segs)
    rows = brd_mcad._idf_readiness_rows(ctx)
    by_item = {row["项目"]: row for row in rows}
    assert by_item["板外形 (Board Outline)"]["状态"].startswith("✔")
    assert by_item["板厚 (IDF 头里要写)"]["状态"].startswith("△")
    assert by_item["器件位号清单 (refdes)"]["状态"].startswith("✔")
    assert by_item["器件 XY 坐标"]["状态"].startswith("✔")
    assert by_item["器件旋转角 / 面别"]["状态"].startswith("✔")
    assert by_item["板边开槽 / 内孔"]["状态"].startswith("✔")
    assert by_item[".brd 归档里的 IDF/IDX 数据段"]["状态"].startswith("✔")


def test_idf_readiness_rows_all_missing(monkeypatch):
    build_idf_facts(
        monkeypatch,
        area={"ok": False, "reason": "没有板框"},
        components={"ok": False, "reason": "无 Part.xml"},
        drills=[],
        lines=[])
    ctx = FakeContext(design={}, segments={}, exports={}, objects={})
    monkeypatch.setattr(brd_mcad, "_board_edge_segs", lambda ctx: [])
    rows = brd_mcad._idf_readiness_rows(ctx)
    statuses = {row["项目"]: row["状态"] for row in rows}
    for item in ("板外形 (Board Outline)", "板厚 (IDF 头里要写)",
                 "器件位号清单 (refdes)", "器件 XY 坐标",
                 "器件旋转角 / 面别", "封装占位外形 (Place Bound)",
                 "安装孔 / 定位孔坐标", "禁布区 / 限高区 (Keepin)",
                 "板边开槽 / 内孔", ".brd 归档里的 IDF/IDX 数据段"):
        assert statuses[item].startswith("✘")


def test_idf_readiness_rows_partial_rotation_and_single_loop(monkeypatch):
    build_idf_facts(
        monkeypatch,
        area={"ok": True, "width_mm": 10, "height_mm": 10, "outline_count": 1},
        components={"ok": True, "count": 2},
        drills=[{"diameter_mm": 1.0}],
        lines=[[(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]])
    segs, _ = square_segments()
    ctx = FakeContext(
        design={"board_thickness_mm": 1.6},
        segments={"assembly": [], "keepin": [], "outline": segs},
        exports={"components": [{"refdes": "R1", "rotation": 0},
                               {"refdes": "R2", "rotation": None}], "holes": []},
        objects={})
    monkeypatch.setattr(brd_mcad, "_board_edge_segs", lambda ctx: segs)
    rows = brd_mcad._idf_readiness_rows(ctx)
    rotation = next(row for row in rows if row["项目"] == "器件旋转角 / 面别")
    assert rotation["状态"].startswith("△")
    assert "1 条缺旋转角" in rotation["缺什么"]
    assert next(row for row in rows if row["项目"] == "安装孔 / 定位孔坐标")["状态"].startswith("✘")
    assert next(row for row in rows if row["项目"] == "禁布区 / 限高区 (Keepin)")["状态"].startswith("✘")


def test_idf_readiness_rows_drills_without_coordinates(monkeypatch):
    build_idf_facts(
        monkeypatch,
        area={"ok": True, "width_mm": 10, "height_mm": 10, "outline_count": 1},
        components={"ok": True, "count": 2},
        drills=[{"diameter_mm": 1.0}],
        lines=[[(0, 0), (10, 0)]])
    ctx = FakeContext(design={}, segments={}, exports={}, objects={})
    monkeypatch.setattr(brd_mcad, "_board_edge_segs", lambda ctx: [])
    rows = brd_mcad._idf_readiness_rows(ctx)
    holes = next(row for row in rows if row["项目"] == "安装孔 / 定位孔坐标")
    assert "1 种孔径" in holes["现有数据 / 来源"]
    loops = next(row for row in rows if row["项目"] == "板边开槽 / 内孔")
    assert loops["状态"].startswith("△")


def test_idf_readiness_rows_multiple_loops(monkeypatch):
    build_idf_facts(
        monkeypatch,
        area={"ok": True, "width_mm": 10, "height_mm": 10, "outline_count": 1},
        components={"ok": True, "count": 1},
        drills=[],
        lines=[[(0, 0), (10, 0)]])
    ctx = FakeContext(design={}, segments={}, exports={}, objects={})
    loops = [
        {"pts": [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]},
        {"pts": [(2, 2), (3, 2), (3, 3), (2, 3), (2, 2)]},
    ]
    monkeypatch.setattr(brd_mcad, "_board_edge_segs", lambda ctx: loops)
    rows = brd_mcad._idf_readiness_rows(ctx)
    slot = next(row for row in rows if row["项目"] == "板边开槽 / 内孔")
    assert slot["状态"].startswith("✔")
    assert "2 个" in slot["现有数据 / 来源"]


def test_cap_idf_and_cap_idx_write_readiness_csv(tmp_path, monkeypatch):
    build_idf_facts(
        monkeypatch,
        area={"ok": True, "width_mm": 10, "height_mm": 10, "outline_count": 1},
        components={"ok": True, "count": 1},
        drills=[],
        lines=[[(0, 0), (10, 0)]])
    ctx = FakeContext(design={}, segments={}, exports={}, objects={},
                      out_dir=str(tmp_path))
    result = brd_mcad.cap_idf(ctx)
    assert result.status == "unavailable"
    assert os.path.isfile(result.artifacts[0]["path"])

    monkeypatch.setattr(brd_mcad, "_user_files", lambda ctx, suffixes: [])
    result = brd_mcad.cap_idx(ctx)
    assert "两侧基准文件都没有" in result.summary
    assert os.path.isfile(result.artifacts[0]["path"])


def test_cap_idx_reports_found_files_without_overclaiming(tmp_path, monkeypatch):
    idx = tmp_path / "a.idx"
    idx.write_text("x", encoding="utf-8")
    monkeypatch.setattr(brd_mcad, "_user_files", lambda ctx, suffixes: [str(idx)])
    ctx = FakeContext(out_dir=str(tmp_path))
    result = brd_mcad.cap_idx(ctx)
    assert "发现 1 个候选" in result.summary
    assert result.warnings and "尚未实现" in result.warnings[0]
    assert result.extra["found_files"] == [str(idx)]


def test_three_d_evidence_objects_fields_and_name_hint(tmp_path):
    board = tmp_path / "3d_board.brd"
    board.write_text("x", encoding="utf-8")
    ctx = FakeContext(
        objects={"STEP/model": b"", "misc": b""},
        has_snapshot=True,
        raw_entries=[{"class": "PACKAGE GEOMETRY", "subclass": "3D"},
                     {"z": 1.0, "other": 2},
                     "not-a-dict",
                     {"class": "x", "subclass": "y"}],
        brd_path=str(board), board_name="3d_board")
    evidence = brd_mcad._three_d_evidence(ctx)
    assert evidence["objects"] == ["STEP/model"]
    assert evidence["objects_total"] == 1
    assert evidence["snapshot"]
    assert evidence["name_hint"] is True


def test_three_d_evidence_stops_after_five_snapshot_hits(tmp_path):
    ctx = FakeContext(
        has_snapshot=True,
        raw_entries=[{"class": "3D", "subclass": "MODEL"} for _ in range(6)])
    evidence = brd_mcad._three_d_evidence(ctx)
    assert len(evidence["snapshot"]) == 5


def test_three_d_evidence_swallows_snapshot_errors(tmp_path, monkeypatch):
    class BrokenEntries:
        def __iter__(self):
            raise RuntimeError("boom")

    ctx = FakeContext(has_snapshot=True, raw_entries=BrokenEntries())
    ctx.raw_entries = BrokenEntries()
    evidence = brd_mcad._three_d_evidence(ctx)
    assert evidence["snapshot"] == []


def test_three_d_rows_with_and_without_files(tmp_path, monkeypatch):
    area = {"ok": True, "width_mm": 10, "height_mm": 10, "outline_count": 1}
    fake_facts(monkeypatch, area=area)
    ctx = FakeContext(design={"board_thickness_mm": 1.6})
    evidence = {"objects": [], "files": [], "snapshot": [], "name_hint": False}
    rows = brd_mcad._three_d_rows(ctx, evidence)
    assert any(row["状态"].startswith("✘") for row in rows)

    step = tmp_path / "a.step"
    step.write_text("x", encoding="utf-8")
    evidence = {"objects": ["STEP"], "files": [str(step)],
                "snapshot": ["字段: z"], "name_hint": False}
    rows = brd_mcad._three_d_rows(ctx, evidence)
    assert any(row["项目"] == "用户已有的三维文件" and row["状态"].startswith("✔")
               for row in rows)

    fake_facts(monkeypatch, area={"ok": False, "reason": "no"})
    ctx = FakeContext(design={})
    rows = brd_mcad._three_d_rows(ctx, {"objects": [], "files": [],
                                        "snapshot": [], "name_hint": False})
    assert any(row["项目"] == "板外形 (闭合轮廓)" and row["状态"].startswith("✘")
               for row in rows)


def test_cap_step_prefers_existing_files(tmp_path, monkeypatch):
    step = tmp_path / "a.step"
    step.write_text("x", encoding="utf-8")
    fake_facts(monkeypatch, area={"ok": True, "width_mm": 1, "height_mm": 1,
                                  "outline_count": 1})
    ctx = FakeContext(out_dir=str(tmp_path))
    monkeypatch.setattr(brd_mcad, "_user_files", lambda ctx, suffixes: [str(step)])
    result = brd_mcad.cap_step(ctx)
    assert result.status == "info"
    assert "用户已有的" in result.warnings[0]
    assert os.path.isfile(result.artifacts[0]["path"])


def test_cap_step_reports_archive_and_snapshot_evidence(tmp_path, monkeypatch):
    fake_facts(monkeypatch, area={"ok": True, "width_mm": 1, "height_mm": 1,
                                  "outline_count": 1})
    monkeypatch.setattr(brd_mcad, "_user_files", lambda ctx, suffixes: [])
    ctx = FakeContext(objects={"STEP/model": b""}, out_dir=str(tmp_path))
    result = brd_mcad.cap_step(ctx)
    assert "归档条目" in result.summary
    assert result.status == "info"

    ctx = FakeContext(has_snapshot=True, raw_entries=[{"class": "3D", "subclass": "MODEL"}],
                      out_dir=str(tmp_path))
    result = brd_mcad.cap_step(ctx)
    assert "内嵌快照" in result.summary


def test_cap_step_without_evidence_stays_unavailable_and_ignores_name_hint(tmp_path, monkeypatch):
    fake_facts(monkeypatch, area={"ok": True, "width_mm": 1, "height_mm": 1,
                                  "outline_count": 1})
    monkeypatch.setattr(brd_mcad, "_user_files", lambda ctx, suffixes: [])
    ctx = FakeContext(board_name="3d_board", brd_path=str(tmp_path / "3d_board.brd"),
                      out_dir=str(tmp_path))
    result = brd_mcad.cap_step(ctx)
    assert result.status == "unavailable"
    assert any("命名习惯" in warning for warning in result.warnings)


def test_cap_creo_reports_found_and_missing(tmp_path, monkeypatch):
    fake_facts(monkeypatch, area={"ok": True, "width_mm": 10, "height_mm": 10,
                                  "outline_count": 1})
    pvz = tmp_path / "a.pvz"
    pvz.write_text("x", encoding="utf-8")
    ctx = FakeContext(design={"board_thickness_mm": 1.6}, out_dir=str(tmp_path))
    monkeypatch.setattr(brd_mcad, "_user_files", lambda ctx, suffixes: [str(pvz)])
    result = brd_mcad.cap_creo(ctx)
    assert result.status == "info"
    assert "用户已有" in result.warnings[0]

    monkeypatch.setattr(brd_mcad, "_user_files", lambda ctx, suffixes: [])
    result = brd_mcad.cap_creo(ctx)
    assert result.status == "unavailable"
    assert result.extra["found_files"] == []
