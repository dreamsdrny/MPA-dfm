"""Database export capabilities: every branch of the eight db.* capabilities.

All inputs are synthetic.  The assertions focus on the module's honesty rules:
a missing data source yields ``unavailable`` with a "how to get it" note, an
imported/derived value is labelled as such, and a diff never turns "no data"
into "no difference".
"""
import os
import sys
from types import SimpleNamespace

import pytest

from src.adapters import brd_database as db


class Ctx:
    def __init__(self, design=None, exports=None, objects=None, brd_path="C:/board.brd",
                 out_dir="", board_name="board", layer_count=4,
                 has_components_xy=False, has_holes_xy=False, has_snapshot=False,
                 has_scale=True, scale=1.0, outline=None, raw_entries=None,
                 export_files=None):
        self.design = design if design is not None else {"ok": True}
        self.design_ok = bool(self.design.get("ok", True))
        self.design_error = self.design.get("error")
        self.exports = exports or {}
        self.objects = objects or {}
        self.brd_path = brd_path
        self.out_dir = out_dir
        self.board_name = board_name
        self.layer_count = layer_count
        self.has_components_xy = has_components_xy
        self.has_holes_xy = has_holes_xy
        self.has_snapshot = has_snapshot
        self.has_scale = has_scale
        self.scale_mm_per_unit = scale
        self.outline = outline or {"method": "draw_size"}
        self.raw_entries = raw_entries or []
        self.export_files = export_files or []

    def howto_components_xy(self):
        return "placement-howto"

    def howto_holes_xy(self):
        return "holes-howto"


def make_facts(monkeypatch, **overrides):
    defaults = dict(
        net_names=lambda ctx: [],
        diff_pair_names=lambda ctx: [],
        diff_pair_guess=lambda names: [],
        power_ground_nets=lambda names: [],
        components=lambda ctx: {"ok": False, "reason": "无 Part.xml"},
        constraint_rows=lambda ctx: [],
    )
    defaults.update(overrides)
    monkeypatch.setattr(db, "facts", SimpleNamespace(**defaults))


def partdefn_xml(*nodes):
    body = "".join(nodes)
    return f"<root>{body}</root>".encode("utf-8")


def node(name, **fields):
    attrs = "".join(
        f'<a N="{key}"><v V="{value}"/></a>' for key, value in fields.items())
    return f'<o N="{name}">{attrs}</o>'


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def test_prefix_and_category_fallbacks(monkeypatch):
    fake = SimpleNamespace()  # 既没有 _prefix_of 也没有 _PREFIX_CATEGORY
    monkeypatch.setitem(sys.modules, "src.brd_components", fake)
    assert db._prefix_of("R3438") == "R"
    assert db._prefix_of("1BAD") == ""
    assert db._prefix_of(None) == ""
    assert db._category_of("R") == "电阻"
    assert db._category_of("") == "未知前缀"


def test_out_dir_branches(tmp_path, monkeypatch):
    assert db._out_dir(Ctx(out_dir=str(tmp_path / "out"))) == str(tmp_path / "out")
    board = Ctx(brd_path=str(tmp_path / "b.brd"), out_dir="")
    assert db._out_dir(board) == str(tmp_path)

    monkeypatch.setattr(db.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert db._out_dir(Ctx(brd_path="", out_dir="")) == str(tmp_path / "tmp")
    # 盘根 -> 退回临时目录
    drive_root = os.path.splitdrive(os.path.abspath(str(tmp_path)))[0] + os.sep
    assert db._out_dir(Ctx(out_dir=drive_root)) == str(tmp_path / "tmp")


def test_db_dir_creates_directory(tmp_path):
    path = db._db_dir(Ctx(out_dir=str(tmp_path)))
    assert path == str(tmp_path / "database") and os.path.isdir(path)


def test_cell_and_format_helpers():
    assert db._cell(None) == ""
    assert db._cell(True) == "是" and db._cell(False) == "否"
    assert db._cell(1.25) == "1.25"
    assert db._cell(2.0) == "2"
    assert db._cell([1, None]) == "1、"
    assert db._cell({"a": 1}) == '{"a": 1}'
    assert db._cell("x") == "x"
    assert db._fmt_value(None) == "未取到"
    assert db._fmt_value([1, 2], "mm") == "1、2mm"
    assert db._fmt_value(1.5) == "1.5"
    assert db._fmt_value(True) == "是"
    assert db._fmt_value("x", "mm") == "xmm"
    assert db._num(True) is None and db._num(None) is None
    assert db._num(3) == 3.0
    assert db._num("3") is None
    assert db._now().count(":") == 2


def test_write_csv_and_json(tmp_path):
    csv_path = db._write_rows_csv(str(tmp_path / "a" / "x.csv"),
                                  ["a", "b"], [{"a": 1, "b": None}])
    assert os.path.isfile(csv_path)
    json_path = db._write_json_file(str(tmp_path / "b" / "x.json"), {"k": [1]})
    assert os.path.isfile(json_path)


# --------------------------------------------------------------------------
# netlist
# --------------------------------------------------------------------------
def test_net_pin_map_only_accepts_dict():
    assert db._net_pin_map(SimpleNamespace(exports={})) == {}
    assert db._net_pin_map(SimpleNamespace(exports={"netlist": "bad"})) == {}
    assert db._net_pin_map(SimpleNamespace(exports={"netlist": {"nets": 1}})) == {}
    assert db._net_pin_map(SimpleNamespace(
        exports={"netlist": {"nets": {"GND": None}}})) == {"GND": []}


def test_netlist_unavailable_without_net_xml(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = db.cap_netlist(Ctx(design={"ok": True, "net_count": 3},
                                objects={"a": b"x"}, out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert result.metrics[0]["value"] == 3


def test_netlist_with_pins_and_mismatch(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               net_names=lambda ctx: ["GND", "VCC", "D1_P", "D1_N"],
               diff_pair_names=lambda ctx: ["D1"],
               diff_pair_guess=lambda names: [("A_P", "A_N")],
               power_ground_nets=lambda names: ["GND", "VCC"])
    ctx = Ctx(design={"ok": True, "net_count": 99},
              exports={"netlist": {"nets": {"GND": ["R1.1", "R2.1"]}}},
              out_dir=str(tmp_path))
    result = db.cap_netlist(ctx)
    assert result.status == "pass"
    assert "4 个网络" in result.summary
    assert any("两者不一致" in warning for warning in result.warnings)
    assert any(row["电源地分类"] == "电源地" for row in result.items)
    assert [item["kind"] for item in result.artifacts] == ["netlist_csv", "netlist_json"]


def test_netlist_without_pins_or_diffpairs(tmp_path, monkeypatch):
    make_facts(monkeypatch, net_names=lambda ctx: ["SIG"])
    result = db.cap_netlist(Ctx(design={"ok": True}, out_dir=str(tmp_path)))
    assert "引脚列表全为空" in result.summary
    assert any("只有网络名没有引脚" in warning for warning in result.warnings)
    assert any("没有读到任何差分对" in warning for warning in result.warnings)
    assert any("每个网络的引脚连接" in item for item in result.missing)


# --------------------------------------------------------------------------
# symbol spreadsheet
# --------------------------------------------------------------------------
def test_scan_object_fields_and_pick_field():
    nodes, error = db._scan_object_fields(b"<not xml")
    assert nodes == [] and "XML 解析失败" in error

    data = partdefn_xml(
        node("R1", PACKAGE="0603", REFDES="R1", EMPTY=""),
        '<o N="U1"><a N=""><v V="x"/></a><a N="FOOTPRINT">DIP8</a></o>',
        '<o N=""><v V="x"/></o>',
        '<o N="NOATTR"/>',
    )
    nodes, error = db._scan_object_fields(data)
    assert error == ""
    assert nodes[0]["fields"]["PACKAGE"] == "0603"
    assert db._pick_field(nodes[1]["fields"], db._PKG_KEY_HINTS) == "DIP8"
    assert db._pick_field({}, db._PKG_KEY_HINTS) == ""


def test_package_map_maps_refdes():
    objects = {
        "objects/PartDefn.xml": partdefn_xml(
            node("R1.1", PACKAGE="0603"),
            node("U1", FOOTPRINT="DIP8", REFDES="U1"),
            node("X9", PACKAGE="NO-MATCH"),
        ),
    }
    out = db._package_map(objects, ["R1", "U1", "C1"])
    assert out["by_refdes"]["R1"]["封装"] == "0603"
    assert out["by_refdes"]["U1"]["封装"] == "DIP8"
    assert out["notes"] == []
    assert out["entries"][0]["映射到位号的节点"] == 2


def test_package_map_notes_and_parse_error():
    objects = {
        "objects/PartDefn.xml": partdefn_xml(node("C1", OTHER="1")),
        "objects/Gate.xml": b"<bad",
    }
    out = db._package_map(objects, ["C1"])
    assert out["by_refdes"] == {}
    assert any("未取到封装" in note for note in out["notes"])
    assert any(entry.get("错误") for entry in out["entries"])


def test_symbol_spreadsheet_unavailable(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = db.cap_symbol_spreadsheet(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"


def test_symbol_spreadsheet_with_package_and_scan_warnings(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "refdes": ["R1", "U1"], "by_category": {"电阻": 1}})
    objects = {
        "objects/PartDefn.xml": partdefn_xml(node("R1", PACKAGE="0603"),
                                             node("U1", OTHER="x")),
        "objects/Gate.xml": b"<bad",
    }
    result = db.cap_symbol_spreadsheet(Ctx(objects=objects, out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any(row["封装"] == "0603" for row in result.items)
    assert "取到封装名" in result.summary
    assert any("XML 解析失败" in warning for warning in result.warnings)


def test_symbol_spreadsheet_without_packages(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "refdes": ["R1"], "by_category": {}})
    result = db.cap_symbol_spreadsheet(Ctx(out_dir=str(tmp_path)))
    assert "封装列为空" in result.summary
    assert any("封装名 (Footprint)" in item for item in result.missing)
    assert any("Part.xml 只有位号" in warning for warning in result.warnings)


# --------------------------------------------------------------------------
# placement
# --------------------------------------------------------------------------
def test_placement_rows_and_txt_handle_bad_rotation():
    rows = db._placement_rows([
        {"refdes": "R2", "x_mm": 1.23456, "y_mm": None, "rotation": "bad",
         "side": None},
        {"refdes": "R1", "x_mm": 2, "y_mm": 3, "rotation": 90, "side": "top"},
    ])
    assert [row["位号"] for row in rows] == ["R1", "R2"]
    text = db._placement_txt(rows, ["placement.rpt"])
    assert "REFDES" in text and "placement.rpt" in text
    assert "ROTATION" in text


def test_placement_unavailable_reports_part_count(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {"ok": True, "count": 5})
    result = db.cap_placement(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert result.metrics[0]["value"] == 5


def test_placement_success_and_count_mismatch(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {"ok": True, "count": 5})
    comps = [{"refdes": "R1", "x_mm": 0, "y_mm": 0, "rotation": 0,
              "side": "top", "source": "placement.rpt"},
             {"refdes": "R2", "x_mm": None, "y_mm": None, "rotation": None,
              "side": ""}]
    result = db.cap_placement(Ctx(exports={"components": comps}, out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any("两者不一致" in warning for warning in result.warnings)
    assert any("不是 Allegro 原生命令产物" in warning for warning in result.warnings)
    assert [item["kind"] for item in result.artifacts] == ["placement_csv", "placement_txt"]


# --------------------------------------------------------------------------
# parameters
# --------------------------------------------------------------------------
def test_parameters_design_error(tmp_path):
    result = db.cap_parameters(Ctx(design={"ok": False, "error": "bad"},
                                   out_dir=str(tmp_path)))
    assert result.status == "unavailable" and "bad" in result.summary


def test_parameters_dfm_module_missing(tmp_path, monkeypatch):
    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "src.dfm_inputs":
            raise ImportError("gone")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    result = db.cap_parameters(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable" and "gone" in result.summary


def test_parameters_without_values(tmp_path, monkeypatch):
    import src.dfm_inputs as dfm_inputs
    monkeypatch.setattr(dfm_inputs, "brd_design_values",
                        lambda doc: ({}, {}))
    result = db.cap_parameters(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"
    assert result.metrics[0]["value"] == 4


def test_parameters_full_export(tmp_path, monkeypatch):
    import src.dfm_inputs as dfm_inputs
    values = {"layer_count": 4, "min_line_width": 0.1, "min_spacing": 0.15,
              "board_size_x": 10, "min_mech_drill": 0.3, "comp_count": 5}
    sources = {"min_line_width": {"source": "PhysicalCSet.xml",
                                  "confidence": "high"}}
    monkeypatch.setattr(dfm_inputs, "brd_design_values",
                        lambda doc: (values, sources))
    make_facts(monkeypatch,
               constraint_rows=lambda ctx: [
                   {"类别": "Physical", "约束集": "P", "约束": "MIN_LINE",
                    "值": 0.1, "单位": "mm"}])
    design = {
        "ok": True, "design_name": "demo", "units": "mm", "units_source": "u",
        "constraint_units": "mm", "constraint_units_source": "c",
        "surface_finishes": ["ENIG"], "impedance": True, "drill_spans": ["1-2"],
        "raw_note": {"notes": {"copper_oz": 1.0}},
        "drill_rows": [{"plating": "PTH", "size_mm": 0.3},
                       {"plating": "NPTH", "size_mm": 2.0},
                       {"plating": "PTH", "size_mm": None}],
        "sources": {"min_line_width": {"source": "PhysicalCSet.xml",
                                       "confidence": "high"}},
        "warnings": ["first", "second", "third", "fourth", "fifth", "sixth",
                     "seventh"],
    }
    result = db.cap_parameters(Ctx(design=design, out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any(row["参数"] == "最大机械钻孔" and row["值"] == 0.3
               for row in result.items)
    assert any(row["参数"] == "最大机械钻孔" for row in result.items)
    assert len(result.artifacts) == 3
    assert any("设计参数里的板厚/铜厚" in warning for warning in result.warnings)
    # 只保留前 6 条 design warning
    assert "seventh" not in result.warnings


def test_dfm_rows_order_fallback(monkeypatch):
    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "src.dfm_inputs":
            raise ImportError("gone")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    rows = db._dfm_rows_order({"b": "B", "a": "A"})
    assert [row[1] for row in rows] == ["a", "b"]


# --------------------------------------------------------------------------
# annotation
# --------------------------------------------------------------------------
def test_entry_text_and_anchor_helpers():
    assert db._entry_text("x") == ""
    assert db._entry_text({"a": {"value": "  hi  "}}) == "hi"
    assert db._entry_text({"a": {"b": {}}}) == ""
    assert db._entry_anchor_mm({"points": [{"x": 1}]}, 0) == (None, None)
    assert db._entry_anchor_mm({"points": [{"x": "bad"}, {"x": 1, "y": 2}]}, 2) \
        == (2.0, 4.0)
    assert db._entry_anchor_mm({"points": [{"y": 1}]}, 1) == (None, None)


def test_annotation_requires_snapshot_and_candidates(tmp_path, monkeypatch):
    result = db.cap_annotation(Ctx(has_snapshot=False, out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    monkeypatch.setattr(db.geom, "classify", lambda entry: "line")
    monkeypatch.setattr(db.geom, "layer_of", lambda entry: "TOP")
    result = db.cap_annotation(Ctx(has_snapshot=True, raw_entries=[{"x": 1}],
                                   out_dir=str(tmp_path)))
    assert result.status == "unavailable"


def test_annotation_with_text_and_no_scale(tmp_path, monkeypatch):
    monkeypatch.setattr(db.geom, "classify", lambda entry: "text")
    monkeypatch.setattr(db.geom, "layer_of", lambda entry: "TOP")
    entries = [{"text": "R1", "points": [{"x": 1, "y": 2}]}, "skip",
               {"text": ""}, {"class": "DIMENSION"}]
    result = db.cap_annotation(Ctx(has_snapshot=True, has_scale=False,
                                   raw_entries=entries, out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any("未标定" in warning for warning in result.warnings)
    assert any("不能当位号位置" in warning for warning in result.warnings)
    assert "entry_fields_seen" in result.extra


def test_annotation_without_text_needs_data(tmp_path, monkeypatch):
    monkeypatch.setattr(db.geom, "classify", lambda entry: "other")
    monkeypatch.setattr(db.geom, "layer_of", lambda entry: "TOP")
    result = db.cap_annotation(Ctx(has_snapshot=True,
                                   raw_entries=[{"class": "OTHER"}],
                                   out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any("文字内容" in item for item in result.missing)


def test_annotation_truncates_at_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(db.geom, "classify", lambda entry: "text")
    monkeypatch.setattr(db.geom, "layer_of", lambda entry: "TOP")
    entries = [{"text": f"T{i}"} for i in range(5002)]
    result = db.cap_annotation(Ctx(has_snapshot=True, raw_entries=entries,
                                   out_dir=str(tmp_path)))
    assert any("统计数仍是全量" in warning for warning in result.warnings)


# --------------------------------------------------------------------------
# techfile
# --------------------------------------------------------------------------
def test_tcf_value_and_render_direct_dict():
    assert db._tcf_value(["A", "B"]) == "A:B"
    assert db._tcf_value(True) == "yes"
    assert db._tcf_value(False) == "no"
    text = db._render_tcf({"P1": {"VIA_LIST": ["V1"], "NONE": None}},
                          {"board": "b"})
    assert "[Physical/P1]" in text
    assert "# NONE = (BRD 里未取到该属性)" in text


def test_techfile_unavailable_and_success(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = db.cap_techfile(Ctx(design={"ok": True}, out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    design = {"ok": True,
              "physical_csets": {"P1": {"MIN_LINE": 0.1, "NONE": None},
                                 "BAD": "skip"},
              "spacing_csets": {"S1": {"MIN_SPACE": 0.2}, "BAD2": 3}}
    make_facts(monkeypatch, constraint_rows=lambda ctx: [
        {"类别": "Physical", "约束集": "P1", "约束": "MIN_LINE",
         "值": 0.1, "单位": "mm"}])
    result = db.cap_techfile(Ctx(design=design, out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any("不是 Allegro 能直接 import" in warning for warning in result.warnings)
    assert [item["kind"] for item in result.artifacts] == ["constraint_tcf"]


# --------------------------------------------------------------------------
# design difference
# --------------------------------------------------------------------------
def test_diff_candidates_filters_paths(tmp_path):
    current = str(tmp_path / "new.brd")
    others, same = db._diff_candidates(Ctx(
        brd_path=current,
        export_files=["", current, str(tmp_path / "old.brd"),
                      str(tmp_path / "old.brd"), str(tmp_path / "x.txt")]))
    assert same == [os.path.abspath(current)]
    assert others == [os.path.abspath(str(tmp_path / "old.brd"))]


def test_diff_row_variants():
    assert db._diff_row("x", None, None)["差异"] == "无法比较"
    assert db._diff_row("x", 1, None)["差异"] == "仅本版有"
    assert db._diff_row("x", None, 1)["差异"] == "仅对比版有"
    assert db._diff_row("x", 1, 1)["差异"] == "无差异"
    assert db._diff_row("x", 2, 1, "", "count")["结论"] == "增加 1"
    assert db._diff_row("x", 1, 2, "", "count")["结论"] == "减少 1"
    assert db._diff_row("x", 2, 1, "mm", "looser_up")["结论"] == "本版更宽松"
    assert db._diff_row("x", 1, 2, "", "looser_up")["结论"].startswith("本版更严")
    assert db._diff_row("x", 2, 1)["结论"] == "变大"
    assert db._diff_row("x", 1, 2)["结论"] == "变小"
    assert db._diff_row("x", "a", "a")["差异"] == "无差异"
    assert db._diff_row("x", "a", "b")["差异"] == "内容不同"


def test_padstack_and_drill_maps_ignore_missing_data():
    pads = db._padstack_map({"via_padstacks": [
        {"name": "V1.pad"}, {"name": "V2.DRA"}, {"name": "V3.psm"}, {}]})
    assert set(pads) >= {"v1", "v2", "v3"}
    drills = db._drill_size_map({"drill_rows": [
        {"size_mm": None, "qty": 2},
        {"size_mm": 0.3, "qty": 2},
        {"size_mm": 0.3, "qty": 3}]})
    assert drills == {(0.3, "PTH"): 5}


def test_difference_rows_cover_add_remove_change():
    cur = {
        "layer_count": 4, "net_count": 10, "part_count": 5, "diff_pair_count": 2,
        "min_line_width_mm": 0.2, "min_spacing_mm": 0.2, "min_neck_width_mm": 0.2,
        "min_drill_mm": 0.3, "min_laser_via_mm": 0.1, "min_annular_ring_mm": 0.1,
        "min_annular_ring_laser_mm": 0.05, "board_thickness_mm": 1.6,
        "board_size_mm": [10, 20],
        "via_padstacks": [{"name": "V1", "drill_mm": 0.3, "pad_mm": 0.6},
                          {"name": "V2", "drill_mm": 0.3}],
        "physical_csets": {"P1": {"MIN_LINE": 0.1}, "P2": {}},
        "spacing_csets": {"S1": {"MIN_SPACE": 0.2}},
        "drill_rows": [{"size_mm": 0.3, "plating": "PTH", "qty": 2}],
    }
    ref = {
        "layer_count": 2, "net_count": 8, "part_count": 7, "diff_pair_count": 2,
        "min_line_width_mm": 0.1, "min_spacing_mm": 0.15, "min_neck_width_mm": 0.1,
        "min_drill_mm": 0.2, "min_laser_via_mm": 0.1, "min_annular_ring_mm": 0.1,
        "min_annular_ring_laser_mm": 0.05, "board_thickness_mm": 1.6,
        "board_size_mm": [10],
        "via_padstacks": [{"name": "V1", "drill_mm": 0.2, "pad_mm": 0.6},
                          {"name": "V3", "drill_mm": 0.3}],
        "physical_csets": {"P1": {"MIN_LINE": 0.2}},
        "spacing_csets": {"S1": {"MIN_SPACE": 0.2}},
        "drill_rows": [{"size_mm": 0.3, "plating": "PTH", "qty": 1},
                       {"size_mm": 0.5, "plating": "NPTH", "qty": 3}],
    }
    rows, stats = db._build_difference_rows(cur, ref, limit=1000)
    assert stats["焊盘栈新增"] == 1
    assert stats["焊盘栈删除"] == 1
    assert stats["焊盘栈改变"] == 1
    assert stats["约束差异"] >= 2
    assert stats["钻孔孔径新增"] == 0
    assert stats["钻孔孔径删除"] == 1
    assert stats["钻孔数量变化"] == 1
    assert any(row["差异"] == "删除" for row in rows)
    assert any(row["差异"] == "新增" for row in rows)
    assert any("焊盘栈定义改变" in row["结论"] for row in rows)
    assert any(row["差异"] == "孔径消失" for row in rows)


def test_difference_same_and_missing_candidates(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    current = str(tmp_path / "new.brd")
    result = db.cap_design_difference(Ctx(brd_path=current,
                                          export_files=[current],
                                          out_dir=str(tmp_path)))
    assert result.status == "unavailable" and "路径相同" in result.summary

    result = db.cap_design_difference(Ctx(brd_path=current, out_dir=str(tmp_path)))
    assert result.status == "unavailable" and "没有提供对比板" in result.summary


def test_difference_reference_parse_failure(tmp_path, monkeypatch):
    import src.brd_design as brd_design

    make_facts(monkeypatch)
    old = str(tmp_path / "old.brd")
    ctx = Ctx(brd_path=str(tmp_path / "new.brd"), export_files=[old],
              out_dir=str(tmp_path))

    def broken(path):
        raise RuntimeError("boom")

    monkeypatch.setattr(brd_design, "extract_brd_design", broken)
    result = db.cap_design_difference(ctx)
    assert result.status == "unavailable" and "boom" in result.summary

    monkeypatch.setattr(brd_design, "extract_brd_design",
                        lambda path: {"ok": False, "error": "bad"})
    result = db.cap_design_difference(ctx)
    assert result.status == "unavailable" and old in result.summary

    monkeypatch.setattr(brd_design, "extract_brd_design",
                        lambda path: {"ok": True})
    result = db.cap_design_difference(Ctx(design={"ok": False, "error": "cur"},
                                          brd_path=str(tmp_path / "new.brd"),
                                          export_files=[old], out_dir=str(tmp_path)))
    assert result.status == "unavailable" and "cur" in result.summary


def test_difference_success_with_warnings(tmp_path, monkeypatch):
    import src.brd_design as brd_design

    make_facts(monkeypatch)
    old1 = str(tmp_path / "old1.brd")
    old2 = str(tmp_path / "old2.brd")
    ref = {"ok": True, "layer_count": 2, "part_count": 3,
           "via_padstacks": [{"name": "V9"}], "drill_rows": []}
    monkeypatch.setattr(brd_design, "extract_brd_design", lambda path: ref)
    cur = {"ok": True, "layer_count": 4, "part_count": 3,
           "via_padstacks": [], "drill_rows": []}
    result = db.cap_design_difference(Ctx(design=cur,
                                          brd_path=str(tmp_path / "new.brd"),
                                          export_files=[old1, old2],
                                          out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any("只比较了第一块" in warning for warning in result.warnings)
    assert any("布线几何与网络连接" in warning for warning in result.warnings)
    assert any("差" in row.get("差异", "") or row.get("项目")
               for row in result.items)


def test_difference_truncated_and_no_changes(tmp_path, monkeypatch):
    import src.brd_design as brd_design

    make_facts(monkeypatch)
    old = str(tmp_path / "old.brd")
    monkeypatch.setattr(brd_design, "extract_brd_design",
                        lambda path: {"ok": True, "layer_count": 2})

    rows = [{"项目": f"x{i}", "本版": "a", "对比版": "b",
             "差异": "无差异", "结论": "一致"} for i in range(310)]
    monkeypatch.setattr(db, "_build_difference_rows",
                        lambda cur, ref, limit=400: (rows, {
                            "差异行数": 310, "截断": True,
                            "焊盘栈新增": 0, "焊盘栈删除": 0, "焊盘栈改变": 0,
                            "焊盘栈不变": 0, "约束差异": 0,
                            "钻孔孔径新增": 0, "钻孔孔径删除": 0,
                            "钻孔数量变化": 0, "钻孔孔径不变": 0}))
    result = db.cap_design_difference(Ctx(design={"ok": True},
                                          brd_path=str(tmp_path / "new.brd"),
                                          export_files=[old],
                                          out_dir=str(tmp_path)))
    assert any("超过 300 行" in warning for warning in result.warnings)
    assert any("没有发现差异" in warning for warning in result.warnings)


# --------------------------------------------------------------------------
# report export / index
# --------------------------------------------------------------------------
def test_count_lines_and_scan_db_files(tmp_path, monkeypatch):
    assert db._count_lines(str(tmp_path / "missing")) .startswith("读取失败")

    db_dir = tmp_path / "database"
    db_dir.mkdir()
    (db_dir / "a.csv").write_text("x\ny\n", encoding="utf-8")
    (db_dir / "b.csv").write_text("x", encoding="utf-8")
    (db_dir / "sub").mkdir()
    records = db._scan_db_files(str(db_dir))
    assert {rec["名称"] for rec in records} == {"a.csv", "b.csv"}
    assert {rec["行数"] for rec in records} == {2, 1}

    monkeypatch.setattr(db.os, "listdir", lambda path: (_ for _ in ()).throw(OSError("x")))
    assert db._scan_db_files(str(db_dir)) == []


def test_scan_db_files_getsize_failure(tmp_path, monkeypatch):
    db_dir = tmp_path / "database"
    db_dir.mkdir()
    (db_dir / "a.csv").write_text("x", encoding="utf-8")
    real_getsize = os.path.getsize

    def fake_getsize(path):
        raise OSError("denied")

    monkeypatch.setattr(db.os.path, "getsize", fake_getsize)
    records = db._scan_db_files(str(db_dir))
    assert records[0]["大小KB"] == ""
    monkeypatch.setattr(db.os.path, "getsize", real_getsize)


def test_readiness_rows_marks_every_source(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               net_names=lambda ctx: ["GND"],
               components=lambda ctx: {"ok": True, "source": "Part.xml",
                                       "refdes": ["R1"]})
    ctx = Ctx(design={"ok": True, "physical_csets": {"P": {}},
                      "spacing_csets": {}},
              exports={"netlist": {"nets": {"GND": ["R1.1"]}},
                       "components": [{"refdes": "R1"}],
                       "holes": [{"x": 1}]},
              objects={"objects/PartDefn.xml": partdefn_xml(node("R1", PACKAGE="0603"))},
              has_components_xy=True, has_holes_xy=True, has_snapshot=True,
              has_scale=True, raw_entries=[{}],
              export_files=[str(tmp_path / "old.brd")], out_dir=str(tmp_path))
    rows = db._readiness_rows(ctx)
    assert len(rows) == 11
    assert all(row["类别"] == "数据准备度" for row in rows)
    assert any(row["说明"] == "有" for row in rows)


def test_report_export_marks_warn_without_products(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = db.cap_report_export(Ctx(out_dir=str(tmp_path)))
    assert result.status == "warn"
    assert "只有本索引" in result.summary
    assert any("先运行 database 类" in item for item in result.missing)
    assert any("writers.py" in warning for warning in result.warnings)
    assert len(result.artifacts) == 2


def test_report_export_lists_products(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    db_dir = tmp_path / "database"
    db_dir.mkdir()
    (db_dir / "netlist.csv").write_text("a\n", encoding="utf-8")
    (db_dir / "custom.bin").write_bytes(b"x")
    result = db.cap_report_export(Ctx(out_dir=str(tmp_path)))
    assert result.status == "pass"
    assert any(row["名称"] == "netlist.csv" for row in result.extra["files"])
    assert any(row["类别"] == "产物文件" and "database 类产物" in row["说明"]
               for row in result.items)
    assert result.metrics[0]["value"] >= 3
