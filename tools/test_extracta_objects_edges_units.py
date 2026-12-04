"""Extracta object geometry: open line groups and ambiguous via nets.

Only synthetic extracta view files are used.  The tests pin the documented
behaviour that unresolved geometry becomes a gap instead of a guessed polygon.
"""
from pathlib import Path

from src.adapters.extracta import OBJECT_VIEWS
from src.adapters.extracta_objects import parse_objects


def write_view(folder, name, rows, unit="mm"):
    _, fields = OBJECT_VIEWS[name]
    lines = ["A!" + "!".join(fields), "J" + "!" * 8 + unit]
    for row in rows:
        lines.append("S!" + "!".join(str(row.get(field, "")) for field in fields) + "!")
    (folder / (name + ".out")).write_text("\n".join(lines) + "\n", encoding="utf-8")


def geometry_row(**values):
    row = {"CLASS": "PIN", "SUBCLASS": "TOP", "REFDES": "R1", "PIN_NUMBER": "1",
           "PAD_STACK_NAME": "S1", "NET_NAME": "GND", "RECORD_TAG": "TAG1",
           "GRAPHIC_DATA_NAME": "LINE", "GRAPHIC_DATA_NUMBER": ""}
    row.update(values)
    return row


def test_open_line_group_is_reported_unsupported(tmp_path):
    write_view(tmp_path, "geometry", [
        geometry_row(GRAPHIC_DATA_1=0, GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=1,
                     GRAPHIC_DATA_4=0, GRAPHIC_DATA_5=0.1),
        geometry_row(GRAPHIC_DATA_1=1, GRAPHIC_DATA_2=0, GRAPHIC_DATA_3=2,
                     GRAPHIC_DATA_4=0, GRAPHIC_DATA_5=0.1,
                     RECORD_TAG="TAG2"),
    ])
    result = parse_objects(tmp_path, "mm", [], ("TOP", "BOTTOM"))
    assert result["pads"] == []
    assert result["raw_geometry_count"] == 2


def test_polygon_line_group_is_projected(tmp_path):
    corners = [((0, 0), (1, 0)), ((1, 0), (1, 1)), ((1, 1), (0, 1)), ((0, 1), (0, 0))]
    rows = []
    for index, ((x1, y1), (x2, y2)) in enumerate(corners):
        rows.append(geometry_row(GRAPHIC_DATA_1=x1, GRAPHIC_DATA_2=y1,
                                 GRAPHIC_DATA_3=x2, GRAPHIC_DATA_4=y2,
                                 GRAPHIC_DATA_5=0.1, RECORD_TAG="TAG"))
    write_view(tmp_path, "geometry", rows)
    result = parse_objects(tmp_path, "mm", [], ("TOP", "BOTTOM"))
    assert len(result["pads"]) == 1
    assert result["pads"][0]["pin"] == "1"
    assert result["pads"][0]["confirmed"] is True


def test_via_pad_with_two_nets_stays_unassigned(tmp_path):
    pads = [
        {"CLASS": "VIA CLASS", "PAD_STACK_NAME": "V1", "START_LAYER_NAME": "TOP",
         "END_LAYER_NAME": "BOTTOM", "REFDES": "", "PIN_NUMBER": "", "VIA_X": 5,
         "VIA_Y": 5, "NET_NAME": net, "TEST_POINT": "NO"}
        for net in ("A", "B")
    ]
    write_view(tmp_path, "pads", pads)
    write_view(tmp_path, "geometry", [
        geometry_row(CLASS="VIA CLASS", SUBCLASS="TOP", REFDES="", PIN_NUMBER="",
                     PAD_STACK_NAME="V1", NET_NAME="", GRAPHIC_DATA_NAME="RECTANGLE",
                     GRAPHIC_DATA_1=4.5, GRAPHIC_DATA_2=4.5, GRAPHIC_DATA_3=5.5,
                     GRAPHIC_DATA_4=5.5, RECORD_TAG="VIA1"),
    ])
    result = parse_objects(tmp_path, "mm", [], ("TOP", "BOTTOM"))
    assert {via["net"] for via in result["vias"]} == {"A", "B"}
    assert len(result["pads"]) == 1
    assert result["pads"][0]["net"] == ""
    assert result["pads"][0]["object_kind"] == "via"
