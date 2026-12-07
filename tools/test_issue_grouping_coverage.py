"""R16：重复问题点合并、链接页全坐标/位号、单张问题图片与能力库覆盖台账。"""
from pathlib import Path

import openpyxl
import pytest

from src.application.gerber_analysis import GerberAnalysisRequest, import_gerber, run_gerber_analysis
from src.application.reports import export_report
from src.domain.pcb_issues import group_issues, issue_identity, issue_locations
from tools.test_gerber_standalone import films


def locations():
    rows = []
    for layer in ("copper_L1", "copper_L2", "copper_L3"):
        for index in range(3):
            rows.append(dict(item=f"{layer} 最小线宽", layer=layer, x_mm=1 + index, y_mm=2 + index,
                             refdes=f"R{index}", net="VCC", measured=.05, required=.07, unit="mm",
                             source="Gerber"))
    return rows


def issues():
    return [dict(rule=f"{layer} 最小线宽", code=f"DFM-{index:02d}", category="线路", severity="危险",
                 status="打开", layer=layer, count=1, description="线宽不足", suggestion="增大线宽",
                 required=.07, unit="mm") for index, layer in enumerate(("copper_L1", "copper_L2", "copper_L3"), 1)]


def test_same_problem_across_layers_becomes_one_row_with_all_coordinates():
    grouped = group_issues(issues(), locations())
    assert len(grouped) == 1
    group = grouped[0]
    assert group["duplicates"] == 3
    assert "L1" in group["rule"] or "3 层" in group["rule"]
    assert group["coordinate_count"] == 9 and group["count"] == 9
    assert group["code"] == "DFM-01 等3条"
    assert "已合并 3 条同类问题点" in group["note"]
    assert len(issue_locations(group, locations())) == 9


def test_different_capability_values_are_not_merged_away():
    rows = issues()
    rows[1]["required"] = .12
    grouped = group_issues(rows, locations())
    assert len(grouped) == 2
    assert {round(float(g["required"]), 3) for g in grouped} == {.07, .12}


def test_unjudged_capability_items_get_visible_status_marker():
    rows = [dict(rule="盲孔凹陷", code="DFM-01", category="电镀", severity="低", status="info",
                 layer="", count=1, description="能力项 25um: 程序没有对应设计字段", suggestion="",
                 required=None, unit="", coverage_state="未接入"),
            dict(rule="最小机械钻孔", code="DFM-02", category="钻孔", severity="低", status="info",
                 layer="", count=1, description="缺数据", suggestion="", required=None, unit="mm",
                 coverage_state="缺数据")]
    grouped = group_issues(rows, [])
    assert {row["display_status"] for row in grouped} == {"未接入·未判定", "缺数据·未判定"}
    assert all(not row["coordinate_count"] for row in grouped)


@pytest.fixture(scope="module")
def gerber_result(tmp_path_factory):
    folder = tmp_path_factory.mktemp("films") / "films"
    films(folder)
    info = import_gerber(str(folder))
    return run_gerber_analysis(GerberAnalysisRequest(str(folder), tuple(info["input_fingerprints"]),
                                                     design={"layer_count": 2, "copper_um": 35}))


def test_report_groups_issues_and_lists_coordinates_once(gerber_result, tmp_path):
    report = tmp_path / "R16.xlsx"
    export_report("pcb", str(report), pcb=gerber_result, board_meta={"board_name": "R16"})
    wb = openpyxl.load_workbook(report)
    summary = wb["Issue summary"]
    rows = [r for r in summary.iter_rows(min_row=5, values_only=True) if r and r[0]]
    detail_sheets = [s for s in wb.sheetnames if s.startswith("Issue") and s != "Issue summary"]
    # 提示型（缺数据/未接入）只保留在汇总与能力库覆盖，不再为每条空占一页。
    from src.adapters.pcb_report import _needs_detail_page
    grouped = group_issues(gerber_result["issues"], gerber_result.get("problem_locations", []))
    assert len(detail_sheets) == sum(1 for row in grouped if _needs_detail_page(row))
    assert 0 < len(detail_sheets) < len(rows)
    assert len(rows) < len(gerber_result["issues"])  # 真实数据里确有重复合并
    # 每个问题点最多一张图：图片数不超过“有坐标的问题点”数
    with_points = sum(1 for row in grouped if row["coordinate_count"])
    assert len(summary._images) == with_points
    # 缺数据/未接入行不再占用图片位，而是写明原因
    texts = [str(cell.value or "") for row in summary.iter_rows(min_row=5) for cell in row]
    assert any("没有可截取的实测图形" in text for text in texts)
    detail = wb[detail_sheets[0]]
    joined = "\n".join(str(cell.value or "") for row in detail.iter_rows() for cell in row)
    assert "代表图片" in joined and "Issue summary" in joined
    assert len(detail._images) == 0  # 链接页只列坐标与位号，不重复贴图
    header = [cell.value for cell in detail[8]]
    assert "位号" in header and "X(mm)" in header and "Y(mm)" in header
    wb.close()


def test_capability_coverage_sheet_lists_every_item(gerber_result, tmp_path):
    report = tmp_path / "R16Cov.xlsx"
    export_report("pcb", str(report), pcb=gerber_result, board_meta={"board_name": "R16"})
    wb = openpyxl.load_workbook(report)
    assert "能力库覆盖" in wb.sheetnames
    sheet = wb["能力库覆盖"]
    body = [r for r in sheet.iter_rows(min_row=4, values_only=True) if r and isinstance(r[0], int)]
    coverage = gerber_result["capability_coverage"]
    assert len(body) == coverage["total"] == len(coverage["ledger"])
    states = [row[4] for row in body]
    pending={"缺数据", "部分检查", "已取得数据", "参考值待确认", "证据待复核", "不适用待复核"}
    assert set(states) <= {"已由检查判定", "已判定", "未接入"} | pending
    # 统计与台账必须一致：每个未判定项都能在这里找到“需要什么资料”
    assert sum(s in pending for s in states) == coverage["missing"]
    assert states.count("未接入") == coverage["unmapped"]
    judged = sum(1 for state in states if state in ("已由检查判定", "已判定"))
    assert judged == coverage["judged_total"] == coverage["covered"] + coverage["judged"]
    need = [row[7] for row in body if row[4] in pending | {"未接入"}]
    assert need and all(text for text in need)
    tail = "\n".join(str(cell.value or "") for row in sheet.iter_rows(min_row=sheet.max_row - 1) for cell in row)
    assert "不计入通过项" in tail
    wb.close()


def test_identity_strips_layer_but_keeps_requirement():
    assert issue_identity(dict(rule="L3 最小线宽", unit="mm", required=.07)) == \
           issue_identity(dict(rule="L7 最小线宽", unit="mm", required=.07))
    assert issue_identity(dict(rule="L3 最小线宽", unit="mm", required=.07)) != \
           issue_identity(dict(rule="L3 最小线宽", unit="mm", required=.09))


def test_capability_coverage_markers_and_unjudged_filter():
    """缺数据/未接入必须显示成自己的标识，并能单独筛出来。"""
    import tkinter as tk
    from src.ui.dfm_results import ResultPanel
    from tools.tk_env import tk_unavailable

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        if not tk_unavailable(exc):
            raise
        pytest.skip(f"Tcl/Tk 初始化资源不可用：{exc}")
    root.withdraw()
    try:
        panel = ResultPanel(root)
        panel.pack()
        panel.render_capability({
            "items": [
                dict(item="线宽", field="line_width", category="线路", status="fail", design=.05,
                     capability=.07, unit="mm", message="线宽不足", source="BRD", note=""),
                dict(item="盲孔凹陷", field="", category="电镀", status="info", design=None,
                     capability=.025, unit="", message="程序没有对应设计字段", source="能力库",
                     note="未接入自动判定", coverage_state="未接入"),
                dict(item="最小机械钻孔", field="min_mech_drill", category="钻孔", status="info", design=None,
                     capability=.2, unit="mm", message="缺数据", source="能力库", note="",
                     coverage_state="缺数据"),
            ],
            "capability_coverage": {"total": 3, "covered": 1, "judged": 0, "missing": 1,
                                    "unmapped": 1, "judged_total": 1, "ledger": []},
            "coverage": {"total": 3, "checked": 1, "ratio": .33, "missing_items": []},
            "verdict": "不通过", "error_count": 1, "warning_count": 0,
        })
        markers = [row[0][0] for row in panel._rows]
        assert "缺数据" in markers and "未接入" in markers and "FAIL" in markers
        assert any(row[0][0] == "未判定" and "能力库覆盖" in row[0][3] for row in panel._rows)
        panel.result_filter.set("未判定（缺数据 / 未接入）")
        shown = [panel.tree.item(i, "values")[0] for i in panel.tree.get_children()]
        assert set(shown) == {"缺数据", "未接入"}
        panel.result_filter.set("不符合 / 待复核")
        assert [panel.tree.item(i, "values")[0] for i in panel.tree.get_children()] == ["FAIL"]
        panel.result_filter.set("全部")
        assert len(panel.tree.get_children()) == len(panel._rows)
    finally:
        root.destroy()
