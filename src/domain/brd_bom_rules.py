"""Pure comparison of BOM rows with an application-validated BRD inventory.

No paths are opened here. Binding the inventory to the current BRD and checking
source changes before/after comparison belong to application.smt_bom.
"""
from collections import defaultdict
from src.domain.bom_scope import nonplacement_reason
from src.domain.bom_association import associate_material, nonplacement_association, association_graph, material_identifier


def object_role(row):
    """Only explicit attributes classify exceptions; never a refdes prefix."""
    role = str(row.get("object_role") or row.get("component_class") or "").strip().lower()
    if role in ("mechanical", "mechanical_part", "机构件", "机械件"):
        return "mechanical"
    if role in ("fiducial", "mark", "定位标记", "基准点") or str(row.get("global_mark", "")).strip().upper() in ("TRUE", "YES", "1", "是"):
        return "fiducial"
    if row.get("dnp") is True and row.get("dnp_explicit") is not False:
        return "dnp"
    return "component"


def _special(row):
    return object_role(row) in ("mechanical", "fiducial")


def compare_brd_bom(bom, native, *, inventory_complete=False, inventory_reason="", input_brd="", brd_sources=()):
    """Compare already validated records; no fallback to other object sources."""
    cad = native.get("components") or []
    cad_records = defaultdict(list)
    for row in cad:
        if row.get("refdes"):
            cad_records[str(row["refdes"]).strip().upper()].append(row)
    duplicates = {ref for ref, rows in cad_records.items() if len(rows) != 1}
    cad_by_ref = {ref: dict(rows[0]) for ref, rows in cad_records.items() if ref not in duplicates}
    properties = defaultdict(list)
    for prop in (native.get("objects") or {}).get("properties", []):
        ref = str(prop.get("refdes", "")).strip().upper()
        properties[ref].append(prop)
        if ref in cad_by_ref:
            old = cad_by_ref[ref]
            for field in ("part_number", "customer_part_number", "manufacturer_part_number", "manufacturer", "value",
                          "footprint", "side", "dnp", "object_role", "component_class"):
                value = prop.get(field)
                if value is None or value == "":
                    continue
                if old.get(field) not in (None, "") and str(value).strip().upper() != str(old[field]).strip().upper():
                    duplicates.add(ref)
                    cad_by_ref.pop(ref)
                    break
                old[field] = value
    bom_by_ref = {row["refdes"].strip().upper(): row for row in bom["rows"] if row.get("refdes")}
    duplicate_bom = {str(ref).upper() for ref in bom.get("stats", {}).get("duplicate_refdes", [])}
    findings, association = [], []
    def finding(rule, reason, ref="", status="review", category="资料完整性"):
        obj = cad_by_ref.get(ref.upper(), {})
        findings.append(dict(rule=rule, label=rule, reason=reason, refdes=ref, status=status, category=category,
            severity="high" if status == "fail" else "medium", side=obj.get("side", ""),
            x_mm=obj.get("x_mm"), y_mm=obj.get("y_mm"), source=bom["input_fingerprints"][0]["path"]))
    if not cad_by_ref:
        finding("BOM/BRD 器件核对", (inventory_reason or "未取得当前.brd器件清单") + "；不采用ODB++或对象JSON代替，BOM仅做自身数据质量检查")
    elif inventory_reason:
        finding("BRD 器件提取完整性", inventory_reason)
    for ref in sorted(duplicates - set(bom_by_ref)):
        finding("BRD 位号重复", "同一位号存在多个BRD对象或冲突属性，未选择或覆盖任何对象", ref)
    for ref, row in bom_by_ref.items():
        obj = cad_by_ref.get(ref)
        errors = []
        field_states = {}
        conflicts = []
        role = object_role(row)
        nonplacement = nonplacement_reason(row)
        if nonplacement:
            association.append(nonplacement_association(row))
            continue
        link = associate_material(row, obj)
        field_states = link["field_states"]
        if row.get("quantity_state") in ("invalid", "conflict"):
            conflicts.append("BOM数量与该行展开位号不一致或数量无效")
        elif row.get("quantity_column_present") and row.get("quantity_state") == "missing":
            errors.append("BOM数量列为空，未核实该行数量")
        if ref in duplicate_bom:
            errors.append("BOM 位号重复，未选择任何一条作为已核实用料")
        if ref in duplicates:
            errors.append("BRD 位号重复或属性冲突，无法选择权威对象")
        elif obj is None:
            if role != "component":
                errors.append("BOM特殊对象未在BRD列出（"+role+"）；需确认装配/机构适用性，不自动判Layout错误")
            elif inventory_complete:
                conflicts.append("BOM 位号未在完整BRD器件清单找到；需核对设计版本或漏放器件")
            else:
                errors.append("BOM 位号未在当前BRD器件清单找到；需核对版本/非贴装对象，缺提取不当作器件不存在")
        else:
            if not inventory_complete:
                errors.append(inventory_reason or "BRD器件清单完整性未确认")
            errors.extend(link["verification_gaps"])
            if _special(row) or _special(obj):
                errors.extend(message+"；特殊对象需核实适用性" for message in link["conflicts"])
            else:
                conflicts.extend(link["conflicts"])
        for error in errors:
            finding("BOM/BRD 待验证", error, ref, "review", "资料完整性")
        for conflict in conflicts:
            finding("BOM/BRD 明确冲突", conflict, ref, "fail", "明确冲突")
        errors += conflicts
        association.append(dict(refdes=row["refdes"], side=(obj or {}).get("side", ""), bom_side=row.get("side", ""), brd_side=(obj or {}).get("side", ""), cad_side=(obj or {}).get("side", ""),
            footprint=(obj or {}).get("footprint", ""), bom_footprint=row.get("footprint", ""), part_number=row.get("part_number"),
            dnp=row.get("dnp") if row.get("dnp_explicit") else None,
            status="conflict" if conflicts or ref in duplicates or ref in duplicate_bom else "review" if errors else "dnp" if row.get("dnp") is True and field_states["dnp"]=="confirmed" else "matched", issues=errors,
            object_role=role, refdes_status="ambiguous" if ref in duplicates or ref in duplicate_bom else "associated" if obj else "missing",
            **{key:deepcopy_rows(value) for key,value in link.items() if key not in ("conflicts", "field_states")},
             field_states=field_states, brd_records=deepcopy_rows(cad_records.get(ref, [])), cad_records=deepcopy_rows(cad_records.get(ref, [])),
             brd_property_records=deepcopy_rows(properties.get(ref, [])),
            sourcing_role=row.get("sourcing_role", ""), manufacturer_part_number=row.get("manufacturer_part_number", ""),
            source_row=row.get("source_row"),sourcing_marker=row.get("sourcing_marker"),sourcing_marker_column=row.get("sourcing_marker_column"),alternatives=row.get("alternatives", [])))
    association.extend(nonplacement_association(row) for row in bom.get("nonplacement_rows", []))
    for ref in sorted(set(cad_by_ref) - set(bom_by_ref)):
        obj=cad_by_ref[ref]
        role = object_role(obj)
        fitted = role == "component" and obj.get("dnp") is False and obj.get("dnp_explicit") is not False
        finding("BRD 位号未列入 BOM", "需核对 DNP/机构件/定位标记，不自动删除器件；分类："+role, ref,
                "fail" if inventory_complete and fitted else "review")
        association.append(dict(refdes=obj["refdes"], side=obj.get("side", ""), footprint=obj.get("footprint", ""),
            part_number=obj.get("part_number", ""), brd_side=obj.get("side", ""), bom_side="", dnp=None, status="brd_only", object_role=role,
            **associate_material({}, obj), issues=["BRD 位号未列入 BOM"]))
    packages = defaultdict(set)
    refs = defaultdict(list)
    for row in bom["rows"]:
        if not _special(row) and not nonplacement_reason(row) and material_identifier(row.get("part_number")) and row.get("footprint"):
            key = material_identifier(row["part_number"])
            packages[key].add(row["footprint"].strip().upper())
            refs[key].append(row["refdes"])
    for key, footprints in packages.items():
        if len(footprints) > 1:
            finding("同料号多封装", key + " 对应多个设计封装名：" + ", ".join(sorted(footprints)) +
                "；名称不同不证明物理不兼容，可能为同器件库的不同模型/别名；需器件库映射或焊盘/引脚证据复核，不自动判冲突", refs[key][0], "review")
    cad_packages=defaultdict(set)
    cad_refs=defaultdict(list)
    for ref,obj in cad_by_ref.items():
        if _special(obj) or _special(bom_by_ref.get(ref, {})) or nonplacement_reason(bom_by_ref.get(ref, {})):
            continue
        pn=material_identifier(obj.get("part_number")) or material_identifier(bom_by_ref.get(ref,{}).get("part_number"))
        if pn and obj.get("footprint"):
            key=pn.strip().upper()
            cad_packages[key].add(obj["footprint"].strip().upper())
            cad_refs[key].append(ref)
    for key,footprints in cad_packages.items():
        if len(footprints)>1:
            finding("BRD 同料号多封装",key+" 在BRD对应多个设计封装名："+", ".join(sorted(footprints))+
                "；仅为名称复核，不证明同库器件不兼容；BOM封装为空时也不自动判冲突",cad_refs[key][0],"review")
    by_footprint=defaultdict(set)
    for row in bom["rows"]:
        if not _special(row) and material_identifier(row.get("part_number")) and row.get("footprint"):
            by_footprint[row["footprint"].strip().upper()].add(material_identifier(row["part_number"]))
    for footprint, numbers in by_footprint.items():
        if len(numbers)>1:
            finding("同封装多料号复核",footprint+" 对应多个料号；可为正常共用封装，不自动判一码一物失败",status="review")
    for warning in bom.get("warnings", []):
        finding("BOM 数据质量", warning)
    for row in bom.get("stats", {}).get("quantity_checks", []):
        if row["status"] in ("conflict", "invalid"):
            finding("BOM 数量与展开位号", f"第{row['source_row']}行：数量 {row['raw_quantity']}，展开位号 {row['expanded_count']} 个", status="fail")
    for ref in sorted(duplicate_bom):
        finding("BOM 位号重复", "同一位号重复用料，需修正；明确主/副替代料不计为重复", ref, "fail")
    applicable_rows = [r for r in association if r.get("placement_applicable", True) and r.get("status") != "brd_only"]
    return dict(path=bom["input_fingerprints"][0]["path"], rows=association, findings=findings,
                 association_graph=association_graph(association,bom["input_fingerprints"][0]["path"]),
                 placement_total=len(applicable_rows), nonplacement_total=sum(r["status"] == "not_applicable" for r in association),
                 refdes_matched=sum(r.get("refdes_status") == "associated" for r in applicable_rows),
                 material_verified=sum(r.get("verification", {}).get("material") == "confirmed" for r in applicable_rows),
                 physical_verified=0, matching_scope="matched仅表示位号及已提供字段无冲突；料号、装配状态和物理兼容性分别记录，不等于制造放行",
                alternate_records=sum(len(r.get("alternatives",[])) for r in association),
                total=len(bom["rows"]), matched=sum(r["status"] == "matched" for r in association),
                  dnp=sum(r["status"] == "dnp" for r in association), brd_total=len(cad_records), cad_total=len(cad_records),
                   inventory_kind="brd_components", inventory_complete=inventory_complete, inventory_reason=inventory_reason,
                   brd_input_fingerprints=brd_sources, input_brd=input_brd,
                   input_brd_sha256=brd_sources[0]["sha256"] if brd_sources else "",
                   inventory_source=(native.get("source") or "BRD器件清单") if cad_records else "BRD器件未取得",
                   duplicate_brd_refdes=sorted(duplicates), duplicate_cad_refdes=sorted(duplicates),
                   duplicate_bom_refdes=sorted(duplicate_bom), duplicate_bom_records=deepcopy_rows(bom.get("stats", {}).get("duplicate_records", [])),
                   quantity_checks=deepcopy_rows(bom.get("stats", {}).get("quantity_checks", [])),
                 source_sha256=bom["input_fingerprints"][0]["sha256"])


def deepcopy_rows(rows):
    from copy import deepcopy
    return deepcopy(rows)
