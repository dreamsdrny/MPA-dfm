"""Allegro export parsing: reports, DRC, netlists, IPC-356, discovery.

All inputs are synthetic text files.  The discipline under test is that a
file which cannot be understood must report a reason instead of silently
returning an empty (and therefore "clean") result.
"""
import os

import pytest

from src.adapters import brd_exports as ex


def write(tmp_path, name, text, encoding="utf-8"):
    path = tmp_path / name
    path.write_bytes(text.encode(encoding) if isinstance(text, str) else text)
    return str(path)


# --------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------
def test_read_text_falls_back_across_encodings(tmp_path):
    gbk = write(tmp_path, "gbk.txt", "网络名", encoding="gbk")
    assert ex.read_text(gbk) == "网络名"

    latin = write(tmp_path, "latin.txt", b"\xff\xfe\x00bad")
    assert isinstance(ex.read_text(latin), str)

    assert ex._basename("C:/a/b/c.txt") == "c.txt"


def test_split_columns_and_clean_title():
    assert ex._split_columns("A   B    C") == ["A", "B", "C"]
    assert ex._split_columns("single") == ["single"]
    assert ex._clean_title("  \x01 REPORT   NAME  ") == "REPORT NAME"
    assert ex._clean_title("x" * 200).endswith("…")


# --------------------------------------------------------------------------
# generic report
# --------------------------------------------------------------------------
def test_parse_allegro_report_sections_and_key_values(tmp_path):
    text = "\n".join([
        "----",
        "Allegro Report",
        "Class : SPACING",
        "A : 1",
        "REFDES     VALUE      PACKAGE",
        "--------------------------------",
        "R1         10k        0603",
        "long single line note",
        "C1         1u         0402 extra column",
        "",
        "Trailing key : value",
    ])
    got = ex.parse_allegro_report(write(tmp_path, "r.rpt", text))
    assert got["ok"] is True
    assert got["title"] == "Allegro Report"
    assert got["key_values"]["Class"] == "SPACING"
    assert got["key_values"]["Trailing key"] == "value"
    section = got["sections"][0]
    assert section["columns"] == ["REFDES", "VALUE", "PACKAGE"]
    assert section["rows"][0]["REFDES"] == "R1"
    assert section["rows"][1]["PACKAGE"] == ""
    assert section["rows"][2]["PACKAGE"] == "0402 extra column"


def test_parse_allegro_report_empty_file(tmp_path):
    got = ex.parse_allegro_report(write(tmp_path, "empty.rpt", ""))
    assert got["ok"] is False
    assert got["sections"] == []


# --------------------------------------------------------------------------
# DRC
# --------------------------------------------------------------------------
def test_parse_drc_report_items_and_split_blocks(tmp_path):
    text = "\n".join([
        "Allegro DRC Report",
        "",
        "ERROR CLASS: SPACING",
        "LAYER: TOP",
        "ACTUAL: 0.1",
        "REQUIRED: 0.2",
        "LOCATION: (1,2)",
        "NET: GND",
        "REFDES: R1",
        "",
        "ERROR CLASS: SHORT",
        "ACTUAL: not-a-number",
        "REQUIRED: 0.2",
        "",
        "unrelated text block",
        "",
        "Error Class: Unconnected Pin",
    ])
    got = ex.parse_drc_report(write(tmp_path, "drc.rpt", text))
    assert got["ok"] is True
    assert len(got["items"]) == 3
    first = got["items"][0]
    assert first["class"] == "SPACING"
    assert first["actual"] == 0.1 and first["required"] == 0.2
    assert first["net"] == "GND" and first["refdes"] == "R1"
    assert got["items"][1]["actual"] is None
    assert got["by_class"]["SPACING"] == 1


def test_parse_drc_explicit_zero_is_clean(tmp_path):
    got = ex.parse_drc_report(write(tmp_path, "clean.rpt",
                                     "DRC Report\nNo DRC errors found\n"))
    assert got["ok"] is True
    assert got["items"] == []


def test_parse_drc_unrecognized_reports_reason(tmp_path):
    got = ex.parse_drc_report(write(tmp_path, "bad.rpt",
                                     "DRC summary\nnothing useful here\n"))
    assert got["ok"] is False
    assert "没有解析出 DRC 违规条目" in got["reason"]


# --------------------------------------------------------------------------
# netlist
# --------------------------------------------------------------------------
def test_parse_netlist_keyword_and_simple_formats(tmp_path):
    keyword = "\n".join([
        "'NET' 'GND'",
        "'PIN' '1' 'R1'",
        "'PIN' '2' 'R1'",
        "'NET' 'VCC'",
        "'PIN' '1' ''",
    ])
    got = ex.parse_netlist(write(tmp_path, "pstxnet.dat", keyword))
    assert got["ok"] is True
    assert got["nets"]["GND"] == ["R1.1", "R1.2"]
    assert got["nets"]["VCC"] == ["1"]
    assert got["pin_count"] == 3

    simple = "NET: N1 R1.1 R2.1\nNET=N2 C1.1\n"
    got = ex.parse_netlist(write(tmp_path, "simple.txt", simple))
    assert got["nets"]["N1"] == ["R1.1", "R2.1"]
    assert got["nets"]["N2"] == ["C1.1"]


def test_parse_netlist_empty(tmp_path):
    got = ex.parse_netlist(write(tmp_path, "empty.txt", "nothing"))
    assert got["ok"] is False and "没有解析出网络连接" in got["reason"]


# --------------------------------------------------------------------------
# IPC-356
# --------------------------------------------------------------------------
def test_parse_ipc356_tracks_net_and_skips_refdes_numbers(tmp_path):
    text = "\n".join([
        "317 GND.",
        "327 TP1 +00017780+00017780",
        "367 +00010000+00002000",
        "327 R2 1.5 2.5",
        "junk line",
    ])
    got = ex.parse_ipc356(write(tmp_path, "x.ipc", text))
    assert got["ok"] is True
    assert got["nets"]["GND"] == 3
    points = got["points"]
    assert points[0]["refdes"] == "TP1"
    assert points[0]["nums"] == [17780.0, 17780.0]
    assert points[1]["type"] == "isolation"
    assert points[2]["net"] == "GND"


def test_parse_ipc356_empty(tmp_path):
    got = ex.parse_ipc356(write(tmp_path, "x.ipc", "no records"))
    assert got["ok"] is False and "没有识别出" in got["reason"]


# --------------------------------------------------------------------------
# discovery and load_exports
# --------------------------------------------------------------------------
def test_discover_classifies_known_files(tmp_path, monkeypatch):
    files = {
        "board.brd": "x",
        "evan_components.csv": "x",
        "place_txt.txt": "x",
        "a.drl": "x",
        "b.xln": "x",
        "c.ipc": "x",
        "d.drc": "x",
        "pstxnet.dat": "x",
        "notes.txt": "x",
        "mystery.bin": "x",
    }
    paths = [write(tmp_path, name, text) for name, text in files.items()]
    found = ex.discover(paths + ["", str(tmp_path / "missing.txt")])
    kinds = {os.path.basename(item["path"]): item["kind"] for item in found}
    assert kinds["board.brd"] == "brd"
    assert kinds["evan_components.csv"] == "skill"
    assert kinds["place_txt.txt"] == "placement"
    assert kinds["a.drl"] == "excellon"
    assert kinds["b.xln"] == "excellon"
    assert kinds["c.ipc"] == "ipc356"
    assert kinds["d.drc"] == "drc"
    assert kinds["pstxnet.dat"] == "netlist"
    assert kinds["notes.txt"] == "report"
    assert "mystery.bin" not in kinds


def test_discover_handles_missing_pick_module(tmp_path, monkeypatch):
    import builtins

    path = write(tmp_path, "weird.drl", "x")
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "src.pick":
            raise ImportError("no pick")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    found = ex.discover([path])
    assert found and found[0]["kind"] == "excellon"


def test_parse_drc_consecutive_class_lines_split(tmp_path):
    text = ("ERROR CLASS: SPACING\nACTUAL: 0.1\nREQUIRED: 0.2\n"
            "ERROR CLASS: SHORT\nACTUAL: 0.3\nREQUIRED: 0.4\n")
    got = ex.parse_drc_report(write(tmp_path, "drc.rpt", text))
    assert [item["class"] for item in got["items"]] == ["SPACING", "SHORT"]


def test_parse_drc_unparseable_numbers_counted(tmp_path):
    text = ("ERROR CLASS: SPACING\nACTUAL: 1.2.3\nREQUIRED: 4.5.6\n")
    got = ex.parse_drc_report(write(tmp_path, "drc.rpt", text))
    assert got["items"][0]["actual"] is None
    assert got["items"][0]["required"] is None
    assert got["unrecognized_blocks"] == 2


def test_parse_drc_empty_file(tmp_path):
    got = ex.parse_drc_report(write(tmp_path, "drc.rpt", ""))
    assert got["ok"] is False


def test_parse_netlist_ignores_pin_without_net(tmp_path):
    got = ex.parse_netlist(write(tmp_path, "p.dat", "'PIN' '1' 'R1'\n"))
    assert got["ok"] is False


def test_looks_like_netlist_variants():
    assert ex._looks_like_netlist("'NET' 'GND'") is True
    assert ex._looks_like_netlist("NET: GND pins") is True
    assert ex._looks_like_netlist("plain text") is False


def test_load_exports_generic_drc_and_netlist_detection(tmp_path, monkeypatch):
    drc = write(tmp_path, "weird.rpt", "DRC\nERROR CLASS: SPACING\nACTUAL: 0.1\nREQUIRED: 0.2\n")
    net = write(tmp_path, "net.txt", "'NET' 'GND'\n'PIN' '1' 'R1'\n")
    result = ex.load_exports("", files=[drc, net])
    assert result["drc"]["count"] == 1
    assert result["netlist"]["nets"]["GND"] == ["R1.1"]


def test_load_exports_records_exception_in_loop(tmp_path, monkeypatch):
    path = write(tmp_path, "x.ipc", "317 GND.\n")

    def boom(p):
        raise RuntimeError("handler exploded")

    monkeypatch.setattr(ex, "parse_ipc356", boom)
    result = ex.load_exports("", files=[path])
    assert any("handler exploded" in e for e in result["errors"])
    assert result["files"] == []


def test_auto_dirs_dedupes_and_includes_bridge(tmp_path):
    sub = tmp_path / "allegro_bridge"
    sub.mkdir()
    brd = str(tmp_path / "board.brd")
    dirs = ex._auto_dirs(brd, [str(tmp_path), str(tmp_path), str(tmp_path / "nope")])
    assert str(tmp_path) == dirs[0]
    assert str(tmp_path) in dirs
    assert str(sub) in dirs
    assert dirs.count(str(tmp_path)) == 1


def test_scan_dir_missing_returns_empty(tmp_path):
    assert ex._scan_dir(str(tmp_path / "missing")) == []


def test_load_exports_parses_all_kinds_and_merges_drc(tmp_path, monkeypatch):
    drc1 = write(tmp_path, "a_drc.rpt", "\n".join([
        "DRC", "ERROR CLASS: SPACING", "ACTUAL: 0.1", "REQUIRED: 0.2"]))
    drc2 = write(tmp_path, "b_drc.rpt", "\n".join([
        "DRC", "ERROR CLASS: SHORT", "ACTUAL: 0.1", "REQUIRED: 0.2"]))
    netlist = write(tmp_path, "pstxnet.dat", "'NET' 'GND'\n'PIN' '1' 'R1'\n")
    ipc = write(tmp_path, "x.ipc", "317 GND.\n327 TP1 1 2\n")
    report = write(tmp_path, "notes.txt", "Title\nKey : Value\n")
    placement = write(tmp_path, "place_txt.txt", "REFDES X Y\nR1 1 2\n")
    board = write(tmp_path, "other.brd", "binary")

    import src.pick as pick
    monkeypatch.setattr(pick, "build_inventory", lambda *a, **k: {
        "components": [{"refdes": "R1"}], "holes": [{"x_mm": 1}],
        "pads": [], "sources": [{"file": "s.csv", "kind": "skill", "count": 2,
                                 "unit": "mm"}],
        "errors": ["bad coord row"]})

    result = ex.load_exports(str(tmp_path / "board.brd"), files=[
        drc1, drc2, netlist, ipc, report, placement, board,
        str(tmp_path / "missing.txt")])
    assert result["ok"] is True
    assert result["components"] == [{"refdes": "R1"}]
    assert result["holes"] == [{"x_mm": 1}]
    assert result["drc"]["count"] == 2
    assert result["drc"]["unrecognized_blocks"] == 0
    assert result["netlist"]["nets"]["GND"] == ["R1.1"]
    assert result["ipc356"]["point_count"] == 1
    assert result["reports"]
    assert any(f["kind"] == "brd" and f["parsed"] is False for f in result["files"])
    assert "bad coord row" in result["errors"]
    assert result["kinds"]["drc"] == 2


def test_load_exports_records_unparsable_file_and_handler_errors(tmp_path):
    broken = write(tmp_path, "broken.txt", "")
    result = ex.load_exports("", files=[broken])
    assert result["ok"] is True
    assert any("解析失败" in e for e in result["errors"])
    assert result["files"][0]["parsed"] is False

    result = ex.load_exports("", files=[write(tmp_path, "x.ipc", "")])
    assert any("x.ipc" in e for e in result["errors"])


def test_load_exports_auto_discovery_and_pick_failure(tmp_path, monkeypatch):
    write(tmp_path, "notes.txt", "Title\n")
    write(tmp_path, "place_txt.txt", "REFDES X Y\nR1 1 2\n")
    import src.pick as pick

    def boom(*args, **kwargs):
        raise RuntimeError("pick exploded")

    monkeypatch.setattr(pick, "build_inventory", boom)
    result = ex.load_exports(str(tmp_path / "board.brd"), extra_dirs=[str(tmp_path)])
    assert result["reports"]
    assert any("坐标文件解析失败" in e for e in result["errors"])


def test_load_exports_generic_report_without_files_is_clean(tmp_path):
    result = ex.load_exports(str(tmp_path / "board.brd"))
    assert result["ok"] is True
    assert result["errors"] == []
    assert result["files"] == []
