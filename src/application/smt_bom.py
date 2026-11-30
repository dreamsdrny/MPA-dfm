"""BOM is checked against components extracted from the current BRD only."""
from collections import defaultdict
from pathlib import Path

from src.adapters.bom_reader import read_bom
from src.infrastructure.snapshots import capture_sources, verify_sources


def inspect_bom(path):
    sources = capture_sources([path])
    bom = read_bom(path, strict=True)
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
    return native, sources, complete, "" if complete else "BRD器件提取不完整或完整性未确认，不能确认全量位号"


def compare_bom(bom, design, data=None):
    # Kept as a compatibility argument, deliberately NOT used as a component
    # inventory. ODB++/manual geometry must never substitute for the BRD.
    native, brd_sources, inventory_complete, inventory_reason = _brd_inventory(design)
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
            for field in ("part_number", "footprint", "side", "dnp"):
                value = prop.get(field)
                if value is None or value == "":
                    continue
                if old.get(field) not in (None, "") and str(value).strip().upper() != str(old[field]).strip().upper():
                    duplicates.add(ref)
                    cad_by_ref.pop(ref)
                    break
                old[field] = value
    bom_by_ref = {row["refdes"].upper(): row for row in bom["rows"]}
    findings, association = [], []
    def finding(rule, reason, ref="", status="review"):
        obj = cad_by_ref.get(ref.upper(), {})
        findings.append(dict(rule=rule, label=rule, reason=reason, refdes=ref, status=status,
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
        if ref in duplicates:
            errors.append("BRD 位号重复或属性冲突，无法选择权威对象")
        elif obj is None:
            errors.append("BOM 位号未在当前BRD器件清单找到；需核对版本/非贴装对象，缺提取不当作器件不存在")
        else:
            if not inventory_complete:
                errors.append(inventory_reason)
            for field, label in (("footprint", "封装"), ("side", "面别"), ("part_number", "料号")):
                if not row.get(field) or not obj.get(field):
                    field_states[field] = "missing"
                    errors.append(label + "在BOM或BRD缺失，未核实")
                elif str(row[field]).strip().upper() != str(obj[field]).strip().upper():
                    field_states[field] = "conflict"
                    conflicts.append(label + "与 BRD 冲突")
                else:
                    field_states[field] = "confirmed"
            if row.get("dnp_explicit") is not True or type(row.get("dnp")) is not bool:
                errors.append("DNP 未明确，不能默认贴装状态")
                field_states["dnp"] = "missing"
            elif type(obj.get("dnp")) is not bool or obj.get("dnp_explicit") is False:
                errors.append("BRD DNP未明确，未核实贴装状态")
                field_states["dnp"] = "missing"
            elif obj["dnp"] != row["dnp"]:
                conflicts.append("DNP与 BRD 冲突")
                field_states["dnp"] = "conflict"
            else:
                field_states["dnp"] = "confirmed"
        for error in errors:
            finding("BOM/BRD 一致性", error, ref, "review")
        for conflict in conflicts:
            finding("BOM/BRD 一致性", conflict, ref, "fail")
        errors += conflicts
        association.append(dict(refdes=row["refdes"], side=row.get("side", ""), bom_side=row.get("side", ""), brd_side=(obj or {}).get("side", ""), cad_side=(obj or {}).get("side", ""),
            footprint=row.get("footprint"), part_number=row.get("part_number"),
            dnp=row.get("dnp") if row.get("dnp_explicit") else None,
            status="conflict" if conflicts or ref in duplicates else "review" if errors else "dnp" if row.get("dnp") is True else "matched", issues=errors,
             field_states=field_states, brd_records=deepcopy_rows(cad_records.get(ref, [])), cad_records=deepcopy_rows(cad_records.get(ref, [])),
             brd_property_records=deepcopy_rows(properties.get(ref, [])),
            sourcing_role=row.get("sourcing_role", ""), manufacturer_part_number=row.get("manufacturer_part_number", ""),
            source_row=row.get("source_row"),sourcing_marker=row.get("sourcing_marker"),sourcing_marker_column=row.get("sourcing_marker_column"),alternatives=row.get("alternatives", [])))
    for ref in sorted(set(cad_by_ref) - set(bom_by_ref)):
        finding("BRD 位号未列入 BOM", "需核对 DNP/非贴装对象，不自动删除器件", ref)
        obj=cad_by_ref[ref]
        association.append(dict(refdes=obj["refdes"], side=obj.get("side", ""), footprint=obj.get("footprint", ""),
            part_number=obj.get("part_number", ""), brd_side=obj.get("side", ""), bom_side="", dnp=None, status="brd_only", issues=["BRD 位号未列入 BOM"]))
    packages = defaultdict(set)
    refs = defaultdict(list)
    for row in bom["rows"]:
        if row.get("part_number") and row.get("footprint"):
            key = row["part_number"].strip().upper()
            packages[key].add(row["footprint"].strip().upper())
            refs[key].append(row["refdes"])
    for key, footprints in packages.items():
        if len(footprints) > 1:
            finding("同料号多封装", key + " 对应多个封装：" + ", ".join(sorted(footprints)) + "；需核对一码一物", refs[key][0], "fail")
    cad_packages=defaultdict(set)
    cad_refs=defaultdict(list)
    for ref,obj in cad_by_ref.items():
        pn=obj.get("part_number") or bom_by_ref.get(ref,{}).get("part_number")
        if pn and obj.get("footprint"):
            key=pn.strip().upper()
            cad_packages[key].add(obj["footprint"].strip().upper())
            cad_refs[key].append(ref)
    for key,footprints in cad_packages.items():
        if len(footprints)>1:
            finding("BRD 同料号多封装",key+" 在BRD对应多个封装："+", ".join(sorted(footprints))+"；BOM封装为空时仍需检查",cad_refs[key][0],"fail")
    by_footprint=defaultdict(set)
    for row in bom["rows"]:
        if row.get("part_number") and row.get("footprint"):
            by_footprint[row["footprint"].strip().upper()].add(row["part_number"].strip().upper())
    for footprint, numbers in by_footprint.items():
        if len(numbers)>1:
            finding("同封装多料号复核",footprint+" 对应多个料号；可为正常共用封装，不自动判一码一物失败",status="review")
    for warning in bom.get("warnings", []):
        finding("BOM 数据质量", warning)
    verify_sources(brd_sources)
    return dict(path=bom["input_fingerprints"][0]["path"], rows=association, findings=findings,
                alternate_records=sum(len(r.get("alternatives",[])) for r in association),
                total=len(bom["rows"]), matched=sum(r["status"] == "matched" for r in association),
                  dnp=sum(r["status"] == "dnp" for r in association), brd_total=len(cad_records), cad_total=len(cad_records),
                   inventory_kind="brd_components", inventory_complete=inventory_complete, inventory_reason=inventory_reason,
                   brd_input_fingerprints=brd_sources, input_brd=design.get("_input_brd", ""),
                   input_brd_sha256=brd_sources[0]["sha256"] if brd_sources else "",
                   inventory_source=(native.get("source") or "BRD器件清单") if cad_records else "BRD器件未取得",
                  duplicate_brd_refdes=sorted(duplicates), duplicate_cad_refdes=sorted(duplicates),
                 source_sha256=bom["input_fingerprints"][0]["sha256"])


def deepcopy_rows(rows):
    from copy import deepcopy
    return deepcopy(rows)
