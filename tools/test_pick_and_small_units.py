"""Coordinate-source parsing, report writing and the remaining small modules.

`pick.py` is the only place that turns a SKILL/Placement/Excellon export into
coordinates.  These tests feed synthetic, hand-written exports through every
parser branch and then through the report writer, so a reader can see exactly
which coordinate was used and which rows were deliberately skipped.  No real
customer board is involved.

The same file covers the thin use-case/adapters around it (locations, Gerber
export, startup guard, crash diagnostics, lazy UI exports) so the low-coverage
corners are exercised without pulling a full GUI session into every test.
"""
import builtins
import json
import sys
import threading
from pathlib import Path

import openpyxl
import pytest

from src import pick
from src.adapters import gerber_export
from src.application import locations
from src.infrastructure import diagnostics
from tools.make_demo_brd import write_demo


def _write(path, text, encoding="utf-8"):
    path.write_text(text, encoding=encoding)
    return path


# --------------------------------------------------------------------------- SKILL CSV
def test_parse_skill_components_and_skips_bad_rows(tmp_path):
    path = _write(tmp_path / "evan_components.csv",
                  "UNITS,millimeters,3,1000\n"
                  "REFDES,X_DBU,Y_DBU,ROTATION,SIDE\n"
                  "U1,1000,2000,90,TOP\n"
                  "# comment\n"
                  "\n"
                  "U2,not-a-number,5,0,BOTTOM\n")
    parsed = pick.parse_skill_csv(str(path))
    assert parsed["ok"] is True
    assert parsed["kind"] == "components"
    assert len(parsed["items"]) == 1
    item = parsed["items"][0]
    assert (item["refdes"], item["x_mm"], item["y_mm"]) == ("U1", 1.0, 2.0)
    assert item["side"] == "TOP" and item["rotation"] == "90"
    assert item["source"].startswith("SKILL 导出")


def test_parse_skill_pads_in_dbu_and_user_units(tmp_path):
    dbu = _write(tmp_path / "evan_pads.csv",
                 "UNITS,millimeters,3,1000\n"
                 "KIND,PADSTACK,X_DBU,Y_DBU,W_DBU,H_DBU,SIDE,NET,REFDES,PIN\n"
                 "PIN,SMD0402,1000,2000,400,500,top,GND,U9,2\n"
                 "PIN,SMD0402,1,2,bad,500,top,GND,U9,3\n"
                 "PIN,SMD0402,1,2,0,500,top,GND,U9,4\n")
    parsed = pick.parse_skill_csv(str(dbu))
    assert parsed["kind"] == "pads"
    assert len(parsed["items"]) == 1
    assert parsed["items"][0]["w_mm"] == 0.4
    assert parsed["items"][0]["h_mm"] == 0.5
    assert parsed["items"][0]["side"] == "TOP"

    uu = _write(tmp_path / "evan_pads_uu.csv",
                "UNITS,mils,3,1000\n"
                "KIND,PADSTACK,X_UU,Y_UU,W_UU,H_UU,SIDE,NET,REFDES,PIN\n"
                "PIN,TH,10,20,4,5,TOP,GND,U1,1\n")
    parsed = pick.parse_skill_csv(str(uu))
    assert parsed["items"][0]["x_mm"] == pytest.approx(0.254)
    assert parsed["items"][0]["w_mm"] == pytest.approx(0.1016)


def test_parse_skill_holes_and_errors(tmp_path):
    holes = _write(tmp_path / "evan_holes.csv",
                   "UNITS,millimeters,3,1000\n"
                   "KIND,PADSTACK,X_UU,Y_UU,DRILL_UU,IS_THROUGH,NET,REFDES,HOLE_TYPE\n"
                   "VIA,VIA20D10,1,2,10,YES,GND,,\n"
                   "PIN,THRU,3,4,bad,NO,VCC,U1,\n")
    parsed = pick.parse_skill_csv(str(holes))
    assert parsed["kind"] == "holes"
    assert len(parsed["items"]) == 2
    first = parsed["items"][0]
    assert first["drill_mm"] == 10.0
    assert first["hole_kind"] == "unknown"
    assert first["is_through"] is True
    assert parsed["items"][1]["drill_mm"] is None

    no_units = _write(tmp_path / "no_units.csv", "REFDES,X_DBU,Y_DBU\nU1,1,2\n")
    assert "缺少 UNITS" in pick.parse_skill_csv(str(no_units))["error"]

    empty = _write(tmp_path / "empty.csv", "UNITS,mm,3,1000\n")
    assert "没有数据行" in pick.parse_skill_csv(str(empty))["error"]

    assert "读不到" in pick.parse_skill_csv(str(tmp_path / "missing.csv"))["error"]


def test_parse_skill_bad_unit_declaration_falls_back(tmp_path):
    path = _write(tmp_path / "evan_components.csv",
                  "UNITS,millimeters,3,not-a-number\n"
                  "REFDES,X_DBU,Y_DBU,ROTATION,SIDE\n"
                  "U1,1,2,0,TOP\n")
    parsed = pick.parse_skill_csv(str(path))
    assert parsed["ok"] is True
    # Invalid DBU is ignored, the default 1000 is used, so 1/1000 mm.
    assert parsed["items"][0]["x_mm"] == pytest.approx(0.001)


# --------------------------------------------------------------------------- Placement
def test_parse_placement_regular_and_comp_xy(tmp_path):
    regular = _write(tmp_path / "place_txt.txt",
                     "# units mils\n"
                     "U1 R0402 100 200 90 TOP\n"
                     "U2 R0402 10 20 0 BOTTOM\n"
                     "garbage line\n")
    parsed = pick.parse_placement_txt(str(regular))
    assert parsed["format"] == "placement"
    assert [item["refdes"] for item in parsed["items"]] == ["U1", "U2"]
    assert parsed["items"][1]["side"] == "BOTTOM"
    assert parsed["items"][0]["x_mm"] == pytest.approx(2.54)

    comp = _write(tmp_path / "comp_xy.txt",
                  "UUNITS = millimeters\n"
                  "R1!10!20!90!M!R0402!LAYER1\n"
                  "R2!bad!20!90!T!R0402\n")
    parsed = pick.parse_placement_txt(str(comp))
    assert parsed["format"] == "COMP_XY"
    assert len(parsed["items"]) == 1
    assert parsed["items"][0]["side"] == "BOTTOM"
    assert parsed["items"][0]["embedded_layer"] == "LAYER1"
    assert "无效坐标行" in parsed["warnings"][0]


def test_parse_placement_requires_declared_units_for_comp_xy(tmp_path):
    path = _write(tmp_path / "comp_xy.txt", "R1!10!20!90!T!R0402\n")
    parsed = pick.parse_placement_txt(str(path))
    assert parsed["ok"] is False
    assert "没有解析到元件行" in parsed["error"]
    assert "读不到" in pick.parse_placement_txt(str(tmp_path / "none.txt"))["error"]


def test_parse_placement_unit_comment_variants(tmp_path):
    for comment, expected in (("# millimeters", "millimeters"),
                              ("; inch", "inches"),
                              ("# um", "um")):
        path = _write(tmp_path / ("place_" + expected + ".txt"),
                      comment + "\nU1 R0402 1000 2000 0 TOP\n")
        parsed = pick.parse_placement_txt(str(path))
        assert parsed["unit"] == expected
        assert parsed["unit_from_file"] is True


# --------------------------------------------------------------------------- Excellon
def test_parse_excellon_metric_trailing_suppression(tmp_path):
    path = _write(tmp_path / "board.drl",
                  "M48\nMETRIC,000.000\nT01C0.100\n%\nT01\nX012000Y034000\nM30\n")
    parsed = pick.parse_excellon(str(path))
    assert parsed["ok"] is True
    assert parsed["items"][0]["x_mm"] == pytest.approx(12.0)
    assert parsed["items"][0]["y_mm"] == pytest.approx(34.0)
    assert parsed["tools_mm"][1] == pytest.approx(0.1)


def test_parse_excellon_rejects_guessing_and_reports_errors(tmp_path):
    incremental = _write(tmp_path / "inc.drl", "M48\nG91\nM30\n")
    parsed = pick.parse_excellon(str(incremental))
    assert parsed["ok"] is False
    assert "增量" in parsed["error"]

    no_format = _write(tmp_path / "nofmt.drl",
                       "M48\nMETRIC\nT01C0.1\n%\nT01\nX012Y034\nM30\n")
    parsed = pick.parse_excellon(str(no_format))
    assert parsed["ok"] is False
    assert "FILE_FORMAT" in parsed["error"] or "单位行" in parsed["error"]

    no_tool = _write(tmp_path / "notool.drl",
                     "M48\n;FILE_FORMAT=3:3\nMETRIC\nX1Y2\nM30\n")
    parsed = pick.parse_excellon(str(no_tool))
    assert parsed["ok"] is False
    assert "刀具" in parsed["error"]

    assert "读不到" in pick.parse_excellon(str(tmp_path / "missing.drl"))["error"]


def test_parse_excellon_supports_comments_and_modal_axis(tmp_path):
    path = _write(tmp_path / "modal.drl",
                  "M48\n%FILE_FORMAT=2:3\nMETRIC,TZ\nT1C0.2\n%\n"
                  "T1\nX01Y02\nX02\nM95\nM00\n")
    parsed = pick.parse_excellon(str(path))
    assert parsed["ok"] is True
    assert [(h["x_mm"], h["y_mm"]) for h in parsed["items"]] == [(1.0, 2.0), (2.0, 2.0)]


# --------------------------------------------------------------------------- discovery / inventory
def test_discover_sources_scans_bridge_subdir(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    _write(root / "evan_components.csv",
           "UNITS,mm,3,1000\nREFDES,X_DBU,Y_DBU,ROTATION,SIDE\nU1,1,2,0,TOP\n")
    _write(root / "place_txt.txt", "# mils\nU1 R0402 1 2 0 TOP\n")
    _write(root / "board.drl", "M48\nMETRIC\nT1C0.1\n%\nT1\nX1Y2\nM30\n")
    _write(root / "notes.txt", "no drill marker here")
    bridge = root / "allegro_bridge"
    bridge.mkdir()
    _write(bridge / "evan_holes.csv",
           "UNITS,mm,3,1000\nKIND,PADSTACK,X_UU,Y_UU,DRILL_UU,IS_THROUGH\n"
           "VIA,VIA20D10,1,2,10,YES\n")

    found = pick.discover_sources(str(root / "board.brd"),
                                  [str(root), str(tmp_path / "missing"), str(root)])
    kinds = sorted((Path(item["path"]).name, item["kind"]) for item in found)
    assert ("evan_components.csv", "skill") in kinds
    assert ("evan_holes.csv", "skill") in kinds
    assert ("place_txt.txt", "placement") in kinds
    assert ("board.drl", "excellon") in kinds
    assert len(found) == 4
    assert pick.discover_sources("") == []
    assert pick._looks_like_drill(str(tmp_path / "missing.drl")) is False


def test_build_inventory_dedupes_and_reports_conflicts(tmp_path):
    comps = _write(tmp_path / "evan_components.csv",
                   "UNITS,mm,3,1000\nREFDES,X_DBU,Y_DBU,ROTATION,SIDE\n"
                   "U1,1000,2000,0,TOP\n")
    placement = _write(tmp_path / "place_txt.txt",
                       "# millimeters\nU1 R0402 10 20 0 TOP\n")
    holes = _write(tmp_path / "evan_holes.csv",
                   "UNITS,mm,3,1000\nKIND,PADSTACK,X_UU,Y_UU,DRILL_UU,IS_THROUGH\n"
                   "VIA,VIA20D10,1,2,10,YES\n")
    bad = _write(tmp_path / "bad.csv", "REFDES,X_DBU,Y_DBU\nU1,1,2\n")

    inventory = pick.build_inventory("", files=[str(comps), str(placement),
                                                str(holes), str(bad)])
    assert inventory["has_components"] is True
    assert inventory["has_holes"] is True
    assert len(inventory["components"]) == 1
    assert any("多份坐标来源不一致" in item for item in inventory["errors"])
    assert any("解析失败" in item for item in inventory["errors"])
    hole = inventory["holes"][0]
    assert hole["name_drill_hint_mm"] == pytest.approx(0.254)
    assert hole["name_pad_hint_mm"] == pytest.approx(0.508)
    assert "仅为提示" in hole["dimension_warning"]
    assert inventory["sources"][0]["kind"] == "components"


def test_build_inventory_uses_directory_discovery_and_placement_warning(tmp_path):
    _write(tmp_path / "place_txt.txt", "U1 R0402 100 200 0 TOP\n")
    inventory = pick.build_inventory(str(tmp_path / "board.brd"))
    assert inventory["has_components"] is True
    assert any("未声明坐标单位" in item for item in inventory["errors"])


# --------------------------------------------------------------------------- locating
def _hole(**overrides):
    base = dict(x_mm=1.0, y_mm=2.0, drill_mm=0.2, pad_mm=0.3,
                technology="mechanical", hole_kind="through",
                padstack="VIA20D10", net="GND", refdes="U1", source="s")
    base.update(overrides)
    return base


def test_locate_failures_annular_and_laser_branches():
    holes = [_hole(), _hole(x_mm=3, drill_mm=0.2, pad_mm=0.22, technology="laser"),
             _hole(x_mm=5, pad_mm=None)]
    result = {"items": [
        dict(field="min_annular_ring", capability=0.06, status="fail"),
        dict(field="min_annular_ring_laser", capability=0.06, status="fail"),
        dict(field="min_annular_ring", capability=0.001, status="fail"),
        dict(field="min_line_width", status="fail"),
        dict(field="", status="warn_limit"),
        dict(field="min_mech_drill", status="pass"),
    ]}
    rows = pick.locate_failures(result, {"holes": holes})
    assert len(rows) == 5
    assert rows[0]["count"] == 1 and rows[0]["located"] is True
    assert rows[0]["coords"][0]["ring_mm"] == pytest.approx(0.05)
    assert rows[1]["count"] == 1
    assert rows[2]["count"] == 0 and rows[2]["located"] is True
    assert "可算孔环" in rows[2]["note"]
    assert "图形几何" in rows[3]["note"]
    assert "不由坐标数据判定" in rows[4]["note"]

    no_sized = pick.locate_failures(
        {"items": [dict(field="min_annular_ring", capability=0.06, status="fail")]},
        {"holes": [{"x_mm": 1, "y_mm": 2, "drill_mm": 0.2}]})
    assert no_sized[0]["count"] is None
    assert no_sized[0]["located"] is False
    assert "不能定位" in no_sized[0]["note"]


def test_locate_failures_drill_matching_branches():
    holes = [_hole(drill_mm=0.2), _hole(x_mm=4, drill_mm=0.3),
             _hole(x_mm=6, drill_mm=0.1, hole_kind="unknown")]
    result = {"items": [
        dict(field="max_mech_drill", design=0.25, capability=0.25, status="fail"),
        dict(field="min_mech_drill", design=0.2, capability=0.3, status="fail"),
        dict(field="min_mech_drill", design=0.2, capability=0.1, status="fail"),
        dict(field="min_mech_drill", design=0.2, status="fail"),
        dict(field="min_laser_via", design=0.1, capability=0.05, status="fail"),
    ]}
    rows = pick.locate_failures(result, {"holes": holes})
    assert rows[0]["count"] == 1
    assert "能力 0.25mm" in rows[0]["note"]
    assert rows[1]["count"] == 1
    assert rows[2]["count"] == 0
    assert rows[3]["count"] == 1
    assert "孔径 = 0.2mm" in rows[3]["note"]
    assert "未参与定位" in rows[0]["note"]
    assert rows[4]["count"] is None and rows[4]["located"] is False

    no_holes = pick.locate_failures(
        {"items": [dict(field="min_mech_drill", design=0.2, status="fail")]},
        {"holes": []})
    assert "没有孔位数据" in no_holes[0]["note"]


def test_locate_components_and_hole_size_summary():
    assert pick.locate_components({}, {}) == []
    inventory = {"components": [
        {"refdes": "U2", "x_mm": 2, "y_mm": 3, "rotation": 90, "side": "TOP", "source": "s"},
        {"refdes": "U1", "x_mm": None, "y_mm": None, "rotation": 0, "side": "BOTTOM", "source": "s"},
    ]}
    rows = pick.locate_components({}, inventory)
    assert [row["refdes"] for row in rows] == ["U1", "U2"]
    assert rows[0]["x_mm"] == 0

    summary = pick.hole_size_summary({"holes": [
        dict(x_mm=1, y_mm=2, drill_mm=0.2), dict(x_mm=3, y_mm=4, drill_mm=0.2),
        dict(x_mm=5, y_mm=6, drill_mm=None),
    ]})
    assert summary == [{"drill_mm": 0.2, "count": 2, "x_min": 1.0, "x_max": 3.0,
                        "y_min": 2.0, "y_max": 4.0, "sample": [(1, 2), (3, 4)]}]
    assert pick.hole_size_summary({"holes": []}) == []


# --------------------------------------------------------------------------- report writing
def _located_row():
    return {
        "category": "钻孔", "item": "最小机械孔", "status": "fail",
        "design": 0.2, "capability": 0.3, "unit": "mm",
        "message": "too small", "source": "DRC", "count": 12,
        "coords": [{"x_mm": float(i), "y_mm": float(-i), "drill_mm": 0.2,
                    "ring_mm": 0.05 if i % 2 else None,
                    "padstack": "VIA20D10", "net": "GND", "refdes": "U1",
                    "source": "s"} for i in range(12)],
        "located": True, "note": "12 个孔", "field": "min_mech_drill",
    }


def test_write_report_produces_all_files_and_script(tmp_path):
    inventory = {
        "components": [{"refdes": "U1", "x_mm": 1, "y_mm": 2, "rotation": 0,
                        "side": "TOP", "source": "s"}],
        "holes": [_hole()],
        "sources": [{"file": "a.csv", "kind": "components", "count": 1, "unit": "mm"},
                    {"file": "b.csv", "kind": "holes", "count": 1, "unit": "mm"}],
    }
    paths = pick.write_report(str(tmp_path), "loc", {"verdict": "PASS"}, inventory,
                              located=[_located_row()],
                              extras={"板名": "DEMO"}, design_unit="mil")
    assert set(paths) == {"xlsx", "csv", "txt", "scr"}
    workbook = openpyxl.load_workbook(paths["xlsx"])
    try:
        assert {"汇总", "不符合项定位", "孔位尺寸汇总", "全部孔位",
                "元件坐标", "数据来源"} <= set(workbook.sheetnames)
        assert workbook["汇总"]["B3"].value == "DEMO"
    finally:
        workbook.close()
    body = Path(paths["txt"]).read_text(encoding="utf-8")
    assert "其余 2 个见 Excel" in body
    assert "按孔径汇总" in body
    script = Path(paths["scr"]).read_text(encoding="utf-8")
    assert "zoom center" in script


def test_write_report_without_scr_and_with_derived_located(tmp_path):
    inventory = {"components": [], "holes": [_hole()], "sources": []}
    result = {"items": [dict(field="min_mech_drill", design=0.2, capability=0.3,
                             status="fail", item="孔", category="钻孔")]}
    paths = pick.write_report(str(tmp_path), "auto", result, inventory)
    assert "scr" not in paths
    assert Path(paths["xlsx"]).exists()
    assert Path(paths["csv"]).exists()
    assert Path(paths["txt"]).exists()

    empty = pick.write_report(str(tmp_path), "empty", {}, {"holes": []}, located=[])
    assert "scr" not in empty
    assert pick._src_desc({"sources": []}, "holes").startswith("无")


def test_write_report_degrades_when_excel_or_csv_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(pick, "Workbook", None)
    paths = pick.write_report(str(tmp_path), "noexcel", {}, {"holes": []},
                              located=[_located_row()])
    assert "xlsx_error" in paths and "未安装 openpyxl" in paths["xlsx_error"]
    assert Path(paths["csv"]).exists()

    import src.csv_safety as csv_safety

    class Boom:
        def __init__(self, *args, **kwargs):
            raise OSError("disk full")

    monkeypatch.setattr(csv_safety, "SafeCSVWriter", Boom)
    paths = pick.write_report(str(tmp_path), "nocs", {}, {"holes": []},
                              located=[_located_row()])
    assert "disk full" in paths["csv_error"]


def test_write_report_txt_error_is_reported(tmp_path, monkeypatch):
    real_open = builtins.open

    def fake_open(path, *args, **kwargs):
        if str(path).endswith(".txt"):
            raise OSError("denied")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fake_open)
    paths = pick.write_report(str(tmp_path), "notxt", {}, {"holes": []}, located=[])
    assert "denied" in paths["txt_error"]


def test_write_scr_handles_units_and_no_points(tmp_path):
    assert pick._write_scr(str(tmp_path / "none.scr"), []) is None

    row = {"coords": [{"x_mm": 25.4, "y_mm": 50.8}]}
    for unit, expected in (("mil", "1000.000"), ("inch", "1.000"), ("mm", "25.400")):
        path = pick._write_scr(str(tmp_path / (unit + ".scr")), [row], unit)
        assert expected in Path(path).read_text(encoding="utf-8")

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(builtins, "open",
                            lambda *a, **k: (_ for _ in ()).throw(OSError("no")))
        assert pick._write_scr(str(tmp_path / "bad.scr"),
                               [{"coords": [{"x_mm": 0, "y_mm": 0}]}]) is None
    finally:
        monkeypatch.undo()


def test_write_sheet_sizes_returns_false_without_holes():
    workbook = openpyxl.Workbook()
    try:
        assert pick._write_sheet_sizes(workbook, {"holes": []}) is False
    finally:
        workbook.close()


# --------------------------------------------------------------------------- one-shot entry points
def test_analyze_and_locate_and_summary(tmp_path, capsys):
    demo = write_demo(str(tmp_path / "demo"), variants=False)
    paths = pick.analyze_and_locate(demo["brd"], out_dir=str(tmp_path / "out"),
                                    result={"verdict": "PASS"})
    assert paths["paths"]["xlsx"] and Path(paths["paths"]["xlsx"]).exists()
    assert paths["out_dir"] == str(tmp_path / "out")
    assert paths["extracted"]["units"]
    assert paths["result"]["board_name"] == "DEMO_BOARD"

    pick.print_summary(paths)
    out = capsys.readouterr().out
    assert "定位清单:" in out
    assert "元件坐标" in out
    pick.print_summary({"paths": {}, "inventory": {}, "located": []})
    assert "没有坐标来源" in capsys.readouterr().out


def test_find_sources_and_main(tmp_path, capsys):
    demo = write_demo(str(tmp_path / "demo"), variants=False)
    assert pick.find_sources(demo["brd"], str(tmp_path / "demo"))
    assert pick.main(["--skill", "--brd", demo["brd"],
                      "--out", str(tmp_path / "skill")]) == 0
    assert "已生成坐标导出脚本" in capsys.readouterr().out
    assert (tmp_path / "skill" / "evan_pick.il").exists()

    assert pick.main(["--brd", demo["brd"], "--out", str(tmp_path / "out"),
                      "--factory", "sihui", "--level", "advanced",
                      "--board-type", "flex"]) == 0
    out = capsys.readouterr().out
    assert "定位清单:" in out


# --------------------------------------------------------------------------- application/locations.py
def test_locations_facade_imports_and_analyzes(tmp_path):
    demo = write_demo(str(tmp_path / "demo"), variants=False)
    assert locations.discover_sources(str(demo["brd"]), [str(tmp_path / "demo")])
    assert locations.discover_sources("") == []

    bundle = locations.analyze_and_locate(
        brd_path=demo["brd"], out_dir=str(tmp_path / "out"),
        result={"verdict": "PASS"})
    assert bundle["paths"]["xlsx"]


def test_locations_detects_source_changed_during_analysis(tmp_path, monkeypatch):
    demo = write_demo(str(tmp_path / "demo"), variants=False)

    def mutate(**options):
        Path(options["brd_path"]).write_text("changed", encoding="utf-8")
        return {}

    monkeypatch.setattr(pick, "analyze_and_locate", mutate)
    with pytest.raises(ValueError, match="内容已变化"):
        locations.analyze_and_locate(brd_path=demo["brd"])


def test_locations_import_and_refresh_coordinates(tmp_path):
    placement = _write(tmp_path / "place.txt",
                       "# millimeters\nU1 R0402 10 20 0 TOP\n")
    coordinates = locations.import_component_coordinates(str(placement))
    assert coordinates[0]["refdes"] == "U1"
    assert coordinates[0]["x_mm"] == pytest.approx(10.0)

    bogus = _write(tmp_path / "bogus.txt", "nothing useful\n")
    with pytest.raises(ValueError, match="没有解析到元件行" ):
        locations.import_component_coordinates(str(bogus))

    work = tmp_path / "work"
    work.mkdir()
    _write(work / "evan_components.csv",
           "UNITS,mm,3,1000\nREFDES,X_DBU,Y_DBU,ROTATION,SIDE\n"
           "U1,1000,2000,0,TOP\n")
    _write(work / "evan_holes.csv",
           "UNITS,mm,3,1000\nKIND,PADSTACK,X_UU,Y_UU,DRILL_UU,IS_THROUGH\n"
           "VIA,VIA20D10,1,2,10,YES\n")
    coordinates, has_evidence = locations.refresh_component_coordinates(
        str(work / "board.brd"), str(work), "mm")
    assert coordinates[0]["refdes"] == "U1"
    assert has_evidence is True

    # Empty directory falls back to the "定位清单" folder beside the source.
    coordinate_dir = tmp_path / "elsewhere"
    coordinate_dir.mkdir()
    fallback = coordinate_dir / "定位清单"
    fallback.mkdir()
    _write(fallback / "place_txt.txt", "# mm\nU2 R0402 1 2 0 TOP\n")
    coordinates, has_evidence = locations.refresh_component_coordinates(
        str(coordinate_dir / "board.brd"), "", "mm")
    assert coordinates[0]["refdes"] == "U2"
    assert has_evidence is False


# --------------------------------------------------------------------------- Gerber export adapter
def test_gerber_files_filters_and_header_detection(tmp_path):
    _write(tmp_path / "top.GTL", "G04 layer*\n")
    _write(tmp_path / "inner.g2", "G04 layer*\n")
    _write(tmp_path / "plain.txt", "%FSLAX24Y24*%\n%ADD10C,0.1*%\n")
    _write(tmp_path / "drill.txt", "M48\nMETRIC\n")
    files = gerber_export.gerber_files(str(tmp_path))
    names = sorted(path.name for path in files)
    assert names == ["inner.g2", "plain.txt", "top.GTL"]
    assert gerber_export._has_gerber_header(tmp_path / "plain.txt") is True


def test_export_brd_gerbers_rejects_missing_inputs(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="BRD 文件不存在"):
        gerber_export.export_brd_gerbers(str(tmp_path / "missing.brd"),
                                         str(tmp_path / "out"))

    board = _write(tmp_path / "board.brd", "binary")
    monkeypatch.setattr(gerber_export, "discover_editor", lambda path: "")
    monkeypatch.setattr(gerber_export.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="artwork.exe"):
        gerber_export.export_brd_gerbers(str(board), str(tmp_path / "out"))


def _fake_editor(tmp_path):
    editor_dir = tmp_path / "cadence"
    editor_dir.mkdir()
    artwork = editor_dir / "artwork.exe"
    artwork.write_bytes(b"")
    return str(editor_dir / "pcb.exe")


def test_export_brd_gerbers_success_and_warning_log(tmp_path, monkeypatch):
    board = _write(tmp_path / "board.brd", "binary")
    monkeypatch.setattr(gerber_export, "discover_editor",
                        lambda path: _fake_editor(tmp_path))

    def run_ok(command, directory, timeout, environment=None):
        Path(directory, "top.art").write_text("%FSLAX24Y24*%\n", encoding="utf-8")
        return 1, "ARTWORK had warnings: check film"

    monkeypatch.setattr("src.infrastructure.processes.run_owned", run_ok)
    result = gerber_export.export_brd_gerbers(str(board), str(tmp_path / "out"))
    assert result["warnings"] is True
    assert len(result["files"]) == 1
    run_dir = Path(result["directory"])
    assert (run_dir / "source.json").exists()
    assert (run_dir / "artwork_export.log").exists()
    payload = json.loads((run_dir / "source.json").read_text(encoding="utf-8"))
    assert payload["brd_sha256"] and payload["files"] == result["files"]


def test_export_brd_gerbers_failure_writes_log(tmp_path, monkeypatch):
    board = _write(tmp_path / "board.brd", "binary")
    monkeypatch.setattr(gerber_export, "discover_editor",
                        lambda path: _fake_editor(tmp_path))
    monkeypatch.setattr("src.infrastructure.processes.run_owned",
                        lambda *a, **k: (1, "no films found"))
    with pytest.raises(ValueError, match="导出失败"):
        gerber_export.export_brd_gerbers(str(board), str(tmp_path / "out"))
    assert (tmp_path / "out" / "artwork_export.log").exists()


def test_export_brd_gerbers_stops_on_hash_change(tmp_path, monkeypatch):
    board = _write(tmp_path / "board.brd", "binary")
    monkeypatch.setattr(gerber_export, "discover_editor",
                        lambda path: _fake_editor(tmp_path))

    import src.pcb_geometry_data as geometry

    values = iter(["before", "changed"])

    def fake_sha(path):
        return next(values)

    monkeypatch.setattr(geometry, "file_sha256", fake_sha)
    with pytest.raises(ValueError, match="复制期间"):
        gerber_export.export_brd_gerbers(str(board), str(tmp_path / "out"))


def test_export_brd_gerbers_stops_when_source_changes_after_run(tmp_path, monkeypatch):
    board = _write(tmp_path / "board.brd", "binary")
    monkeypatch.setattr(gerber_export, "discover_editor",
                        lambda path: _fake_editor(tmp_path))

    def run_ok(command, directory, timeout, environment=None):
        Path(directory, "top.art").write_text("%FSLAX24Y24*%\n", encoding="utf-8")
        return 0, "ok"

    monkeypatch.setattr("src.infrastructure.processes.run_owned", run_ok)

    import src.pcb_geometry_data as geometry

    values = iter(["same", "same", "changed"])
    monkeypatch.setattr(geometry, "file_sha256", lambda path: next(values))
    with pytest.raises(ValueError, match="导出期间"):
        gerber_export.export_brd_gerbers(str(board), str(tmp_path / "out"))


# --------------------------------------------------------------------------- startup guard
def test_startup_guard_returns_deployment_status(monkeypatch):
    import src.startup_guard as guard

    monkeypatch.setattr(guard, "deployment_status",
                        lambda license_path=None: {"state": "ok", "path": license_path})
    assert guard.check_startup(None) == {"state": "ok", "path": None}


def test_startup_guard_shows_machine_code_on_error(monkeypatch):
    import tkinter.messagebox as messagebox

    import src.startup_guard as guard
    import src.licensing as licensing

    seen = []
    monkeypatch.setattr(messagebox, "showerror", lambda *args, **kwargs: seen.append(args))
    monkeypatch.setattr(licensing, "machine_code", lambda: "MACHINE-1")
    monkeypatch.setattr(guard, "deployment_status",
                        lambda license_path=None: (_ for _ in ()).throw(
                            ValueError("授权缺失")))
    assert guard.check_startup("root") is None
    assert seen and "MACHINE-1" in seen[0][1]
    assert "授权缺失" in seen[0][1]


# --------------------------------------------------------------------------- crash diagnostics
def test_diagnostics_install_wires_hooks_and_logs(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    original_thread = threading.excepthook
    original_sys = sys.excepthook
    original_fault = diagnostics._fault_handle
    root = type("Root", (), {})()
    try:
        diagnostics.install(root)
        caught = []
        root.report_callback_exception = lambda *args: caught.append(args)
        diagnostics.install(root)
        root.report_callback_exception(ValueError, ValueError("tk boom"), None)

        class Args:
            thread = type("Thread", (), {"name": "worker"})()
            exc_type = ValueError
            exc_value = ValueError("thread boom")
            exc_traceback = None

        threading.excepthook(Args())
        sys.excepthook(ValueError, ValueError("unhandled boom"), None)
        body = diagnostics.log_path().read_text(encoding="utf-8")
        assert "tk callback" in body
        assert "thread worker" in body
        assert "unhandled" in body
        assert "ValueError: thread boom" in body
    finally:
        sys.excepthook = original_sys
        threading.excepthook = original_thread
        if diagnostics._fault_handle is not None:
            try:
                diagnostics._fault_handle.close()
            finally:
                diagnostics._fault_handle = original_fault


def test_diagnostics_swallows_filesystem_errors(tmp_path, monkeypatch):
    def broken():
        raise OSError("no log dir")

    monkeypatch.setattr(diagnostics, "log_path", broken)
    diagnostics.log_exception("unit", ValueError, ValueError("x"), None)

    original_thread = threading.excepthook
    original_sys = sys.excepthook
    original_fault = diagnostics._fault_handle
    root = type("Root", (), {})()
    try:
        diagnostics.install(root)
        root.report_callback_exception(ValueError, ValueError("x"), None)
        threading.excepthook(type("Args", (), {
            "thread": type("Thread", (), {"name": "t"})(),
            "exc_type": ValueError, "exc_value": ValueError("y"),
            "exc_traceback": None})())
        sys.excepthook(ValueError, ValueError("z"), None)
    finally:
        sys.excepthook = original_sys
        threading.excepthook = original_thread
        if diagnostics._fault_handle is not None:
            try:
                diagnostics._fault_handle.close()
            finally:
                diagnostics._fault_handle = original_fault


# --------------------------------------------------------------------------- lazy UI exports
def test_ui_lazy_exports_and_unknown_attribute():
    import src.ui as ui

    from src.ui.dfm_dialog import DFMDialog
    from src.ui.fields import DFM_FIELDS
    from src.ui.main_window import MainWindow

    assert ui.MainWindow is MainWindow
    assert ui.BRD_AIGUI is MainWindow
    assert ui.DFMDialog is DFMDialog
    assert ui.DFM_FIELDS is DFM_FIELDS
    with pytest.raises(AttributeError, match="no attribute"):
        assert ui.DoesNotExist
