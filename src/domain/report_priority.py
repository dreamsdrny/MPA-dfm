"""Per-item low-priority selection for report presentation.

The report builders historically had one switch: hide every low-priority
finding or show every one.  Reviewers also need the middle ground -- hide the
noisy Info/low queue but keep a few findings they explicitly selected.  The
selection is presentation-only: it never changes a verdict, severity, coverage
or release decision.

Selection keys are stable across the raw analysis rows and the grouped review
entries because both sides derive them from :func:`pcb_issues.issue_identity`.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, Set

LOW_PRIORITY_SEVERITIES = frozenset({"低", "low", "LOW", "info", "Info", "INFO"})


def is_low_priority(record: Dict[str, Any]) -> bool:
    """True for a low/Info severity row (the existing review-report rule)."""
    return str(record.get("severity") or "") in LOW_PRIORITY_SEVERITIES


def report_keep_key(record: Dict[str, Any]) -> str:
    """Stable, JSON-safe identity used to carry one finding into the report."""
    scope = str(record.get("scope") or "PCB").upper()
    if scope == "SMT":
        token = (record.get("field") or record.get("rule") or record.get("id")
                 or record.get("code") or record.get("label") or "")
        identity = ["SMT", str(token)]
    else:
        from src.domain.pcb_issues import issue_identity
        raw = record.get("identity")
        identity = ["PCB", *(raw if raw else issue_identity(record))]
    return json.dumps([str(part) for part in identity], ensure_ascii=False)


def keep_keys(value: Any) -> Set[str]:
    """Normalize a board-meta value (list/string/None) into a key set."""
    if not value:
        return set()
    if isinstance(value, str):
        return {value}
    if isinstance(value, (list, tuple, set, frozenset)):
        return {str(item) for item in value if item}
    return set()


def keep_key_list(records: Iterable[Dict[str, Any]]) -> list[str]:
    """Unique keys in input order (stable for UI round-trips and tests)."""
    return list(dict.fromkeys(report_keep_key(record) for record in records))
