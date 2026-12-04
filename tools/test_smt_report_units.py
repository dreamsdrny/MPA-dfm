"""SMT workbook writer: BOM audit, association and optional-report sheets.

Only sheet contents are asserted.  Issue pictures are disabled so the test does
not depend on a display or image assets.
"""
from openpyxl import Workbook, load_workbook

from src.adapters.smt_report import append_smt_sheets, export_smt_report


def sample_result():
    return {
        "meta": {"factory": "factory", "revision": "R1"},
        "config_path": "cap.yaml",
        "profile_label": "profile",
        "verdict": "通过",
        "coverage": 0.9,
        "risk": "低",
        "conclusion_note": "note",
        "items": [{"id": "1", "label": "line", "scope": "design", "actual": 1,
                   "requirement": 2, "unit": "mm", "margin": 1, "status": "pass",
                   "source": "measure", "reason": "", "advice": "", "note": ""}],
        "source_workbook": {"sheets": [{"name": "Sheet1", "cells": [
            {"coordinate": "A1", "value": 1, "data_type": "n", "cached_value": None,
             "comment": None, "hyperlink": None},
            {"coordinate": "B1", "value": "text", "data_type": "s", "cached_value": None,
             "comment": "c", "hyperlink": "http://x"},
        ]}]},
        "object_findings": [{"id": "O1", "label": "space", "status": "fail",
                             "refdes": "R1", "other_refdes": "R2", "side": "TOP",
                             "x_mm": 1, "y_mm": 2, "actual": 0.1, "requirement": 0.2,
                             "applied_rule": "r", "applied_limit": 0.2, "unit": "mm",
                             "source": "s", "reason": "r", "advice": "a"}],
        "assembly_findings": [{"id": "A1", "label": "tilt", "status": "warn",
                               "refdes": "R1", "other_refdes": "R2", "side": "TOP",
                               "x_mm": 1, "y_mm": 2, "actual": 1, "requirement": 2,
                               "unit": "mm", "source": "s", "reason": "r",
                               "advice": "a", "pin": "1", "other_pin": "2",
                               "measurement_basis": "b", "overlap_area_mm2": 0.1}],
        "object_errors": ["geometry missing"],
        "bom_analysis": {
            "rows": [{"refdes": "R1", "side": "TOP", "footprint": "0402",
                      "part_number": "P1", "dnp": False, "status": "matched",
                      "issues": [], "source_row": 2, "sourcing_marker": "",
                      "sourcing_marker_column": "", "object_role": "chip",
                      "alternatives": [{"part_number": "P2",
                                        "manufacturer_part_number": "M2",
                                        "source_row": 3, "sourcing_marker": "*",
                                        "sourcing_marker_column": "refdes"}]}],
            "path": "bom.csv", "source_sha256": "abc",
            "quantity_checks": [{"source_row": 2, "refdes_text": "R1",
                                 "raw_quantity": "1", "expanded_count": 1,
                                 "status": "ok"}],
            "duplicate_bom_records": [{"source_row": 5, "refdes": "R1", "quantity": 2}],
            "inventory_complete": True, "input_brd": "board.brd",
            "input_brd_sha256": "def",
        },
        "supplement_analysis": {"odb": {"status": "ok", "detail": {"a": 1}}},
        "assembly_coverage": [{"check_key": "k", "label": "l", "phase": "p",
                               "verdict": "v", "checked": 1, "missing": 0,
                               "required_data": "d", "source": "s"}],
        "assembly_errors": ["assembly missing"],
        "inspection_states": [{"check_key": "k", "phase": "p", "verdict": "v"}],
        "source_association": {
            "rows": [{"refdes": "R1", "side": "TOP", "status": "matched",
                      "boundary": "body", "category": "chip", "height_mm": 0.5,
                      "footprint": "0402", "issues": ["none"]}],
            "errors": ["association warning"],
        },
        "assembly_completeness": {"TOP": {"components": True}},
        "baseline_comparison": [{"label": "l", "field": "f", "baseline_limit": 1,
                                 "supplier_limit": 2, "unit": "mm", "status": "pass",
                                 "reason": "r"}],
        "baseline_result": {"items": [{"id": "1", "label": "l", "actual": 1,
                                       "requirement": 2, "unit": "mm", "status": "pass",
                                       "source": "s", "reason": "r"}]},
        "manual_requirements": [{"id": "1", "category": "c", "process": "p",
                                 "item": "i", "spec": "s", "supplier_value": "v",
                                 "equipment": "e", "inspection": "i",
                                 "design_guidance": "g", "reference": "r"}],
        "baseline_config": {"meta": {"revision": "B"}, "path": "baseline.yaml"},
        "baseline_verdict": "通过",
        "inspection_mode": "mode",
        "manual_review_count": 0,
    }


def test_append_smt_sheets_covers_bom_and_optional_sheets(tmp_path):
    wb = Workbook()
    wb.remove(wb.active)
    result = sample_result()
    append_smt_sheets(wb, result, pictures=False)
    try:
        names = wb.sheetnames
        assert "采集表原文" in names and "概览" in names
        assert "逐项比较" in names and "对象问题" in names
        assert "BOM核对" in names and "BOM数量与重复" in names
        assert "BOM主副料" in names and "ODB_STP协同核对" in names
        assert "装配补充检查" in names and "统一检查状态" in names
        assert "资料关联" in names and "内部基线对比" in names
        assert "内部基线检测" in names and "工艺条件评审" in names

        assert wb["概览"]["A2"].value == "厂商"
        assert wb["BOM核对"].max_row == 2
        assert wb["BOM核对"]["I2"].value == "abc"
        assert wb["BOM数量与重复"].max_row == 3
        assert wb["BOM主副料"].max_row == 3
        assert wb["资料关联"].max_row == 4
        assert wb["ODB_STP协同核对"].max_row == 3
        assert wb["装配补充检查"].max_row == 3
        assert wb["内部基线对比"]["F2"].value == "通过"
    finally:
        wb.close()


def test_export_smt_report_writes_xlsx_and_json(tmp_path):
    result = sample_result()
    result.pop("source_workbook")  # also exercise the no-source-workbook path
    target = tmp_path / "smt.xlsx"
    export_smt_report(result, str(target))
    assert target.exists()
    json_path = target.with_suffix(".json")
    assert json_path.exists() and "verdict" in json_path.read_text(encoding="utf-8")
    book = load_workbook(target)
    try:
        assert "概览" in book.sheetnames
    finally:
        book.close()
