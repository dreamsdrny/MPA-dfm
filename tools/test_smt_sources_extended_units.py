"""SMT source association: conflict, explicit-flag, gerber-alignment branches.

Synthetic native payloads stand in for an extracta export.  Nothing here claims
real customer compatibility; each case checks one documented contract.
"""
import csv
import json
import math
from pathlib import Path

import pytest
from shapely.geometry import LineString, Point, Polygon, box

from src.adapters.smt_evidence import sha256_file
from src.application.smt_sources import build_smt_sources, dimension, explicit_bool
from src.brd_input import content_sha256


def make_design(tmp_path, components, objects=None, extra=None):
    board = tmp_path / "board.brd"
    board.write_bytes(b"fixture")
    folder = tmp_path / "native"
    folder.mkdir(exist_ok=True)
    native = dict(status="extracted", directory=str(folder),
                  source_brd_sha256=content_sha256(board), unit="mm",
                  component_count=len(components), components=components,
                  updates={"layers": ["TOP", "BOTTOM"]},
                  objects=dict(properties=[], pins=[], pads=[], bounds=[], holes=[],
                               pin_metadata=[], board_outline=[[0, 0], [20, 0], [20, 20], [0, 20]],
                               vcut_lines=[], complete={"geometry": True}))
    if objects:
        native["objects"].update(objects)
    design = dict(_input_brd=str(board), _native_payload=native)
    if extra:
        design.update(extra)
    return design


def placement(refdes, side="TOP", **values):
    row = dict(refdes=refdes, side=side, rotation=0, x_mm=5, y_mm=5, footprint="0402")
    row.update(values)
    return row


def write_bom(tmp_path, headers, rows, name="bom.csv"):
    path = tmp_path / name
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    return path


def square(cx=5, cy=5, size=0.5):
    return list(box(cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2).exterior.coords)


def test_explicit_bool_and_dimension_contracts():
    assert explicit_bool(True) is True and explicit_bool(False) is False
    assert explicit_bool(" YES ") is True and explicit_bool("n") is False
    assert explicit_bool("是") is True and explicit_bool("unknown") is None
    assert dimension(None) is None and dimension("") is None
    assert dimension("1.5") == 1.5
    for bad in ("x", 0, -1, math.inf, math.nan):
        with pytest.raises(ValueError):
            dimension(bad)


def test_build_requires_board_and_matching_pcb_snapshot(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="需要当前 BRD"):
        build_smt_sources({})

    design = make_design(tmp_path, [])
    board = design["_input_brd"]
    with pytest.raises(ValueError, match="不一致"):
        build_smt_sources(design, pcb_result={"input_brd_sha256": "stale"})

    monkeypatch.setattr("src.application.pcb_workflow.verify_analysis_sources",
                        lambda pcb: (_ for _ in ()).throw(ValueError("source changed")))
    with pytest.raises(ValueError, match="source changed"):
        build_smt_sources(design, pcb_result={"input_brd_sha256": sha256_file(board)})


def test_build_prepares_native_when_missing_and_rejects_wrong_board(tmp_path, monkeypatch):
    board = tmp_path / "board.brd"
    board.write_bytes(b"fixture")
    folder = tmp_path / "prepared"
    folder.mkdir()
    prepared = dict(source_brd_sha256=content_sha256(board), component_count=0,
                    components=[], updates={"layers": []}, unit="mm",
                    objects={"properties": [], "pins": [], "pads": [], "bounds": [],
                             "holes": [], "complete": {}})
    monkeypatch.setattr("src.application.brd_extraction.prepare_brd_data",
                        lambda brd, output, editor: prepared)
    result = build_smt_sources({"_input_brd": str(board)}, output_dir=str(tmp_path / "out"))
    assert result["data"]["components"] == []

    prepared["source_brd_sha256"] = "other"
    with pytest.raises(ValueError, match="另一版 BRD"):
        build_smt_sources({"_input_brd": str(board)}, output_dir=str(tmp_path / "out2"))


def test_duplicate_bounds_and_unknown_side_are_reported(tmp_path):
    outline = square()
    design = make_design(
        tmp_path,
        [placement("R1", "TOP"), placement("R2", "")],
        objects={"bounds": [
            {"refdes": "R1", "side": "TOP", "outline": outline, "source": "a"},
            {"refdes": "r1", "side": "TOP", "outline": outline, "source": "b"},
        ]},
    )
    result = build_smt_sources(design)
    errors = result["data"]["source_association"]["errors"]
    assert any("多个 PLACE_BOUND" in error for error in errors)
    assert any("面别未获取" in error for error in errors)
    assert not result["data"]["complete"]["components"]
    assert [row["refdes"] for row in result["data"]["components"]] == ["R1"]


def test_bom_conflicts_duplicate_side_footprint_part_and_category(tmp_path, monkeypatch):
    components = [placement(refdes, "TOP", footprint="0402") for refdes in ("R1", "R2", "R3", "R4", "R5")]
    design = make_design(tmp_path, components, objects={
        "properties": [{"refdes": "R4", "part_number": "P4"}]})
    path = tmp_path / "bom.csv"
    path.write_text("refdes\n", encoding="utf-8")
    columns = {name: name for name in ("refdes", "footprint", "side", "dnp", "category",
                                       "part_number", "duplicate_refdes")}
    base = dict(footprint="0402", side="TOP", dnp=False, dnp_explicit=True,
                duplicate_refdes=False, quantity_state="ok", part_number="")
    rows = [
        dict(base, refdes="R1", category="chip_0402", duplicate_refdes=True),
        dict(base, refdes="R2", side="BOTTOM", category="chip_0402"),
        dict(base, refdes="R3", footprint="0603", category="chip_0603"),
        dict(base, refdes="R4", category="chip_0402", part_number="P9"),
        dict(base, refdes="R5", category="unknown_kind"),
    ]
    monkeypatch.setattr("src.application.smt_sources.read_bom",
                        lambda value, strict: {"rows": rows, "columns": columns, "warnings": []})
    result = build_smt_sources(design, bom_path=str(path))
    errors = " ".join(result["data"]["source_association"]["errors"])
    assert "重复" in errors
    assert "面别与 BRD 冲突" in errors
    assert "封装与 BRD 冲突" in errors
    assert "料号与 BRD 冲突" in errors
    assert "不在受支持字典" in errors
    for row in result["data"]["components"]:
        assert row["category"] == "" and "outline" not in row


def test_global_mark_tooling_and_mounting_flags_use_exact_objects(tmp_path):
    pad = {"refdes": "R1", "pin": "1", "side": "TOP", "outline": square(5, 5, 2)}
    design = make_design(
        tmp_path,
        [placement("R1"), placement("R2"), placement("R3"), placement("R4")],
        objects={
            "pads": [pad, {"refdes": "R4", "pin": "1", "side": "TOP", "outline": square(6, 6, 1)}],
            "pins": [{"refdes": "R4", "pin": "1", "net": "GND"}],
            "holes": [{"refdes": "R2", "x_mm": 3, "y_mm": 3, "drill_mm": 1.0,
                       "plated": False, "start_layer": "TOP", "end_layer": "BOTTOM"}],
        })
    headers = ["refdes", "footprint", "side", "dnp", "global_mark", "tooling_hole",
               "mounting_hole", "mounting_sides", "test_point"]
    rows = [
        dict(refdes="R1", footprint="0402", side="TOP", dnp="NO", global_mark="YES"),
        dict(refdes="R2", footprint="0402", side="TOP", dnp="NO", tooling_hole="YES"),
        dict(refdes="R3", footprint="0402", side="TOP", dnp="NO", mounting_hole="YES",
             mounting_sides="LEFT"),
        dict(refdes="R4", footprint="0402", side="TOP", dnp="NO", test_point="YES"),
    ]
    path = write_bom(tmp_path, headers, rows)
    data = build_smt_sources(design, bom_path=str(path))["data"]
    assert data["marks"][0]["id"] == "R1"
    assert data["marks"][0]["diameter_mm"] is not None
    assert data["tooling_holes"][0]["id"] == "R2"
    assert data["test_pads"] and data["test_pads"][0]["identity_confirmed"] is True
    errors = " ".join(data["source_association"]["errors"])
    assert "螺丝孔检查面未明确" in errors
    assert "没有精确关联孔位" in errors
    assert "R1" in data["non_assembly_refdes"]
    assert "R2" in data["non_assembly_refdes"]


def test_global_mark_with_multiple_pads_is_not_confirmed(tmp_path):
    design = make_design(
        tmp_path,
        [placement("R1")],
        objects={"pads": [
            {"refdes": "R1", "pin": "1", "side": "TOP", "outline": square(4, 4)},
            {"refdes": "R1", "pin": "2", "side": "TOP", "outline": square(6, 6)},
        ]})
    path = write_bom(tmp_path, ["refdes", "footprint", "side", "dnp", "global_mark"],
                     [dict(refdes="R1", footprint="0402", side="TOP", dnp="NO", global_mark="YES")])
    data = build_smt_sources(design, bom_path=str(path))["data"]
    assert data["marks"][0]["global_confirmed"] is False
    assert data["complete"]["marks"] is False


def test_smd_pth_inference_and_expected_pin_count(tmp_path):
    design = make_design(
        tmp_path,
        [placement("R1"), placement("R2")],
        objects={
            "pin_metadata": [{"refdes": "R1", "pin": "1", "start_layer": "TOP", "end_layer": "TOP"}],
            "holes": [{"refdes": "R2", "x_mm": 1, "y_mm": 1, "drill_mm": 1.0, "plated": True,
                       "start_layer": "TOP", "end_layer": "BOTTOM"}],
        })
    path = write_bom(tmp_path, ["refdes", "footprint", "side", "dnp", "expected_pin_count"],
                     [dict(refdes="R1", footprint="0402", side="TOP", dnp="NO", expected_pin_count="4"),
                      dict(refdes="R2", footprint="0402", side="BOTTOM", dnp="NO", expected_pin_count="")])
    data = build_smt_sources(design, bom_path=str(path))["data"]
    by_ref = {row["refdes"]: row for row in data["components"]}
    assert by_ref["R1"]["smd"] is True and by_ref["R1"]["expected_pin_count"] == 4
    assert by_ref["R2"]["pth"] is True

    bad = write_bom(tmp_path, ["refdes", "footprint", "side", "dnp", "expected_pin_count"],
                    [dict(refdes="R1", footprint="0402", side="TOP", dnp="NO", expected_pin_count="2.5")],
                    name="bad.csv")
    with pytest.raises(ValueError, match="expected_pin_count"):
        build_smt_sources(design, bom_path=str(bad))


def test_property_height_and_place_bound_fallback(tmp_path):
    outline = square()
    design = make_design(
        tmp_path,
        [placement("R1")],
        objects={
            "properties": [{"refdes": "R1", "height_mm": 2.0}],
            "bounds": [{"refdes": "R1", "side": "TOP", "outline": outline, "source": "bound"}],
        })
    data = build_smt_sources(design)["data"]
    row = data["components"][0]
    assert row["height_mm"] == 2.0
    assert "BRD COMP_HEIGHT" in row["height_source"]
    assert row["boundary"] == "place_bound"


def test_native_warnings_without_objects_are_reported(tmp_path):
    design = make_design(tmp_path, [])
    design["_native_payload"]["objects"] = None
    design["_native_payload"]["warnings"] = ["native warning"]
    data = build_smt_sources(design)["data"]
    assert any("native warning" in error for error in data["source_association"]["errors"])


def test_bom_extra_refdes_and_all_dnp_are_flagged(tmp_path):
    design = make_design(tmp_path, [placement("R1")])
    path = write_bom(tmp_path, ["refdes", "footprint", "side", "dnp"],
                     [dict(refdes="R1", footprint="0402", side="TOP", dnp="YES"),
                      dict(refdes="R9", footprint="0402", side="TOP", dnp="NO")])
    data = build_smt_sources(design, bom_path=str(path))["data"]
    errors = " ".join(data["source_association"]["errors"])
    assert "BOM 存在 BRD 无位号" in errors
    assert data["components"] == []
    assert "没有可检查的贴装器件" in errors


def test_incomplete_native_component_count_marks_sides_incomplete(tmp_path):
    design = make_design(tmp_path, [placement("R1")])
    design["_native_payload"]["component_count"] = 3
    design["_native_payload"]["objects"]["properties"] = [{"refdes": "R1"}]
    data = build_smt_sources(design)["data"]
    assert data["complete"]["components"] is False


def write_gerber_files(folder):
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for name in ("TOP.gtl", "MASK.gts"):
        path = folder / name
        path.write_text("x", encoding="utf-8")
        files.append(path)
    return files


def test_gerber_without_validated_origin_is_not_used(tmp_path, monkeypatch):
    design = make_design(tmp_path, [])
    folder = tmp_path / "gerber"
    files = write_gerber_files(folder)
    monkeypatch.setattr("src.adapters.gerber_export.gerber_files", lambda path: files)
    data = build_smt_sources(design, gerber_dir=str(folder))["data"]
    assert data["gerber_alignment_confirmed"] is False
    assert any("外部 Gerber" in error for error in data["source_association"]["errors"])


def test_confirmed_gerber_reconstructs_single_outline(tmp_path, monkeypatch):
    design = make_design(tmp_path, [])
    design["_native_payload"]["objects"]["board_outline"] = []
    folder = tmp_path / "gerber"
    files = write_gerber_files(folder)
    lines = [LineString([(0, 0), (10, 0)]), LineString([(10, 0), (10, 10)]),
             LineString([(10, 10), (0, 10)]), LineString([(0, 10), (0, 0)])]
    monkeypatch.setattr("src.adapters.gerber_export.gerber_files", lambda path: files)
    monkeypatch.setattr("src.adapters.gerber_analysis.read_film",
                        lambda path: {"role": "outline" if Path(path).name == "TOP.gtl" else "copper",
                                      "objects": [{"centerline": line} for line in lines]})
    data = build_smt_sources(design, gerber_dir=str(folder), gerber_confirmed=True)["data"]
    assert data["board_outline"]
    assert data["gerber_alignment_confirmed"] is True


def test_confirmed_gerber_ambiguous_outline_is_not_guessed(tmp_path, monkeypatch):
    design = make_design(tmp_path, [])
    design["_native_payload"]["objects"]["board_outline"] = []
    folder = tmp_path / "gerber"
    files = write_gerber_files(folder)
    open_line = LineString([(0, 0), (10, 0)])
    monkeypatch.setattr("src.adapters.gerber_export.gerber_files", lambda path: files)
    monkeypatch.setattr("src.adapters.gerber_analysis.read_film",
                        lambda path: {"role": "outline", "objects": [{"centerline": open_line}]})
    data = build_smt_sources(design, gerber_dir=str(folder), gerber_confirmed=True)["data"]
    assert data["board_outline"] == []
    assert any("多轮廓/挖空/未闭合" in error for error in data["source_association"]["errors"])


def test_confirmed_mask_film_confirms_test_pad(tmp_path, monkeypatch):
    pad_outline = square(5, 5, 1)
    design = make_design(
        tmp_path,
        [placement("R1")],
        objects={"pads": [{"refdes": "R1", "pin": "1", "side": "TOP", "outline": pad_outline}],
                 "pins": [{"refdes": "R1", "pin": "1", "net": "GND"}],
                 "board_outline": [[0, 0], [10, 0], [10, 10], [0, 10]]})
    folder = tmp_path / "gerber"
    files = write_gerber_files(folder)
    path = write_bom(tmp_path, ["refdes", "footprint", "side", "dnp", "test_point"],
                     [dict(refdes="R1", footprint="0402", side="TOP", dnp="NO", test_point="YES")])

    def film(path):
        if Path(path).name == "MASK.gts":
            return {"role": "mask_top", "path": str(path),
                    "geometry": Polygon(box(0, 0, 10, 10))}
        return {"role": "copper", "path": str(path), "objects": []}

    monkeypatch.setattr("src.adapters.gerber_export.gerber_files", lambda path: files)
    monkeypatch.setattr("src.adapters.gerber_analysis.read_film", film)
    data = build_smt_sources(design, bom_path=str(path), gerber_dir=str(folder),
                             gerber_confirmed=True)["data"]
    assert data["test_pads"][0]["confirmed"] is True
    assert data["test_pads"][0]["exposure_source"].endswith("MASK.gts")
    assert not any("测试点开窗未核对" in error for error in data["source_association"]["errors"])


def test_uncovered_test_pad_keeps_side_unconfirmed(tmp_path, monkeypatch):
    pad_outline = square(5, 5, 1)
    design = make_design(
        tmp_path,
        [placement("R1")],
        objects={"pads": [{"refdes": "R1", "pin": "1", "side": "TOP", "outline": pad_outline}],
                 "board_outline": [[0, 0], [10, 0], [10, 10], [0, 10]]})
    folder = tmp_path / "gerber"
    files = write_gerber_files(folder)
    path = write_bom(tmp_path, ["refdes", "footprint", "side", "dnp", "test_point"],
                     [dict(refdes="R1", footprint="0402", side="TOP", dnp="NO", test_point="YES")])
    monkeypatch.setattr("src.adapters.gerber_export.gerber_files", lambda path: files)
    monkeypatch.setattr("src.adapters.gerber_analysis.read_film",
                        lambda path: {"role": "mask_top", "path": str(path),
                                      "geometry": Polygon(box(0, 0, 1, 1))})
    data = build_smt_sources(design, bom_path=str(path), gerber_dir=str(folder),
                             gerber_confirmed=True)["data"]
    assert data["test_pads"][0]["confirmed"] is False
    assert data["complete"]["test_pads"] is False
    assert data["complete"]["test_pads_top"] is False


def test_large_snapshot_is_split_into_bounded_object_files(tmp_path, monkeypatch):
    from src.application import smt_sources

    design = make_design(tmp_path, [placement("R1"), placement("R2")])
    output = tmp_path / "out"
    output.mkdir()
    real_dumps = smt_sources.json.dumps
    calls = {"top": False}

    def fake_dumps(obj, *args, **kwargs):
        text = real_dumps(obj, *args, **kwargs)
        if isinstance(obj, dict) and "association_contract" in obj:
            if not calls["top"]:
                calls["top"] = True
                return "x" * (16 * 1024 * 1024 + 1)
            return text
        if isinstance(obj, dict) and "refdes" in obj:
            return "y" * (5 * 1024 * 1024)
        return text

    monkeypatch.setattr(smt_sources.json, "dumps", fake_dumps)
    result = build_smt_sources(design, output_dir=str(output))
    folder = Path(result["path"]).parent
    written = json.loads((folder / "smt_objects.json").read_text(encoding="utf-8"))
    assert written["components"] == []
    assert sorted(row["path"] for row in written["object_files"]) == [
        "objects-components-0.json", "objects-components-1.json"]
    assert sorted(path.name for path in folder.glob("objects-components-*.json")) == [
        "objects-components-0.json", "objects-components-1.json"]


def test_single_object_over_chunk_budget_is_rejected(tmp_path, monkeypatch):
    from src.application import smt_sources

    design = make_design(tmp_path, [placement("R1")])
    output = tmp_path / "out"
    output.mkdir()
    real_dumps = smt_sources.json.dumps
    calls = {"top": False}

    def fake_dumps(obj, *args, **kwargs):
        text = real_dumps(obj, *args, **kwargs)
        if isinstance(obj, dict) and "association_contract" in obj:
            if not calls["top"]:
                calls["top"] = True
                return "x" * (16 * 1024 * 1024 + 1)
            return text
        if isinstance(obj, dict) and "refdes" in obj:
            return "y" * (8 * 1024 * 1024 + 1)
        return text

    monkeypatch.setattr(smt_sources.json, "dumps", fake_dumps)
    with pytest.raises(ValueError, match="单个原生对象超出分块预算"):
        build_smt_sources(design, output_dir=str(output))
