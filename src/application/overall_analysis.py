"""Overall run contracts: one immutable SMT request plus UI-safe combined verdict."""
from copy import deepcopy

from src.application.smt_analysis import analyze_smt_workflow, design_facts
from src.domain.combined_verdict import combined_verdict as _combined_verdict


def combined_summary(pcb, smt):
    """UI 只调用应用层；综合结论仍由领域层唯一口径计算。"""
    return _combined_verdict(pcb or {}, smt or {})


def compute_smt_snapshot(snapshot, design, pcb, progress=None):
    snapshot=deepcopy(snapshot)
    fields=snapshot.pop("fields"); overrides=snapshot.pop("overrides")
    facts=design_facts(design,fields,overrides)
    if progress is not None:
        snapshot["progress"] = progress
    return analyze_smt_workflow(facts=facts,design=design,pcb_result=pcb,**snapshot)


def has_inspection_gaps(pcb=None, smt=None):
    pcb, smt = pcb or {}, smt or {}
    return bool(pcb.get("release_blockers") or pcb.get("gerber_errors") or
        any(r.get("status") != "measured" for r in pcb.get("geometry_coverage", [])) or
        any(r.get("phase") in ("unavailable", "available", "partial") for r in pcb.get("inspection_states", [])) or
        smt.get("object_errors") or smt.get("assembly_errors") or smt.get("manual_review_count") or
        any(r.get("status") in ("missing", "unconfigured", "review") for r in smt.get("items", [])) or
        any(r.get("missing") or r.get("phase") in ("unavailable", "partial") for r in smt.get("assembly_coverage", [])))
