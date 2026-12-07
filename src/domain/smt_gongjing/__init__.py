"""共进 SMT 专用判定：条件/分档规则，通用单阈值引擎无法表达的部分。

缺数据只记覆盖缺口，绝不输出通过；与通用 smt_objects 已测字段不重复报告。
"""
from src.domain.smt_gongjing.checks import GONGJING_FACTORIES, CHECKS, scan_gongjing_checks

__all__ = ["GONGJING_FACTORIES", "CHECKS", "scan_gongjing_checks"]