"""BRD reader helpers: zip carving, structural validation, unit inference.

Fixtures are hand-built ZIP records and XML fragments.  These tests document
the budget guards and the "reject non-Cadence or damaged archives" behaviour.
"""
import io
import os
import struct
import zipfile
import zlib

import pytest

from src.adapters import brd_reader as reader


def entry(name=b"a.xml", data=b"", method=0, flags=0, csize=None, usize=None):
    if csize is None:
        csize = len(data)
    if usize is None:
        usize = len(data)
    header = b"PK\x03\x04" + struct.pack(
        "<HHHHHIIIHH", 20, flags, method, 0, 0, 0, csize, usize, len(name), 0)
    return header + name + data


def make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files:
            zf.writestr(name, data)
    return buf.getvalue()


def test_carve_entries_reads_stored_and_deflated():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(zipfile.ZipInfo("stored.txt"), b"abc")
        zf.writestr("deflated.txt", b"hello " * 50, compress_type=zipfile.ZIP_DEFLATED)
    items = reader._carve_entries(buf.getvalue())
    names = {name: data for _off, name, data in items}
    assert names["stored.txt"] == b"abc"
    assert names["deflated.txt"].startswith(b"hello")


def test_carve_entries_skips_malformed_records():
    raw = b""
    raw += entry(name=b"")                       # nlen == 0
    raw += entry(name=b"ok.xml", flags=0x08)      # data descriptor
    raw += entry(name=b"ok.xml", method=3)        # unsupported method
    raw += entry(name=b"\xff.xml")                # invalid utf-8
    raw += entry(name=b"zero.xml", data=b"")      # csize == 0
    raw += entry(name=b"short.xml", data=b"x", csize=10)  # truncated body
    assert reader._carve_entries(raw) == []


def test_carve_entries_budget_guards(monkeypatch):
    monkeypatch.setattr(reader, "MAX_BRD_BYTES", 0)
    with pytest.raises(reader.InputBudgetExceeded):
        reader._carve_entries(b"PK\x03\x04")

    monkeypatch.setattr(reader, "MAX_BRD_BYTES", 10_000)
    monkeypatch.setattr(reader, "MAX_BRD_ENTRY_BYTES", 1)
    with pytest.raises(reader.InputBudgetExceeded):
        reader._carve_entries(entry(data=b"ab"))

    monkeypatch.setattr(reader, "MAX_BRD_ENTRY_BYTES", 100)
    monkeypatch.setattr(reader, "MAX_BRD_UNPACKED_BYTES", 1)
    with pytest.raises(reader.InputBudgetExceeded):
        reader._carve_entries(entry(data=b"ab", usize=0))


def test_carve_entries_skips_zlib_errors_truncation_and_size_mismatch():
    assert reader._carve_entries(entry(data=b"garbage", method=8, usize=10)) == []

    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    full = co.compress(b"hello world hello world") + co.flush()
    truncated = entry(data=full[:6], method=8, usize=len(full))
    assert reader._carve_entries(truncated) == []

    mismatched = entry(name=b"x.xml", data=b"ab", usize=5)
    assert reader._carve_entries(mismatched) == []


def test_read_brd_objects_accepts_valid_archive(tmp_path):
    header = b'<root physical="7"/>'
    design = b'<root><o N="TOP"/></root>'
    raw = make_zip([("Header.xml", header), ("objects/Net.xml", design)])
    objects, info = reader.read_brd_objects(str(tmp_path / "x.brd"), raw=raw)
    assert "Header.xml" in objects
    assert info["entry_count"] == 2
    assert info["physical_revision"] == 7


def test_read_brd_objects_rejects_invalid_archives(tmp_path):
    with pytest.raises(ValueError, match="没有找到 zip"):
        reader.read_brd_objects(str(tmp_path / "x.brd"), raw=b"")

    raw = make_zip([("Header.xml", b'<root/>'), ("objects/Net.xml", b"<root/>")])
    with pytest.raises(ValueError, match="缺少可验证的设计对象"):
        reader.read_brd_objects(str(tmp_path / "x.brd"), raw=raw)

    raw = make_zip([("objects/Net.xml", b"<root/>")])
    with pytest.raises(ValueError, match="缺少有效 Header.xml"):
        reader.read_brd_objects(str(tmp_path / "x.brd"), raw=raw)

    raw = make_zip([("Header.xml", b"<not-root/>"), ("objects/Net.xml", b"<root/>")])
    with pytest.raises(ValueError, match="Header.xml 结构无效"):
        reader.read_brd_objects(str(tmp_path / "x.brd"), raw=raw)

    raw = make_zip([("Header.xml", b"<root/>"),
                    ("objects/PhysicalCSet.xml", b"<broken")])
    with pytest.raises(ValueError, match="XML 损坏"):
        reader.read_brd_objects(str(tmp_path / "x.brd"), raw=raw)

    raw = make_zip([("Header.xml", b"<root/>"),
                    ("objects/PhysicalCSet.xml", b"<not-root/>")])
    with pytest.raises(ValueError, match="根节点无效"):
        reader.read_brd_objects(str(tmp_path / "x.brd"), raw=raw)

    raw = make_zip([("Header.xml", b"<root/>"),
                    ("objects/PhysicalCSet.xml", b"<root/>")])
    with pytest.raises(ValueError, match="缺少可验证的设计对象"):
        reader.read_brd_objects(str(tmp_path / "x.brd"), raw=raw)


def test_default_min_line_g_and_via_list():
    assert reader._default_min_line_g(b"<broken") is None
    assert reader._default_min_line_g(b"<root/>") is None
    assert reader._default_min_line_g(
        b'<root><o N="DEFAULT"><a N="OTHER"><v G="1"/></a></o></root>') is None
    data = (b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v G="4.02"/></a>'
            b'<a N="VIA_LIST"><v V="VIA1"/></a></o></root>')
    assert reader._default_min_line_g(data) == "4.02"
    assert reader._find_via_list([], data) is None
    assert reader._find_via_list([data], data) == "VIA1"
    assert reader._find_via_list([data], b"<root/>") == "VIA1"

    other = (b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v G="9.99"/></a>'
             b'<a N="VIA_LIST"><v V="WRONG"/></a></o></root>')
    assert reader._find_via_list([other, data], data) == "VIA1"


def test_xml_floats_and_attr_values():
    assert reader._xml({}, "x") is None
    assert reader._xml({"x": b"<broken"}, "x") is None
    assert reader._xml({"x": b"<root/>"}, "x").tag == "root"

    assert reader._floats(None) == []
    assert reader._floats("0::bad:1.5") == [1.5]

    import xml.etree.ElementTree as ET
    node = ET.fromstring(
        '<o><a N="A"><v V="1:2"/></a><a><v V="3"/></a>'
        '<a N="B"/><a N="C"><v/></a><a N="D"><v G="4"/></a></o>')
    vals = reader._attr_values(node)
    assert vals["A"] == [1.0, 2.0]
    assert vals["D"] == [4.0]


def test_collect_length_values_prefers_line_width():
    objects = {"objects/PhysicalCSet.xml": (
        b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v V="0.09"/></a>'
        b'<a N="MIN_LINE_WIDTH"><v V="5"/></a></o></root>')}
    assert reader._collect_length_values(objects) == [0.09, 5.0]

    objects = {"objects/SpacingCSet.xml": (
        b'<root><o N="S"><a N="LINE_TO_LINE_SPACING"><v V="0.1"/></a>'
        b'<a N="OTHER"><v V="9"/></a></o></root>')}
    assert reader._collect_length_values(objects) == [0.1]

    assert reader._collect_length_values({"objects/SpacingCSet.xml": b"<root/>"}) == []


def test_resolve_units_scores_banner_and_bannerless():
    objects = {"objects/PhysicalCSet.xml": (
        b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v V="4"/></a></o></root>')}
    raw_scan = {"units": {"factor": 0.0254, "source": "banner", "unit": "mil"}}
    units = reader._resolve_units(objects, raw_scan)
    assert units["factor"] == 0.0254
    assert units["inferred"] is True and units["score"] == 1.0

    units = reader._resolve_units({}, {"units": {}})
    assert units["factor"] in (0.0254, 1.0)
    assert units["inferred"] is False
    assert units["score"] == 0.0


def test_design_units_prefers_quickview():
    assert reader._design_units({"quickview": {"found": True, "unit": "mm"}})["unit"] == "mm"
    assert reader._design_units({"units": {"unit": "mil", "source": "b"}})["unit"] == "mil"
    unknown = reader._design_units({})
    assert unknown["unit"] is None and "不生成猜测" in unknown["source"]


def test_constraint_declarations_and_through_span():
    objects = {"objects/PhysicalCSet.xml": (
        b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v V="0.1" G="4"/></a>'
        b'<a N="OTHER"><v V="9"/></a></o></root>')}
    rows = reader._constraint_declarations(objects)
    assert rows == [{"cset": "DEFAULT", "field": "MIN_LINE_WIDTH",
                     "V": "0.1", "G": "4"}]
    assert reader._is_through_span("TOP to BOTTOM") is True
    assert reader._is_through_span("TOP") is False
    assert reader._is_through_span("BOTTOM to TOP") is False


def test_field_sources_all_fields():
    extracted = {
        "design_name": "demo",
        "layer_count": 4,
        "min_line_width_mm": 0.1,
        "min_spacing_mm": 0.15,
        "min_drill_mm": None,
        "min_laser_via_mm": None,
        "min_annular_ring_mm": None,
        "min_annular_ring_laser_mm": None,
        "board_thickness_mm": None,
        "components": {"ok": True, "count": 12, "refdes": [f"R{i}" for i in range(12)]},
        "holes": {"pth_span_count": 2, "npth_span_count": 1},
        "net_count": 5,
        "diff_pair_count": 1,
        "units": "mm",
        "units_source": "qv",
        "constraint_units": "mil",
        "constraint_units_source": "score",
        "drill_spans": ["1-2", "3-4"],
        "sources": {"min_line_width_mm": {"source": "P.xml", "confidence": "low"}},
    }
    rows = reader.field_sources(extracted)
    labels = {row[0]: row for row in rows}
    assert labels["最小线宽"][2].endswith("（低置信，建议核对）")
    assert labels["器件数"][1] == "12 个"
    assert labels["器件位号"][1].endswith("…")
    assert "PTH 2 种 / NPTH 1 种" in labels["钻孔分类"][1]
    assert labels["钻孔跨度"][1] == "1-2 / 3-4"

    empty = reader.field_sources({})
    labels = {row[0]: row for row in empty}
    assert labels["设计名"][1] == "—"
    assert labels["器件数"][1] == "—"
    assert labels["最小钻孔"][1] == "—"
    assert "钻孔跨度" not in labels


# --------------------------------------------------------------------------
# extract_brd_design: missing file + resource limit + synthetic archive
# --------------------------------------------------------------------------
def test_extract_missing_file_and_budget(tmp_path, monkeypatch):
    result = reader.extract_brd_design(str(tmp_path / "missing.brd"))
    assert result["ok"] is False and "文件不存在" in result["error"]

    board = tmp_path / "x.brd"
    board.write_bytes(b"x")

    def boom(path):
        raise reader.InputBudgetExceeded("too big")

    monkeypatch.setattr(reader, "read_bounded", boom)
    result = reader.extract_brd_design(str(board))
    assert result["ok"] is False and result["resource_limit_exceeded"] is True


def synthetic_objects():
    header = b'<root physical="3"/>'
    old_physical = (
        b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v G="4.02"/></a>'
        b'<a N="VIA_LIST"><v V="VIA20D10.pad:VIA8-16"/></a></o></root>')
    current_physical = (
        b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v G="4.02"/></a></o></root>')
    spacing = (b'<root><o N="S1"><a N="LINE_TO_LINE_SPACING"><v V="6"/></a>'
               b'<a N="LINE_TO_SMDPIN_SPACING"><v V="8"/></a></o></root>')
    subclass = b'<root><o N="Etch/TOP"/></root>'
    return [
        ("Header.xml", header),
        ("objects/PhysicalCSet.xml", old_physical),
        ("objects/PhysicalCSet.xml", current_physical),
        ("objects/SpacingCSet.xml", spacing),
        ("objects/SubClass.xml", subclass),
        ("objects/Net.xml", b'<root><o N="GND"/></root>'),
        ("objects/DiffPair.xml", b'<root><o N="D1"/></root>'),
        ("objects/Design.xml", b'<root><o N="#TMP"/></root>'),
    ]


def raw_scan_fixture():
    return {
        "units": {"factor": 0.0254, "source": "banner", "unit": "mil"},
        "layer_count": 2,
        "layer_count_source": "preview",
        "layer_count_confidence": "medium",
        "layers": {"names": ["TOP", "BOTTOM"], "note": "note"},
        "quickview": {"found": True, "name": "QV_NAME", "unit": "mm"},
        "padstacks": {"vias": [], "names": [], "min_annular_mm": None},
        "drill": {"rows": [
            {"plating": "PTH", "span": "TOP to BOTTOM", "size_mil": 12, "qty": 2},
            {"plating": "NPTH", "span": "TOP to BOTTOM", "size_mil": 40, "qty": 1},
        ], "spans": ["TOP to BOTTOM"], "charts": [], "total_holes": 3},
        "notes": {"board_thickness_mm": 99, "surface_finishes": ["ENIG"],
                  "impedance": True},
        "warnings": [],
    }


def test_extract_synthetic_archive_warnings_and_legacy_via(tmp_path, monkeypatch):
    board = tmp_path / "x.brd"
    board.write_bytes(b"placeholder")
    raw = make_zip(synthetic_objects())

    import src.brd_raw as brd_raw
    import src.pcb_hole_types as hole_types
    monkeypatch.setattr(brd_raw, "scan_brd_raw", lambda raw: raw_scan_fixture())
    monkeypatch.setattr(reader, "_resolve_units", lambda objects, scan: {
        "factor": 0.0254, "unit": "mil", "score": 0.5, "source": "inferred",
        "banner_unit": "mil", "inferred": True, "anchor_values": [4.0]})
    monkeypatch.setattr(hole_types, "classify_hole",
                        lambda name: {"kind": "blind", "reason": "test blind"})

    result = reader.extract_brd_design(str(board), raw=raw)
    assert result["ok"] is True
    assert result["design_name"] == "QV_NAME"
    assert result["via_list_source"].startswith("较早副本")
    assert any("锚点不完全一致" in warning for warning in result["warnings"])
    assert any("Etch 层" in warning for warning in result["warnings"])
    assert any("超出合理范围" in warning for warning in result["warnings"])
    assert any("盲/埋孔" in warning for warning in result["warnings"])
    assert result["via_padstacks"]
    assert result["board_thickness_mm"] is None


def test_find_via_list_mismatch_and_missing_via():
    current = (b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v G="4.02"/></a>'
               b'</o></root>')
    other = (b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v G="9.99"/></a>'
             b'<a N="VIA_LIST"><v V="WRONG"/></a></o></root>')
    assert reader._find_via_list([other], current) is None
    no_via = b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v G="4.02"/></a></o></root>'
    assert reader._find_via_list([no_via], current) is None


def test_collect_length_values_skips_empty_values():
    objects = {"objects/PhysicalCSet.xml": (
        b'<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v/></a>'
        b'<a N="MIN_LINE_WIDTH"><v V=""/></a></o></root>'),
        "objects/SpacingCSet.xml": (
        b'<root><o N="S"><a N="LINE_TO_LINE_SPACING"><v/></a></o></root>')}
    assert reader._collect_length_values(objects) == []


def test_extract_catches_unexpected_reader_error(tmp_path, monkeypatch):
    board = tmp_path / "x.brd"
    board.write_bytes(b"x")

    def boom(path, raw=None):
        raise ValueError("broken archive")

    monkeypatch.setattr(reader, "read_brd_objects", boom)
    result = reader.extract_brd_design(str(board), raw=b"raw")
    assert result["ok"] is False and result["error"] == "broken archive"


def test_extract_design_name_attrs_layer_fallback(tmp_path, monkeypatch):
    board = tmp_path / "x.brd"
    board.write_bytes(b"placeholder")
    physical = (
        b'<root><o N="DEFAULT"><a N="MAX_LINE_WIDTH"><v V="10"/></a>'
        b'<a N="DIFFP_PRIMARY_GAP"><v V="4"/></a>'
        b'<a N="VIA_LIST"><v V="VIA20D10"/></a></o>'
        b'<o N="G"><a N="VIA_LIST"><v G="JUNK"/></a></o></root>')
    files = [
        ("Header.xml", b'<root/>'),
        ("objects/PhysicalCSet.xml", physical),
        ("objects/SubClass.xml", b'<root><o N="Etch/TOP"/></root>'),
        ("objects/Design.xml", b'<root><o N="DEMO"/></root>'),
        ("objects/Net.xml", b'<root><o N="GND"/></root>'),
    ]
    raw = make_zip(files)
    scan = raw_scan_fixture()
    scan["layer_count"] = None
    scan["quickview"] = {"found": False}
    scan["drill"] = {"rows": [], "spans": [], "charts": []}

    import src.brd_raw as brd_raw
    import src.pcb_hole_types as hole_types
    monkeypatch.setattr(brd_raw, "scan_brd_raw", lambda raw: scan)
    monkeypatch.setattr(reader, "_resolve_units", lambda objects, scan: {
        "factor": 0.0254, "unit": "mil", "score": 1.0, "source": "x",
        "banner_unit": "mil", "inferred": True, "anchor_values": []})
    monkeypatch.setattr(hole_types, "classify_hole",
                        lambda name: {"kind": "blind", "reason": "blind test"})

    result = reader.extract_brd_design(str(board), raw=raw)
    assert result["design_name"] == "DEMO"
    assert result["layer_count"] == 1
    assert result["min_line_width_mm"] is None
    assert result["min_drill_mm"] is None
    assert any(v["name"] == "JUNK" for v in result["via_kind_unknown"])
    assert result["physical_csets"]["DEFAULT"]["max_line_width_mm"] == 0.254
    assert result["physical_csets"]["DEFAULT"]["diff_gap_mm"] == 0.1016


def test_extract_raw_padstack_fallback_and_silk_metrics(tmp_path, monkeypatch):
    board = tmp_path / "x.brd"
    board.write_bytes(b"placeholder")
    files = [
        ("Header.xml", b'<root/>'),
        ("objects/PhysicalCSet.xml", b'<root/>'),
        ("objects/Net.xml", b'<root><o N="GND"/></root>'),
    ]
    raw = make_zip(files)
    scan = raw_scan_fixture()
    scan["padstacks"] = {"vias": [{"name": "V1", "drill_mm": 0.3, "pad_mm": 0.6,
                                   "anti_mm": None, "annular_mm": 0.15,
                                   "span": None}],
                         "names": ["V1"], "min_annular_mm": 0.15}
    scan["drill"] = {"rows": [], "spans": [], "charts": []}

    import src.brd_raw as brd_raw
    import src.design_geometry as design_geometry
    import src.pad_metrics as pad_metrics
    import src.silkscreen as silkscreen
    import src.pads as pads
    monkeypatch.setattr(brd_raw, "scan_brd_raw", lambda raw: scan)
    monkeypatch.setattr(reader, "_resolve_units", lambda objects, scan: {
        "factor": 0.0254, "unit": "mil", "score": 1.0, "source": "x",
        "banner_unit": "mil", "inferred": True, "anchor_values": []})
    monkeypatch.setattr(design_geometry, "_decode_snapshot", lambda raw: {})
    monkeypatch.setattr(design_geometry, "board_geometry",
                        lambda *a, **k: {"ok": True, "outline": {
                            "ok": True, "width_mm": 10, "height_mm": 20,
                            "bbox_units": [0, 0, 1, 1], "scale_mm_per_unit": 1.0,
                            "confidence": "high"}})
    monkeypatch.setattr(pad_metrics, "extract_pad_metrics",
                        lambda doc, scale: {"ok": True, "min_d_mm": 0.5,
                                            "source": "snapshot", "pads": 1})
    monkeypatch.setattr(silkscreen, "silkscreen_stats",
                        lambda doc, scale: {"ok": True, "has_widths": True,
                                            "min_width_mm": 0.15,
                                            "source": "snapshot"})
    monkeypatch.setattr(silkscreen, "silkscreen_to_outline",
                        lambda doc, scale: {"ok": True, "min_mm": 0.2,
                                            "source": "snapshot"})
    monkeypatch.setattr(pads, "extract_pads",
                        lambda doc, scale: {"ok": True, "min_d_mm": 0.5,
                                            "source": "snapshot"})
    monkeypatch.setattr(pads, "detect_test_points",
                        lambda info: {"ok": True, "count": 1})
    monkeypatch.setattr(silkscreen, "silk_to_component",
                        lambda doc, scale: {"ok": True})

    result = reader.extract_brd_design(str(board), raw=raw)
    assert result["via_list_source"] == "二进制焊盘栈命名"
    assert result["via_padstacks"][0]["name"] == "V1"
    assert result["board_size_mm"] == [10, 20]
    assert result["min_silkscreen_width_mm"] == 0.15
    assert result["silkscreen_to_outline_mm"] == 0.2
    assert result["min_test_pad_mm"] == 0.5


def test_extract_geometry_failures_are_contained(tmp_path, monkeypatch):
    board = tmp_path / "x.brd"
    board.write_bytes(b"placeholder")
    raw = make_zip(synthetic_objects())

    import src.brd_raw as brd_raw
    import src.design_geometry as design_geometry
    import src.pad_metrics as pad_metrics
    monkeypatch.setattr(brd_raw, "scan_brd_raw", lambda raw: raw_scan_fixture())
    monkeypatch.setattr(reader, "_resolve_units", lambda objects, scan: {
        "factor": 0.0254, "unit": "mil", "score": 1.0, "source": "x",
        "banner_unit": "mil", "inferred": True, "anchor_values": []})

    def broken_snapshot(raw):
        raise RuntimeError("snapshot broken")

    monitor = {"decode_calls": 0}

    def counted_snapshot(raw):
        monitor["decode_calls"] += 1
        raise RuntimeError("snapshot broken")

    monkeypatch.setattr(design_geometry, "_decode_snapshot", counted_snapshot)
    result = reader.extract_brd_design(str(board), raw=raw)
    assert result["board_geometry"]["ok"] is False
    assert any("内嵌几何快照未完成" in warning for warning in result["warnings"])

    def broken_pads(doc, scale):
        raise RuntimeError("pads broken")

    monkeypatch.setattr(pad_metrics, "extract_pad_metrics", broken_pads)
    result = reader.extract_brd_design(str(board), raw=raw)
    assert result["pad_metrics"]["pads"] == 0
    assert "焊盘几何解析失败" in result["pad_metrics"]["reason"]
    assert "丝印解析失败" in result["silkscreen"]["reason"]
    assert "丝印到板框解析失败" in result["silkscreen_to_outline"]["reason"]


def test_to_design_params_and_include_geometry_false(tmp_path, monkeypatch):
    board = tmp_path / "x.brd"
    board.write_bytes(b"placeholder")
    raw = make_zip(synthetic_objects())

    import src.brd_raw as brd_raw
    monkeypatch.setattr(brd_raw, "scan_brd_raw", lambda raw: raw_scan_fixture())
    monkeypatch.setattr(reader, "_resolve_units", lambda objects, scan: {
        "factor": 0.0254, "unit": "mil", "score": 1.0, "source": "x",
        "banner_unit": "mil", "inferred": True, "anchor_values": []})
    result = reader.extract_brd_design(str(board), raw=raw, include_geometry=False)
    assert result["geometry_deferred"] is True

    params = reader.to_design_params(result)
    assert params["_data_origin"] == "BRD"
    assert params["board_name"] == "QV_NAME"
    assert params["surface_finish"] == "ENIG"
    assert params["_holes"]["pth_span_count"] == 1
