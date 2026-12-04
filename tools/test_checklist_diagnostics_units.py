"""Checklist flow, rule bundle, diagnostics and small I/O adapters.

The checklist path is the one a reviewer actually sees: a template is filled in
place and a report is produced.  These tests drive the real writer/report
modules with a two-row template and a five-status decision set, so every status
colour/row branch runs without touching a customer file.
"""
import datetime
import sys
import threading
from pathlib import Path

import openpyxl
import pytest

from src.application import checklist_workflow
from src.infrastructure import diagnostics
from src.application.ipc_net_inventory import attach_ipc_net_inventory
from src.adapters.checklist_report import write_excel_report, write_report, write_text_report
from src.adapters.checklist_writer import (
    auto_fill_checklist,
    fill_checklist,
    generate_checklist_summary,
)
from src.adapters.staged_workbooks import prepare_workbooks
from src.domain.checklist_decisions import MANUAL, NA, VERIFY

PASS = "PASS"
FAIL = "FAIL"
from src.domain.constraint_rules import compute_class_constraints


def _template(path):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Checklist"
    sheet.append(["编号", "类别", "级别", "检查项", "检查", "签核", "原因"])
    sheet.append([1, "布线", "mandatory", "最小线宽", "", "", ""])
    sheet.append([2, "布线", "recommend", "过孔排列", "", "", ""])
    sheet.append([3, "丝印", "mandatory", "丝印压焊盘", "", "", ""])
    sheet.append([4, "装配", "recommend", "器件间距", "", "", ""])
    sheet.append([5, "资料", "mandatory", "叠层信息", "", "", ""])
    workbook.save(path)
    workbook.close()
    return {
        "path": str(path), "sheet": "Checklist", "header_row": 1,
        "columns": {"no": 1, "category": 2, "grade": 3, "item": 4,
                    "check": 5, "approved": 6, "note": 7},
        "column_headers": {"no": "编号", "category": "类别", "grade": "级别",
                           "item": "检查项", "check": "检查",
                           "approved": "签核", "note": "原因"},
        "method": "header", "count": 5, "warnings": ["示例模板"],
    }


def _decisions():
    return [
        {"row": 2, "no": 1, "category": "布线", "grade_type": "mandatory",
         "item": "最小线宽", "status": PASS, "rule_id": "r1", "rule_name": "线宽",
         "reason": "0.15mm >= 0.10mm", "evidence": {}},
        {"row": 3, "no": 2, "category": "布线", "grade_type": "recommend",
         "item": "过孔排列", "status": FAIL, "rule_id": "r2", "rule_name": "过孔",
         "reason": "0.20mm < 0.30mm", "evidence": {}},
        {"row": 4, "no": 3, "category": "丝印", "grade_type": "mandatory",
         "item": "丝印压焊盘", "status": VERIFY, "rule_id": "r3", "rule_name": "丝印",
         "reason": "需 DRC 复核", "evidence": {}},
        {"row": 5, "no": 4, "category": "装配", "grade_type": "recommend",
         "item": "器件间距", "status": MANUAL, "rule_id": "",
         "rule_name": "", "reason": "规则库未覆盖", "evidence": {}},
        {"row": 6, "no": 5, "category": "资料", "grade_type": "mandatory",
         "item": "叠层信息", "status": NA, "rule_id": "r5", "rule_name": "叠层",
         "reason": "单面板无需叠层", "evidence": {}},
    ]


def test_fill_checklist_writes_every_status_and_summary(tmp_path):
    template = _template(tmp_path / "checklist.xlsx")
    out = tmp_path / "filled.xlsx"
    result = fill_checklist(template, {}, str(out), checker_name="QA",
                            rules=[], decisions=_decisions())
    assert result["stats"] == {"total": 5, "auto_pass": 1, "auto_fail": 1,
                               "auto_verify": 1, "manual": 1, "na": 1,
                               "unmatched": 1, "rule_matched": 4}
    workbook = openpyxl.load_workbook(out)
    try:
        sheet = workbook["Checklist"]
        assert [sheet.cell(row, 5).value for row in range(2, 7)] == [
            "PASS", "FAIL", "VERIFY", "MANUAL", "N/A"]
        assert all(sheet.cell(row, 6).value == "QA / " + result["timestamp"]
                   for row in range(2, 7))
        assert "[自动] 0.15mm >= 0.10mm" in sheet.cell(2, 7).value
        assert "[不符合] 0.20mm < 0.30mm" in sheet.cell(3, 7).value
        summary = workbook["summary"]
        assert summary.cell(1, 4).value == (
            "Checklist: 5 项, PASS 1, VERIFY 1, FAIL 1, MANUAL 1, N/A 1")
    finally:
        workbook.close()


def test_auto_fill_legacy_wrapper_reads_template(tmp_path):
    template = _template(tmp_path / "checklist.xlsx")
    out, stats = auto_fill_checklist(
        template["path"], {"net_count": 3}, {"net_classes": {}},
        {"physical_constraints": []}, {"passed": True}, str(tmp_path / "legacy.xlsx"))
    assert Path(out).exists()
    assert stats["total"] == 5
    assert stats["auto_verify"] == 0


def test_checklist_report_writes_overview_and_all_sheets(tmp_path):
    template = _template(tmp_path / "checklist.xlsx")
    result = fill_checklist(template, {}, str(tmp_path / "filled.xlsx"),
                            rules=[], decisions=_decisions())
    xlsx = write_excel_report(result, str(tmp_path / "report.xlsx"),
                              board_meta={"board_name": "DEMO", "factory": "hongban",
                                          "board_type": "rigid", "level": "standard"})
    workbook = openpyxl.load_workbook(xlsx)
    try:
        assert {"概览", "逐项判定", "需人工确认", "不符合",
                "待验证", "模板识别"} <= set(workbook.sheetnames)
        overview = workbook["概览"]
        assert overview["A1"].value == "Checklist 自动填写报告"
        assert overview["A4"].value == "单板名称" and overview["B4"].value == "DEMO"
    finally:
        workbook.close()

    text = write_text_report(result, str(tmp_path / "report.txt"),
                             board_meta={"board_name": "DEMO"})
    body = Path(text).read_text(encoding="utf-8")
    assert "Checklist 自动填写报告" in body
    assert "[FAIL]" in body or "FAIL" in body

    report_xlsx, report_txt = write_report(result, str(tmp_path / "wrapper.xlsx"),
                                           board_meta={"board_name": "DEMO"})
    assert Path(report_xlsx).exists() and Path(report_txt).exists()


def test_checklist_summary_text_lists_counts(tmp_path):
    target = tmp_path / "summary.txt"
    text = generate_checklist_summary(
        {"total": 10, "auto_pass": 4, "auto_fail": 1, "manual": 3, "na": 2},
        str(target))
    body = Path(text).read_text(encoding="utf-8")
    assert "10" in body and "40.0%" in body


def test_workflow_demo_runs_end_to_end(tmp_path):
    result = checklist_workflow.run(demo=True, output_dir=str(tmp_path),
                                    factory="hongban", board_type="rigid")
    assert result["stats"]["total"] > 0
    for key in ("filled", "report_xlsx", "report_txt"):
        assert Path(result["files"][key]).exists(), key
    assert result["board_info"]["net_count"] > 0


def test_constraint_rules_build_physical_spacing_via_and_diff_pair():
    classification = {
        "net_classes": {
            "POWER": {"nets": ["VCC"], "width_rule": "POWER",
                      "spacing_rule": "POWER", "protocol": None},
            "USB3": {"nets": ["USB3_DP", "USB3_DN"], "width_rule": "USB3",
                     "spacing_rule": "USB3", "protocol": "USB3",
                     "is_diff_pair": True},
            "CLK": {"nets": ["CLK"], "width_rule": "CLOCK",
                    "spacing_rule": "CLOCK_3W", "protocol": None,
                    "impedance_target": 50},
        },
        "diff_pairs": [["USB3_DP", "USB3_DN"]],
    }
    rules = {"differential_impedance": {"default": {"impedance": 90,
                                                    "tolerance": 10,
                                                    "unit": "ohm"}}}
    result = compute_class_constraints(classification, rules)
    assert [row["name"] for row in result["physical_constraints"]] == [
        "PHYS_POWER", "PHYS_USB3", "PHYS_CLK"]
    assert result["physical_constraints"][1]["width_min"] == 0.09
    # USB3 has a width rule but no spacing row; the fallback default applies.
    assert result["spacing_constraints"][1]["line_to_line"] == 0.15
    assert result["via_constraints"][0]["pad"] > 0
    electrical = {row["name"]: row for row in result["electrical_constraints"]}
    assert electrical["ELEC_USB3"]["impedance_target"] == 90
    # A single-ended target with no protocol falls back to 50 ohm.
    assert electrical["ELEC_CLK"]["impedance_target"] == 50
    assert result["diff_pairs"] == [["USB3_DP", "USB3_DN"]]


def _ipc356_text():
    def record(net, ref, x, y):
        return ("327" + net.ljust(16) + " " + ref.ljust(6) + "-1".ljust(2)
                + " " * 10 + "A14" + f"X{x:+07d}Y{y:+07d}")

    lines = ["C  IPC-D-356A DEMO", "P  JOB DEMO", "P  UNITS CUST 0",
             "317GND".ljust(19), record("GND", "TP1", 5000, 6000),
             "317VCC".ljust(19), record("VCC", "TP2", 10000, 10000),
             "999"]
    return "\n".join(lines) + "\n"


def test_ipc356_inventory_becomes_an_alternative_source(tmp_path):
    path = tmp_path / "netlist.ipc"
    path.write_text(_ipc356_text(), encoding="ascii")
    result = {"brd_auxiliary_export": {"stages": {"ipc356": {
        "status": "exported", "path": str(path)}}},
        "net_inventory": {"nets": [{"name": "EXISTING"}]}}
    updated = attach_ipc_net_inventory(result)
    alternatives = updated["net_inventory"]["alternatives"]
    assert alternatives[0]["name_source"] == "当前BRD原生 IPC-D-356A 网表"
    assert alternatives[0]["nets"][0]["items"][0]["x_mm"] == pytest.approx(12.7, abs=0.01)
    assert "电气测试点坐标" in alternatives[0]["warnings"][-1]


def test_ipc356_inventory_reports_unreadable_stage(tmp_path):
    result = {"brd_auxiliary_export": {"stages": {"ipc356": {
        "status": "exported", "path": str(tmp_path / "missing.ipc")}}}}
    updated = attach_ipc_net_inventory(result)
    assert "net_inventory" not in updated
    assert any("IPC356网表读取未完成" in item
               for item in updated["release_blockers"])


def test_ipc356_inventory_ignores_non_exported_stage():
    result = {"brd_auxiliary_export": {"stages": {"ipc356": {"status": "missing"}}}}
    assert attach_ipc_net_inventory(result) is result


def test_staged_workbooks_rewrite_only_matching_paths(tmp_path):
    staged = tmp_path / "staged"
    target = tmp_path / "published"
    staged.mkdir()
    target.mkdir()
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet["A1"] = str(staged / "a.xlsx")
    sheet["A2"] = "keep me"
    workbook.save(staged / "one.xlsx")
    workbook.close()

    prepare_workbooks(staged, target)
    result = openpyxl.load_workbook(staged / "one.xlsx")
    try:
        assert result.active["A1"].value == str(target / "a.xlsx")
        assert result.active["A2"].value == "keep me"
    finally:
        result.close()


def test_diagnostics_writes_traceback_below_localappdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = diagnostics.log_path()
    assert path.parent.name == "logs"

    try:
        raise ValueError("boom")
    except ValueError:
        diagnostics.log_exception("unit", sys.exc_info()[0], sys.exc_info()[1],
                                  sys.exc_info()[2])
    body = path.read_text(encoding="utf-8")
    assert "unit" in body and "ValueError: boom" in body
