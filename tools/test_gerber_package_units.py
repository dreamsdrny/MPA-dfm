"""Gerber package import: archive handling, X2 attributes and role warnings.

The Gerber programs are small synthetic RS-274X/X2 fixtures.  They verify the
adapter contract, not compatibility with any particular customer CAD export.
"""
import zipfile
from pathlib import Path

import pytest

from src.adapters.gerber_package import _is_gerber, parse_gerber_package


def program(function=None, attrs=(), flash="X1000000Y1000000D03*"):
    lines = ["%FSLAX46Y46*%", "%MOMM*%"]
    if function:
        lines.append(f"%TF.FileFunction,{function}*%")
    lines.append("%ADD10C,0.6*%")
    lines.extend(f"%TO.{attr}*%" for attr in attrs)
    lines.extend(["D10*", flash, "M02*"])
    return "\n".join(lines) + "\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="ascii")
    return path


def make_zip(tmp_path, entries, name="gerbers.zip"):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as archive:
        for entry, text in entries.items():
            archive.writestr(entry, text)
    return path


def test_is_gerber_accepts_known_extensions_and_numeric_inner_layers(tmp_path):
    assert _is_gerber("board.GTL") is True
    assert _is_gerber("board.pho") is True
    assert _is_gerber("board.g1") is True
    assert _is_gerber("board.g12") is True
    assert _is_gerber("board.txt") is False
    assert _is_gerber("board.gx") is False


def test_single_file_exposes_x2_components_without_inventing_placement(tmp_path):
    path = write(tmp_path / "board.gtl",
                 program("Copper,L1,Top",
                         ["C,R1", "CFtp,0402", "CVal,10k", "CMPN,MPN1",
                          "P,R1,1"]))
    data = parse_gerber_package(path)
    assert data["status"] == "partial"
    assert data["components_available"] is True
    record = data["component_records"][0]
    assert record["refdes"] == "R1"
    assert record["package"] == "0402"
    assert record["value"] == "10k"
    assert record["manufacturer_part_number"] == "MPN1"
    assert record["coordinate_kind"] == "not_provided"
    assert record["pins"][0]["pin"] == "1"
    assert record["pins"][0]["coordinate_kind"] == "pad_flash"
    assert record["pins"][0]["layer"] == "copper_top"
    assert data["warnings"][-1].startswith("Gerber 引脚位置不等于器件放置原点")


def test_blank_refdes_is_ignored_and_component_without_pins_is_kept(tmp_path):
    path = write(tmp_path / "board.gtl",
                 program("Copper,L1,Top", ["C,  ", "C,R1"]))
    data = parse_gerber_package(path)
    assert [row["refdes"] for row in data["component_records"]] == ["R1"]
    assert data["component_records"][0]["pins"] == []


def test_archive_skips_non_gerber_entries(tmp_path):
    archive = make_zip(tmp_path, {
        "films/top.gtl": program("Copper,L1,Top", ["C,R1", "P,R1,1"]),
        "readme.txt": "not a film",
    })
    data = parse_gerber_package(archive)
    assert [film["name"] for film in data["films"]] == ["films/top.gtl"]
    assert data["films"][0]["source"].endswith("!/films/top.gtl")
    assert data["component_records"][0]["refdes"] == "R1"


def test_unknown_role_falls_back_to_layer_identification(tmp_path):
    path = write(tmp_path / "mystery.pho", program())
    data = parse_gerber_package(path)
    assert data["films"][0]["role"] == "unknown"
    assert any("图层角色未知" in warning for warning in data["warnings"])


def test_missing_x2_attributes_are_reported_not_guessed(tmp_path):
    path = write(tmp_path / "board.gtl", program("Copper,L1,Top"))
    data = parse_gerber_package(path)
    assert data["components_available"] is False
    assert any("没有明确 X2 器件属性" in warning for warning in data["warnings"])


def test_multiple_files_for_one_role_are_flagged(tmp_path):
    archive = make_zip(tmp_path, {
        "a.gtl": program("Copper,L1,Top", ["C,R1"]),
        "b.gtl": program("Copper,L1,Top", ["C,R2"]),
    })
    data = parse_gerber_package(archive)
    assert any("多文件" in warning for warning in data["warnings"])


def test_cross_side_and_attribute_conflicts_are_flagged(tmp_path):
    archive = make_zip(tmp_path, {
        "01_top.gto": program("Legend,Top", ["C,R1", "CFtp,0402", "CVal,10k"]),
        "02_bottom.gbo": program("Legend,Bottom", ["C,R1", "CFtp,0603", "CVal,20k"]),
    })
    data = parse_gerber_package(archive)
    warnings = " ".join(data["warnings"])
    assert "跨两面" in warnings
    assert "属性 package 不一致" in warnings
    assert "属性 value 不一致" in warnings
    record = data["component_records"][0]
    assert record["side"] == "TOP"
    assert record["package"] == "0402"


def test_invalid_gerber_is_reported_and_no_film_raises(tmp_path):
    path = write(tmp_path / "broken.gtl", "G04 nothing\n")
    with pytest.raises(ValueError, match="未读取到有效 Gerber 图层"):
        parse_gerber_package(path)
