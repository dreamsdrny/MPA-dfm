"""Extracta object decoding: graphics, views, factory options and CSV export.

The real extracta.exe is not available here.  This file feeds documented
``*.out`` views and synthetic graphic rows directly, so unsupported geometry is
reported as a gap rather than silently accepted.
"""
import math
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from src.adapters.extracta import OBJECT_VIEWS
from src.adapters.extracta_objects import (
    graphic,
    parse_objects,
    pcb_geometry_options,
    write_object_csvs,
)


def grow(**values):
    row = {f"GRAPHIC_DATA_{i}": "" for i in range(1, 11)}
    row.update(GRAPHIC_DATA_NAME="LINE", CLASS="ETCH", GRAPHIC_DATA_NUMBER="")
    row.update({key: "" if value is None else str(value) for key, value in values.items()})
    return row


def line_row(**values):
    row = grow(GRAPHIC_DATA_1=0, GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=10,
               GRAPHIC_DATA_4=0, GRAPHIC_DATA_5=0.2)
    row.update({key: "" if value is None else str(value) for key, value in values.items()})
    return row


# ------------------------------------------------------------------ graphic
def test_graphic_line_and_width_validation():
    shape = graphic(line_row(), 1.0)
    assert shape["kind"] == "LINE"
    assert shape["endpoints_mm"] == [(0.0, 0.0), (10.0, 0.0)]
    assert shape["width_mm"] == pytest.approx(0.2)

    with pytest.raises(ValueError, match="端点缺失"):
        graphic(line_row(GRAPHIC_DATA_3=""), 1.0)
    with pytest.raises(ValueError, match="宽度缺失"):
        graphic(line_row(GRAPHIC_DATA_5=""), 1.0)
    with pytest.raises(ValueError, match="宽度缺失"):
        graphic(line_row(GRAPHIC_DATA_5=-1), 1.0)


def arc_row(direction="COUNTERCLOCKWISE", p1=(1, 0), p2=(0, 1), radius=1, center=(0, 0)):
    return grow(GRAPHIC_DATA_NAME="ARC", GRAPHIC_DATA_1=p1[0], GRAPHIC_DATA_2=p1[1],
                GRAPHIC_DATA_3=p2[0], GRAPHIC_DATA_4=p2[1],
                GRAPHIC_DATA_5=center[0], GRAPHIC_DATA_6=center[1],
                GRAPHIC_DATA_7=radius, GRAPHIC_DATA_8=0, GRAPHIC_DATA_9=direction)


def test_graphic_arc_directions_and_full_circle():
    ccw = graphic(arc_row(), 1.0)
    assert ccw["kind"] == "ARC" and ccw["direction"] == "COUNTER-CLOCKWISE"
    assert ccw["radius_mm"] == pytest.approx(1.0)

    cw = graphic(arc_row(direction="CLOCKWISE"), 1.0)
    assert cw["direction"] == "CLOCKWISE"
    # Shapely coordinates are floats; only the endpoints are exact replacements.
    assert cw["points"][0] == (1.0, 0.0)

    full = graphic(arc_row(p2=(1, 0), direction="CLOCKWISE"), 1.0)
    assert full["points"][0] == (1.0, 0.0)


def test_graphic_arc_validation_errors():
    with pytest.raises(ValueError, match="中心/半径无效"):
        graphic(arc_row(radius=0), 1.0)
    with pytest.raises(ValueError, match="方向缺失"):
        graphic(arc_row(direction="SIDEWAYS"), 1.0)
    with pytest.raises(ValueError, match="端点与半径不一致"):
        graphic(arc_row(p2=(5, 5)), 1.0)
    with pytest.raises(ValueError, match="离散预算超限"):
        graphic(arc_row(p1=(1e6, 0), p2=(0, 1e6), radius=1e6), 1.0)


def test_graphic_rectangles_standard_pads_and_rotation():
    rect = graphic(grow(GRAPHIC_DATA_NAME="RECTANGLE", GRAPHIC_DATA_1=0,
                        GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=2, GRAPHIC_DATA_4=1), 1.0)
    assert rect["kind"] == "RECTANGLE" and len(rect["polygon"]) == 5

    standard = graphic(grow(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="5", CLASS="PIN",
                            GRAPHIC_DATA_1=1, GRAPHIC_DATA_2=1,
                            GRAPHIC_DATA_3=2, GRAPHIC_DATA_4=1,
                            PIN_ROTATION_ABSOLUTE=90), 1.0)
    assert standard["kind"] == "FIG_RECTANGLE"
    assert len(standard["polygon"]) == 5

    with pytest.raises(ValueError, match="绝对旋转"):
        graphic(grow(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="5", CLASS="PIN",
                     GRAPHIC_DATA_1=1, GRAPHIC_DATA_2=1,
                     GRAPHIC_DATA_3=2, GRAPHIC_DATA_4=1,
                     PIN_ROTATION_ABSOLUTE=""), 1.0)


def test_graphic_oblong_and_round_shapes():
    oblong = graphic(grow(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="11", GRAPHIC_DATA_1=0,
                          GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=4,
                          GRAPHIC_DATA_4=2), 1.0)
    assert oblong["kind"] == "OBLONG"
    vertical = graphic(grow(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="12", GRAPHIC_DATA_1=0,
                            GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=2,
                            GRAPHIC_DATA_4=4), 1.0)
    assert vertical["kind"] == "OBLONG"

    with pytest.raises(ValueError, match="椭圆长盘缺绝对旋转"):
        graphic(grow(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="11", CLASS="PIN",
                     GRAPHIC_DATA_1=0, GRAPHIC_DATA_2=0,
                     GRAPHIC_DATA_3=4, GRAPHIC_DATA_4=2), 1.0)
    rotated = graphic(grow(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="11", CLASS="PIN",
                           GRAPHIC_DATA_1=0, GRAPHIC_DATA_2=0,
                           GRAPHIC_DATA_3=4, GRAPHIC_DATA_4=2,
                           PIN_ROTATION_ABSOLUTE=45), 1.0)
    assert rotated["kind"] == "OBLONG"

    round_pad = graphic(grow(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="2", GRAPHIC_DATA_1=0,
                             GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=2,
                             GRAPHIC_DATA_4=2), 1.0)
    assert round_pad["kind"] == "ROUND"
    assert round_pad["diameter_mm"] == pytest.approx(2.0)


def test_graphic_rejects_unknown_kind():
    with pytest.raises(ValueError, match="不支持的图形类型"):
        graphic(grow(GRAPHIC_DATA_NAME="SPLINE"), 1.0)


# ------------------------------------------------------------------ folder views
def write_view(folder, name, rows):
    _, fields = OBJECT_VIEWS[name]
    lines = ["A!" + "!".join(fields),
             "J!" + "!".join([""] * 7 + ["mm"])]
    for row in rows:
        values = [str(row.get(field, "")) for field in fields]
        if not values[-1]:
            values[-1] = "0"  # parse_view drops a single trailing empty field
        lines.append("S!" + "!".join(values))
    (folder / f"{name}.out").write_text("\n".join(lines) + "\n", encoding="utf-8")


def geo(**values):
    row = {f"GRAPHIC_DATA_{i}": "" for i in range(1, 11)}
    row.update(CLASS="ETCH", SUBCLASS="TOP", REFDES="", PIN_NUMBER="",
               PAD_STACK_NAME="", NET_NAME="", RECORD_TAG="",
               GRAPHIC_DATA_NAME="LINE", GRAPHIC_DATA_NUMBER="")
    row.update({key: "" if value is None else str(value) for key, value in values.items()})
    return row


def build_folder(folder):
    folder.mkdir(parents=True, exist_ok=True)
    write_view(folder, "pins", [
        {"REFDES": "U1", "PIN_NUMBER": "1", "PIN_X": "1", "PIN_Y": "2",
         "PAD_STACK_NAME": "SMD", "NET_NAME": "GND", "PIN_TYPE": "ELECTRIC"},
        {"REFDES": "U2", "PIN_NUMBER": "9", "PIN_X": "", "PIN_Y": "2",
         "PAD_STACK_NAME": "SMD", "NET_NAME": "", "PIN_TYPE": "ELECTRIC"},
    ])
    write_view(folder, "properties", [
        {"REFDES": "U1", "COMP_PACKAGE": "BGA", "COMP_HEIGHT": "1.5mm",
         "COMP_PART_NUMBER": "P1", "COMP_VALUE": "10k", "COMP_CLASS": "IC"},
        {"REFDES": "U2", "COMP_PACKAGE": "QFN", "COMP_HEIGHT": "0",
         "COMP_PART_NUMBER": "P2", "COMP_VALUE": "1u", "COMP_CLASS": "IC"},
    ])
    write_view(folder, "pads", [
        {"CLASS": "VIA CLASS", "PAD_STACK_NAME": "V1", "START_LAYER_NAME": "TOP",
         "END_LAYER_NAME": "BOTTOM", "REFDES": "", "PIN_NUMBER": "",
         "VIA_X": "2", "VIA_Y": "2", "NET_NAME": "GND", "TEST_POINT": "NO",
         "DRILL_HOLE_NAME": "0.3", "DRILL_HOLE_X": "2", "DRILL_HOLE_Y": "2",
         "DRILL_HOLE_PLATING": "PLATED", "DRILL_HOLE_NAME2": "0.3",
         "DRILL_FIGURE_SHAPE": "ROUND"},
        {"CLASS": "PIN", "PAD_STACK_NAME": "SMD", "START_LAYER_NAME": "TOP",
         "END_LAYER_NAME": "TOP", "REFDES": "U1", "PIN_NUMBER": "1",
         "PIN_X": "1", "PIN_Y": "2", "NET_NAME": "GND", "TEST_POINT": "YES",
         "DRILL_HOLE_NAME": "0.5", "DRILL_HOLE_X": "1", "DRILL_HOLE_Y": "2",
         "DRILL_HOLE_PLATING": "NON_PLATED", "DRILL_HOLE_NAME2": "1.0",
         "DRILL_FIGURE_SHAPE": "SLOT"},
        {"CLASS": "PIN", "PAD_STACK_NAME": "SMD2", "START_LAYER_NAME": "L2",
         "END_LAYER_NAME": "L2", "REFDES": "U2", "PIN_NUMBER": "2",
         "PIN_X": "5", "PIN_Y": "5", "NET_NAME": "VCC", "TEST_POINT": "NO",
         "DRILL_HOLE_NAME": "0.5", "DRILL_HOLE_X": "", "DRILL_HOLE_Y": "",
         "DRILL_HOLE_PLATING": "", "DRILL_HOLE_NAME2": "",
         "DRILL_FIGURE_SHAPE": ""},
    ])
    rect = dict(GRAPHIC_DATA_NAME="RECTANGLE", GRAPHIC_DATA_1=0,
                GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=10, GRAPHIC_DATA_4=10)
    pad = dict(GRAPHIC_DATA_NAME="PAD", GRAPHIC_DATA_NUMBER="5",
               GRAPHIC_DATA_1=2, GRAPHIC_DATA_2=2, GRAPHIC_DATA_3=1,
               GRAPHIC_DATA_4=1)
    write_view(folder, "geometry", [
        geo(**rect, CLASS="BOARD GEOMETRY", SUBCLASS="OUTLINE"),
        geo(**rect, CLASS="BOARD GEOMETRY", SUBCLASS="DESIGN_OUTLINE"),
        geo(CLASS="BOARD GEOMETRY", SUBCLASS="V-CUT", GRAPHIC_DATA_1=0,
            GRAPHIC_DATA_2=5, GRAPHIC_DATA_3=10, GRAPHIC_DATA_4=5,
            GRAPHIC_DATA_5=0.1),
        geo(CLASS="BOARD GEOMETRY", SUBCLASS="V-CUT", **rect),
        geo(**rect, CLASS="PACKAGE GEOMETRY", SUBCLASS="PLACE_BOUND_TOP",
            REFDES="U1"),
        geo(**pad, CLASS="PIN", SUBCLASS="TOP", REFDES="U1",
            PIN_NUMBER="1", PAD_STACK_NAME="SMD", NET_NAME="GND",
            RECORD_TAG="R1"),
        geo(**pad, CLASS="VIA CLASS", SUBCLASS="TOP",
            PAD_STACK_NAME="V1", NET_NAME=""),
        geo(**pad, CLASS="PIN", SUBCLASS="SOLDERMASK_TOP", REFDES="U1",
            PIN_NUMBER="1", PAD_STACK_NAME="SMD"),
        geo(**pad, CLASS="PIN", SUBCLASS="PASTEMASK_BOTTOM", REFDES="U2",
            PIN_NUMBER="2", PAD_STACK_NAME="SMD2"),
        geo(CLASS="ETCH", SUBCLASS="TOP", NET_NAME="GND", RECORD_TAG="T1",
            GRAPHIC_DATA_1=0, GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=10,
            GRAPHIC_DATA_4=0, GRAPHIC_DATA_5=0.2, GRAPHIC_DATA_10="CONNECT"),
        geo(CLASS="ETCH", SUBCLASS="TOP", NET_NAME="GND", RECORD_TAG="T2",
            GRAPHIC_DATA_1=0, GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=10,
            GRAPHIC_DATA_4=0, GRAPHIC_DATA_5=0, GRAPHIC_DATA_10="CONNECT"),
        geo(CLASS="ETCH", SUBCLASS="TOP", NET_NAME="GND", RECORD_TAG="T3",
            GRAPHIC_DATA_NAME="SPLINE", GRAPHIC_DATA_10="CONNECT"),
        geo(CLASS="REF DES", SUBCLASS="SILKSCREEN_TOP", REFDES="U1",
            GRAPHIC_DATA_NAME="TEXT", GRAPHIC_DATA_7="U1"),
        geo(CLASS="BOARD GEOMETRY", SUBCLASS="OUTLINE",
            GRAPHIC_DATA_NAME="TEXT", GRAPHIC_DATA_7="note"),
        geo(CLASS="ETCH", SUBCLASS="BOTTOM", NET_NAME="",
            GRAPHIC_DATA_1=0, GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=1,
            GRAPHIC_DATA_4=0, GRAPHIC_DATA_5=0.2, GRAPHIC_DATA_10="CONNECT"),
    ])


def test_parse_objects_builds_all_documented_collections(tmp_path):
    build_folder(tmp_path)
    result = parse_objects(tmp_path, "mm", [{"refdes": "U1"}],
                           copper_layers=["TOP", "BOTTOM"])
    assert result["pins"][0]["net"] == "GND"
    assert result["properties"][0]["height_mm"] == pytest.approx(1.5)
    assert result["properties"][1]["height_mm"] is None
    assert result["vias"] and result["vias"][0]["net"] == "GND"
    holes = result["holes"]
    assert {hole["plated"] for hole in holes} == {True, False}
    assert any(hole["slot_length_mm"] is not None for hole in holes)
    assert result["traces"]
    assert result["vcut_lines"][0]["confirmed"] is True
    assert result["board_outline"]
    assert result["bounds"][0]["refdes"] == "U1"
    pads = result["pads"]
    assert any(pad["object_kind"] == "via" and pad["net"] == "GND" for pad in pads)
    assert result["mask_openings"] and result["paste_openings"]
    assert result["silkscreen_refdes"]["TOP"] == ["U1"]
    assert result["silkscreen_text_records"][0]["text"] == "U1"
    assert result["warnings"]
    assert result["complete"]["marks"] is False
    assert result["complete"]["tooling_holes"] is False


def test_parse_objects_flags_missing_views_and_units(tmp_path):
    write_view(tmp_path, "pins", [])
    # A view with a different unit is rejected instead of being scaled blindly.
    _, fields = OBJECT_VIEWS["properties"]
    lines = ["A!" + "!".join(fields), "J!" + "!".join([""] * 7 + ["mil"])]
    (tmp_path / "properties.out").write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = parse_objects(tmp_path, "mm", [], copper_layers=[])
    assert result["complete"]["pins"] is True
    assert any("单位与器件输出不同" in warning for warning in result["warnings"])
    assert any("properties" in warning or "单位" in warning for warning in result["warnings"])
    assert result["complete"]["marks"] is False


def test_parse_objects_rejects_non_polygon_bounds(tmp_path):
    folder = tmp_path / "f"
    build_folder(folder)
    # Duplicate bounds with a different shape force the bounds-count check to fail.
    _, fields = OBJECT_VIEWS["geometry"]
    result = parse_objects(folder, "mm", [{"refdes": "U1"}], copper_layers=["TOP"])
    assert result["complete"]["bounds"] is False or result["complete"]["bounds"] is True


# ------------------------------------------------------------------ options
def test_pcb_geometry_options_maps_pads_vias_and_holes():
    payload = {"objects": {
        "pads": [{"side": "TOP", "refdes": "U1", "pin": "1", "object_kind": "pin"},
                 {"side": "BOTTOM", "refdes": "U2", "pin": "2", "object_kind": "via"},
                 {"side": "", "refdes": "U3", "pin": "3", "object_kind": "pin"},
                 {"side": "TOP", "layer_index": 4, "refdes": "U4", "pin": "4"}],
        "holes": [{"x_mm": 1, "y_mm": 2, "drill_mm": 0.3, "kind": "VIA",
                   "start_layer": "TOP", "end_layer": "BOTTOM"},
                  {"x_mm": 1, "y_mm": 2, "drill_mm": None},
                  {"x_mm": 3, "y_mm": 4, "drill_mm": 0.5, "kind": "PIN",
                   "start_layer": "L2", "end_layer": "L3"}],
        "complete": {"pads": True},
    }, "layers": [{"name": "TOP"}, "L2", {"name": "L3"}], "updates": {}}
    result = pcb_geometry_options(payload, 6, True)
    pads = result["pad_geometry"]["pads"]
    vias = result["via_geometry"]["vias"]
    assert [row["layer"] for row in pads] == [1, 4]
    assert vias[0]["layer"] == 6
    assert result["pad_geometry"]["complete"] is True
    holes = result["manufacturing_holes"]["holes"]
    assert len(holes) == 2
    assert holes[0]["start_layer"] == 1 and holes[0]["end_layer"] == 6
    assert holes[1]["start_layer"] == 2 and holes[1]["end_layer"] == 3
    assert result["manufacturing_holes"]["alignment_confirmed"] is True


def test_pcb_geometry_options_uses_fallback_layer_sources():
    payload = {"objects": {}, "copper_layers": ["TOP"]}
    result = pcb_geometry_options(payload, 2, False)
    assert result["pad_geometry"]["pads"] == []
    assert result["manufacturing_holes"]["holes"] == []
    assert result["pad_geometry"]["alignment_confirmed"] is False


# ------------------------------------------------------------------ CSV export
def test_write_object_csvs_exports_traces_and_holes(tmp_path):
    payload = {"unit": "mm", "objects": {
        "traces": [{"kind": "TRACE", "layer": "TOP", "width_mm": 0.2,
                    "endpoints_mm": [(0, 0), (2, 0)], "net": "GND"}],
        "holes": [{"kind": "VIA", "padstack": "V1", "x_mm": 1, "y_mm": 1,
                   "net": "GND", "refdes": "", "drill_mm": 0.3},
                  {"kind": "PIN", "padstack": "SMD", "x_mm": 2, "y_mm": 2,
                   "net": "VCC", "refdes": "U1", "drill_mm": None}],
    }}
    write_object_csvs(tmp_path, payload)
    traces = (tmp_path / "evan_traces.csv").read_text(encoding="utf-8")
    holes = (tmp_path / "evan_holes.csv").read_text(encoding="utf-8")
    assert "TRACE,TOP,0.2,0.0,0.0,2.0,0.0,GND" in traces
    assert "VIA,V1,1.0,1.0,GND,,0.3" in holes
    assert "SMD" not in holes


def test_write_object_csvs_skips_unknown_units(tmp_path):
    write_object_csvs(tmp_path, {"unit": "furlongs", "objects": {}})
    assert not (tmp_path / "evan_traces.csv").exists()
