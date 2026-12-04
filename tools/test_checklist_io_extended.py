"""Checklist template I/O and decision coverage.

The legacy formula reader and the modern alias-based reader are both used by
the delivery workflow, but only their happy path ran in the pipeline tests.
These cases pin the parsing contract: headers are detected by alias rather than
fixed columns, merged category cells are filled down, absent values stay empty,
and structural problems produce an explicit warning instead of a fake PASS.
"""
import os

import openpyxl
import pytest

from src.adapters.checklist_reader import (
    BUILTIN_COLUMN_ALIASES,
    LEGACY_COLUMNS,
    _as_int,
    _as_positive_int,
    _cell_text,
    _map_columns,
    _score_header,
    config_candidates,
    create_demo_template,
    default_config_path,
    detect_layout,
    detect_sheet,
    load_config,
    read_items,
    read_template,
)
from src.checklist_auto_rules import load_rules as load_auto_rules
from src.checklist_reader import (
    _extract_category,
    _parse_value_with_unit,
    merge_checklist_with_defaults,
    read_checklist_excel,
)
from src.domain.checklist_decisions import _stats, decide_items
from src.domain.checklist_rules import MANUAL, PASS


def _cfg(**over):
    cfg = {
        "columns": dict(BUILTIN_COLUMN_ALIASES),
        "header_scan_rows": 10,
        "required": ["no", "items", "check"],
        "sheet_candidates": ["check list", "checklist"],
        "rules": [],
        "config_path": "",
    }
    cfg.update(over)
    return cfg


# ------------------------------------------------------- legacy value parser
@pytest.mark.parametrize("text,expected", [
    (None, None),
    ("", None),
    (12, None),
    ("no digits", {}),
    ("0.15 mm", {"min": 0.15, "unit": "mm"}),
    ("5 mil", {"min": 5.0, "unit": "mil"}),
    ("1 inch", {"min": 1.0, "unit": "inch"}),
    ("10 μm", {"min": 10.0, "unit": "um"}),
    ("≥ 0.2 mm", {"min": 0.2, "unit": "mm"}),
    ("≤ 0.3 mm", {"min": 0.3, "unit": "mm"}),
    ("1 oz", {"min": 1.0, "unit": "oz"}),
    ("2 A", {"min": 2.0, "unit": "A"}),
    ("50 Ω", {"min": 50.0, "unit": "ohm"}),
    ("50 ohm", {"min": 50.0, "unit": "ohm"}),
])
def test_legacy_value_parser(text, expected):
    assert _parse_value_with_unit(text) == expected


def test_legacy_value_parser_collects_multiple_mm_values():
    assert _parse_value_with_unit("0.1 mm and 0.2 mm")["values"] == [0.1, 0.2]


@pytest.mark.parametrize("text,category", [
    ("Design Input 设计输入", "design_input"),
    ("Components Check 器件检查", "components"),
    ("Function Check 功能检查", "function"),
    ("Thermal 热设计", "thermal"),
    ("Power Check", "power"),
    ("Constraint Setting 约束设置", "constraint"),
    ("A/D", "analog"),
    ("Clock 时钟", "high_speed"),
    ("EMC Reliability", "emc"),
    ("Power GND", "power_gnd"),
    ("Keepout 禁布", "keepout"),
    ("Route from Pad 出线", "route"),
    ("Silkscreen 丝印", "silkscreen"),
    ("Bar Code 条码", "barcode"),
    ("Through Hole 过孔", "via"),
    ("Test Points 测试点", "testpoint"),
    ("DRC", "drc"),
    ("Optical Anchor 光学", "fiducial"),
    ("Solder Mask 阻焊", "solder_mask"),
    ("Validation Fixture", "fixture"),
    ("Standardization 标准化", "standardization"),
    ("unknown", "other"),
])
def test_legacy_category_mapping(text, category):
    assert _extract_category({"items": text}) == category


def _legacy_workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "check list"
    ws.cell(1, 3, "No.")
    rows = [
        ("Constraint Setting", "spacing 0.1mm"),
        ("High Speed", "diff 0.2mm"),
        ("Power Check", "power 0.3mm"),
        ("Keepout", "keepout 0.4mm"),
        ("Test Points", "test point 0.8mm"),
        ("Silkscreen", "silk 0.15mm"),
        ("Solder Mask", "mask 0.1mm"),
        ("Components Check", "component 0.2mm"),
        ("Route from Pad", "route 0.25mm"),
        ("Through Hole", "via 0.3mm"),
    ]
    for idx, (category, item) in enumerate(rows, 1):
        row = idx + 1
        ws.cell(row, 1, category)
        ws.cell(row, 3, idx)
        ws.cell(row, 4, "规定")
        ws.cell(row, 5, item)
        ws.cell(row, 6, "0.2 mm")
        ws.cell(row, 7, "note")
    wb.save(path)
    wb.close()
    return path


def test_legacy_reader_extracts_items_and_every_rule_bucket(tmp_path):
    path = _legacy_workbook(tmp_path / "legacy.xlsx")
    got = read_checklist_excel(str(path))
    assert got["total_items"] == 10
    assert got["total_rules_extracted"] == 10
    for bucket in ("spacing", "high_speed", "power", "board_edge", "test_point",
                   "silkscreen", "solder_mask", "components", "route", "via"):
        assert got["rules"][bucket], bucket
    assert got["rules"]["spacing"]["rule_1"]["source"] == "checklist_1"
    assert got["items"][0]["category"] == "constraint"


def test_legacy_reader_skips_blank_and_invalid_rows(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "check list"
    ws.cell(1, 3, "No.")
    ws.cell(4, 3, 1)
    ws.cell(4, 5, "good 0.1 mm")
    ws.cell(4, 6, "0.1 mm")
    ws.cell(5, 3, "bad")
    ws.cell(5, 5, "bad number")
    ws.cell(6, 3, 2)
    ws.cell(6, 5, None)
    path = tmp_path / "sparse.xlsx"
    wb.save(path)
    wb.close()
    got = read_checklist_excel(str(path))
    assert got["total_items"] == 1
    assert got["items"][0]["no"] == 1


def test_legacy_merge_keeps_defaults_and_only_min_rules():
    defaults = {"spacing": {"rule_1": {"min": 0.2, "unit": "mm"}},
                "custom": {"keep": 1}}
    extracted = {"rules": {
        "spacing": {"rule_1": {"min": 0.1, "unit": "mm"},
                    "rule_2": {"unit": "mm"}},
        "new_bucket": {"x": {"min": 1, "unit": "mm"}},
        "custom": {"other": {"min": 2}},
    }}
    merged = merge_checklist_with_defaults(extracted, defaults)
    assert merged["spacing"]["rule_1"]["min"] == 0.1
    assert "rule_2" not in merged["spacing"]
    assert merged["new_bucket"]["x"]["min"] == 1
    assert merged["custom"]["keep"] == 1
    assert defaults["spacing"]["rule_1"]["min"] == 0.2  # deep copy


# ------------------------------------------------------- modern alias reader
def test_config_candidates_include_external_and_bundled_paths():
    candidates = config_candidates()
    assert len(candidates) >= 2
    assert all(path.replace("\\", "/").endswith("config/checklist_auto_rules.yaml")
               for path in candidates)
    assert os.path.exists(default_config_path())


def test_load_config_reads_overrides_and_rejects_missing_explicit_path(tmp_path):
    path = tmp_path / "rules.yaml"
    path.write_text(
        "template:\n"
        "  sheet_candidates: [Check List]\n"
        "  header_scan_rows: 0\n"
        "  columns:\n"
        "    no: [编号]\n"
        "  required: [no, items]\n"
        "rules:\n"
        "  - id: r1\n",
        encoding="utf-8")
    cfg = load_config(str(path))
    assert cfg["sheet_candidates"] == ["check list"]
    assert cfg["header_scan_rows"] == 15  # invalid 0 falls back to the default
    # YAML resolves the bare key `no` to False, so the documented behaviour is
    # that the alias list lands under the stringified key while `no` keeps the
    # built-in aliases rather than being silently dropped.
    assert cfg["columns"]["false"] == ["编号"]
    assert "no." in cfg["columns"]["no"]
    assert cfg["rules"] == [{"id": "r1"}]
    with pytest.raises(ValueError, match="不存在"):
        load_config(str(tmp_path / "missing.yaml"))


@pytest.mark.parametrize("value,expected", [
    (5, 5), (0, 15), (-2, 15), ("4", 4), ("bad", 15), (None, 15),
])
def test_positive_int_helper(value, expected):
    assert _as_positive_int(value, 15) == expected


def test_detect_sheet_exact_substring_and_fallback():
    workbook = openpyxl.Workbook()
    workbook.active.title = "Summary"
    workbook.create_sheet("My Check List 2026")
    assert detect_sheet(workbook, ["check list"]) == ("My Check List 2026", None)
    workbook.create_sheet("checklist")
    assert detect_sheet(workbook, ["checklist"]) == ("checklist", None)
    workbook.remove(workbook["checklist"])
    workbook.remove(workbook["My Check List 2026"])
    name, warning = detect_sheet(workbook, ["nope"])
    assert name == "Summary" and "未找到常见的工作表名" in warning


@pytest.mark.parametrize("text,aliases,expected", [
    ("编号", ["编号"], 102),
    ("编号 No.", ["编号"], 52),
    ("条目内容 Items", ["条目内容"], 54),
    ("检查结果", ["检查"], 52),
    ("本行检查结果", ["检查"], 12),
    ("", ["检查"], 0),
    ("other", ["检查"], 0),
])
def test_score_header_prefers_exact_then_prefix_then_contains(text, aliases, expected):
    assert _score_header(text, aliases) == expected


def test_map_columns_assigns_one_column_per_logical_field():
    wb = openpyxl.Workbook()
    ws = wb.active
    for col, text in enumerate(["编号", "编号 No.", "条目内容", "检查"], 1):
        ws.cell(1, col, text)
    mapping, headers, score = _map_columns(ws, 1, dict(BUILTIN_COLUMN_ALIASES))
    assert mapping["items"] == 3 and mapping["check"] == 4
    # The exact `编号` header out-scores the `编号 No.` variant, so the exact
    # column wins and each logical field keeps exactly one physical column.
    assert mapping["no"] == 1
    assert headers["items"] == "条目内容"
    assert score > 0
    wb.close()


def test_detect_layout_uses_aliases_on_demo_template(tmp_path):
    path = create_demo_template(str(tmp_path / "demo.xlsx"))
    wb = openpyxl.load_workbook(path, data_only=True)
    try:
        layout = detect_layout(wb["check list"], _cfg())
    finally:
        wb.close()
    assert layout["method"] == "表头识别"
    assert layout["header_row"] == 1
    assert layout["columns"]["items"] == 5
    assert layout["warnings"] == []


def test_detect_layout_falls_back_to_legacy_columns_and_warns():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(1, 1, "unrelated")
    ws.cell(2, 2, "still unrelated")
    layout = detect_layout(ws, _cfg())
    assert layout["method"] == "固定列兜底"
    assert layout["header_row"] == 3
    assert layout["columns"] == LEGACY_COLUMNS
    assert any("表头识别失败" in text for text in layout["warnings"])
    assert any("必需列" in text for text in layout["warnings"])
    wb.close()


@pytest.mark.parametrize("value,expected", [
    (12, 12), (12.9, 12), ("12", 12), ("No.12", 12), ("12.", 12),
    ("-3", -3), (None, None), ("none", None), ("", None),
])
def test_as_int_variants(value, expected):
    assert _as_int(value) == expected


def test_cell_text_handles_blank_integer_float_and_missing_column():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(1, 1, 12.0)
    ws.cell(1, 2, "  text  ")
    assert _cell_text(ws, 1, None) == ""
    assert _cell_text(ws, 1, 1) == "12"
    assert _cell_text(ws, 1, 2) == "text"
    assert _cell_text(ws, 2, 1) == ""
    wb.close()


def test_read_items_fills_merged_categories_and_grade_types():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(1, 1, "类别")
    ws.cell(1, 2, "子类")
    ws.cell(1, 3, "编号")
    ws.cell(1, 4, "级别")
    ws.cell(1, 5, "条目内容")
    rows = [
        ("输入", "资料", 1, "规定", "第一项"),
        (None, None, 2, "推荐", "第二项"),
        (None, "封装", 3, "提示", "第三项"),
        (None, None, 4, "强制", "第四项"),
    ]
    for offset, values in enumerate(rows, start=2):
        for col, value in enumerate(values, 1):
            ws.cell(offset, col, value)
    ws.cell(6, 3, 5)  # number without item text is skipped
    items = read_items(ws, {"header_row": 1,
                            "columns": {"category": 1, "subcategory": 2, "no": 3,
                                        "grade": 4, "items": 5}}, _cfg())
    assert [item["item"] for item in items] == ["第一项", "第二项", "第三项", "第四项"]
    assert [item["category"] for item in items] == ["输入"] * 4
    assert items[1]["subcategory"] == "资料"
    assert items[2]["subcategory"] == "封装"
    assert [item["grade_type"] for item in items] == [
        "mandatory", "recommend", "remind", "mandatory"]
    wb.close()


def test_read_template_reports_demo_items_and_numbers(tmp_path):
    path = create_demo_template(str(tmp_path / "demo.xlsx"))
    got = read_template(path, _cfg())
    assert got["sheet"] == "check list"
    assert got["count"] == 12 and got["numbered"] == 12
    assert got["method"] == "表头识别"
    assert got["warnings"] == []
    assert got["items"][0]["grade_type"] == "mandatory"


def test_read_template_warns_when_no_items(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "check list"
    ws.cell(1, 3, "No.")
    path = tmp_path / "empty.xlsx"
    wb.save(path)
    wb.close()
    got = read_template(str(path), _cfg())
    assert got["count"] == 0
    assert any("没有读到任何检查项" in text for text in got["warnings"])


# ------------------------------------------------------------ rule decisions
def _rules():
    return [{
        "id": "r1", "name": "最小线宽", "all": ["最小线宽"], "any": [], "not": [],
        "category": [], "result": "manual", "judge": {}, "when": {},
        "pass": "", "fail": "", "verify": "", "manual": "请人工确认线宽",
        "missing": "",
    }]


def test_decide_items_matches_rules_and_marks_unmatched_manual():
    template = {"items": [
        {"row": 2, "no": 1, "category": "布线", "item": "最小线宽是否满足",
         "grade_type": "mandatory"},
        {"row": 3, "no": 2, "category": "布线", "item": "过孔排列是否合理",
         "grade_type": "recommend"},
    ]}
    decisions = decide_items(template, {}, load_auto_rules({"rules": _rules()}))
    assert decisions[0]["status"] == MANUAL
    assert decisions[0]["rule_id"] == "r1"
    assert decisions[0]["reason"] == "请人工确认线宽"
    assert decisions[1]["rule_id"] == ""
    assert "规则库未覆盖" in decisions[1]["reason"]
    assert set(decisions[0]) >= {"row", "no", "category", "item", "grade_type",
                                "status", "rule_id", "rule_name", "reason", "evidence"}


def test_decision_stats_counts_each_status_and_unmatched():
    decisions = [
        {"status": PASS, "rule_id": "r1"},
        {"status": MANUAL, "rule_id": ""},
        {"status": "FAIL", "rule_id": "r2"},
        {"status": "VERIFY", "rule_id": "r3"},
        {"status": "N/A", "rule_id": "r4"},
    ]
    stats = _stats(decisions, ["r1", "r2", "r3", "r4"])
    assert stats == {"total": 5, "auto_pass": 1, "auto_fail": 1,
                     "auto_verify": 1, "manual": 1, "na": 1,
                     "unmatched": 1, "rule_matched": 4}


def test_auto_rules_facade_uses_supplied_config():
    rules = load_auto_rules({"rules": _rules()})
    assert rules[0]["id"] == "r1"
    assert rules[0]["all"] == ["最小线宽"]
