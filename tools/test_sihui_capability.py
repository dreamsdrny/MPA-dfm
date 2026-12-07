"""四会能力库与 02-10 硬板/软板评估表的审计回归。

这些断言锁定审计中确认的合并单元格、空白单元格和 OSP 双规格语义：
- F11:F12 合并为 NA 时，车规 Class1 与 Class2 都不能写成 20um；
- 原表未提供的 SMT 焊盘档位保持 null，不能从相邻档位推算；
- OSP 的 F2/F3 两种膜厚规格必须分别保留；
- 丝印“文字印在铜面与底材间”一行在硬板/软板、三个等级中都要有。
"""
import pytest

from src.dfm_engine import load_capability
from src.domain.capability_inspection import evaluate_capabilities, rules_for

FACTORY = "sihui"
LEVELS = ("standard", "automotive", "extreme")


def cap(board_type, level):
    return load_capability(board_type, level, FACTORY)


def test_rigid_automotive_merged_na_cell_is_not_a_number():
    hole = cap("rigid", "automotive")["hole_copper"]
    assert hole["class1"]["value"] is None
    assert hole["class2"]["value"] is None
    assert hole["class3"]["value"] == 25


@pytest.mark.parametrize("board_type,level,expected", [
    ("rigid", "standard", 4), ("rigid", "automotive", 4), ("rigid", "extreme", 3),
    ("flex", "standard", 4), ("flex", "automotive", 4), ("flex", "extreme", 3),
])
def test_silkscreen_over_copper_item_present(board_type, level, expected):
    silk = cap(board_type, level)["silkscreen"]
    item = silk["min_to_solder_mask_over_copper"]
    assert item["value"] == expected
    assert item["unit"] == "mil"
    assert "铜面" in item["note"]


@pytest.mark.parametrize("board_type", ["rigid", "flex"])
@pytest.mark.parametrize("level", LEVELS)
def test_osp_keeps_both_f2_and_f3_specs(board_type, level):
    osp = cap(board_type, level)["surface_finish"]["OSP"]
    assert osp["film_f2_um"] == [0.2, 0.35]
    assert osp["film_f3_um"] == [0.12, 0.25]
    assert "film_um" not in osp


@pytest.mark.parametrize("level", LEVELS)
def test_flex_missing_smt_cell_is_not_extrapolated(level):
    rows = cap("flex", level)["trace"]["smt_pad_position_tol"]
    unknown = [r for r in rows if r.get("pad_min_um") == 200 and r.get("pad_shape") == "rect"
               and r.get("copper_min_um") == 55]
    assert len(unknown) == 1
    assert unknown[0]["tol_um"] is None
    assert "未提供" in unknown[0]["note"]
    # 硬板同一档位在原表中有值，不能因为软板空白而一起删掉。
    rigid = cap("rigid", level)["trace"]["smt_pad_position_tol"]
    rigid_row = [r for r in rigid if r.get("pad_min_um") == 200 and r.get("pad_shape") == "rect"
                 and r.get("copper_min_um") == 55][0]
    assert rigid_row["tol_um"] in (150, 140)


@pytest.mark.parametrize("board_type", ["rigid", "flex"])
@pytest.mark.parametrize("level", LEVELS)
def test_impedance_bands_are_preserved(board_type, level):
    bands = cap(board_type, level)["impedance"]["bands"]
    assert len(bands) == (7 if board_type == "rigid" else 5)
    assert all(b["tolerance"] == 0.1 for b in bands)


@pytest.mark.parametrize("board_type", ["rigid", "flex"])
@pytest.mark.parametrize("level", LEVELS)
def test_sihui_legacy_rules_are_executable(board_type, level):
    capability = cap(board_type, level)
    rules = rules_for(capability)
    assert rules
    null_limits = [spec for rule in rules.values() for spec in rule.get("criteria", [])
                   if spec["op"] != "enum" and spec.get("limit") is None]
    assert null_limits == []


def test_unknown_flex_smt_branch_is_reported_as_missing_not_pass():
    path = "trace/smt_pad_position_tol"
    rule = rules_for(cap("flex", "extreme"))[path]
    row = dict(capability_path=path, confirmed=True, source="synthetic", scope="unit",
               values={"deviation": {"value": 120, "unit": "um"}},
               context={"pad_um": 250, "copper_um": 60, "pad_shape": "rect"})
    actual = evaluate_capabilities({"inspection_rules": {path: rule}}, inputs=[row])[0]
    assert actual["coverage_state"] == "缺数据"
    assert actual["status"] != "pass"
