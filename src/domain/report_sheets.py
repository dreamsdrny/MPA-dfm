"""DFM 报告可选 Sheet 白名单。

报告默认输出下列 Sheet；导出对话框允许逐项取消。这里的标题必须与
``src/adapters/pcb_report.py`` 实际创建的工作表标题完全一致。
"""
from typing import Iterable, List, Optional

# 用户明确要求“可选择不输出”的 Sheet。顺序即对话框中的展示顺序。
OPTIONAL_SHEETS = (
    ("Main", "封面：单板信息、问题汇总与判定依据"),
    ("叠构剖面", "按 Rigid/Flex 截面自动生成的叠层剖面图与分层依据"),
    ("叠构图", "按 Rigid CX 截面生成的叠构表与层序图"),
    ("BRD器件坐标", "BRD 器件位号与坐标"),
    ("问题坐标", "逐项问题的对象级坐标"),
    ("坐标说明与来源", "坐标口径、单位与来源证据"),
    ("原生导出与校验", "Cadence 原生制造导出阶段与校验"),
    ("几何覆盖与缺数据", "Gerber/ODB++ 几何覆盖范围与未完成项"),
    ("逐项能力", "全部能力项比对结果"),
    ("孔工艺实测", "孔到孔、孔到边等实测记录"),
    ("数据来源", "字段来源与置信度"),
    ("能力库覆盖", "能力库逐项覆盖状态"),
    ("器件清单", "BRD 归档器件清单"),
    ("统一检查状态", "各检查项的统一状态"),
    ("制造检查实测", "制造检查实测值"),
    ("几何扫描预算", "几何扫描对象数与耗时"),
    ("逐层线宽与颈宽", "同源逐层宽度量测与见证坐标、算法范围"),
    ("网络连通检查", "逻辑网表与物理铜图连通性、完整性缺口"),
)

OPTIONAL_SHEET_TITLES = tuple(title for title, _label in OPTIONAL_SHEETS)
OPTIONAL_SHEET_LABELS = dict(OPTIONAL_SHEETS)


def normalize_selection(sheets: Optional[Iterable[str]]) -> Optional[List[str]]:
    """Return a de-duplicated, known selection; ``None`` means keep every sheet.

    Unknown titles are ignored so older UI/test snapshots cannot remove a
    sheet that a future report adds.  An empty list is meaningful: the caller
    explicitly deselected every optional sheet.
    """
    if sheets is None:
        return None
    wanted = []
    for title in sheets:
        name = str(title or "")
        if name in OPTIONAL_SHEET_LABELS and name not in wanted:
            wanted.append(name)
    return wanted


def excluded_sheets(selected: Optional[Iterable[str]]) -> Optional[List[str]]:
    """Convert an include-list to the exclusion set used by the workbook builder."""
    selection = normalize_selection(selected)
    if selection is None:
        return None
    return [title for title in OPTIONAL_SHEET_TITLES if title not in selection]
