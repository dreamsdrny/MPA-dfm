"""可选报告 Sheet 与 Rigid CX（Stack-up）叠构导入的回归用例。"""
import json
from pathlib import Path

import openpyxl
import pytest

from src.domain.report_sheets import OPTIONAL_SHEET_TITLES, excluded_sheets, normalize_selection


def copper():
    return [dict(index=1, name="TOP", copper_um=18, outer=True, source="synthetic BRD"),
            dict(index=2, name="BOTTOM", copper_um=18, outer=True, source="synthetic BRD")]


def materials():
    return [dict(kind="mask", side="TOP", material="GREEN", thickness_um=20, source="synthetic"),
            dict(kind="dielectric", after_layer=1, material="FR4", thickness_um=100, source="synthetic"),
            dict(kind="mask", side="BOTTOM", material="GREEN", thickness_um=20, source="synthetic")]


def rigid_cx_demo():
    path = Path(r"D:\Evan\Stack-up\PCB\release\examples\PCB-Unified-Demo.json")
    if not path.is_file():
        pytest.skip("参考 Stack-up 示例不存在")
    return path


def test_registry_normalizes_unknown_titles_and_computes_exclusions():
    assert normalize_selection(None) is None
    assert normalize_selection(["Main", "Main", "不存在的页"]) == ["Main"]
    assert excluded_sheets(OPTIONAL_SHEET_TITLES) == []
    keep = [t for t in OPTIONAL_SHEET_TITLES if t not in ("Main", "叠构图")]
    excluded = excluded_sheets(keep)
    assert "Main" in excluded and "叠构图" in excluded
    assert "叠构剖面" not in excluded


def test_workbook_sheet_selection_removes_only_requested_titles(tmp_path):
    from src.dfm_engine import analyze_design
    from src.adapters.workbench_report import export_report
    result = analyze_design(dict(layer_count=2, stackup=copper(), material_stackup=materials(),
                                 board_thickness=.16), board_type="rigid")
    target = tmp_path / "selected.xlsx"
    export_report("pcb", str(target), pcb=result,
                  board_meta={"board_name": "selected", "report_sheets": ["问题坐标", "Issue summary"]})
    wb = openpyxl.load_workbook(target)
    assert "Main" not in wb.sheetnames
    assert "叠构剖面" not in wb.sheetnames
    assert "叠构图" not in wb.sheetnames
    assert "问题坐标" in wb.sheetnames
    assert "Issue summary" in wb.sheetnames
    wb.close()


def test_stackup_sheets_follow_cross_section_data(tmp_path):
    from src.dfm_engine import analyze_design
    from src.adapters.pcb_report import build_dfm_workbook
    result = analyze_design(dict(layer_count=2, stackup=copper(), material_stackup=materials(),
                                 board_thickness=.16), board_type="rigid")
    wb = build_dfm_workbook(result)
    assert "叠构剖面" in wb.sheetnames and "叠构图" in wb.sheetnames
    diagram = [row for row in wb["叠构图"].values if row and row[0] not in (None, "")]
    assert any(str(row[2]) == "铜层" for row in diagram if len(row) > 2)
    assert any(str(row[2]) == "介质" for row in diagram if len(row) > 2)
    # Main 目录包含所有保留 Sheet 的链接，方便在长报告中跳转。
    main = wb["Main"]
    links = {cell.hyperlink.target for row in main.iter_rows() for cell in row
             if cell.hyperlink and cell.hyperlink.target}
    assert "#'叠构图'!A1" in links and "#'Issue summary'!A1" in links
    wb.close()


def test_rigid_cx_import_builds_rigid_stackup_and_marks_default_copper():
    from src.application.pcb_inputs import import_stackup
    imported = import_stackup(str(rigid_cx_demo()), "10", "")
    assert imported["count"] == 10
    assert imported["board_type"] == "rigid"
    assert len(imported["rows"]) == 10
    assert imported["source_note"].startswith("Rigid CX")
    # 未在 config.coppers 明确的铜厚来自生成器默认规则，必须标明需确认。
    default_copper = [row for row in imported["rows"]
                      if "默认铜厚规则" in str(row.get("source") or "")]
    assert default_copper
    assert all(row["copper_um"] == row["design_copper_um"] for row in default_copper)
    assert any(row["kind"] == "dielectric" for row in imported["material_stackup"])
    assert any(row["kind"] == "mask" for row in imported["material_stackup"])


def test_rigid_cx_explicit_copper_is_used_as_supplied_value():
    from src.domain.rigid_cross_section import to_stackup_payload
    document = {
        "config": {"layers": 2, "core_count": 0, "symmetric": True, "family1": "S1170G",
                   "target_mm": 0.2, "measure": "SM-SM", "ink": "阻焊", "sm_um": 18,
                   "coppers": [{"layer": "L1", "customer_um": 35, "residual": 80},
                               {"layer": "L2", "customer_um": 35, "residual": 80}]},
        "catalogue": {"S1170G": [{"type": "PP", "code": "1037", "rc": 65, "nominal_mm": 0.1,
                                  "database_ply": 1}]},
    }
    payload = to_stackup_payload(document)
    assert [row["copper_um"] for row in payload["rows"]] == [35, 35]
    assert payload["rows"][0]["source"].startswith("Rigid CX config.coppers")


def test_packaged_report_diagnostic_passes_on_synthetic_rigid_cx(tmp_path):
    from src.application.report_diagnostic import check_packaged_report_sheets
    result = check_packaged_report_sheets(tmp_path / "report.json")
    assert result["valid"] and all(result["checks"].values())
    assert result["customer_board_tested"] is False
    assert "叠构图" in result["full_sheets"] and "叠构图" not in result["selected_sheets"]


def test_rigid_cx_report_creates_both_stackup_sheets():
    from src.application.pcb_inputs import import_stackup
    from src.dfm_engine import analyze_design
    from src.adapters.pcb_report import build_dfm_workbook
    imported = import_stackup(str(rigid_cx_demo()), "10", "")
    result = analyze_design(dict(layer_count=imported["count"], stackup=imported["rows"],
                                 material_stackup=imported["material_stackup"],
                                 board_thickness=imported["board_thickness_mm"]), board_type="rigid")
    wb = build_dfm_workbook(result)
    assert "叠构剖面" in wb.sheetnames and "叠构图" in wb.sheetnames
    assert wb["叠构剖面"]._images and wb["叠构图"]._images
    wb.close()
