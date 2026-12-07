"""Canonical PCB design units and strict numeric inputs (unknown is None)."""
import math

EXTRA_UNITS = {
    "copper_um":"um", "core_thickness_mm":"mm", "material_tg_c":"C", "material_td_c":"C",
    "material_dk":"", "material_df":"", "etch_factor":"ratio", "copper_roughness_um":"um",
    "warpage_percent":"percent", "min_drill_for_ar":"mm", "plug_board_thickness":"mm",
    "silkscreen_char_width":"mm", "silkscreen_char_height":"mm", "test_pad_4wire":"mm",
    "pth_to_blind_spacing":"mm", "blind_to_blind_spacing":"mm", "min_laser_blind":"mm",
    "pth_aspect_ratio":"ratio", "plug_hole_aspect_ratio":"ratio", "blind_via_fill_aspect":"ratio",
    "panel_utilization":"ratio", "chip_pad_symmetry_ratio":"ratio",
    "board_size":"mm", "panel_size":"mm", "coverlay_window":"mm",
    "mark_count":"count", "tooling_hole_count":"count", "bga_pitch":"mm", "bga_pad_annular":"mm",
    "min_routing_width":"mm", "outline_tolerance":"mm", "test_pad_2wire":"mm",
}


def design_unit(field, expected=""):
    from src.domain.pcb_inputs import FIELD_META
    unit=EXTRA_UNITS.get(field, FIELD_META.get(field, {}).get("unit"))
    if unit is None and field.endswith(("_mm", "_um", "_percent")):
        unit=field.rsplit("_",1)[1]
    if unit is None:
        # Non-length typed properties (e.g. enum) retain their declared contract.
        if expected in ("mm", "um", "mil"):
            raise ValueError("设计字段缺明确源单位："+field)
        unit=expected
    return {"个":"count", "层":"count", "%":"percent"}.get(unit,unit)


def validate_design_numbers(design, capability):
    from src.domain.pcb_inputs import DFM_FIELDS
    if not isinstance(design,dict):
        raise ValueError("设计参数必须为对象")
    # Preserve large native immutable observations; copy only the numeric
    # projections we normalize, rather than duplicating whole CAD payloads.
    result=dict(design)
    fields={key for _,key,_,_ in DFM_FIELDS} | set(EXTRA_UNITS)
    units={field:design_unit(field) for field in fields}
    for rule in capability.get("inspection_rules",{}).values():
        for spec in rule.get("criteria",[]):
            field=rule.get("design_fields",{}).get(spec["field"])
            if field and spec["op"]!="enum":
                fields.add(field)
                units[field]=design_unit(field,spec.get("unit",""))
    def numeric(value, field):
        if isinstance(value,bool):raise ValueError(field+"：布尔值不能作为数值")
        try:value=float(value)
        except (TypeError,ValueError,OverflowError):raise ValueError(field+"：需要有效有限数值") from None
        if not math.isfinite(value) or value<0:raise ValueError(field+"：需要非负有限数值")
        unit=units.get(field,design_unit(field))
        if unit=="count":
            if not value.is_integer():raise ValueError(field+"：数量必须为整数")
            return int(value)
        if unit=="percent" and value>100:raise ValueError(field+"：百分比必须为0至100")
        return value
    for field in fields:
        value=result.get(field)
        if value is not None:
            if field in ("board_size","panel_size","coverlay_window") and isinstance(value,(list,tuple)):
                result[field]=[numeric(v,field) for v in value]
            else:result[field]=numeric(value,field)
    for field in ("board_size","panel_size","coverlay_window"):
        value=result.get(field)
        if value is not None:
            if not isinstance(value,(list,tuple)) or len(value)!=2:raise ValueError(field+"：需要二维尺寸")
            result[field]=[numeric(v,field+"_mm") for v in value]
    rows=result.get("stackup") or []
    container=rows if isinstance(rows,dict) else None
    if container is not None:rows=container.get("layers",[])
    if not isinstance(rows,(list,tuple)):raise ValueError("stackup必须为铜层数组")
    if any(not isinstance(row,dict) for row in rows):raise ValueError("stackup必须为铜层记录")
    rows=[dict(row) for row in rows]
    for row in rows:
        if not isinstance(row,dict):raise ValueError("stackup必须为铜层记录")
        for field in ("min_line_width","min_spacing","solder_mask_bridge","pad_to_mask_clearance","pad_to_mask_clearance_min"):
            if row.get(field) is not None:row[field]=numeric(row[field],field)
    if "stackup" in design:
        result["stackup"]=dict(container,layers=rows) if container is not None else rows
    return result
