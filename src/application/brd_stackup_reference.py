"""Hash-bound basic layer/stackup context for explicitly selected BRD sets."""
from copy import deepcopy
from pathlib import Path

from src.domain.stackup_reference import basic_stackup, map_reference
from src.infrastructure.snapshots import capture_sources, verify_sources


def reference_from_result(result):
    native = result.get("native_extraction") or {}
    if not native.get("source_brd_sha256"):
        return None  # no hash-bound extraction: retain gaps, do not invent a donor
    path = result.get("input_brd") or native.get("source_brd")
    if not path or not Path(path).is_file():
        return None
    sources = capture_sources([path])
    digest = sources[0]["sha256"]
    if native.get("source_brd_sha256") != digest or result.get("input_brd_sha256") not in (None, "", digest):
        raise ValueError("层数/stack-up参考与当前BRD哈希不一致")
    design = deepcopy(result.get("analyzed_design") or native.get("updates") or {})
    checked = basic_stackup(design)
    if checked["status"] == "conflict":
        return dict(**checked, source=path, sources=sources)
    if not checked["stackup"]:
        return None
    return dict(layer_count=checked["count"], stackup=checked["stackup"], source=path, sources=sources,
        status=checked["status"], note=checked["note"], reference_only=True)


def apply_reference(design, layout):
    """Do not require coordinate registration for a *reference* layer table."""
    reference = design.pop("_selected_brd_stackup_reference", None)
    if not reference:
        return None
    verify_sources(reference["sources"])
    assessment = map_reference(reference, layout)
    assessment.update(source=reference["source"], sources=deepcopy(reference["sources"]),
        layer_count=reference["layer_count"], reference_only=True)
    if assessment["status"] == "reference" and not design.get("stackup"):
        design.update(stackup=deepcopy(assessment["stackup"]), layer_count=reference["layer_count"],
            copper_um=None, stackup_reference=deepcopy({k: v for k, v in assessment.items() if k != "stackup"}))
        from src.domain.stackup import layer_number
        for film in layout.get("films", []):
            if str(film.get("role", "")).startswith("copper") and not film.get("copper_index"):
                film["copper_index"] = layer_number(film["role"].removeprefix("copper_"), reference["layer_count"])
    elif assessment["status"] == "reference":
        assessment["status"] = "explicit_design"
        assessment["note"] = "保留用户明确stack-up；未用BRD参考覆盖"
    return assessment


def attach_basic_stackup(result, design):
    checked = basic_stackup(design)
    result["brd_stackup_assessment"] = checked
    if checked["status"] == "conflict":
        result.setdefault("release_blockers", []).append(checked["note"])
    result.setdefault("items", []).append(dict(category="BRD层数/叠构", item="层数与stack-up基础核对",
        field="brd_stackup_basic", design=checked["count"], capability=None, unit="层",
        status="warn_limit" if checked["status"] == "conflict" else "info", message=checked["note"],
        source="当前BRD", decision_scope="basic_stackup", full_board_complete=False))
    return result
