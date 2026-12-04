"""RS-274X reader: role detection, coordinate formats and command branches.

The fixtures are hand-written ASCII Gerber programs.  They exercise the adapter
contract only; they do not claim compatibility with a customer CAD export.
"""
from pathlib import Path

import pytest

from src.adapters.gerber_reader import _role, parse_gerber


def gerber(tmp_path, body, name="board.gtl"):
    path = tmp_path / name
    path.write_text(body, encoding="ascii")
    return path


HEADER = "%FSLAX24Y24*%\n%MOMM*%\n"


def test_role_prefers_x2_file_function(tmp_path):
    path = tmp_path / "any.dat"
    assert _role(path, "%TF.FileFunction,Copper,L1,Top*%") == ("copper_top", "x2_file_function")
    assert _role(path, "%TF.FileFunction,Copper,L3*%") == ("copper_l3", "x2_file_function")
    assert _role(path, "%TF.FileFunction,Soldermask,Bottom*%") == ("mask_bottom", "x2_file_function")
    assert _role(path, "%TF.FileFunction,Legend,Top*%") == ("silkscreen_top", "x2_file_function")
    assert _role(path, "%TF.FileFunction,Profile,NP*%") == ("outline", "x2_file_function")
    assert _role(path, "%TF.FileFunction,Other,Thing*%") == ("unknown", "x2_file_function")


def test_role_falls_back_to_extension_then_unknown(tmp_path):
    assert _role(tmp_path / "a.GTL", "") == ("copper_top", "extension")
    assert _role(tmp_path / "a.gm1", "") == ("outline", "extension")
    assert _role(tmp_path / "a.xyz", "") == ("unknown", "unidentified")


def test_missing_format_or_units_is_unsupported(tmp_path):
    result = parse_gerber(gerber(tmp_path, "G04 nothing*%MOMM*%\n"))
    assert result["status"] == "unsupported"
    assert result["geometry"] == []
    assert "FS" in result["warnings"][0]


def test_incremental_coordinates_are_rejected(tmp_path):
    path = gerber(tmp_path, "%FSLIX24Y24*%\n%MOMM*%\n")
    result = parse_gerber(path)
    assert result["status"] == "unsupported"
    assert result["warnings"] == ["暂不支持增量坐标"]


def test_full_program_parses_moves_draws_flashes_and_apertures(tmp_path):
    body = HEADER + (
        "%ADD10C,0.5*%\n"
        "%ADD11R,1.0X0.5*%\n"
        "%ADD12O,0.8X0.4*%\n"
        "D10*\n"
        "X100000Y100000D02*\n"
        "X200000Y100000D01*\n"
        "X200000Y200000D03*\n"
        "M02*\n"
    )
    result = parse_gerber(gerber(tmp_path, body))
    assert result["status"] == "parsed"
    assert result["role"] == "copper_top"
    assert result["unit"] == "mm"
    assert result["apertures"]["10"]["parameters_mm"] == [0.5]
    assert result["apertures"]["11"]["parameters_mm"] == [1.0, 0.5]
    assert [item["type"] for item in result["geometry"]] == ["linear", "flash"]
    first, second = result["geometry"]
    assert first["start_mm"] == [10.0, 10.0]
    assert first["end_mm"] == [20.0, 10.0]
    assert second["end_mm"] == [20.0, 20.0]
    assert first["aperture"] == "10"


def test_coordinate_formats_include_decimal_trailing_zero_and_inch(tmp_path):
    body = "%FSTAX24Y24*%\n%MOMM*%\n%ADD10C,0.5*%\nD10*\nX1234Y1.5D03*\n"
    item = parse_gerber(gerber(tmp_path, body))["geometry"][0]
    assert item["end_mm"] == [12.34, 1.5]

    body = "%FSLAX24Y24*%\n%MOIN*%\n%ADD10C,0.010*%\nD10*\nX010000Y020000D03*\n"
    item = parse_gerber(gerber(tmp_path, body))["geometry"][0]
    assert item["end_mm"] == [25.4, 50.8]


def test_signed_coordinates_and_leading_plus(tmp_path):
    body = HEADER + "%ADD10C,0.5*%\nD10*\nX-1234Y+1234D03*\nX0Y0D03*\n"
    first = parse_gerber(gerber(tmp_path, body))["geometry"][0]
    assert first["end_mm"] == [-0.1234, 0.1234]


def test_coordinate_overflow_raises(tmp_path):
    body = "%FSLAX11Y11*%\n%MOMM*%\n%ADD10C,0.5*%\nD10*\nX1234Y1D02*\n"
    with pytest.raises(ValueError, match="超出 FS"):
        parse_gerber(gerber(tmp_path, body))


def test_polygon_aperture_keeps_raw_parameters_and_warns(tmp_path):
    body = HEADER + "%ADD13P,1X6X0*%\nD13*\nX100000Y100000D03*\n"
    result = parse_gerber(gerber(tmp_path, body))
    aperture = result["apertures"]["13"]
    assert aperture["shape"] == "P"
    assert aperture["parameters"] == ["1", "6", "0"]
    assert "parameters_mm" not in aperture
    assert any("多边形孔径" in warning for warning in result["warnings"])


def test_macro_aperture_and_bad_dimensions_warn_instead_of_crashing(tmp_path):
    body = HEADER + "%ADD14MACRO,1X2*%\n%ADD15C,not-a-number*%\n"
    result = parse_gerber(gerber(tmp_path, body))
    assert result["apertures"]["14"]["shape"] == "MACRO"
    assert result["apertures"]["15"]["parameters_mm"] == []
    assert any("未展开孔径宏" in warning for warning in result["warnings"])


def test_unknown_parameter_and_polarity_blocks(tmp_path):
    body = HEADER + "%LPC*%\n%LPD*%\n%ZZ*%\n%ADD10C,0.5*%\nD10*\nX100000Y100000D03*\n"
    result = parse_gerber(gerber(tmp_path, body))
    assert any("未处理 Gerber 参数" in warning for warning in result["warnings"])
    assert result["geometry"][0]["polarity"] == "dark"


def test_region_and_arc_interpolation_are_recorded(tmp_path):
    body = HEADER + (
        "G36*\n"
        "%ADD10C,0.2*%\n"
        "D10*\n"
        "X100000Y100000D02*\n"
        "G02X200000Y200000I50000J50000D01*\n"
        "G37*\n"
        "M02*\n"
    )
    result = parse_gerber(gerber(tmp_path, body))
    item = result["geometry"][0]
    assert item["type"] == "clockwise_arc"
    assert item["region"] is True
    assert item["start_mm"] == [10.0, 10.0]
    assert item["center_offset_mm"] == [5.0, 5.0]


def test_arc_quadrant_mode_is_kept_as_warning(tmp_path):
    body = HEADER + "G74*\nG75*\n"
    result = parse_gerber(gerber(tmp_path, body))
    assert any("圆弧象限模式" in warning for warning in result["warnings"])


def test_unknown_command_and_uninitialised_coordinates_warn(tmp_path):
    body = HEADER + "FOO*\nD01*\nX100000*\n"
    result = parse_gerber(gerber(tmp_path, body))
    warnings = " ".join(result["warnings"])
    assert "未处理 Gerber 命令" in warnings
    assert "坐标或操作未初始化" in warnings
    assert result["status"] == "partial"


def test_draw_without_start_point_warns(tmp_path):
    body = HEADER + "%ADD10C,0.5*%\nD10*\nX100000Y100000D01*\n"
    result = parse_gerber(gerber(tmp_path, body))
    assert any("绘制起点未初始化" in warning for warning in result["warnings"])
    assert result["geometry"] == []


def test_geometry_without_aperture_definition_warns(tmp_path):
    body = HEADER + "D10*\nX100000Y100000D02*\nX200000Y100000D01*\n"
    result = parse_gerber(gerber(tmp_path, body))
    assert any("没有孔径定义" in warning for warning in result["warnings"])
    assert result["geometry"]


def test_non_ascii_input_raises_unicode_error(tmp_path):
    path = tmp_path / "bad.gtl"
    path.write_bytes("G04 中文*\n".encode("utf-8"))
    with pytest.raises(UnicodeDecodeError):
        parse_gerber(path)
