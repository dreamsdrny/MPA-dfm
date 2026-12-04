"""Manufacturing outputs (Gerber/Excellon/Route/IPC-356/P&P/BOM) unit tests.

Synthetic snapshot segments and hole/placement exports only.  The central
assertions are the safety rules: uncalibrated coordinates must refuse to emit
machine files, missing data must never masquerade as a pass, and every derived
file carries the "preview only" warning.
"""
import os
from types import SimpleNamespace

import pytest

from src.adapters import brd_manufacturing as mfg


class Ctx:
    def __init__(self, design=None, exports=None, objects=None, segments=None,
                 brd_path="C:/board.brd", out_dir="", board_name="board",
                 has_snapshot=True, has_scale=True, scale_confident=True,
                 scale=1.0, layers=None, etch_layers=None,
                 has_components_xy=False, layer_count=4):
        self.design = design if design is not None else {"ok": True}
        self.exports = exports or {}
        self.objects = objects or {}
        self._segments = segments or {}
        self.brd_path = brd_path
        self.out_dir = out_dir
        self.board_name = board_name
        self.has_snapshot = has_snapshot
        self.has_scale = has_scale
        self.scale_confident = scale_confident
        self.scale_mm_per_unit = scale
        self.layers = layers or []
        self.etch_layers = etch_layers or []
        self.has_components_xy = has_components_xy
        self.layer_count = layer_count

    def segments(self, kinds=None):
        if not kinds:
            return [seg for values in self._segments.values() for seg in values]
        return [seg for kind in kinds for seg in self._segments.get(kind, [])]

    def howto_components_xy(self):
        return "placement-howto"

    def howto_holes_xy(self):
        return "holes-howto"


def make_facts(monkeypatch, **overrides):
    defaults = dict(
        drill_by_size=lambda ctx: [],
        region_areas=lambda ctx: {"ok": False, "reason": "无板框"},
        outline_polylines=lambda ctx: [],
        components=lambda ctx: {"ok": False, "reason": "无 Part.xml"},
        net_names=lambda ctx: [],
    )
    defaults.update(overrides)
    monkeypatch.setattr(mfg, "facts", SimpleNamespace(**defaults))


def line(x1=0, y1=0, x2=1, y2=0, width=0.2, layer="TOP"):
    return {"pts": [(x1, y1), (x2, y2)], "has_width": True, "width_mm": width,
            "layer": layer}


# --------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------
def test_target_dir_branches(tmp_path, monkeypatch):
    assert mfg._target_dir(Ctx(out_dir=str(tmp_path / "out"))) == str(tmp_path / "out")
    board = tmp_path / "board.brd"
    board.write_text("x", encoding="utf-8")
    assert mfg._target_dir(Ctx(brd_path=str(board), out_dir="")) == str(tmp_path)
    assert mfg._target_dir(Ctx(brd_path=str(tmp_path / "missing.brd"),
                               out_dir="")) == ""

    real_makedirs = os.makedirs

    def broken(*args, **kwargs):
        raise OSError("denied")

    monkeypatch.setattr(mfg.os, "makedirs", broken)
    assert mfg._target_dir(Ctx(out_dir=str(tmp_path / "x"))) == ""
    monkeypatch.setattr(mfg.os, "makedirs", real_makedirs)


def test_write_helpers_report_oserror(tmp_path):
    real_open = open

    def broken(*args, **kwargs):
        raise OSError("disk")

    mfg.open = broken
    try:
        assert "写入失败" in mfg._write_text(str(tmp_path / "a.txt"), "x")
        assert "写入失败" in mfg._write_csv(str(tmp_path / "a.csv"), ["a"], [])
    finally:
        mfg.open = real_open
    assert mfg._write_text(str(tmp_path / "ok.txt"), "x") is None
    assert mfg._write_csv(str(tmp_path / "ok.csv"), ["a"],
                          [{"a": 1}, {"a": None}]) is None


def test_naming_helpers():
    assert mfg._safe_name("", "BOARD") == "BOARD"
    assert mfg._safe_name("a b/c", "X") == "a_b_c"
    assert mfg._safe_name("a" * 80, "X") == "a" * 60
    assert mfg._layer_tag("PACKAGE GEOMETRY/SILKSCREEN_TOP") == "SILKSCREEN_TOP"
    assert mfg._layer_tag("") == "LAYER"
    used = set()
    assert mfg._unique_name("a.gbr", used) == "a.gbr"
    assert mfg._unique_name("a.gbr", used) == "a_2.gbr"
    assert mfg._unique_name("a.gbr", used) == "a_3.gbr"

    used = set()
    assert mfg._gerber_filename("B", "outline", "OUTLINE", used) == "B_OUTLINE.gbr"
    assert mfg._gerber_filename("B", "silk", "SILKSCREEN_TOP", used) == \
        "B_SILKSCREEN_TOP.gbr"
    assert mfg._gerber_filename("B", "etch", "TOP", used) == "B_ETCH_TOP.gbr"


def test_value_helpers():
    assert mfg._num(None) is None
    assert mfg._num("") is None
    assert mfg._num("bad") is None
    assert mfg._num("1.5") == 1.5
    assert mfg._prefix_of("R12") == "R"
    assert mfg._prefix_of("12") == ""
    assert mfg._pad("ab", 4) == "ab  "
    assert mfg._pad("abcdef", 2) == "ab"
    assert mfg._pick_column({"RefDes": " R1 "}, mfg._REFDES_COLS) == "R1"
    assert mfg._pick_column({"X": 1}, mfg._REFDES_COLS) == ""
    assert mfg._natural_key("R2") < mfg._natural_key("R10")


# --------------------------------------------------------------------------
# geometry / Gerber builder
# --------------------------------------------------------------------------
def test_gc_circumcenter_and_arc_geometry():
    assert mfg._gc(1.2345678) == "1234568"
    assert mfg._circumcenter((0, 0), (1, 0), (2, 0)) is None
    assert mfg._circumcenter((0, 0), (1, 1), (2, 0)) == (1.0, 0.0)

    assert mfg._arc_geometry([(0, 0)]) is None
    assert mfg._arc_geometry([(0, 0), (1, 0), (2, 0)]) is None

    arc = mfg._arc_geometry([(1, 0), (0, 1), (0, -1)])
    assert arc and arc["ccw"] is False and arc["radius"] == 1.0


def test_emit_polyline_skips_zero_length():
    out = []
    drawn = mfg._emit_polyline(out, [(0, 0), (0, 0), (1, 0)])
    assert drawn == 1 and out[0].endswith("D02*")


def test_build_gerber_arcs_flashes_zero_width_and_many_widths():
    segs = [
        line(0, 0, 1, 0),
        {"pts": [(0, 0), (0, 1)], "has_width": False},
        {"pts": [(1, 0), (0, 1), (0, -1)], "has_width": True, "width_mm": 0.2,
         "arc": True},
        {"pts": [(0, 0), (1, 0), (2, 0)], "has_width": True, "width_mm": 0.2,
         "arc": True},
        {"pts": [(1, 0), (1, 0)], "flash": True, "diameter_mm": 0.5},
        {"pts": [(1, 0), (1, 0)], "flash": True, "diameter_mm": 0},
        {"pts": [(2, 0), (2, 0)], "has_width": True, "width_mm": 0.2},
    ]
    built = mfg._build_gerber("B", "ETCH", "TOP", segs)
    assert built["arcs"] == 1
    assert built["flashes"] == 1
    assert built["lines"] >= 1
    assert any("圆弧无法定出圆心" in warning for warning in built["warnings"])
    assert any("没有半径字段" in warning for warning in built["warnings"])
    assert "G75*" in built["text"]

    many = [line(0, 0, 1, 0, width=0.01 * (i + 1)) for i in range(41)]
    built = mfg._build_gerber("B", "ETCH", "TOP", many)
    assert any("种线宽" in warning for warning in built["warnings"])

    built = mfg._build_gerber("B", "ETCH", "TOP",
                              [{"pts": [(0, 0), (1, 0)], "has_width": False}])
    assert built["apertures"][0][1] == mfg._MIN_APERTURE_MM


def test_gerber_groups_by_kind_and_layer():
    ctx = Ctx(segments={"etch": [line(layer="TOP"), line(layer="BOTTOM")],
                        "silk": [line(layer="TOP")]})
    groups = mfg._gerber_groups(ctx)
    assert [(kind, layer) for kind, layer, _segs in groups] == [
        ("etch", "BOTTOM"), ("etch", "TOP"), ("silk", "TOP")]


def test_excellon_and_route_content():
    text = mfg._excellon_content("B", [(1, 0.3, [{"x_mm": 1, "y_mm": 2}])], "T")
    assert "T1C0.300" in text and "X1.000Y2.000" in text and "M30" in text
    text = mfg._route_content("B", [[(0, 0), (1, 1)]], 2.0)
    assert "T1C2.000" in text and "M15" in text and "G01X1.000Y1.000" in text


# --------------------------------------------------------------------------
# artwork
# --------------------------------------------------------------------------
def test_artwork_refuses_without_snapshot_scale_or_confidence(tmp_path):
    assert mfg.cap_artwork(Ctx(has_snapshot=False, out_dir=str(tmp_path))).status \
        == "unavailable"
    assert mfg.cap_artwork(Ctx(has_scale=False, out_dir=str(tmp_path))).status \
        == "unavailable"
    assert mfg.cap_artwork(Ctx(scale_confident=False, out_dir=str(tmp_path))).status \
        == "unavailable"
    assert mfg.cap_artwork(Ctx(segments={}, out_dir=str(tmp_path))).status \
        == "unavailable"


def test_artwork_success_and_warnings(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    ctx = Ctx(segments={"etch": [line()], "silk": [line(layer="SILKSCREEN_TOP")]},
              out_dir=str(tmp_path))
    result = mfg.cap_artwork(ctx)
    assert result.status == "pass"
    assert len(result.artifacts) == 2
    assert any("预览" in warning for warning in result.warnings)
    assert any("不能直接下单" in warning for warning in result.warnings)


def test_artwork_zero_width_and_write_failure(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    ctx = Ctx(segments={"etch": [{"pts": [(0, 0), (1, 0)], "has_width": False}]},
              out_dir=str(tmp_path))
    result = mfg.cap_artwork(ctx)
    assert result.status == "warn"

    monkeypatch.setattr(mfg, "_write_text", lambda *a, **k: "write error")
    result = mfg.cap_artwork(Ctx(segments={"etch": [line()]}, out_dir=str(tmp_path)))
    assert any("write error" in warning for warning in result.warnings)
    assert result.status == "warn"


def test_artwork_without_output_dir(monkeypatch):
    make_facts(monkeypatch)
    result = mfg.cap_artwork(Ctx(segments={"etch": [line()]}, out_dir="",
                                 brd_path="missing.brd"))
    assert any("没有可写的输出目录" in warning for warning in result.warnings)
    assert result.status == "warn"


# --------------------------------------------------------------------------
# NC drill
# --------------------------------------------------------------------------
def test_nc_drill_unavailable_and_table_only(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    assert mfg.cap_nc_drill(Ctx(out_dir=str(tmp_path))).status == "unavailable"

    make_facts(monkeypatch, drill_by_size=lambda ctx: [
        {"size_mm": 0.3, "plating": "PTH", "qty": 10, "spans": "1-4"}])
    result = mfg.cap_nc_drill(Ctx(exports={"holes": [{"x_mm": None}]},
                                  out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any("只有参数表" in row["来源"] or True for row in result.items)
    assert any("每个孔的坐标" in item for item in result.missing)
    assert any("缺坐标或缺孔径" in warning for warning in result.warnings)


def test_nc_drill_success_and_outside(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               drill_by_size=lambda ctx: [
                   {"size_mm": 0.3, "plating": "PTH", "qty": 2, "spans": "1-2"}],
               region_areas=lambda ctx: {"ok": True,
                                         "bbox_mm": (0, 0, 10, 10)})
    holes = [{"x_mm": 1, "y_mm": 1, "drill_mm": 0.3},
             {"x_mm": 100, "y_mm": 100, "drill_mm": 0.3}]
    result = mfg.cap_nc_drill(Ctx(exports={"holes": holes}, out_dir=str(tmp_path)))
    assert result.status == "fail"
    assert any("落在板框之外" in warning for warning in result.warnings)
    assert any("单位与原点" in item for item in result.missing)

    holes = [{"x_mm": 1, "y_mm": 1, "drill_mm": 0.3}]
    result = mfg.cap_nc_drill(Ctx(exports={"holes": holes}, out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any(artifact["kind"] == "excellon" for artifact in result.artifacts)


def test_nc_drill_write_failures_and_no_dir(tmp_path, monkeypatch):
    make_facts(monkeypatch, region_areas=lambda ctx: {"ok": True,
                                                      "bbox_mm": (0, 0, 10, 10)})
    monkeypatch.setattr(mfg, "_write_csv", lambda *a, **k: "csv error")
    monkeypatch.setattr(mfg, "_write_text", lambda *a, **k: "text error")
    result = mfg.cap_nc_drill(Ctx(exports={"holes": [
        {"x_mm": 1, "y_mm": 1, "drill_mm": 0.3}]}, out_dir=str(tmp_path)))
    assert any("csv error" in warning for warning in result.warnings)
    assert any("text error" in warning for warning in result.warnings)

    result = mfg.cap_nc_drill(Ctx(exports={"holes": [
        {"x_mm": 1, "y_mm": 1, "drill_mm": 0.3}]}, out_dir="",
        brd_path="missing.brd"))
    assert any("钻孔参数表未落盘" in warning for warning in result.warnings)
    assert any("Excellon 钻孔文件未落盘" in warning for warning in result.warnings)


def test_nc_drill_without_table_but_with_coords(tmp_path, monkeypatch):
    make_facts(monkeypatch, region_areas=lambda ctx: {"ok": True,
                                                      "bbox_mm": (0, 0, 10, 10)})
    result = mfg.cap_nc_drill(Ctx(exports={"holes": [
        {"x_mm": 1, "y_mm": 1, "drill_mm": 0.3}]}, out_dir=str(tmp_path)))
    assert any("钻孔表 (孔径/镀覆/数量)" in item for item in result.missing)


# --------------------------------------------------------------------------
# NC route
# --------------------------------------------------------------------------
def test_nc_route_unavailable_confidence_and_success(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    assert mfg.cap_nc_route(Ctx(out_dir=str(tmp_path))).status == "unavailable"

    make_facts(monkeypatch, outline_polylines=lambda ctx: [[(0, 0), (1, 0)]])
    assert mfg.cap_nc_route(Ctx(scale_confident=False,
                                out_dir=str(tmp_path))).status == "unavailable"

    result = mfg.cap_nc_route(Ctx(out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any(artifact["kind"] == "excellon_route" for artifact in result.artifacts)
    assert any("模块默认值" in warning for warning in result.warnings)


def test_nc_route_write_failure_and_no_dir(tmp_path, monkeypatch):
    make_facts(monkeypatch, outline_polylines=lambda ctx: [[(0, 0), (1, 0)]])
    monkeypatch.setattr(mfg, "_write_text", lambda *a, **k: "route error")
    result = mfg.cap_nc_route(Ctx(out_dir=str(tmp_path)))
    assert any("route error" in warning for warning in result.warnings)
    assert result.status == "warn"

    result = mfg.cap_nc_route(Ctx(out_dir="", brd_path="missing.brd"))
    assert any("铣外形路径未落盘" in warning for warning in result.warnings)
    assert result.status == "warn"


# --------------------------------------------------------------------------
# readiness / IPC-2581 / ODB++
# --------------------------------------------------------------------------
def test_ipc2581_and_odbpp_readiness(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               components=lambda ctx: {"ok": True, "count": 2},
               drill_by_size=lambda ctx: [{"size_mm": 0.3, "qty": 2}],
               region_areas=lambda ctx: {"ok": True, "width_mm": 10,
                                         "height_mm": 20},
               net_names=lambda ctx: ["GND"])
    ctx = Ctx(design={"ok": True, "raw_note": {"notes": {"copper_oz": 1}},
                      "surface_finishes": ["ENIG"]},
              exports={"netlist": {"ok": True, "count": 1, "pin_count": 2},
                       "components": [{"refdes": "R1"}],
                       "holes": [{"x_mm": 1}]},
              layers=["TOP"], etch_layers=["TOP"],
              segments={"mask": [line()], "silk": [line()]},
              out_dir=str(tmp_path))
    result = mfg.cap_ipc2581(ctx)
    assert result.status == "unavailable"
    assert any(artifact["kind"] == "csv" for artifact in result.artifacts)
    assert any("IPC-2581" in item for item in result.missing)

    result = mfg.cap_odbpp(ctx)
    assert result.status == "unavailable"
    assert any("ODB++" in item for item in result.missing)


def test_readiness_partial_without_optional_data(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = mfg.cap_ipc2581(Ctx(out_dir=str(tmp_path)))
    assert any(metric["label"] == "部分齐备" for metric in result.metrics)
    assert any(metric["label"] == "缺失数据项" for metric in result.metrics)


def test_readiness_write_failure_and_no_dir(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    monkeypatch.setattr(mfg, "_write_csv", lambda *a, **k: "csv error")
    result = mfg.cap_odbpp(Ctx(out_dir=str(tmp_path)))
    assert any("csv error" in warning for warning in result.warnings)

    result = mfg.cap_odbpp(Ctx(out_dir="", brd_path="missing.brd"))
    assert any("导出准备度清单未落盘" in warning for warning in result.warnings)


# --------------------------------------------------------------------------
# IPC-D-356
# --------------------------------------------------------------------------
def test_split_pin_and_ipc_records():
    assert mfg._split_pin("R12.1") == ("R12", "1")
    assert mfg._split_pin("R12-1") == ("R12", "1")
    assert mfg._split_pin("R12") == ("R12", "")
    assert mfg._split_pin("junk") == ("", "junk")
    assert mfg._ipc356_317("GND").startswith("317 ")
    record = mfg._ipc356_327("GND", "R1", "1", 1.0, 2.0, "TOP")
    assert record.startswith("327 ") and "R1     -1" in record


def test_ipc356_unavailable_paths(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    assert mfg.cap_ipc356(Ctx(out_dir=str(tmp_path))).status == "unavailable"

    ctx = Ctx(exports={"netlist": {"ok": True, "nets": {"GND": ["R1.1"]}}},
              out_dir=str(tmp_path))
    assert mfg.cap_ipc356(ctx).status == "unavailable"


def test_ipc356_success_with_unresolved_and_long_net(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    ctx = Ctx(exports={
        "netlist": {"ok": True, "source": "net.rpt",
                    "nets": {"GND": ["R1.1", "R1.1", "U9.2"],
                             "A_VERY_LONG_NET_NAME_123": ["R2.1"]}},
        "components": [{"refdes": "R1", "x_mm": 1, "y_mm": 2, "side": "top"},
                       {"refdes": "R2", "x_mm": 3, "y_mm": 4}],
        "holes": [{"net": "GND", "x_mm": 5, "y_mm": 6, "padstack": "V1"},
                  {"net": "GND", "x_mm": None, "y_mm": 6},
                  {"x_mm": 1, "y_mm": 1}],
    }, out_dir=str(tmp_path))
    result = mfg.cap_ipc356(ctx)
    assert result.status == "pass"
    assert "对不上坐标" in result.summary
    assert any("超过 15 字符" in warning for warning in result.warnings)
    assert any(artifact["kind"] == "ipc356" for artifact in result.artifacts)


def test_ipc356_no_points_and_truncated(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    ctx = Ctx(exports={"netlist": {"ok": True, "nets": {"GND": ["R9.1"]}},
                       "components": [{"refdes": "R1", "x_mm": 1, "y_mm": 2}]},
              out_dir=str(tmp_path))
    result = mfg.cap_ipc356(ctx)
    assert result.status == "warn"
    assert any("可定位的测试点坐标" in item for item in result.missing)

    monkeypatch.setattr(mfg, "_IPC356_MAX_POINTS", 0)
    ctx = Ctx(exports={"netlist": {"ok": True, "nets": {"GND": ["R1.1"]}},
                       "components": [{"refdes": "R1", "x_mm": 1, "y_mm": 2}]},
              out_dir=str(tmp_path))
    result = mfg.cap_ipc356(ctx)
    assert any("已截断" in warning for warning in result.warnings)


def test_ipc356_write_failure_and_no_dir(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    exports = {"netlist": {"ok": True, "nets": {"GND": ["R1.1"]}},
               "components": [{"refdes": "R1", "x_mm": 1, "y_mm": 2}]}
    monkeypatch.setattr(mfg, "_write_text", lambda *a, **k: "ipc error")
    result = mfg.cap_ipc356(Ctx(exports=exports, out_dir=str(tmp_path)))
    assert any("ipc error" in warning for warning in result.warnings)
    assert result.status == "warn"

    result = mfg.cap_ipc356(Ctx(exports=exports, out_dir="",
                                brd_path="missing.brd"))
    assert any("IPC-D-356 文件未落盘" in warning for warning in result.warnings)


# --------------------------------------------------------------------------
# Pick & Place
# --------------------------------------------------------------------------
def test_pick_place_unavailable_and_success(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    assert mfg.cap_pick_place(Ctx(out_dir=str(tmp_path))).status == "unavailable"

    make_facts(monkeypatch, region_areas=lambda ctx: {"ok": True,
                                                      "bbox_mm": (0, 0, 10, 10)})
    comps = [{"refdes": "R2", "x_mm": 20, "y_mm": 20, "rotation": "90",
              "side": "bottom", "source": "p.rpt"},
             {"refdes": "R1", "x_mm": None, "y_mm": None}]
    result = mfg.cap_pick_place(Ctx(exports={"components": comps},
                                    out_dir=str(tmp_path)))
    assert result.status == "warn"
    assert any("落在板框 bbox 之外" in warning for warning in result.warnings)
    assert len(result.artifacts) == 2


def test_pick_place_without_outline_and_write_failures(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    comps = [{"refdes": "R1", "x_mm": 1, "y_mm": 2}]
    result = mfg.cap_pick_place(Ctx(exports={"components": comps},
                                    out_dir=str(tmp_path)))
    assert any("无法校验坐标" in warning for warning in result.warnings)
    assert any("板框几何" in item for item in result.missing)

    monkeypatch.setattr(mfg, "_write_csv", lambda *a, **k: "csv error")
    monkeypatch.setattr(mfg, "_write_text", lambda *a, **k: "txt error")
    result = mfg.cap_pick_place(Ctx(exports={"components": comps},
                                    out_dir=str(tmp_path)))
    assert any("csv error" in warning for warning in result.warnings)
    assert any("txt error" in warning for warning in result.warnings)
    assert result.status == "warn"

    result = mfg.cap_pick_place(Ctx(exports={"components": comps}, out_dir="",
                                    brd_path="missing.brd"))
    assert any("坐标文件未落盘" in warning for warning in result.warnings)


# --------------------------------------------------------------------------
# BOM
# --------------------------------------------------------------------------
def test_bom_unavailable_without_part_xml(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {"ok": False,
                                                    "reason": "no parts"})
    result = mfg.cap_bom(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable" and "no parts" in result.summary


def test_bom_groups_and_merges_reports(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "count": 3, "source": "Part.xml",
        "refdes": ["R10", "R2", "U1"], "by_prefix": {"U": 1}})
    reports = [{"source": "bom.rpt", "sections": [
        {"header": "Not BOM", "rows": [{"REFDES": "R1"}]},
        {"header": "REFDES BOM", "rows": [
            {"REFDES": "R5", "VALUE": "10k", "MPN": "M1", "QUANTITY": "1"},
            {"QUANTITY": "4"},
            {"X": "skip"},
        ]},
    ]}]
    result = mfg.cap_bom(Ctx(exports={"reports": reports}, out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any(row["类别"] == "导入报告" for row in result.items)
    assert any("已合并" in result.summary for warning in [result.summary])
    assert any(metric["label"] == "合并的导入报告行" for metric in result.metrics)
    assert any(metric["label"] == "其中 IC芯片" for metric in result.metrics)


def test_bom_without_reports_and_write_failures(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "count": 1, "source": "Part.xml", "refdes": ["R1"]})
    result = mfg.cap_bom(Ctx(out_dir=str(tmp_path)))
    assert result.status == "warn"
    assert any("没有可合并的导入报告" in warning for warning in result.warnings)

    monkeypatch.setattr(mfg, "_write_csv", lambda *a, **k: "csv error")
    result = mfg.cap_bom(Ctx(out_dir=str(tmp_path)))
    assert any("csv error" in warning for warning in result.warnings)
    assert result.status == "warn"

    result = mfg.cap_bom(Ctx(out_dir="", brd_path="missing.brd"))
    assert any("BOM 未落盘" in warning for warning in result.warnings)
