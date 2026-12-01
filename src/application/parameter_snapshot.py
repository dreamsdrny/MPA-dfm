"""Analysis-to-form projection. Display observations never become next-run inputs."""
from copy import deepcopy
from math import isfinite

from src.domain.pcb_inputs import DFM_FIELDS, FIELD_META

ALIASES = {
    "line_width": "min_line_width", "line_spacing": "min_spacing",
    "gerber_trace_width": "min_line_width", "gerber_silk_width": "silkscreen_width",
    "gerber_silk_mask": "silkscreen_to_mask", "gerber_silk_edge": "silkscreen_to_outline",
    "gerber_mask_bridge": "solder_mask_bridge", "gerber_npth_edge": "npth_to_edge",
    "gerber_copper_spacing": "min_spacing", "gerber_copper_width": "min_line_width",
}


def _number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value) and value >= 0


def build_parameter_snapshot(result, design=None):
    """Every form field receives a value OR an explicit absence reason.

    Only measurement/evidence records supply observations, never capability
    limits or the absence of findings. Multiple scopes remain visible.
    """
    design = result.get("analyzed_design", design or {})
    fields = {}
    sources = design.get("_sources", {})
    reasons = {row.get("check_key"): row.get("required_data") or row.get("note")
               for row in result.get("inspection_evidence", []) if row.get("required_data") or row.get("note")}
    for _, key, _, _ in DFM_FIELDS:
        value = design.get(key)
        if key in ("board_size_x", "board_size_y", "panel_size_x", "panel_size_y"):
            pair = design.get("board_size" if key.startswith("board_") else "panel_size")
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                value = pair[0 if key.endswith("_x") else 1]
        fields[key] = dict(value=value if _number(value) else None, unit=FIELD_META.get(key, {}).get("unit", ""), basis="design",
                           source=sources.get(key, {}).get("source") or ("当前分析输入" if _number(value) else ""),
                           scope="设计资料（不等于制造实测）", complete=False,
                           reason="设计/确认值，非生产实测" if _number(value) else reasons.get(key) or "本轮未取得明确资料；不使用默认值", observations=[])
    # These collections include both compliant and failing observations. They
    # can still be candidate/budget-limited scans, never global extrema proof.
    records = list(result.get("manufacturing_measurements", []))
    records += list(result.get("observed_measurements", []))
    # Findings are explicit witnesses too, but only candidate/local values.
    for row in result.get("items", []):
        field = row.get("field")
        key = ALIASES.get(field, field)
        if key in fields and row.get("source") in ("Gerber", "ODB++", "NC Drill") and _number(row.get("design")):
            records.append(dict(check_key=key, measured=row["design"], source=row.get("source_detail") or row["source"],
                                scope=row.get("layer", "本轮已列问题对象"), note="问题位置候选值，非全板极值"))
    records += [r for r in result.get("inspection_evidence", []) if r.get("measured") is not None]
    objects = (result.get("native_extraction") or {}).get("objects") or {}
    for trace in objects.get("traces", []):
        if _number(trace.get("width_mm")) and trace["width_mm"] > 0:
            records.append(dict(check_key="min_line_width", measured=trace["width_mm"],
                                source=trace.get("source", "BRD 原生走线"), scope=trace.get("layer", "")))
    for row in records:
        key = ALIASES.get(row.get("check_key"), row.get("check_key"))
        if key not in fields:
            continue
        value = row.get("measured")
        if not _number(value):
            continue
        fields[key]["observations"].append(dict(value=value, source=row.get("source", ""),
            scope=row.get("scope") or row.get("layer", ""), note=row.get("note", "")))
    for key, entry in fields.items():
        observations = entry["observations"]
        if observations:
            # Retain the design constraint alongside the displayed observation.
            entry["design_value"] = entry["value"]
            entry["design_source"] = entry["source"]
            value = (max if key == "max_mech_drill" else min)(r["value"] for r in observations)
            entry.update(value=value, basis="geometry", source="；".join(dict.fromkeys(r["source"] for r in observations if r["source"])),
                         scope=" / ".join(dict.fromkeys(r["scope"] for r in observations if r["scope"])) or "本轮已列对象",
                         reason="局部/候选量测，不代表全板极值或成品实测")
    native = result.get("native_extraction", {})
    updates = native.get("updates", {})
    for key in ("layer_count", "comp_count", "board_thickness"):
        if _number(updates.get(key)):
            fields[key].update(value=updates[key], basis="design", source="当前 BRD 原生提取", reason="")
    outline = objects.get("board_outline") or []
    dimensions = result.get("observed_board_size")
    if outline and (objects.get("complete") or {}).get("board_outline"):
        dimensions = [max(p[i] for p in outline)-min(p[i] for p in outline) for i in (0, 1)]
    if dimensions and len(dimensions) == 2:
        for key, value in zip(("board_size_x", "board_size_y"), dimensions):
            if _number(value) and fields[key]["value"] is None:
                fields[key].update(value=value, basis="geometry", source="本轮已解析闭合板框", reason="板框包络尺寸，非生产实测")
    count = result.get("observed_layer_count")
    if _number(count) and fields["layer_count"]["value"] is None:
        fields["layer_count"].update(value=count, source="本轮实际解析铜层（不含未提供层）", reason="")
    special = {}
    for kind, key in (("mask", "solder_mask_ink_um"),):
        rows = [r for r in design.get("material_stackup", []) if r.get("kind") == kind and _number(r.get("thickness_um"))]
        if rows and fields[key]["value"] is None:
            values = {r["thickness_um"] for r in rows}
            if len(values) == 1:
                fields[key].update(value=rows[0]["thickness_um"], source="；".join(dict.fromkeys(r.get("source", "") for r in rows)),
                                   reason="明确叠构中的标称/设计厚度，非成品实测")
    for key in ("copper_um", "surface_finish", "polarity_marked", "panelized"):
        special[key] = dict(value=deepcopy(design.get(key)), source=sources.get(key, {}).get("source", ""),
                            reason="未获取明确资料" if design.get(key) is None else "设计/确认资料，非生产实测")
    return dict(fields=fields, special=special, board_name=design.get("board_name", ""),
                source_brd_sha256=result.get("input_brd_sha256", ""))


def attach_parameter_snapshot(result, design=None):
    result["parameter_snapshot"] = build_parameter_snapshot(result, design)
    return result
