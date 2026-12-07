"""BOM material -> placed instance -> CAD model links, without file or geometry I/O.

Refdes association, typed material identity, optional attributes and assembly
verification are independent. A CAD Value is a candidate, never an approved MPN
mapping. CAD package names do not prove physical compatibility.
"""
import math

from src.domain.bom_scope import nonplacement_reason


def text(value):
    value = str(value if value is not None else "").strip()
    return "" if value.upper() in ("?", "???", "N/A", "UNKNOWN") else value


def same(first, second):
    return text(first).upper() == text(second).upper()


def material_identifier(value):
    """An explicit no-IPN marker is not a shared material identity.

    Keep the raw BOM value in records; only identity comparisons/grouping use
    this key. Do not strip punctuation from real part numbers or apply these
    markers to package names, refdes or device descriptions.
    """
    value = text(value)
    marker = "".join(value.upper().split())
    if marker in ("", "N/A", "NA", "NONE", "NULL", "-", "--", "TBD", "TBC",
                  "无", "无料号", "不需要IPN", "无需IPN", "不需要料号", "无需料号",
                  "NOIPN", "IPNNOTREQUIRED", "NOTREQUIRED"):
        return ""
    return value.upper()


def component_location(obj, *, applicable=True):
    if not applicable:
        return dict(x_mm=None, y_mm=None, location_status="无板上位置，不适用")
    if obj and all(type(obj.get(k)) in (int, float) and math.isfinite(obj[k]) for k in ("x_mm", "y_mm")):
        return dict(x_mm=obj["x_mm"], y_mm=obj["y_mm"], location_status="按位号关联器件原点；无需Gerber几何")
    return dict(x_mm=None, y_mm=None, location_status="未取得唯一器件坐标；位号/料号核对无需Gerber")


def associate_material(row, obj=None):
    """Return traceable dimensions; only explicit contradictory fields conflict."""
    obj = obj or {}
    scope = nonplacement_reason(row)
    applicable = not bool(scope)
    states, details, conflicts, gaps = {}, {}, [], []
    for field, label in (("footprint", "封装"), ("side", "面别"),
                         ("part_number", "料号"), ("customer_part_number", "客户料号"),
                         ("manufacturer_part_number", "制造商料号")):
        raw_left = text(row.get(field))
        raw_right = text(obj.get(field) or (obj.get("package") if field == "footprint" else ""))
        is_identity = field in ("part_number", "customer_part_number", "manufacturer_part_number")
        left = material_identifier(raw_left) if is_identity else raw_left
        right = material_identifier(raw_right) if is_identity else raw_right
        # No equality between IPN/CPN and MPN, and no global punctuation stripping.
        state = "not_applicable" if not applicable else "not_provided" if not left else "missing" if not right else "confirmed" if same(left, right) else "conflict"
        states[field] = state
        note = ("不适用" if not applicable else "BOM未提供；保留设计来源值，不视为冲突" if not left else
                "器件清单未提供，尚未验证" if not right else "明确字段一致" if state == "confirmed" else "明确字段不一致")
        if is_identity and raw_left and not left:
            note = "BOM为无料号/不需要IPN占位声明，不能作为物料身份或分组依据"
        details[field] = dict(status=state, bom=raw_left, design=raw_right, note=note)
        if state == "conflict":
            conflicts.append(label + "与器件清单明确字段冲突")
        elif state == "missing" and field in ("footprint", "side"):
            gaps.append("BOM提供" + label + "，但器件清单缺失，尚未验证")
    known_bom = row.get("dnp_explicit") is True and type(row.get("dnp")) is bool
    known_cad = obj.get("dnp_explicit") is not False and type(obj.get("dnp")) is bool
    dnp_state = ("not_applicable" if not applicable else "missing" if not known_bom or not known_cad
                 else "confirmed" if row["dnp"] == obj["dnp"] else "conflict")
    states["dnp"] = dnp_state
    details["dnp"] = dict(status=dnp_state, bom=row.get("dnp") if known_bom else None,
                          design=obj.get("dnp") if known_cad else None,
                          note="未明确装配状态；不默认贴装，也不影响位号关联" if dnp_state == "missing" else dnp_state)
    if dnp_state == "conflict":
        conflicts.append("DNP与器件清单明确字段冲突")
    elif applicable and known_bom and not known_cad:
        gaps.append("BOM已明确DNP，但器件清单未提供装配状态，尚未验证")
    identity_fields = ("part_number", "customer_part_number", "manufacturer_part_number")
    identity = "not_applicable" if not applicable else "conflict" if any(states[k] == "conflict" for k in identity_fields) else "confirmed" if any(states[k] == "confirmed" for k in identity_fields) else "unverified"
    candidate = None
    if applicable and material_identifier(row.get("manufacturer_part_number")) and text(obj.get("value")):
        candidate = dict(bom_mpn=text(row["manufacturer_part_number"]), cad_value=text(obj["value"]),
                         status="text_equal" if same(row["manufacturer_part_number"], obj["value"]) else "unverified",
                         approved=False, note="CAD Value仅作候选，不能代替制造商料号或批准映射")
    package = text(obj.get("footprint") or obj.get("package"))
    model = dict(cad_package=package, source=obj.get("source", ""),
                 status="linked_unverified" if package and applicable else "not_applicable" if not applicable else "unavailable",
                 compatibility="unverified" if applicable else "not_applicable",
                 library_model_id=None, note="仅关联设计封装；尚未接入器件库，不证明焊盘/引脚/尺寸/高度兼容")
    material = dict(part_number=text(row.get("part_number")), customer_part_number=text(row.get("customer_part_number")),
                    manufacturer=text(row.get("manufacturer")), manufacturer_part_number=text(row.get("manufacturer_part_number")),
                    identity_status=identity, value_candidate=candidate, alternatives=row.get("alternatives", []))
    instance = dict(refdes=obj.get("refdes", row.get("refdes", "")), side=obj.get("side", ""),
                    rotation=obj.get("rotation"), source=obj.get("source", ""),
                    **component_location(obj, applicable=applicable))
    verification = dict(material=identity, package_name=states["footprint"], side=states["side"],
                        assembly=dnp_state, physical_model=model["compatibility"])
    notes = [] if not applicable else [label+"："+details[key]["note"] for key,label in
        (("footprint","封装"),("side","面别"),("part_number","料号"),("customer_part_number","客户料号"),("manufacturer_part_number","MPN"))
        if states[key] not in ("confirmed", "conflict") and (key not in identity_fields or details[key]["bom"])]
    if applicable and dnp_state == "missing":
        notes.append(details["dnp"]["note"])
    if applicable:
        notes.append(model["note"])
    return dict(field_states=states, field_details=details, verification=verification,
                material=material, instance=instance, physical_model=model, conflicts=conflicts,
                verification_gaps=gaps, verification_notes=notes, placement_applicable=applicable,
                scope_reason=scope, **component_location(obj, applicable=applicable))


def nonplacement_association(row):
    link = associate_material(row)
    result = dict(row)
    result.update(link)
    result.update(status="not_applicable", refdes=row.get("refdes", ""), issues=[],
                  note=link["scope_reason"]+"；无板上位置，不适用", refdes_status="not_applicable")
    return result


def association_graph(rows, source):
    """Source-scoped typed links; CAD models are explicitly not library models."""
    from src.domain.finding_identity import identity
    materials, instances, models, links = {}, {}, {}, []
    for row in rows:
        material = row.get("material", {})
        keys = [material_identifier(material.get(k)) for k in
                ("part_number", "customer_part_number", "manufacturer_part_number")]
        # A manufacturer alone, or the same placeholder on several objects,
        # cannot collapse different devices into a single material node.
        material_id = identity("material-", [source, keys, text(material.get("manufacturer")),
            None if any(keys) else [row.get("source_row"), row.get("refdes")]])
        materials.setdefault(material_id, dict(material, material_id=material_id))
        instance_id = model_id = None
        if row.get("refdes_status") == "associated":
            instance = row.get("instance", {})
            instance_id = identity("instance-", [source, instance.get("source"), row.get("refdes")])
            instances[instance_id] = dict(instance, instance_id=instance_id)
            model = row.get("physical_model", {})
            if model.get("cad_package"):
                model_id = identity("cad-model-", [source, model.get("source"), model["cad_package"]])
                models.setdefault(model_id, dict(model, model_id=model_id))
        link = dict(material_id=material_id, instance_id=instance_id, cad_model_id=model_id,
                    source_row=row.get("source_row"), refdes=row.get("refdes"),
                    status=row.get("status"), verification=row.get("verification", {}))
        row["association_ids"] = dict(material_id=material_id, instance_id=instance_id, cad_model_id=model_id)
        links.append(link)
    return dict(schema_version=1, materials=list(materials.values()), instances=list(instances.values()),
                cad_models=list(models.values()), links=links, library_models=[],
                scope="位号/物料/设计封装来源关联；不证明物料身份映射、装配状态或物理兼容；未连接PCB_LIB")
