"""Exhaustive supplier leaf inventory, including tables and composite limits."""


def capability_specs(node, prefix=""):
    if not prefix and isinstance(node, dict) and "inspection_rules" in node:
        # Rule implementation/source metadata is not thousands of additional
        # supplier requirements. Inventory the real capability paths once.
        rows = capability_specs({k: v for k, v in node.items() if k != "inspection_rules"})
        for path, rule in node["inspection_rules"].items():
            units = {s.get("unit", "") for s in rule.get("criteria", [])}
            rows.setdefault(path, dict(value=rule.get("source_value"),
                unit=next(iter(units)) if len(units) == 1 else "", label=rule.get("label", path)))
        return rows
    rows = {}
    if isinstance(node, list):
        for index, value in enumerate(node):
            rows.update(capability_specs(value, prefix+"/"+str(index)))
    elif isinstance(node, dict):
        if "value" in node or "width_mil" in node or "height_mil" in node or "unit" in node or not any(isinstance(v, (dict, list)) for v in node.values()):
            rows[prefix] = node
        else:
            for key, value in node.items():
                path = (prefix+"/"+key).lstrip("/")
                if isinstance(value, (dict, list)):
                    rows.update(capability_specs(value, path))
                else:
                    rows[path] = dict(value=value)
    return rows


FIELD_PATHS = {
    "gerber_silk_width": "silkscreen/min_line_width",
    "gerber_silk_mask": "silkscreen/min_to_solder_mask",
    "gerber_silk_edge": "silkscreen/min_to_outline",
    "gerber_copper_edge": "trace/trace_to_board_edge",
    "design_silk_on_pad": "silkscreen/min_to_solder_mask",
    "design_silk_edge": "silkscreen/min_to_outline",
    "design_copper_edge": "trace/trace_to_board_edge",
    "board_size": "panel/max_working_panel",
    "board_thickness": "lamination/board_thickness",
    "native_pth_wall_spacing": "trace/hole_to_hole_spacing/pth_to_pth",
}


def matching_specs(item, specs):
    explicit = item.get("capability_paths") or ([item["capability_path"]] if item.get("capability_path") else [])
    if explicit:
        return [p for p in explicit if p in specs]
    path = FIELD_PATHS.get(item.get("field"))
    return [path] if path in specs else []
