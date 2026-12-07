"""Validate legacy constraint numbers before optional capability checks skip them."""
import math
import re

FIELDS = {
    "physical_constraints": ("width_min", "width_preferred", "width_max"),
    "spacing_constraints": ("line_to_line", "line_to_pin", "line_to_via"),
    "via_constraints": ("drill", "pad"),
    "electrical_constraints": ("min_line_width", "pref_line_width", "max_line_width", "min_gap", "pref_gap",
        "max_gap", "impedance_target", "impedance_tolerance"),
}


def validate_constraint_numbers(constraints):
    """Keep explicit missing values, reject invalid numbers, preserve named W/H rules."""
    if not isinstance(constraints,dict):raise ValueError("约束输入必须为对象")
    def number(value, label):
        if value is None:return None
        if isinstance(value,bool):raise ValueError(label+"：布尔值不能作为数值")
        try:result=float(value)
        except (TypeError,ValueError,OverflowError):raise ValueError(label+"：需要非负有限数值") from None
        if not math.isfinite(result) or result<0:raise ValueError(label+"：需要非负有限数值")
        return result
    result=dict(constraints)
    for collection,fields in FIELDS.items():
        rows=constraints.get(collection,[])
        if not isinstance(rows,(list,tuple)) or any(not isinstance(row,dict) for row in rows):
            raise ValueError(collection+"必须为约束对象数组")
        normalized=[]
        for i,original in enumerate(rows):
            row=dict(original)
            for field in fields:
                if field not in row:continue
                value=row[field]
                # The legacy rules explicitly support symbolic 3W/5H spacing;
                # these are not measured millimetres and must remain symbolic.
                symbolic=collection=="spacing_constraints" and field=="line_to_line" and isinstance(value,str) and re.fullmatch(r"\d+(?:\.\d+)?[WH]",value)
                if not symbolic:row[field]=number(value,f"{collection}[{i}].{field}")
            normalized.append(row)
        if collection in constraints:result[collection]=normalized
    if "board_thickness_mm" in constraints:
        result["board_thickness_mm"]=number(constraints["board_thickness_mm"],"board_thickness_mm")
    def checklist(node, label):
        if not isinstance(node,dict):return node
        return {key:number(value,label+"."+key) if key in ("min","max","preferred") else
            checklist(value,label+"."+key) if isinstance(value,dict) else value for key,value in node.items()}
    if "checklist_rules" in constraints:
        if not isinstance(constraints["checklist_rules"],dict):raise ValueError("checklist_rules必须为对象")
        result["checklist_rules"]=checklist(constraints["checklist_rules"],"checklist_rules")
    return result
