"""BOM use case: read input, bind native BRD inventory, compare, reverify.

Public entry points stay compatible with PCB/SMT workflows and old callers.
Field matching and consistency rules live in domain.brd_bom_rules.
"""
from pathlib import Path

from src.adapters.bom_reader import read_bom
from src.domain.brd_bom_rules import compare_brd_bom, deepcopy_rows  # noqa: F401 compatibility
from src.infrastructure.snapshots import capture_sources, verify_sources


def inspect_bom(path):
    sources = capture_sources([path])
    # Audit preserves duplicate/quantity defects as reportable evidence; safety
    # budgets and malformed containers remain hard read failures.
    bom = read_bom(path, strict="audit")
    verify_sources(sources)
    return dict(bom, input_fingerprints=sources)


def _brd_inventory(design):
    """Accept only a hash-bound native inventory of the selected, unchanged BRD.

    The legacy reader's capped _components and all manufacturing object lists
    are deliberately excluded. Overall extraction status may be partial while
    the SYMBOL inventory is complete, so completeness has its own flag.
    """
    native = design.get("_native_payload") or {}
    path = design.get("_input_brd")
    if not isinstance(native, dict) or not path or Path(path).suffix.lower() != ".brd" or not Path(path).is_file():
        return {}, [], False, "未取得绑定当前.brd的原生器件清单"
    try:
        sources = capture_sources([path])
    except (OSError, ValueError):
        return {}, [], False, "当前.brd不可读取，不能核实器件提取来源"
    digest = sources[0]["sha256"]
    if (native.get("source_brd_sha256") != digest or
            design.get("_brd_sha256") not in (None, "", digest)):
        return {}, sources, False, "器件提取SHA-256与当前.brd不一致，请重新提取"
    if native.get("source_brd") and Path(native["source_brd"]).resolve() != Path(path).resolve():
        return {}, sources, False, "器件提取路径不是本次选择的.brd，请重新提取"
    if not isinstance(native.get("components"), list) or any(not isinstance(r, dict) for r in native["components"]):
        return {}, sources, False, "BRD原生器件清单格式无效"
    complete = native.get("components_complete") is True
    if isinstance(native.get("component_inventory"),list):
        if any(not isinstance(r,dict) for r in native["component_inventory"]):
            return {},sources,False,"BRD原生完整位号清单格式无效"
        native=dict(native,components=native["component_inventory"])
    return native, sources, complete, "" if complete else "BRD器件提取不完整或完整性未确认，不能确认全量位号"


def compare_bom(bom, design, data=None):
    # data is retained for callers but never supplies BRD component identities.
    native, sources, complete, reason = _brd_inventory(design)
    result = compare_brd_bom(bom, native, inventory_complete=complete,
                             inventory_reason=reason, input_brd=design.get("_input_brd", ""), brd_sources=sources)
    verify_sources(sources)
    return result
