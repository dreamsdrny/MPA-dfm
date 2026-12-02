"""Report content selection for reviewer-focused output.

This is presentation-only.  Selecting or hiding a section never changes the
analysis verdict, severity of a finding, coverage or release decision.

Defaults match the requested slim review: Issue summary, its per-issue detail
pages and IPC terminal comparison.  The legacy ``Info`` sheet is no longer
written by any workbook builder.  Low-priority findings are opt-in, so a
default export does not pad the issue queue with informational notices.
"""
from typing import Any, Dict, Optional

# (key, label, default enabled)
CONTENT_OPTIONS = (
    ("issue_summary", "Issue summary 汇总", True),
    ("issue_details", "对应问题明细（Issue 页 / 定位图）", True),
    ("ipc_terminal", "IPC 端子核对", True),
    ("problem_locations", "问题坐标（逐点）", False),
    ("scope_gaps", "检查范围与缺口", False),
    ("manufacturing_bom", "制造 BOM 核对", False),
    ("placement", "器件坐标核对", False),
    ("material_ledger", "PCB 资料清单", False),
    ("low_priority", "低优先级问题点（低 / Info）", False),
)

DEFAULT_CONTENT = {key: default for key, _label, default in CONTENT_OPTIONS}
CONTENT_LABELS = {key: label for key, label, _default in CONTENT_OPTIONS}


def full_content() -> Dict[str, bool]:
    """Every section enabled: legacy API/script behaviour when nothing is passed."""
    return {key: True for key, _label, _default in CONTENT_OPTIONS}


def normalize_content(value: Optional[Any], *, default: Optional[Dict[str, bool]] = None) -> Dict[str, bool]:
    """Return a complete option map; unknown keys are ignored.

    ``None`` keeps every section by default, so existing API/script callers
    that never pass ``report_content`` still receive the full audit workbook
    (mirroring the ``report_layout`` rule where an omitted layout stays
    ``engineering``).  The review layouts pass ``default=DEFAULT_CONTENT``
    because a concise/detailed review is slim unless the caller says more.
    The Qt dialog always passes ``DEFAULT_CONTENT`` explicitly.  A partial
    dict fills the remaining keys from ``DEFAULT_CONTENT``.
    """
    if value is None:
        return dict(default) if default is not None else full_content()
    content = dict(DEFAULT_CONTENT)
    if isinstance(value, dict):
        for key in content:
            if key in value:
                content[key] = bool(value[key])
    return content


def describe_content(content: Optional[Any]) -> str:
    """Human-readable selection, including the explicit low-priority note."""
    selected = normalize_content(content)
    parts = [CONTENT_LABELS[key] for key, _label, _default in CONTENT_OPTIONS
             if key != "low_priority" and selected.get(key)]
    if not selected.get("low_priority"):
        parts.append("不输出低优先级问题")
    return "；".join(parts) or "仅报告封面"
