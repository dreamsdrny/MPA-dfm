"""Rigid CX（Stack-up 工程 ``rigid`` 段）转换。

参考 ``D:\\Evan\\Stack-up\\PCB\\native\\python\\pcb_model.py`` 的生成规则：
Config 给出层数/CORE/材料系列，catalogue 给出 CORE/PP 材料明细，生成
S/M → L1 → PP/CORE → L2 … → S/M 的物理层序。

这里只做“把已给的 Rigid 配置转换为 DFM 叠构输入”，不执行 Excel 宏，
也不把生成值当作实测成品。生成行会标注 ``Rigid CX`` 来源；调用方仍须
按未知/未确认字段显示“未获取/待确认”。
"""
from __future__ import annotations

import copy
import math
import re
from typing import Any, Dict, List, Optional


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _number(value: Any, optional: bool = False) -> Optional[float]:
    if optional and _text(value) in ("", "NA", "None", "null"):
        return None
    try:
        number = float(str(value).replace("%", "").replace("％", ""))
    except (TypeError, ValueError):
        raise ValueError(f"无效数字：{value}") from None
    if not math.isfinite(number):
        raise ValueError(f"数值必须有限：{value}")
    return number


def _flag(value: Any, default: bool = False) -> bool:
    text = _text(value)
    if text == "":
        return default
    return text.upper() in ("TRUE", "YES", "1", "是")


def _parse_pairs(value: Any, count: int) -> List[tuple]:
    text = _text(value)
    if text.upper() in ("", "NA"):
        return []
    out = []
    for token in re.split(r"[;,，；\s]+", text):
        if not token:
            continue
        match = re.fullmatch(r"L?(\d+)[-/]L?(\d+)", token, re.I)
        if not match:
            raise ValueError("层对格式错误：" + token + "；应为L1-L2，用逗号分隔")
        a, b = map(int, match.groups())
        if a == b or not (1 <= a <= count and 1 <= b <= count):
            raise ValueError("层对越界或相同：" + token)
        if (a, b) in out:
            raise ValueError("层对重复：" + token)
        out.append((a, b))
    return out


def _core_positions(count: int, core_count: int, manual: str = "", symmetric: bool = True) -> List[int]:
    if manual.strip():
        pairs = _parse_pairs(manual, count)
        if any(abs(a - b) != 1 for a, b in pairs):
            raise ValueError("CORE位置只能指定相邻层，例如L3-L4")
        positions = sorted({min(a, b) for a, b in pairs})
        if len(positions) != len(pairs):
            raise ValueError("CORE层对存在正反重复")
        if len(positions) != core_count:
            raise ValueError("手动CORE层对数量与CORE数量不一致")
        return positions
    if not 0 <= core_count <= count - 1:
        raise ValueError("CORE数量须在0至层间数量内")
    if core_count == 1 and symmetric:
        return [math.ceil(count / 2)] if count > 1 else []
    positions = [math.floor(count / (core_count + 1) * i + 0.5) for i in range(1, core_count + 1)]
    return sorted({position for position in positions if 0 < position < count})


def _match_material(records: List[dict], kind: str, code: Any, rc: Any):
    candidates = [row for row in records if row["type"] == kind and row["code"] == _text(code)]
    if not candidates:
        raise ValueError(f"材料库无 {kind} / {_text(code)} 规格")
    requested = _number(rc, True)
    exact = [row for row in candidates if requested is None or row["rc"] == requested]
    pool = exact or candidates
    picked = next((row for row in pool if row["database_ply"] == 1), pool[0])
    return picked, bool(requested is not None and picked["rc"] != requested)


def _resolve_material(document: dict, family: str, kind: str, code: Any, rc: Any):
    records = document["catalogue"].get(family)
    if records is None:
        raise ValueError(f"材料系列不存在：{family}")
    if any(row["type"] == kind and row["code"] == _text(code) for row in records):
        record, fallback = _match_material(records, kind, code, rc)
        return record, fallback, family
    for item in document.get("index") or []:
        candidate = item.get("family") or item.get("name") or ""
        records = document["catalogue"].get(candidate)
        if records and any(row["type"] == kind and row["code"] == _text(code) for row in records):
            record, fallback = _match_material(records, kind, code, rc)
            return record, fallback, candidate
    raise ValueError(f"材料库及MaterialsIndex中无 {family}/{kind}/{_text(code)}")


def extract_document(document: Any) -> Optional[dict]:
    """Return a Rigid CX document from common wrappers, or ``None``.

    Accepts:
      * the unified Stack-up JSON with a ``rigid`` object;
      * a standalone object containing ``config`` + ``catalogue``;
      * ``rigid_cross_section`` / ``cross_section`` wrappers.
    """
    if not isinstance(document, dict):
        return None
    for key in ("rigid", "rigid_cross_section", "cross_section", "rigid_stackup"):
        candidate = document.get(key)
        if isinstance(candidate, dict) and isinstance(candidate.get("config"), dict) and isinstance(candidate.get("catalogue"), dict):
            return candidate
    if isinstance(document.get("config"), dict) and isinstance(document.get("catalogue"), dict):
        return document
    return None


def _catalogue(document: dict) -> Dict[str, List[dict]]:
    raw = document.get("catalogue")
    if not isinstance(raw, dict) or not raw:
        raise ValueError("Rigid CX 缺少 catalogue 材料明细")
    result = {}
    for family, records in raw.items():
        if not isinstance(records, list):
            raise ValueError(f"Rigid CX 材料系列 {family} 不是列表")
        cleaned = []
        for row in records:
            if not isinstance(row, dict):
                continue
            kind = _text(row.get("type")).upper()
            code = _text(row.get("code"))
            if kind not in ("CORE", "PP") or not code:
                continue
            cleaned.append(dict(
                type=kind,
                code=code,
                rc=_number(row.get("rc"), True),
                database_ply=_number(row.get("database_ply"), True),
                nominal_mm=_number(row.get("nominal_mm"), True),
                dk=_number(row.get("dk"), True),
                df=_number(row.get("df"), True),
                source_row=row.get("source_row"),
                origin=row.get("origin"),
                note=row.get("note"),
            ))
        if cleaned:
            result[str(family)] = cleaned
    if not result:
        raise ValueError("Rigid CX catalogue 没有 CORE/PP 材料行")
    return result


def generate(document: dict) -> dict:
    """Generate the rigid physical rows from ``config`` + ``catalogue``.

    This is a port of the reference project's generator, not a fabrication
    approval.  The caller must retain the returned warnings and sources.
    """
    config = copy.deepcopy(document.get("config") or {})
    catalogue = _catalogue(document)
    document = dict(document, catalogue=catalogue)
    if not config:
        raise ValueError("Rigid CX 缺少 config")

    layers_value = _number(config.get("layers"))
    core_value = _number(config.get("core_count", 0))
    count, core_count = int(layers_value), int(core_value)
    if layers_value != count or not 1 <= count <= 50:
        raise ValueError("层数须为1–50整数")
    if core_value != core_count or not 0 <= core_count <= count - 1:
        raise ValueError("CORE数量须为0–(层数-1)整数")

    symmetric = _flag(config.get("symmetric"), True)
    mixed = _flag(config.get("mixed"), False)
    cores = _core_positions(count, core_count, _text(config.get("manual_core")), symmetric)
    if len(cores) != core_count:
        raise ValueError("自动CORE位置不能满足数量，请手动指定")

    family1 = _text(config.get("family1"))
    family2 = _text(config.get("family2"))
    if family1 not in catalogue:
        raise ValueError("主要材料系列不在材料明细库中")
    if mixed and family2 not in catalogue:
        raise ValueError("混压请选有效的第二材料系列")

    target = _number(config.get("target_mm"))
    if target <= 0:
        raise ValueError("目标总厚须>0")
    measure = _text(config.get("measure")) or "SM-SM"
    if measure not in ("SM-SM", "Cu-Cu", "Au-Au"):
        raise ValueError("量测方式不支持")
    sm = _number(config.get("sm_um", 0))
    if sm < 0:
        raise ValueError("阻焊厚度不能为负")

    warnings: List[str] = []
    if _flag(config.get("through"), True) and count == 1:
        warnings.append("单层板不能建立层间通孔；已不画通孔，请确认孔结构。")
    if measure == "Au-Au":
        warnings.append("Au-Au暂不计入金厚，请勿视为含表面镀层实测板厚。")
    warnings.append("Rigid CX 的 vendor/actual 厚度来自材料库或配置，不等于已确认压后实测值。")
    warnings.append("目标总厚只是对照，不自动调厚。")

    selections = {}
    for row in config.get("interlayers") or []:
        if not isinstance(row, dict):
            continue
        pair = int(_number(row.get("pair"), True) or 0)
        if not 1 <= pair < count or pair in selections:
            raise ValueError("层间配置重复或超出层数")
        selections[pair] = row

    copper_cfg = {}
    for copper in config.get("coppers") or []:
        if not isinstance(copper, dict):
            continue
        layer_id = _text(copper.get("layer"))
        match = re.fullmatch(r"L(\d+)", layer_id)
        if not match or not 1 <= int(match.group(1)) <= count or layer_id in copper_cfg:
            raise ValueError("铜层配置编号无效、重复或越界：" + layer_id)
        copper_cfg[layer_id] = copper

    rows: List[dict] = []
    by_pair: Dict[int, dict] = {}

    def surface(side: str) -> None:
        value = sm if measure == "SM-SM" else None
        rows.append({
            "id": "S/M (" + side + ")",
            "layer_type": _text(config.get("ink")) or "阻焊",
            "actual_mm": value / 1000 if value is not None else 0.0,
            "customer_um": value,
            "plant_um": value,
            "source": "Rigid CX config.sm_um" if value is not None else "",
        })

    surface("Top")
    for layer in range(1, count + 1):
        outer = layer <= 2 or layer >= count - 1
        residual = 65 if outer else 78 if layer % 2 == 0 else 85
        copper = {
            "id": "L" + str(layer),
            "layer_type": "Plane" if layer % 2 == 0 else "Signal",
            "copper": "MLS-G" if outer else "MLS-G3",
            "residual": residual,
            "customer_um": 26 if residual == 85 else 23,
            "plant_um": None,
            "source": "Rigid CX 默认铜厚规则（需确认）",
        }
        override = copper_cfg.get(copper["id"], {})
        for key in ("layer_type", "copper", "residual", "customer_um", "plant_um"):
            if _text(override.get(key)) != "":
                copper[key] = _number(override[key]) if key in ("residual", "customer_um", "plant_um") else _text(override[key])
                copper["source"] = "Rigid CX config.coppers / " + copper["id"]
        if copper["customer_um"] <= 0 or not 0 <= copper["residual"] <= 100:
            raise ValueError("铜厚须>0，残铜率须0–100")
        if copper.get("plant_um") is not None and copper["plant_um"] < 0:
            raise ValueError("厂规厚度不能为负")
        copper["actual_mm"] = copper["customer_um"] / 1000
        rows.append(copper)
        if layer == count:
            continue

        kind = "CORE" if layer in cores else "PP"
        selection = selections.get(layer, {})
        mirror = count - layer
        if symmetric and layer > mirror and mirror in by_pair and by_pair[mirror]["id"] == kind:
            source = by_pair[mirror]
            family, code, rc, ply = source["family"], source["code"], source["rc"], source["ply"]
            if any(_text(selection.get(k)) for k in ("code", "rc", "family", "ply")):
                if any(_text(selection.get(k)) and _text(selection[k]) != _text(source[k])
                       for k in ("code", "rc", "family", "ply")):
                    warnings.append(f"L{layer}-L{layer+1} 按对称模式镜像上半层间，忽略不同的下半选择。")
        else:
            family = _text(selection.get("family")) or (family2 if mixed and layer > count // 2 else family1)
            if family not in catalogue:
                raise ValueError("未知材料系列：" + family)
            defaults = [row for row in catalogue[family] if row["type"] == kind]
            if not defaults:
                raise ValueError(f"{family} 没有{kind}明细")
            code = _text(selection.get("code")) or (_text(config.get("pp_code")) if kind == "PP" else "") or defaults[0]["code"]
            for_code = next((row for row in defaults if row["code"] == code), None)
            if not for_code:
                for_code, _, _ = _resolve_material(document, family, kind, code, selection.get("rc"))
            rc = selection.get("rc") if _text(selection.get("rc")) else for_code["rc"]
            ply = _number(selection.get("ply") or 1)
        if ply != int(ply) or ply < 1:
            raise ValueError("ply须为正整数")
        record, fallback, resolved_family = _resolve_material(document, family, kind, code, rc)
        if record.get("database_ply") not in (None, 1):
            warnings.append(f"L{layer}-L{layer+1}：材料行原库ply={record['database_ply']}，厚度语义须确认。")
        if resolved_family != family:
            warnings.append(f"L{layer}-L{layer+1}：{family}无{kind}/{code}，跨材料兜底到{resolved_family}；请确认替代是否允许。")
        if fallback:
            warnings.append(f"L{layer}-L{layer+1}：RC={rc}无精确匹配，兜底到RC={record['rc']}。")

        vendor = None if record["nominal_mm"] is None else record["nominal_mm"] * (ply if resolved_family == family else 1)
        if resolved_family != family and ply != 1:
            warnings.append(f"L{layer}-L{layer+1}：跨材料兜底分支不乘ply，请勿当作正常材料选择。")
        core_um = _number(config.get("core_um"), True)
        if kind == "CORE" and core_um is not None:
            if core_um <= 0:
                raise ValueError("CORE指定厚度须>0")
            vendor = core_um / 1000
        df = record["df"]
        if df is None and resolved_family == family and catalogue.get(resolved_family):
            df = next((row["df"] for row in catalogue[resolved_family] if row["df"] is not None), None)
        if vendor is None:
            warnings.append(f"L{layer}-L{layer+1} 厚度缺失，不输出有效总厚结论。")
        dielectric = {
            "id": kind,
            "family": family,
            "code": code,
            "rc": _number(rc, True),
            "ply": int(ply),
            "vendor_mm": vendor,
            "actual_mm": vendor,
            "dk": record["dk"],
            "df": df,
            "customer_um": round(vendor * 1000) if kind == "PP" and vendor is not None else None,
            "source": f"{resolved_family}!row{record.get('source_row')}",
            "matched_rc": record["rc"],
            "resolved_family": resolved_family,
            "pair": f"L{layer}-L{layer+1}",
            "material_note": record.get("note") or "",
        }
        rows.append(dielectric)
        by_pair[layer] = dielectric
    surface("Bottom")

    if symmetric and set(cores) != {count - i for i in cores}:
        warnings.append("CORE位置不完全对称；仅相同CORE/PP类型的层间可镜像，请检查。")
    if mixed and symmetric:
        warnings.append("对称镜像优先于混压下半材料；需要非对称混压请关闭对称。")

    vias: List[dict] = []
    blind_mode = _text(config.get("blind_mode")) or "阶数生成"
    if blind_mode not in ("阶数生成", "指定层对"):
        raise ValueError("激光孔定义方式无效")
    stage_value = _number(config.get("laser_stages", 0))
    stages = int(stage_value)
    if blind_mode != "指定层对" and (stage_value != stages or not 0 <= stages <= (count - 1) // 2):
        raise ValueError("Laser阶数须为整数且不超出两侧可用层数")
    if blind_mode == "指定层对":
        blind = _parse_pairs(config.get("blind_pairs"), count)
        if not blind:
            raise ValueError("已选择指定激光层对，请填写层对或切换为阶数生成")
    else:
        blind = [(i, i + 1) for i in range(1, stages + 1)] + [(count - i, count - i - 1) for i in range(stages)]
    canonical_blind = [tuple(sorted(pair)) for pair in blind]
    if len(set(canonical_blind)) != len(canonical_blind):
        raise ValueError("激光孔层对存在正反重复")
    for kind, pairs in (("盲孔", blind), ("埋孔", _parse_pairs(config.get("buried_pairs"), count)),
                        ("通孔", [(1, count)] if _flag(config.get("through"), True) and count > 1 else []),
                        ("背钻", _parse_pairs(config.get("backdrill_pairs"), count))):
        for a, b in pairs:
            if kind == "埋孔" and (min(a, b) == 1 or max(a, b) == count):
                raise ValueError("埋孔应连接内部层，不含最外铜层")
            if kind == "背钻" and (a not in (1, count) or not _flag(config.get("through"), True)):
                raise ValueError("背钻须从外层开始，且开启通孔")
            vias.append({"type": kind, "start": a, "end": b, "label": f"{kind} L{a}-L{b}"})

    complete = all(row.get("actual_mm") is not None for row in rows)
    actual = round(sum(row["actual_mm"] for row in rows), 6) if complete else None
    totals = {
        "target_mm": target,
        "actual_mm": actual,
        "delta_mm": None if actual is None else round(actual - target, 6),
        "customer_sum_um": sum(row.get("customer_um") or 0 for row in rows),
        "measure": measure,
    }
    warnings.append("客规合计按原表口径，CORE 客规为空，不能当作完整板厚。")
    return {
        "config": config,
        "rows": rows,
        "vias": vias,
        "cores": cores,
        "totals": totals,
        "warnings": list(dict.fromkeys(warnings)),
        "source": document.get("source") or {},
    }


def to_stackup_payload(document: dict, *, board_thickness_mm: Optional[float] = None) -> dict:
    """Convert a generated Rigid CX document to DFM ``stackup`` input."""
    generated = generate(document)
    copper_rows: List[dict] = []
    materials: List[dict] = []
    copper_index = 0
    for row in generated["rows"]:
        row_id = _text(row.get("id"))
        source = row.get("source") or "Rigid CX"
        if row_id.startswith("L") and row_id[1:].isdigit():
            copper_index += 1
            design_um = row.get("customer_um")
            # Rigid CX 生成器给出的铜厚（含默认规则值）作为设计输入采用，
            # 来源保留“默认铜厚规则（需确认）”，不冒充实测成品铜厚。
            explicit = str(row.get("source") or "").startswith("Rigid CX config.coppers")
            copper_rows.append({
                "index": copper_index,
                "name": row_id,
                "copper_um": design_um,
                "design_copper_um": design_um,
                "source": source,
                "design_stackup": True,
                "supplied": explicit,
            })
        elif row_id.startswith("S/M"):
            side = "TOP" if "top" in row_id.lower() else "BOTTOM"
            thickness = row.get("customer_um")
            if thickness is None and row.get("actual_mm") is not None:
                thickness = row["actual_mm"] * 1000
            materials.append({
                "kind": "mask",
                "side": side,
                "material": row.get("layer_type") or "阻焊",
                "label": "阻焊 " + side,
                "thickness_um": thickness,
                "source": source,
            })
        else:
            thickness = row.get("actual_mm")
            if thickness is None:
                thickness = row.get("vendor_mm")
            materials.append({
                "kind": "dielectric",
                "after_layer": copper_index,
                "label": f"{row_id} L{copper_index}-L{copper_index + 1}" if copper_index else row_id,
                "material": "/".join(part for part in (row.get("family"), row.get("code")) if part),
                "thickness_um": None if thickness is None else thickness * 1000,
                "source": source,
                "code": row.get("code"),
                "family": row.get("family"),
                "rc": row.get("rc"),
                "ply": row.get("ply"),
                "dk": row.get("dk"),
                "df": row.get("df"),
                "resolved_family": row.get("resolved_family"),
                "matched_rc": row.get("matched_rc"),
            })
    if not copper_rows:
        raise ValueError("Rigid CX 未生成铜层")
    actual = generated["totals"].get("actual_mm")
    thickness = board_thickness_mm
    if thickness is None:
        thickness = actual if actual is not None else generated["config"].get("target_mm")
    return {
        "rows": copper_rows,
        "material_stackup": materials,
        "layer_count": len(copper_rows),
        "board_thickness_mm": thickness,
        "board_type": "rigid",
        "source_kind": "rigid_cx",
        "source_note": "Rigid CX（Stack-up config/catalogue 生成）",
        "warnings": generated["warnings"],
        "totals": generated["totals"],
        "vias": generated["vias"],
        "config": generated["config"],
    }
