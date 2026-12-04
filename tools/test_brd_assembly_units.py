"""SMT / assembly capabilities: placement checks, BOM merge and snapshot SVG.

Every fixture is synthetic.  The tests assert that missing placement/BOM data
stays explicit and that no coordinate is invented from a snapshot.
"""
import os
from types import SimpleNamespace

import pytest

from src.adapters import brd_assembly as assembly


class Ctx:
    def __init__(self, design=None, exports=None, objects=None, segments=None,
                 snapshot=None, scale=1.0, has_scale=True, has_snapshot=True,
                 scale_confident=True, out_dir="", brd_path="C:/board.brd",
                 board_name="board"):
        self.design = design if design is not None else {"ok": True}
        self.exports = exports or {}
        self.objects = objects or {}
        self._segments = segments or {}
        self.snapshot = snapshot
        self.scale_mm_per_unit = scale
        self.has_scale = has_scale
        self.has_snapshot = has_snapshot
        self.scale_confident = scale_confident
        self.out_dir = out_dir
        self.brd_path = brd_path
        self.board_name = board_name

    def segments(self, kinds=None):
        if not kinds:
            return [seg for values in self._segments.values() for seg in values]
        return [seg for kind in kinds for seg in self._segments.get(kind, [])]

    def howto_components_xy(self):
        return "placement"


def make_facts(monkeypatch, **overrides):
    defaults = dict(
        components=lambda ctx: {"ok": False, "reason": "无 Part.xml"},
        region_areas=lambda ctx: {"ok": False, "reason": "无板框"},
    )
    defaults.update(overrides)
    monkeypatch.setattr(assembly, "facts", SimpleNamespace(**defaults))


def component(refdes="R1", x_mm=1.0, y_mm=2.0, rotation=0, side="TOP",
              source="placement"):
    return {"refdes": refdes, "x_mm": x_mm, "y_mm": y_mm,
            "rotation": rotation, "side": side, "source": source}


def test_out_root_and_smt_dir(tmp_path, monkeypatch):
    assert assembly._out_root(Ctx(out_dir=str(tmp_path))) == str(tmp_path)
    board = Ctx(brd_path=str(tmp_path / "board.brd"))
    assert assembly._out_root(board) == str(tmp_path)
    monkeypatch.setattr(assembly.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert assembly._out_root(Ctx(brd_path="")) == str(tmp_path / "tmp")
    assert assembly._smt_dir(Ctx(out_dir=str(tmp_path))) == str(tmp_path / "smt")


def test_ensure_dir_and_write_helpers(tmp_path, monkeypatch):
    assert assembly._ensure_dir(str(tmp_path / "x")) is True
    original_makedirs = os.makedirs

    def broken_makedirs(*args, **kwargs):
        raise OSError("denied")

    monkeypatch.setattr(assembly.os, "makedirs", broken_makedirs)
    assert assembly._ensure_dir(str(tmp_path / "y")) is False
    assert assembly._write_csv(str(tmp_path / "y" / "a.csv"), ["a"], []) is None
    assert assembly._write_text(str(tmp_path / "y" / "a.svg"), "x") is None
    monkeypatch.setattr(assembly.os, "makedirs", original_makedirs)

    def failing_open(*args, **kwargs):
        raise OSError("write")

    monkeypatch.setattr(assembly, "open", failing_open, raising=False)
    assert assembly._write_csv(str(tmp_path / "a.csv"), ["a"], [{"a": 1}]) is None
    assert assembly._write_text(str(tmp_path / "a.svg"), "x") is None


def test_numeric_and_natural_helpers():
    assert assembly._num(None) is None
    assert assembly._num(True) is None
    assert assembly._num(3) == 3.0
    assert assembly._num("90.0°") == 90.0
    assert assembly._num("1,5") == 15.0
    assert assembly._num("  ") is None
    assert assembly._num("bad") is None
    assert assembly._int("4", 7) == 4
    assert assembly._int(None, 7) == 7

    assert assembly._natural_key("R2") < assembly._natural_key("R10")
    assert assembly._sample([]) == ""
    assert assembly._sample(["R1", "R2"], 1) == "R1 等 2 个"
    assert assembly._category_of("R1")
    assert assembly._category_of("X1")


def test_angle_bucket_variants():
    assert assembly._angle_bucket(None) == ("未知", None)
    assert assembly._angle_bucket(0)[0] == "0°"
    assert assembly._angle_bucket(-90)[0] == "270°"
    assert assembly._angle_bucket(360)[0] == "0°"
    assert assembly._angle_bucket(45)[0].startswith("非正交")


def test_placement_rows_normalises_fields():
    rows = assembly._placement_rows([
        {"refdes": " R10 ", "x_mm": "1,5", "y_mm": 2, "rotation": "",
         "side": "top", "source": "x"},
        {"refdes": "R2", "x_mm": None, "y_mm": None, "rotation": 90,
         "side": None}])
    assert [row["位号"] for row in rows] == ["R2", "R10"]
    assert rows[1]["X_mm"] == 15.0 and rows[1]["旋转"] == ""
    assert rows[0]["面别"] == ""


def test_placement_without_coordinates_reports_part_xml(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "count": 3, "source": "Part.xml"})
    result = assembly.cap_placement(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert "3 个位号" in result.summary
    assert result.extra["skill_bundle"]

    make_facts(monkeypatch, components=lambda ctx: {"ok": False, "reason": "x"})
    result = assembly.cap_placement(Ctx(out_dir=str(tmp_path)))
    assert "没有器件 XY 坐标, 也没有位号清单" in result.summary


def test_placement_checks_outside_duplicates_and_missing(tmp_path, monkeypatch):
    comps = [component("R1", 0, 0), component("R2", 100, 100),
             component("R3", 100, 100), component("R4", None, None),
             component("R5", 5, 5, side="")]
    make_facts(
        monkeypatch,
        components=lambda ctx: {"ok": True, "count": 2, "source": "Part.xml",
                                "refdes": ["R1", "R9"]},
        region_areas=lambda ctx: {"ok": True, "bbox_mm": (0, 0, 10, 10)})
    result = assembly.cap_placement(Ctx(exports={"components": comps},
                                        out_dir=str(tmp_path)))
    assert result.status == "warn"
    assert result.extra["checks"]["outside_board"] == ["R2", "R3"]
    assert result.extra["checks"]["duplicate_coords"] == ["R2", "R3"]
    assert result.extra["checks"]["missing_xy"] == ["R4"]
    assert result.extra["checks"]["zero_xy"] == ["R1"]
    assert any("比例过高" in warning for warning in result.warnings)
    assert any("不在 Part.xml" in warning for warning in result.warnings)
    assert any("没有坐标" in warning for warning in result.warnings)


def test_placement_outside_ratio_small_and_missing_outline(tmp_path, monkeypatch):
    comps = [component("R1", 20, 20), component("R2", 1, 1),
             component("R3", 2, 2), component("R4", 3, 3),
             component("R5", 4, 4)]
    make_facts(monkeypatch,
               region_areas=lambda ctx: {"ok": True, "bbox_mm": (0, 0, 10, 10)})
    result = assembly.cap_placement(Ctx(exports={"components": comps},
                                        out_dir=str(tmp_path)))
    assert any("落在板框外" in warning for warning in result.warnings)

    make_facts(monkeypatch,
               region_areas=lambda ctx: {"ok": False, "reason": "no outline"})
    result = assembly.cap_placement(Ctx(exports={"components": comps},
                                        out_dir=str(tmp_path)))
    assert any("板框几何" in item for item in result.missing)


def test_placement_csv_failure_warns(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    monkeypatch.setattr(assembly, "_write_csv", lambda *a, **k: None)
    result = assembly.cap_placement(
        Ctx(exports={"components": [component()]}, out_dir=str(tmp_path)))
    assert any("CSV 写盘失败" in warning for warning in result.warnings)


def test_rotation_distribution_and_unknown_angles(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    comps = [component("R1", rotation=0), component("R2", rotation=90),
             component("R3", rotation=45), component("R4", rotation=None)]
    result = assembly.cap_rotation(Ctx(exports={"components": comps},
                                       out_dir=str(tmp_path)))
    assert result.status == "warn"
    assert any(row["角度"].startswith("非正交") for row in result.items)
    assert any("未知" in row["角度"] for row in result.items)
    assert any("不是 90°" in warning for warning in result.warnings)
    assert any("旋转角没读到" in warning for warning in result.warnings)


def test_rotation_without_components(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = assembly.cap_rotation(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert "缺器件旋转角" in result.summary


def test_refdes_listing_and_cross_check(tmp_path, monkeypatch):
    refs = [f"R{i}" for i in range(1, 15)] + ["U1", "C1"]
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "source": "Part.xml", "refdes": refs,
        "by_prefix": {f"P{i}": i for i in range(14)},
        "by_category": {"电阻": 1}})
    comps = [component("R1"), component("X9")]
    result = assembly.cap_refdes(Ctx(exports={"components": comps},
                                     out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any(metric["label"] == "其余前缀" for metric in result.metrics)
    assert any("位号清单与坐标文件不一致" in warning for warning in result.warnings)

    result = assembly.cap_refdes(Ctx(exports={"components": []},
                                     out_dir=str(tmp_path)))
    assert any("器件 XY 坐标" in item for item in result.missing)

    result = assembly.cap_refdes(Ctx(exports={"components": [component("R1")]},
                                     out_dir=str(tmp_path)))
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "source": "Part.xml", "refdes": ["R1"],
        "by_prefix": {}, "by_category": {}})
    result = assembly.cap_refdes(Ctx(exports={"components": [component("R1")]},
                                     out_dir=str(tmp_path)))
    assert any(metric["label"] == "与坐标文件的位号差异" for metric in result.metrics)


def test_refdes_missing_and_csv_failure(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = assembly.cap_refdes(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "source": "Part.xml", "refdes": ["R1"],
        "by_prefix": {}, "by_category": {}})
    monkeypatch.setattr(assembly, "_write_csv", lambda *a, **k: None)
    result = assembly.cap_refdes(Ctx(out_dir=str(tmp_path)))
    assert any("CSV 写盘失败" in warning for warning in result.warnings)


def test_pick_col_and_split_refs():
    assert assembly._pick_col(["RefDes", "Value"], ("REFDES",)) == "RefDes"
    assert assembly._pick_col([], ("REFDES",)) is None
    assert assembly._split_refs("R1,R2;R3 R4") == ["R1", "R2", "R3", "R4"]
    assert assembly._split_refs(None) == []


def test_bom_from_reports_maps_columns_and_quantities():
    reports = [{
        "source": "bom.rpt",
        "sections": [
            {"header": "not a bom", "columns": ["X"], "rows": [{"X": 1}]},
            {"header": "REFDES BOM", "columns": ["REFDES", "VALUE", "FOOTPRINT", "MPN",
                                          "QTY"],
             "rows": [{"REFDES": "R1,R2", "VALUE": "10k", "FOOTPRINT": "0603",
                      "MPN": "M1", "QTY": "0"},
                     {"REFDES": "", "QTY": "5"},
                     "skip"]}]}]
    rows = assembly._bom_from_reports(Ctx(exports={"reports": reports}))
    assert rows == [
        {"source": "bom.rpt", "header": "REFDES BOM", "refs": ["R1", "R2"], "qty": 2,
         "value": "10k", "footprint": "0603", "mpn": "M1"},
        {"source": "bom.rpt", "header": "REFDES BOM", "refs": [], "qty": 5,
         "value": "", "footprint": "", "mpn": ""},
    ]


def test_bom_unavailable_without_part_or_report(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = assembly.cap_bom(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert "没有 Part.xml" in result.summary


def test_bom_merges_reports_and_deduplicates(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "count": 2, "source": "Part.xml", "refdes": ["R1", "R2"]})
    comps = [component("R1", side="TOP"), component("R2", side="BOTTOM")]
    reports = [{"source": "bom.rpt", "sections": [{
        "header": "REFDES BOM", "columns": ["REFDES", "VALUE", "MPN"],
        "rows": [{"REFDES": "R1", "VALUE": "10k", "MPN": "M1"},
                 {"REFDES": "R3", "VALUE": "1k", "MPN": "M3"},
                 {"REFDES": "R4", "VALUE": "2k", "MPN": "M4"},
                 {"REFDES": "R5", "VALUE": "3k", "MPN": "M5"},
                 {"REFDES": "R6", "VALUE": "4k", "MPN": "M6"}]}]}]
    result = assembly.cap_bom(Ctx(exports={"components": comps,
                                           "reports": reports},
                                  out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any("重复" in warning for warning in result.warnings)
    assert any(row["Value"] == "10k" for row in result.items)
    assert any("等" in row["Value"] for row in result.items)
    assert result.extra["report_rows"]


def test_bom_report_only_and_no_side(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    reports = [{"source": "bom.rpt", "sections": [{
        "header": "REFDES BOM", "columns": ["QUANTITY"],
        "rows": [{"QUANTITY": "7"}]}]}]
    result = assembly.cap_bom(Ctx(exports={"reports": reports},
                                  out_dir=str(tmp_path)))
    assert result.status == "info"
    assert "取自导入报告" in result.summary
    assert any(row["位号前缀"] == assembly._NO_REFDES for row in result.items)


def test_bom_missing_side_and_attributes(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "count": 1, "source": "Part.xml", "refdes": ["R1"]})
    result = assembly.cap_bom(Ctx(out_dir=str(tmp_path)))
    assert any("面别" in item for item in result.missing)
    assert any("Value / Footprint / MPN" in warning for warning in result.warnings)

    monkeypatch.setattr(assembly, "_write_csv", lambda *a, **k: None)
    result = assembly.cap_bom(Ctx(out_dir=str(tmp_path)))
    assert any("BOM CSV 写盘失败" in warning for warning in result.warnings)


def test_svg_helpers():
    assert assembly._svg_bbox([]) is None
    assert assembly._svg_bbox([{"pts": [(0, 0), (2, 3)]}]) == (0, 0, 2, 3)
    assert "stroke-width" in assembly._svg_polyline(
        {"pts": [(0, 0)], "has_width": True, "width_mm": 0.2})
    assert "stroke-width" not in assembly._svg_polyline({"pts": [(0, 0)]})
    assert assembly._write_assembly_svg(
        "unused", [], [], "t", "d") is None


def test_assembly_drawing_requires_snapshot_scale_and_geometry(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    assert assembly.cap_assembly_drawing(
        Ctx(has_snapshot=False, out_dir=str(tmp_path))).status == "unavailable"
    assert assembly.cap_assembly_drawing(
        Ctx(has_scale=False, out_dir=str(tmp_path))).status == "unavailable"
    assert assembly.cap_assembly_drawing(
        Ctx(segments={}, out_dir=str(tmp_path))).status == "unavailable"


def test_assembly_drawing_svg_and_warnings(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    segments = {
        "assembly": [{"pts": [(0, 0), (2, 0)], "has_width": True, "width_mm": 0.2}],
        "silk": [{"pts": [(0, 0), (0, 2)]}],
        "outline": [{"pts": [(0, 0), (10, 0), (10, 10)]}],
    }
    result = assembly.cap_assembly_drawing(
        Ctx(segments=segments, out_dir=str(tmp_path), scale_confident=False))
    assert result.status == "pass"
    assert any(artifact["kind"] == "svg" for artifact in result.artifacts)
    assert any("未记录线宽的图形" in metric["label"] for metric in result.metrics)
    assert any("经验系数" in warning for warning in result.warnings)


def test_assembly_drawing_silk_only_and_write_failure(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    segments = {"silk": [{"pts": [(0, 0), (1, 0)]}],
                "outline": [{"pts": [(0, 0), (1, 0)]}]}
    result = assembly.cap_assembly_drawing(
        Ctx(segments=segments, out_dir=str(tmp_path)))
    assert result.status == "warn"
    assert "仅丝印" in result.summary

    monkeypatch.setattr(assembly, "_write_assembly_svg", lambda *a, **k: None)
    result = assembly.cap_assembly_drawing(
        Ctx(segments=segments, out_dir=str(tmp_path)))
    assert any("SVG 写盘失败" in warning for warning in result.warnings)


def test_silkscreen_unavailable_paths(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    assert assembly.cap_silkscreen(
        Ctx(snapshot=None, out_dir=str(tmp_path))).status == "unavailable"
    assert assembly.cap_silkscreen(
        Ctx(snapshot={}, scale=0, out_dir=str(tmp_path))).status == "unavailable"


def test_silkscreen_success_with_distances(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.silkscreen as silk

    monkeypatch.setattr(silk, "silkscreen_stats", lambda doc, scale: {
        "ok": True, "segments": 3, "by_class": {"TOP": 3},
        "has_widths": True, "min_width_mm": 0.15, "max_width_mm": 0.2,
        "widths_mm": [0.15, 0.2]})
    monkeypatch.setattr(silk, "silkscreen_to_outline", lambda doc, scale: {
        "ok": True, "min_mm": 0.5, "silk_segments": 3})
    monkeypatch.setattr(silk, "silk_to_component", lambda doc, scale: {
        "ok": True, "min_mm": 0.2, "body_segments": 2, "note": "note"})
    result = assembly.cap_silkscreen(Ctx(snapshot={}, out_dir=str(tmp_path)))
    assert result.status == "info"
    assert "note" in result.warnings
    assert any("最小丝印线宽" in metric["label"] for metric in result.metrics)


def test_silkscreen_missing_width_and_distances(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.silkscreen as silk

    monkeypatch.setattr(silk, "silkscreen_stats", lambda doc, scale: {
        "ok": True, "segments": 1, "by_class": {}, "has_widths": False})
    monkeypatch.setattr(silk, "silkscreen_to_outline", lambda doc, scale: {
        "ok": False, "reason": "no outline"})
    monkeypatch.setattr(silk, "silk_to_component", lambda doc, scale: {
        "ok": False, "reason": "no body"})
    result = assembly.cap_silkscreen(Ctx(snapshot={}, out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert "2 项" in result.summary
    assert any("线宽" in warning for warning in result.warnings)


def test_silkscreen_stats_unavailable(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.silkscreen as silk

    monkeypatch.setattr(silk, "silkscreen_stats", lambda doc, scale: {
        "ok": False, "reason": "没有丝印"})
    result = assembly.cap_silkscreen(Ctx(snapshot={}, out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert "没有丝印" in result.summary


def test_testpoint_pack_rows():
    assert assembly._pack_rows([1, "x", None]) == "1 x None"


def test_testpoint_ipc_records_without_coordinates(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.pads as pads

    monkeypatch.setattr(pads, "extract_pads", lambda *a: {"ok": False, "reason": "none"})
    monkeypatch.setattr(pads, "detect_test_points", lambda *a: {"ok": False, "count": 0})
    ipc = {"ok": True, "source": "a.ipc", "nets": {"GND": 1},
           "points": [{"net": "GND", "type": "continuity", "refdes": "R1",
                       "nums": [1, 2], "tail": "327"}]}
    result = assembly.cap_testpoint(Ctx(exports={"ipc356": ipc},
                                        out_dir=str(tmp_path)))
    assert result.status == "warn"
    assert any("没有可用坐标" in warning for warning in result.warnings)


def test_testpoint_snapshot_stencil_coordinates(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.pads as pads

    monkeypatch.setattr(pads, "extract_pads", lambda *a: {
        "ok": True, "pads": 3, "stencil_pads": 1, "min_d_mm": 0.5,
        "max_d_mm": 1.0, "source": "snapshot"})
    monkeypatch.setattr(pads, "detect_test_points", lambda *a: {"ok": True, "count": 1})
    monkeypatch.setattr(pads, "_entries", lambda doc: [{"entry": 1}, {"entry": 2}])
    monkeypatch.setattr(pads, "_looks_like_pad", lambda entry: entry.get("entry") == 1)
    monkeypatch.setattr(pads, "_circle_of", lambda entry, scale: {
        "x": 1.0, "y": 2.0, "d": 0.5, "layer": "TOP", "stencil": True})
    ipc = {"ok": True, "source": "a.ipc", "nets": {}, "points": []}
    result = assembly.cap_testpoint(Ctx(snapshot={"x": 1}, exports={"ipc356": ipc},
                                        out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any(row["来源"].startswith("内嵌快照钢网层") for row in result.items)
    assert any("两者数量不一致" in warning for warning in result.warnings)
    assert any("快照圆焊盘" in metric["label"] for metric in result.metrics)


def test_testpoint_both_sources_missing(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.pads as pads

    monkeypatch.setattr(pads, "extract_pads", lambda *a: {"ok": False, "reason": "none"})
    monkeypatch.setattr(pads, "detect_test_points", lambda *a: {"ok": False, "count": 0})
    result = assembly.cap_testpoint(Ctx(exports={"ipc356": {"ok": False, "reason": "bad"}},
                                        out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert "bad" in result.summary

    def broken(*args):
        raise RuntimeError("pads broken")

    monkeypatch.setattr(pads, "extract_pads", broken)
    result = assembly.cap_testpoint(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"


def test_testpoint_pad_source_without_stencil(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.pads as pads

    monkeypatch.setattr(pads, "extract_pads", lambda *a: {
        "ok": True, "pads": 2, "stencil_pads": 0, "min_d_mm": 0.5,
        "max_d_mm": 0.5, "source": "snapshot"})
    monkeypatch.setattr(pads, "detect_test_points", lambda *a: {"ok": True, "count": 0})
    monkeypatch.setattr(pads, "_entries", lambda doc: [])
    result = assembly.cap_testpoint(Ctx(snapshot={}, out_dir=str(tmp_path)))
    assert any("没有钢网层" in warning for warning in result.warnings)


def test_variant_with_and_without_part_xml(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "source": "Part.xml", "refdes": ["R1", "R2"]})
    result = assembly.cap_variant(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert result.extra["base_bom_rows"] == 2
    assert any(artifact["kind"] == "csv" for artifact in result.artifacts)

    make_facts(monkeypatch)
    result = assembly.cap_variant(Ctx(out_dir=str(tmp_path)))
    assert "连比对基准都缺" in result.summary
    assert any("基础 BOM" in item for item in result.missing)


def test_variant_csv_failure_warns(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "source": "Part.xml", "refdes": ["R1"]})
    monkeypatch.setattr(assembly, "_write_csv", lambda *a, **k: None)
    result = assembly.cap_variant(Ctx(out_dir=str(tmp_path)))
    assert any("基础 BOM 写盘失败" in warning for warning in result.warnings)
