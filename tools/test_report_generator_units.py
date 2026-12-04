"""Unit coverage for the legacy Excel/text report writer.

`src.report_generator` is only reached through the legacy CLI, so its empty and
partial-input branches never ran.  The writer is a formatting layer, and the
tests assert exactly that: every documented sheet exists, blank inputs still
produce a readable file, and the text report keeps errors/warnings distinct
from a passing summary.
"""
import openpyxl

from src.report_generator import generate_excel_report, generate_text_report


def _empty_inputs():
    return {}, {}, {}, {}


def test_excel_report_survives_completely_empty_inputs(tmp_path):
    path = tmp_path / "empty.xlsx"
    wrote = generate_excel_report(*_empty_inputs(), str(path))
    assert wrote == str(path)
    wb = openpyxl.load_workbook(path, data_only=True)
    try:
        assert wb.sheetnames == [
            "Summary", "Net Classes", "Physical Constraints", "Spacing Constraints",
            "Electrical Constraints", "DFM Report", "Checklist Rules"]
        summary = wb["Summary"]
        assert summary.cell(3, 1).value == "Board Name"
        assert summary.cell(3, 2).value == "N/A"
        assert summary.cell(6, 2).value == 0          # Total Nets
        assert summary.cell(15, 2).value == "NO"      # DFM Passed
        assert wb["DFM Report"].cell(3, 1).value == "Passed: NO"
    finally:
        wb.close()


def test_excel_report_writes_every_constraint_sheet(tmp_path):
    constraints = {
        "physical_constraints": [
            {"name": "P1", "net_class": "DDR", "width_min": 0.1,
             "width_preferred": 0.12, "width_max": 0.2},
        ],
        "spacing_constraints": [
            {"name": "S1", "net_class": "DDR", "line_to_line": 0.15,
             "line_to_pin": 0.2, "line_to_via": 0.25, "unit": "mm"},
        ],
        "electrical_constraints": [
            {"name": "E1", "net_class": "USB", "protocol": "USB3",
             "is_diff_pair": True, "impedance_target": 90,
             "impedance_tolerance": 10, "min_line_width": 0.1, "min_gap": 0.15},
            {"name": "E2", "is_diff_pair": False, "min_line_width": 0.3},
        ],
        "via_constraints": [{"name": "V1"}],
        "checklist_rules": {
            "spacing": {"rule_1": {"min": 0.1, "unit": "mm", "source": "checklist"}},
            "impedance": {"rule_2": {"impedance": 50, "unit": "ohm"}},
            "value_only": {"rule_3": {"value": 3}},
            "not_a_rule": "skipped",
            "not_a_dict": [1, 2],
        },
    }
    classification = {
        "total_classes": 2, "total_diff_pairs": 1,
        "net_classes": {
            "DDR": {"count": 8, "protocol": "DDR4", "is_diff_pair": False,
                    "is_power": False, "is_gnd": False,
                    "width_rule": "0.1", "spacing_rule": "0.15"},
            "GND": {"count": 3, "is_gnd": True},
        },
    }
    dfm = {"error_count": 1, "warning_count": 2, "passed": True,
           "capability_level": "standard",
           "errors": ["clearance"], "warnings": ["mask sliver", "silk"]}
    board = {"board_name": "demo", "file_size_mb": 1.5,
             "net_count": 11, "layer_count": 4}
    path = tmp_path / "full.xlsx"
    generate_excel_report(constraints, classification, dfm, board, str(path))
    wb = openpyxl.load_workbook(path, data_only=True)
    try:
        summary = wb["Summary"]
        assert summary.cell(3, 2).value == "demo"
        assert summary.cell(5, 2).value == 11
        assert summary.cell(9, 2).value == 1          # Physical Constraints
        assert summary.cell(13, 2).value == 1         # DFM Errors
        assert summary.cell(15, 2).value == "YES"
        assert summary.cell(16, 2).value == "standard"

        assert wb["Net Classes"].cell(2, 1).value == "DDR"
        assert wb["Net Classes"].cell(3, 6).value == "YES"   # GND
        assert wb["Physical Constraints"].cell(2, 3).value == 0.1
        assert wb["Spacing Constraints"].cell(2, 3).value == "0.15"
        assert wb["Electrical Constraints"].cell(2, 6).value == "±10%"
        assert wb["Electrical Constraints"].cell(3, 7).value in (None, "")

        dfm_sheet = wb["DFM Report"]
        assert dfm_sheet.cell(6, 2).value == "clearance"
        assert dfm_sheet.cell(8, 1).value == "WARNINGS"
        assert dfm_sheet.cell(9, 2).value == "mask sliver"

        checklist = wb["Checklist Rules"]
        rows = [[checklist.cell(r, c).value for c in range(1, 6)]
                for r in range(2, checklist.max_row + 1)]
        assert ["spacing", "rule_1", "0.1", "mm", "checklist"] in rows
        assert ["impedance", "rule_2", "50", "ohm", None] in rows
        assert ["value_only", "rule_3", "3", None, None] in rows
        assert all(row[0] != "not_a_rule" for row in rows)
    finally:
        wb.close()


def test_excel_report_creates_missing_parent_directory(tmp_path):
    path = tmp_path / "nested" / "deeper" / "report.xlsx"
    generate_excel_report(*_empty_inputs(), str(path))
    assert path.exists()


def test_text_report_marks_errors_and_warnings(tmp_path):
    constraints = {"physical_constraints": [{}], "via_constraints": [{}, {}]}
    classification = {"total_classes": 2, "total_diff_pairs": 1, "net_classes": {
        "DDR": {"count": 8, "protocol": "DDR4", "is_diff_pair": True},
        "GND": {"count": 3, "is_gnd": True},
        "PWR": {"count": 1, "is_power": True},
    }}
    dfm = {"passed": False, "error_count": 1, "warning_count": 1,
           "errors": ["clearance"], "warnings": ["mask sliver"]}
    board = {"board_name": "demo", "net_count": 12}
    path = tmp_path / "report.txt"
    wrote = generate_text_report(constraints, classification, dfm, board, str(path))
    text = open(wrote, encoding="utf-8").read()
    assert "Board: demo" in text
    assert "Total Nets:       12" in text
    assert "Physical Rules:   1" in text
    assert "Via Rules:        2" in text
    assert "DFM Passed:       NO" in text
    assert "--- DFM Errors ---" in text and "[ERROR] clearance" in text
    assert "--- DFM Warnings ---" in text and "[WARN]  mask sliver" in text
    assert "DDR" in text and "DIFF" in text
    assert "GND" in text and "PWR" in text


def test_text_report_without_problems_has_no_sections(tmp_path):
    path = tmp_path / "clean.txt"
    generate_text_report(*_empty_inputs(), str(path))
    text = open(path, encoding="utf-8").read()
    assert "DFM Passed:       NO" in text
    assert "--- DFM Errors ---" not in text
    assert "--- DFM Warnings ---" not in text
    assert "Report Complete" in text
