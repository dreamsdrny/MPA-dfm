"""PCB form contracts, metadata and confirmed stackup import use cases."""
import json
from math import isfinite
from copy import deepcopy

from src.adapters.pcb_configuration import list_levels
from src.domain.stackup import copper_layers, layer_count
from src.domain.stackup_visual import build_visual as stackup_visual, layer_label, material_layers
from src.domain.stackup_visual import KINDS as STACKUP_KINDS
from src.domain.pcb_rules import normalize_copper_um, normalize_level
from src.domain.pcb_inputs import (BRD_COMPONENT_CAP, BRD_FIELDS, CATEGORY_HINTS, DFM_FIELDS,
                           FIELD_META, brd_design_values, brd_dfm_fields, brd_extra_values,
                           surface_finish_choices)
from src.infrastructure.resources import read_bounded
from src.infrastructure.snapshots import capture_sources, verify_sources

__all__ = ["BRD_COMPONENT_CAP", "BRD_FIELDS", "CATEGORY_HINTS", "DFM_FIELDS", "FIELD_META",
           "brd_design_values", "brd_dfm_fields", "brd_extra_values", "copper_layers",
           "layer_label", "list_levels", "normalize_copper_um", "normalize_level", "STACKUP_KINDS",
           "stackup_visual",
           "surface_finish_choices"]


def import_stackup(path, current_count, copper_um):
    sources = capture_sources([path])
    doc = json.loads(read_bounded(path, 4 * 1024 * 1024).decode("utf-8-sig"))
    if not isinstance(doc, dict):
        raise ValueError("JSON 需包含 layer_count 和 stackup 铜层表")
    from src.domain.rigid_cross_section import extract_document, to_stackup_payload
    rigid = extract_document(doc)
    rigid_warnings = []
    if rigid is not None and not doc.get("stackup"):
        payload = to_stackup_payload(rigid)
        rigid_warnings = list(payload.get("warnings") or [])
        doc = dict(doc, stackup=payload["rows"], material_stackup=payload["material_stackup"],
                   layer_count=payload["layer_count"], board_type="rigid",
                   board_thickness_mm=payload["board_thickness_mm"],
                   source_note=payload["source_note"])
    if not doc.get("stackup"):
        raise ValueError("JSON 需包含 layer_count 和 stackup 铜层表，或 Rigid CX 的 config + catalogue")
    declared_count=layer_count(doc.get("layer_count"))
    current_count=layer_count(current_count)
    count = declared_count or current_count
    if current_count and count and current_count != count:
        raise ValueError("叠构层数与当前 BRD 不一致，请确认板版本")
    blank=copper_um is None or isinstance(copper_um,str) and not copper_um.strip()
    rows = copper_layers(dict(doc, layer_count=count), None if blank else normalize_copper_um(copper_um))
    if not rows:
        raise ValueError("未读到铜层")
    verify_sources(sources)
    materials = material_layers(doc.get("material_stackup"), len(rows))
    board_type = doc.get("board_type")
    if board_type is not None and board_type not in ("rigid", "flex"):
        raise ValueError("叠构board_type必须为rigid或flex")
    thickness = doc.get("board_thickness_mm", doc.get("board_thickness"))
    if thickness is not None:
        if isinstance(thickness, bool) or not isinstance(thickness, (int, float)) or not isfinite(thickness) or thickness <= 0:
            raise ValueError("叠构板厚必须为正有限毫米数")
        if doc.get("board_thickness") is not None and doc.get("board_thickness_mm") is not None and doc["board_thickness"] != thickness:
            raise ValueError("叠构board_thickness与board_thickness_mm冲突")
    verify_sources(sources)
    return {"rows": deepcopy(rows), "count": len(rows),
            "material_stackup": materials, "board_type": board_type,
            "board_thickness_mm": thickness,
            "source_note": doc.get("source_note") or "板厂确认叠构 JSON导入",
            "warnings": rigid_warnings,
            "input_fingerprints": sources}
