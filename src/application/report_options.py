"""Report option helpers that need adapters but must stay outside the UI layer.

The Qt workbench may import ``src.application`` but not ``src.adapters`` (see
``tools/test_layered_architecture.py``).  Build the low-priority picker rows
here so the dialog and the packaged self-check can share one code path.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple


def filter_low_priority(pcb: Dict[str, Any] | None, smt: Dict[str, Any] | None,
                        keep: Any = None) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
    """Apply the presentation-only low-priority filter for Excel/HTML.

    Package diagnostics may call this without importing ``src.adapters`` from
    the Qt layer; the report builders still own the actual filtering.
    """
    from src.adapters.workbench_report import filter_report_priority

    return filter_report_priority(pcb, smt, keep)


def low_priority_key(record: Dict[str, Any]) -> str:
    """Selection key for one low-priority finding, shared by UI and reports."""
    from src.domain.report_priority import report_keep_key

    return report_keep_key(record)


def low_priority_choices(pcb: Dict[str, Any] | None, smt: Dict[str, Any] | None) -> List[Tuple[str, str]]:
    """Return ``[(selection key, display text)]`` for low/Info findings.

    Keys are the values accepted by ``board_meta["report_keep_low_priority"]``;
    text is only for display.  A broken/partial result never blocks the export
    dialog -- it simply has no individually selectable low-priority findings.
    """
    from src.adapters.review_report import review_entries
    from src.domain.report_priority import is_low_priority, report_keep_key

    try:
        entries = [entry for entry in review_entries(pcb, smt) if is_low_priority(entry)]
    except Exception:
        entries = []
    choices: List[Tuple[str, str]] = []
    seen = set()
    for entry in entries:
        key = report_keep_key(entry)
        if key in seen:
            continue
        seen.add(key)
        label = str(entry.get("label") or entry.get("rule") or entry.get("code") or "低优先级问题")
        description = str(entry.get("description") or "")
        text = f"[{entry.get('scope', 'PCB')}] {label}"
        if description:
            text += " — " + description
        count = int(entry.get("count") or 0)
        if count > 1:
            text += f"（{count} 处）"
        choices.append((key, text[:140]))
    return choices
