"""Explicit workbench state: source set, current result, revision counters.

No widget or dialog code lives here. The controller transitions this state and
pages render it; QtWorkbench keeps delegating properties so existing callers
and tests work unchanged. Two separate generations guard two lifecycles:

- ``revision``: result generation. Any input change bumps it; stale analysis
  callbacks are rejected instead of published.
- ``import_generation``: import transaction generation. Import callbacks that
  belong to a superseded selection are dropped, never committed.

Naming follows the qt-only packaging rule: Qt-side modules start with ``qt_``
so ``collect_submodules('src.ui')`` filtering keeps them in frozen builds.
"""
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class Phase(str, Enum):
    EMPTY = "empty"          # 尚未导入任何主来源
    IMPORTING = "importing"  # 正在读取/确认资料
    IMPORTED = "imported"    # 已导入，尚未执行分析
    ANALYZING = "analyzing"  # 分析任务运行中（绿色旋转，不代表通过）
    ANALYZED = "analyzed"    # 本轮结果已接受（流程结束，不代表放行）


@dataclass
class WorkbenchState:
    phase: Phase = Phase.EMPTY
    primary: dict | None = None            # 主来源记录（BRD/ODB/IPC/Gerber）
    supplements: list = field(default_factory=list)
    bom: dict | None = None
    stackup: dict | None = None            # 用户确认的逐层叠构
    options: dict = field(default_factory=dict)  # 工艺/对象配置与联合合同
    brd_settings: dict = field(default_factory=lambda: dict(editor_path="", odb_exporter=""))
    result: dict | None = None             # 当前有效 PCB 结果
    smt_result: dict | None = None
    smt_design: dict = field(default_factory=dict)
    model: dict | None = None              # 当前版图模型
    view_models: list = field(default_factory=list)
    batch_mode: bool = False               # 资料集（多来源）模式
    revision: int = 0
    import_generation: int = 0


def brd_replacement_candidate(primary, paths):
    """Return the new BRD path when the selection would replace another BRD.

    A different BRD never merges with the current board (``plan_inputs``
    rejects the batch). The UI turns this candidate into an explicit replace
    prompt instead of a silent swap; ``None`` means no replacement decision.
    """
    if not primary or primary.get("kind") != "brd" or not paths:
        return None
    current = str(Path(primary["source"]).resolve()).casefold()
    for value in paths:
        if Path(value).suffix.lower() != ".brd":
            continue
        if str(Path(value).resolve()).casefold() != current:
            return value
    return None
