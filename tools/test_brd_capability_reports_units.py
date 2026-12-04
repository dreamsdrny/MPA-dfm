"""PCB report capabilities: formatting, imported-report merging and every branch.

Synthetic contexts stand in for a .brd.  Assertions are about the documented
honesty rules: no data means unavailable, imported reports are labelled, and a
report is never silently presented as a direct read.
"""
import os
from types import SimpleNamespace

import pytest

from src.adapters import brd_capability_reports as reports


class Ctx:
    def __init__(self, design=None, exports=None, objects=None, raw_entries=None,
                 has_snapshot=False, scale=1.0, has_scale=True,
                 outline=None, etch_layers=None, out_dir="", brd_path="C:/b.brd",
                 board_name="board", layer_count=4):
        self.design = design if design is not None else {"ok": True}
        self.design_ok = bool(self.design.get("ok", True))
        self.design_error = self.design.get("error")
        self.exports = exports or {}
        self.objects = objects or {}
        self.raw_entries = raw_entries or []
        self.has_snapshot = has_snapshot
        self.scale_mm_per_unit = scale
        self.has_scale = has_scale
        self.outline = outline or {"method": "draw_size"}
        self.etch_layers = etch_layers or []
        self.out_dir = out_dir
        self.brd_path = brd_path
        self.board_name = board_name
        self.layer_count = layer_count
        self.snapshot = None

    @property
    def has_holes_xy(self):
        return bool(self.exports.get("holes"))

    def howto_stackup(self):
        return "stackup"

    def howto_drc_report(self):
        return "drc"

    def howto_holes_xy(self):
        return "holes"


def make_facts(monkeypatch, **overrides):
    defaults = dict(
        components=lambda ctx: {"ok": False, "reason": "无 Part.xml"},
        net_names=lambda ctx: [],
        diff_pair_names=lambda ctx: [],
        via_rows=lambda ctx: [],
        drill_by_size=lambda ctx: [],
        hole_kind_label=lambda kind: kind or "?",
        power_ground_nets=lambda names: [n for n in names if n in ("GND", "VCC")],
        copper_stats=lambda ctx: [],
        stackup_rows=lambda ctx: [],
        constraint_rows=lambda ctx: [],
        region_areas=lambda ctx: {"ok": False, "reason": "无板框"},
    )
    defaults.update(overrides)
    facts = SimpleNamespace(**defaults)
    monkeypatch.setattr(reports, "facts", facts)
    return facts


def imported_report(title="PIN REPORT", source="pin.rpt", sections=None,
                    key_values=None):
    doc = {"title": title, "source": source, "sections": sections or []}
    if key_values is not None:
        doc["key_values"] = key_values
    return doc


def test_formatting_helpers_cover_all_types():
    assert reports._fmt(None) == ""
    assert reports._fmt(True) == "是"
    assert reports._fmt(False) == "否"
    assert reports._fmt(float("nan")) == ""
    assert reports._fmt(4.0) == "4"
    assert reports._fmt(1.25) == "1.25"
    assert reports._fmt([1, 2]) == "1、2"
    assert reports._fmt({"a": 1, "b": None}) == "a=1; b="
    assert reports._fmt("x") == "x"
    assert reports._cell(" a\r\nb ") == "a  b"
    assert reports._known(0) is True and reports._known(False) is True
    assert reports._known(None) is False and reports._known("  ") is False
    assert reports._known([]) is False and reports._known([0]) is True
    assert reports._display(0) == "0"
    assert reports._display(None) == "未解析到"


def test_join_list_truncates_with_total():
    assert reports._join_list(["a", "b"]) == "a、b"
    assert "共 3 个" in reports._join_list(["a", "b", "c"], 2)


def test_source_text_with_and_without_confidence():
    ctx = Ctx(design={"ok": True, "sources": {
        "a": {"source": "Part.xml", "confidence": "high"},
        "b": {"source": "Net.xml"},
        "c": {},
    }})
    assert reports._source_text(ctx, "a") == "Part.xml（置信度 high）"
    assert reports._source_text(ctx, "b") == "Net.xml"
    assert reports._source_text(ctx, "c", "fallback") == "fallback"
    assert reports._source_text(ctx, "missing", "fallback") == "fallback"


def test_display_width_and_pad():
    assert reports._disp_width("中文") == 4
    assert reports._disp_width("a\u0301") == 1
    assert reports._pad("a", 3) == "a  "
    assert reports._pad("long", 2) == "long"


def test_out_dir_falls_back_to_brd_dir_and_temp(tmp_path, monkeypatch):
    explicit = Ctx(out_dir=str(tmp_path / "out"))
    assert reports._out_dir(explicit) == str(tmp_path / "out" / "reports")

    board = Ctx(brd_path=str(tmp_path / "board.brd"))
    assert reports._out_dir(board) == str(tmp_path / "reports")

    monkeypatch.setattr(reports.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    assert reports._out_dir(Ctx(brd_path="")) == str(tmp_path / "tmp" / "reports")

    real_makedirs = reports.os.makedirs
    calls = []

    def failing_makedirs(path, **kwargs):
        calls.append(path)
        if len(calls) == 1:
            raise OSError("denied")
        return real_makedirs(path, **kwargs)

    monkeypatch.setattr(reports.os, "makedirs", failing_makedirs)
    fallback = reports._out_dir(Ctx(out_dir=str(tmp_path / "x")))
    assert fallback == str(tmp_path / "tmp" / "brd_reports")


def test_write_rpt_csv_html_and_emit(tmp_path):
    rows = [{"项目": "层数", "值": "4"}]
    rpt = tmp_path / "x.rpt"
    csv_path = tmp_path / "x.csv"
    html_path = tmp_path / "x.html"
    reports._write_rpt(str(rpt), "Board", "板", ["项目", "值"], rows, "note")
    assert "板 / Board" in rpt.read_text(encoding="utf-8") and "说明: note" in rpt.read_text(encoding="utf-8")
    reports._write_csv(str(csv_path), "Board", "板", ["项目", "值"], rows)
    assert csv_path.read_text(encoding="utf-8-sig").startswith("项目,值")
    reports._write_html(str(html_path), "Board", "板", ["项目", "值"], rows, "note")
    assert "<html" in html_path.read_text(encoding="utf-8")
    assert "note" in html_path.read_text(encoding="utf-8")

    res = reports.Result(reports.CATALOG_MAP["report.board"])
    res.extra["merge_note"] = "合并说明"
    emitted = reports._emit(res, Ctx(out_dir=str(tmp_path)), "Board", "板",
                            ["项目", "值"], [], "note")
    assert emitted.summary == "合并说明"
    assert emitted.items[0]["项目"].startswith("（无明细数据")
    assert [item["kind"] for item in emitted.artifacts] == ["rpt", "csv", "html"]


def test_emit_survives_write_failures(tmp_path, monkeypatch):
    res = reports.Result(reports.CATALOG_MAP["report.board"])
    real = reports._write_rpt

    def failing(path, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(reports, "_write_rpt", failing)
    emitted = reports._emit(res, Ctx(out_dir=str(tmp_path)), "Board", "板",
                            ["项目"], [{"项目": "x"}])
    assert any("RPT 写出失败" in warning for warning in emitted.warnings)
    assert [item["kind"] for item in emitted.artifacts] == ["csv", "html"]


def test_report_blob_and_match_reports():
    doc = {"title": "Pin Report",
           "sections": [{"header": "Pins", "columns": [" REFDES ", "", "PIN"]}]}
    assert reports._report_blob(doc) == ("PIN REPORT", "PINS", ["REFDES", "PIN"])

    title_hit = imported_report(title="PIN REPORT")
    header_hit = imported_report(title="Something", sections=[{"header": "Pin Report"}])
    col_hit = imported_report(title="Something", sections=[{"header": "x", "columns": ["PIN"]}])
    other_type = imported_report(title="VIA REPORT",
                                 sections=[{"header": "x", "columns": ["PIN"]}])
    ctx = Ctx(exports={"reports": [title_hit, header_hit, col_hit, other_type, "skip"]})
    found = reports._match_reports(ctx, ("PIN REPORT",), ("PIN",), ("PIN REPORT",))
    assert found == [title_hit, header_hit, col_hit]


def test_merge_imported_key_values_only():
    doc = imported_report(title="BOARD REPORT", source="board.rpt",
                          key_values={"Layer count": "4", "Units": "mm"})
    ctx = Ctx(exports={"reports": [doc]})
    rows, docs = reports._merge_imported(ctx, ("BOARD REPORT",), (), ["项目", "值"], [])
    assert docs == [doc]
    assert rows == [
        {"项目": "[导入] Layer count", "值": "4", "来源": "board.rpt"},
        {"项目": "[导入] Units", "值": "mm", "来源": "board.rpt"},
    ]


def test_merge_imported_maps_alias_and_keeps_unmapped():
    doc = imported_report(
        title="PIN REPORT", source="pin.rpt",
        sections=[{"header": "Pins", "columns": ["NET", "PIN COUNT", "EXTRA"],
                   "rows": [{"NET": "GND", "PIN COUNT": 2, "EXTRA": "x"},
                            {"ODD": "only"}, "not-a-row"]}])
    ctx = Ctx(exports={"reports": [doc]})
    rows, docs = reports._merge_imported(
        ctx, ("PIN REPORT",), (), ["网络", "引脚数"], [])
    assert docs == [doc]
    banner, first, second = rows
    assert banner["网络"].startswith("【导入报告】pin.rpt")
    assert first["网络"] == "GND" and first["引脚数"] == 2
    assert "未映射: EXTRA=x" in first["来源"]
    assert second["网络"] == "ODD=only"


def test_merge_imported_without_docs_returns_input():
    rows = [{"a": 1}]
    merged, docs = reports._merge_imported(Ctx(), ("X",), (), ["a"], rows)
    assert merged is rows and docs == []


def test_merge_note_and_merge_into():
    docs = [{"source": "a.rpt"}, {"source": "b.rpt"}]
    assert "2 份" in reports._merge_note(docs)
    assert reports._merge_note([]) == ""

    res = reports.Result(reports.CATALOG_MAP["report.board"], reports.INFO, "base")
    ctx = Ctx(exports={"reports": [imported_report(source="a.rpt")]})
    rows, note = reports._merge_into(res, ctx, ("PIN REPORT",), (), ["网络"], [])
    assert "1 份" in note and res.extra["merge_note"] == note
    assert any("用户导入的报告" in source for source in res.sources)


def test_board_report_unavailable_when_design_fails():
    ctx = Ctx(design={"ok": False, "error": "bad"})
    result = reports.cap_board_report(ctx)
    assert result.status == "unavailable"
    assert "bad" in result.summary


def test_board_report_full_design(tmp_path, monkeypatch):
    make_facts(
        monkeypatch,
        components=lambda ctx: {"ok": True, "count": 3, "source": "Part.xml"},
        net_names=lambda ctx: ["GND", "VCC", "SIG"],
        diff_pair_names=lambda ctx: ["D1"],
        via_rows=lambda ctx: [{"name": "V1"}],
        region_areas=lambda ctx: {"ok": True, "width_mm": 11, "height_mm": 22},
    )
    design = {
        "ok": True, "file_size_mb": 2.0, "layer_count": 4,
        "board_size_mm": [10, 20], "board_thickness_mm": 1.6,
        "surface_finishes": ["ENIG"], "drill_spans": "1-2",
        "hole_count": None, "hole_count_partial": 5,
        "units": "mm", "units_source": "u", "constraint_units": "mm",
        "constraint_units_source": "c", "constraint_units_factor": 0.001,
        "physical_csets": {"p": {}}, "spacing_csets": {"s": {}},
        "raw_note": {"quickview": {"found": True, "unit": "mm", "accuracy": 4,
                                   "drawing_w_mm": 100, "drawing_h_mm": 80},
                     "notes": {"copper_oz": 1.0}},
        "warnings": ["design warning"],
        "sources": {"design_name": {"source": "Design.xml", "confidence": "high"}},
        "layer_note": "layer note",
    }
    ctx = Ctx(design=design, objects={"objects/Net.xml": b"", "objects/DiffPair.xml": b""},
              raw_entries=[{"class": "x"}], has_snapshot=True,
              exports={"files": [{"kind": "netlist"}]}, out_dir=str(tmp_path))
    result = reports.cap_board_report(ctx)
    assert result.status == "info"
    assert result.metrics[0]["value"] == 4
    assert any(row["项目"] == "图纸单位与精度" and "精度 4" in row["值"]
               for row in result.items)
    assert any("部分行缺数量列" in row["来源 / 说明"] for row in result.items)
    assert "design warning" in result.warnings
    assert len(result.artifacts) == 3


def test_board_report_size_and_metadata_fallbacks(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               region_areas=lambda ctx: {"ok": True, "width_mm": 11, "height_mm": 22},
               components=lambda ctx: {"ok": False, "reason": "no parts"})
    ctx = Ctx(design={"ok": True, "raw_note": {"quickview": {"source": "binary"}}},
              out_dir=str(tmp_path))
    result = reports.cap_board_report(ctx)
    assert any(row["项目"] == "板尺寸" and row["值"] == "11 × 22" for row in result.items)
    assert any("binary" in row["来源 / 说明"] for row in result.items)
    assert any("板厚与表面处理" in item for item in result.missing)

    make_facts(monkeypatch,
               region_areas=lambda ctx: {"ok": False, "reason": "no outline"},
               components=lambda ctx: {"ok": False, "reason": "no parts"})
    result = reports.cap_board_report(Ctx(design={"ok": True}, out_dir=str(tmp_path)))
    assert any("no outline" in row["来源 / 说明"] for row in result.items)
    assert any("板尺寸" in item for item in result.missing)


def test_component_report_native_and_imported(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {
        "ok": True, "count": 2, "source": "Part.xml",
        "refdes": ["R1", "U1"], "by_prefix": {"R": 1, "": 1},
        "by_category": {"电阻": 1}})
    result = reports.cap_component_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "info"
    assert result.metrics[0]["value"] == 2
    assert any(row["位号"] == "[前缀汇总] R" for row in result.items)
    assert any(row["位号"] == "[类别汇总] 电阻" for row in result.items)


def test_component_report_requires_rows(tmp_path, monkeypatch):
    make_facts(monkeypatch, components=lambda ctx: {"ok": False, "reason": "no parts"})
    result = reports.cap_component_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    ctx = Ctx(exports={"reports": [imported_report(
        title="COMPONENT REPORT", sections=[{"header": "x",
                                             "columns": ["REFDES"], "rows": [{"REFDES": "R1"}]}])]},
              out_dir=str(tmp_path))
    result = reports.cap_component_report(ctx)
    assert result.status == "info"
    assert any("不是从 .brd 直读" in warning for warning in result.warnings)


def test_pin_report_native_and_fallbacks(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    netlist = {"ok": True, "count": 1, "pin_count": 3, "source": "net.rpt",
               "nets": {"GND": ["R1.1", "R2.1", "U1.1"]}}
    result = reports.cap_pin_report(Ctx(exports={"netlist": netlist}, out_dir=str(tmp_path)))
    assert result.status == "info"
    assert result.metrics[0]["value"] == 1

    result = reports.cap_pin_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    ctx = Ctx(exports={"reports": [imported_report(
        title="PIN REPORT", sections=[{"header": "x", "columns": ["NET"],
                                       "rows": [{"NET": "GND"}]}])]},
              out_dir=str(tmp_path))
    result = reports.cap_pin_report(ctx)
    assert any("不是从网表直读" in warning for warning in result.warnings)


def test_net_report_classifies_power_diff_and_signal(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               net_names=lambda ctx: ["GND", "D1_P", "SIG"],
               diff_pair_names=lambda ctx: ["D1_P"])
    netlist = {"ok": True, "source": "net.rpt", "nets": {"GND": ["a", "b"], "SIG": ["c"]}}
    result = reports.cap_net_report(Ctx(exports={"netlist": netlist,
                                                 "reports": []}, out_dir=str(tmp_path)))
    kinds = {row["网络"]: row["类型"] for row in result.items}
    assert kinds == {"GND": "电源/地", "D1_P": "差分对", "SIG": "信号"}
    assert any(metric["label"] == "有引脚数信息的网络" for metric in result.metrics)

    make_facts(monkeypatch, net_names=lambda ctx: ["GND"])
    result = reports.cap_net_report(Ctx(out_dir=str(tmp_path)))
    assert any("每个网络的引脚数" in item for item in result.missing)

    make_facts(monkeypatch, net_names=lambda ctx: [])
    assert reports.cap_net_report(Ctx(out_dir=str(tmp_path))).status == "unavailable"


def test_net_report_imported_only(tmp_path, monkeypatch):
    make_facts(monkeypatch, net_names=lambda ctx: [])
    ctx = Ctx(exports={"reports": [imported_report(
        title="NET REPORT", sections=[{"header": "x", "columns": ["NET"],
                                       "rows": [{"NET": "GND"}]}])]},
        out_dir=str(tmp_path))
    result = reports.cap_net_report(ctx)
    assert any("不是从 .brd 直读" in warning for warning in result.warnings)


def test_net_report_imported_rows_without_native_manifest(tmp_path, monkeypatch):
    make_facts(monkeypatch, net_names=lambda ctx: ["SIG"])
    result = reports.cap_net_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any(row["网络"] == "SIG" for row in result.items)


def test_net_report_unavailable(tmp_path, monkeypatch):
    make_facts(monkeypatch, net_names=lambda ctx: [])
    result = reports.cap_net_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"


def test_via_report_native_without_hole_coordinates(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               via_rows=lambda ctx: [{"name": "V1", "kind": "through"}])
    result = reports.cap_via_report(Ctx(out_dir=str(tmp_path)))
    assert any("每个孔的坐标与孔径" in item for item in result.missing)
    assert "缺孔位坐标" in result.summary


def test_via_report_covers_vias_drills_and_holes(tmp_path, monkeypatch):
    make_facts(monkeypatch,
               via_rows=lambda ctx: [{"name": "V1", "kind": "through", "drill_mm": 0.3,
                                      "pad_mm": 0.6, "annular_mm": 0.15,
                                      "span": (1, 4)}],
               drill_by_size=lambda ctx: [{"size_mm": 0.3, "plating": "PTH",
                                           "spans": "1-4", "qty": 10}],
               hole_kind_label=lambda kind: "通孔")
    holes = [{"pad_mm": 0.6, "drill_mm": 0.3, "padstack": "V1", "net": "GND",
              "refdes": "U1", "x_mm": 1, "y_mm": 2},
             {"pad_mm": None, "drill_mm": None, "tool": "T1"},
             "skip"]
    result = reports.cap_via_report(Ctx(exports={"holes": holes}, out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any(row["类型"] == "孔位" and row["孔环mm"] == 0.15 for row in result.items)
    assert len(result.artifacts) == 3


def test_via_report_missing_and_imported_only(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    result = reports.cap_via_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    ctx = Ctx(exports={"reports": [imported_report(
        title="VIA REPORT", sections=[{"header": "x", "columns": ["VIA"],
                                       "rows": [{"VIA": "V1"}]}])]},
              out_dir=str(tmp_path))
    result = reports.cap_via_report(ctx)
    assert any("不是从 .brd 直读" in warning for warning in result.warnings)


def test_via_report_truncates_hole_rows(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    monkeypatch.setattr(reports, "_MAX_HOLE_ROWS", 1)
    holes = [{"drill_mm": 0.3, "x_mm": i} for i in range(3)]
    result = reports.cap_via_report(Ctx(exports={"holes": holes}, out_dir=str(tmp_path)))
    assert sum(1 for row in result.items if row["来源"] == "导入的钻孔 / 坐标文件") == 1


def test_etch_report_stats_and_constraints(tmp_path, monkeypatch):
    make_facts(monkeypatch, copper_stats=lambda ctx: [
        {"层": "TOP", "图形数": 2, "走线总长mm": 10.5, "最小线宽mm": 0.1}])
    ctx = Ctx(design={"ok": True, "min_line_width_mm": 0.1,
                      "min_spacing_mm": 0.15,
                      "sources": {"min_line_width_mm": {"source": "PhysicalCSet.xml"}}},
              out_dir=str(tmp_path))
    result = reports.cap_etch_report(ctx)
    assert result.status == "info"
    assert any(row["层"] == "【约束】最小线宽" for row in result.items)
    assert any("铜占比" in warning for warning in result.warnings)

    make_facts(monkeypatch, copper_stats=lambda ctx: [])
    result = reports.cap_etch_report(
        Ctx(design={"ok": True, "min_line_width_mm": 0.1,
                    "min_spacing_mm": 0.2}, out_dir=str(tmp_path)))
    assert "只给出约束" in result.summary


def test_etch_report_unavailable_and_imported(tmp_path, monkeypatch):
    make_facts(monkeypatch, copper_stats=lambda ctx: [])
    result = reports.cap_etch_report(Ctx(design={"ok": True}, out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    ctx = Ctx(design={"ok": True},
              exports={"reports": [imported_report(
                  title="ETCH REPORT", sections=[{"header": "x", "columns": ["WIDTH"],
                                                  "rows": [{"WIDTH": 0.1}]}])]},
              out_dir=str(tmp_path))
    result = reports.cap_etch_report(ctx)
    assert any("不是从快照直读" in warning for warning in result.warnings)


def test_layer_report_native_and_fallbacks(tmp_path, monkeypatch):
    make_facts(monkeypatch, stackup_rows=lambda ctx: [
        {"层号": 1, "层名": "TOP", "用途": "信号"},
        {"层号": 2, "层名": "GND", "用途": "平面"}])
    ctx = Ctx(design={"ok": True, "layer_note": "注意"},
              etch_layers=["TOP"], layer_count=2, out_dir=str(tmp_path))
    result = reports.cap_layer_report(ctx)
    assert result.status == "info"
    assert "注意" in result.warnings
    assert any(metric["label"] == "快照里有铜箔的层" for metric in result.metrics)

    make_facts(monkeypatch, stackup_rows=lambda ctx: [])
    assert reports.cap_layer_report(Ctx(out_dir=str(tmp_path))).status == "unavailable"

    ctx = Ctx(exports={"reports": [imported_report(
        title="LAYER REPORT", sections=[{"header": "x", "columns": ["LAYER"],
                                         "rows": [{"LAYER": "TOP"}]}])]},
              out_dir=str(tmp_path))
    result = reports.cap_layer_report(ctx)
    assert any("不是从 .brd 直读" in warning for warning in result.warnings)


def test_unconnected_report_fail_unavailable_and_warn(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    drc = {"ok": True, "count": 1, "source": "drc.rpt",
           "items": [{"class": "Unconnected", "detail": "RATSNEST", "net": "GND"}]}
    result = reports.cap_unconnected_report(Ctx(exports={"drc": drc}, out_dir=str(tmp_path)))
    assert result.status == "fail"
    assert "1 条" in result.summary

    drc_clean = {"ok": True, "count": 0, "source": "drc.rpt", "items": []}
    result = reports.cap_unconnected_report(Ctx(exports={"drc": drc_clean},
                                                out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    ctx = Ctx(exports={
        "drc": drc_clean,
        "reports": [imported_report(title="UNCONNECTED",
                                    sections=[{"header": "x", "columns": ["NET"],
                                               "rows": [{"NET": "GND"}]}])]},
        out_dir=str(tmp_path))
    result = reports.cap_unconnected_report(ctx)
    assert result.status == "warn"
    assert "需与原始报告核对" in result.summary

    result = reports.cap_unconnected_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    ctx = Ctx(exports={"reports": [imported_report(
        title="UNCONNECTED", sections=[{"header": "x", "columns": ["NET"],
                                        "rows": [{"NET": "GND"}]}])]},
              out_dir=str(tmp_path))
    result = reports.cap_unconnected_report(ctx)
    assert result.status == "info"
    assert any("不是从 DRC 解析结果直读" in warning for warning in result.warnings)


def test_drc_report_violations_zero_and_imported(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    drc = {"ok": True, "count": 3, "source": "drc.rpt",
           "by_class": {"Spacing": 2, "Width": 1}, "unrecognized_blocks": 2,
           "items": [{"class": "Spacing", "detail": "too close"}]}
    result = reports.cap_drc_report(Ctx(exports={"drc": drc}, out_dir=str(tmp_path)))
    assert result.status == "fail"
    assert any("没能解析出字段" in warning for warning in result.warnings)

    clean = {"ok": True, "count": 0, "source": "drc.rpt", "by_class": {},
             "items": [{"class": "Spacing"}]}
    result = reports.cap_drc_report(Ctx(exports={"drc": clean}, out_dir=str(tmp_path)))
    assert result.status == "unavailable"

    assert reports.cap_drc_report(Ctx(out_dir=str(tmp_path))).status == "unavailable"

    ctx = Ctx(exports={"reports": [imported_report(
        title="DRC REPORT", sections=[{"header": "x", "columns": ["VIOLATION"],
                                       "rows": [{"VIOLATION": "x"}]}])]},
        out_dir=str(tmp_path))
    result = reports.cap_drc_report(ctx)
    assert any("不是解析器识别" in warning for warning in result.warnings)


def test_constraint_report_values_sources_and_missing(tmp_path, monkeypatch):
    make_facts(monkeypatch, constraint_rows=lambda ctx: [
        {"类别": "Physical", "约束集": "P1", "约束": "min_line_width_mm",
         "值": 0.1, "单位": "mm"},
        {"类别": "Spacing", "约束集": "S1", "约束": "LINE_TO_LINE_SPACING",
         "值": [0.1, 0.2], "单位": "mm"},
        {"类别": "Physical", "约束集": "P1", "约束": "UNKNOWN", "值": None},
    ])
    ctx = Ctx(design={"ok": True, "physical_csets": {"p": {}},
                      "spacing_csets": {"s": {}},
                      "sources": {"min_line_width_mm": {"source": "P.xml",
                                                        "confidence": "high"}}},
              out_dir=str(tmp_path))
    result = reports.cap_constraint_report(ctx)
    assert result.status == "warn"
    assert any(row["值"] == "0.1、0.2" for row in result.items)
    assert any(row["值"] == "未取值" for row in result.items)
    assert any("置信度 high" in row["出处"] for row in result.items)
    assert any(row["出处"] == "PhysicalCSet.xml 归档对象" for row in result.items)


def test_constraint_report_unavailable_and_imported(tmp_path, monkeypatch):
    make_facts(monkeypatch, constraint_rows=lambda ctx: [])
    assert reports.cap_constraint_report(Ctx(out_dir=str(tmp_path))).status == "unavailable"

    ctx = Ctx(exports={"reports": [imported_report(
        title="CONSTRAINT REPORT", sections=[{"header": "x", "columns": ["CONSTRAINT"],
                                              "rows": [{"CONSTRAINT": "x"}]}])]},
        out_dir=str(tmp_path))
    result = reports.cap_constraint_report(ctx)
    assert any("不是从 .brd 归档直读" in warning for warning in result.warnings)


def test_testpoint_report_ipc_with_and_without_points(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    ipc = {"ok": True, "source": "a.ipc", "point_count": 2, "count": 1,
           "points": [{"net": "GND", "type": "continuity", "refdes": "R1",
                      "tail": "327"},
                     {"net": "VCC", "type": "insulation", "refdes": "R2"}]}
    result = reports.cap_testpoint_report(Ctx(exports={"ipc356": ipc}, out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any(row["类型"].startswith("连通性") for row in result.items)

    empty = {"ok": True, "source": "a.ipc", "point_count": 0, "count": 1, "points": []}
    result = reports.cap_testpoint_report(Ctx(exports={"ipc356": empty}, out_dir=str(tmp_path)))
    assert any("只有网络定义" in row["坐标 / 原始记录"] for row in result.items)


def test_testpoint_report_snapshot_pads_and_failure(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.pads as pads

    monkeypatch.setattr(pads, "extract_pads",
                        lambda snapshot, scale: {"ok": True, "pads": 4,
                                                 "stencil_pads": 2, "min_d_mm": 0.5,
                                                 "max_d_mm": 1.0, "layers": ["TOP"],
                                                 "source": "snapshot"})
    monkeypatch.setattr(pads, "detect_test_points",
                        lambda info: {"ok": True, "count": 2, "note": "note"})
    result = reports.cap_testpoint_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "info"
    assert any(row["项目"] == "测试点数量" and row["值"] == 2 for row in result.items)

    def broken(*args, **kwargs):
        raise RuntimeError("bad pads")

    monkeypatch.setattr(pads, "extract_pads", broken)
    result = reports.cap_testpoint_report(Ctx(out_dir=str(tmp_path)))
    assert result.status == "unavailable"


def test_testpoint_report_imported_only(tmp_path, monkeypatch):
    make_facts(monkeypatch)
    import src.pads as pads

    monkeypatch.setattr(pads, "extract_pads", lambda *a: {"ok": False})
    monkeypatch.setattr(pads, "detect_test_points", lambda *a: {"ok": False, "count": 0})
    ctx = Ctx(exports={"reports": [imported_report(
        title="TESTPOINT REPORT", sections=[{"header": "x", "columns": ["TESTPOINT"],
                                             "rows": [{"TESTPOINT": "x"}]}])]},
        out_dir=str(tmp_path))
    result = reports.cap_testpoint_report(ctx)
    assert any("不是本工具识别的数据源" in warning for warning in result.warnings)
