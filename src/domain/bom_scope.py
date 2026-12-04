"""Classify non-placement BOM materials from explicit type/description only.

Reference prefixes alone are not sufficient evidence to exempt a component.
"""
import re


def nonplacement_reason(row):
    role = str(row.get("object_role") or row.get("component_class") or "").strip().lower()
    roles = {"consumable": "耗材", "solder_paste": "锡膏耗材", "bare_board": "裸PCB物料",
             "document": "图纸/文档", "schematic": "原理图", "assembly_drawing": "装配图纸",
             "assembly": "PCBA总成", "pcba": "PCBA总成"}
    if role in roles:
        return "明确对象类型：" + roles[role]
    text = str(row.get("description") or "").strip()
    if re.match(r"(?i)^PCBA\s*[,，:：]", text):
        return "BOM物料描述明确为PCBA总成：" + text
    if re.match(r"(?i)^(PCB|SCH|SCHEMATIC|ASSY\s*DWG|ASSEMBLY\s*DRAWING)\s*[,，:：]", text):
        return "BOM物料描述明确为裸板/图纸：" + text
    if re.search(r"(?i)\bsolder\s+paste\b|锡膏|焊锡膏", text):
        return "BOM物料描述明确为锡膏耗材：" + text
    return ""
