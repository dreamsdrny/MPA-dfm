"""叠构剖面数据模型：只把已给厚度画成比例，缺失保持“未获取”，不用外层值猜内层或介质。"""
from math import isfinite

COPPER, DIELECTRIC, FINISH, MASK = "copper", "dielectric", "finish", "mask"
COVERLAY, ADHESIVE, STIFFENER = "coverlay", "adhesive", "stiffener"
KINDS = dict(copper=COPPER, dielectric=DIELECTRIC, finish=FINISH, mask=MASK,
             coverlay=COVERLAY, adhesive=ADHESIVE, stiffener=STIFFENER)
BOARD_LABELS = {"rigid": "硬板 Rigid", "flex": "软板 FLEX"}
MATERIAL_LABELS = {DIELECTRIC: "介质", MASK: "阻焊", COVERLAY: "覆盖膜", ADHESIVE: "胶层", STIFFENER: "局部补强"}


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) and value >= 0 else None


def layer_label(index, name):
    """层号与层名可能重复（L2 / L2 GND）；只显示一次，避免剖面与核对表出现“L2 L2 GND”。"""
    text = str(name or f"L{index}").strip()
    if not text:
        return f"L{index}"
    upper = text.upper()
    return text if upper.startswith(f"L{index}") or upper in ("TOP", "BOTTOM", "BOT") else f"L{index} {text}"


def material_layers(records, layer_count):
    """Validate explicit non-copper stack rows. Order is physical top to bottom.

    side TOP/BOTTOM locates exterior rows; after_layer locates an inter-copper
    gap. These are display/design facts, not fabrication acceptance evidence.
    """
    if records is None:
        return []
    if not isinstance(records, list) or len(records) > 256:
        raise ValueError("material_stackup需要不超过256条非铜层记录")
    result = []
    for row in records:
        if not isinstance(row, dict) or row.get("kind") not in MATERIAL_LABELS:
            raise ValueError("非铜叠构kind需为dielectric/mask/coverlay/adhesive/stiffener")
        side, after = row.get("side"), row.get("after_layer")
        if side in ("TOP", "BOTTOM") and after is None:
            pass
        elif side is None and type(after) is int and 1 <= after < layer_count:
            if row["kind"] not in (DIELECTRIC, ADHESIVE):
                raise ValueError("铜层间仅接受明确介质/胶层，覆盖膜/阻焊/补强需指定表面")
        else:
            raise ValueError("非铜层需明确side:TOP/BOTTOM或有效after_layer，不能猜层序")
        raw = row.get("thickness_um")
        thickness = _number(raw)
        if raw is not None and (thickness is None or thickness <= 0):
            raise ValueError("非铜层厚度需为正有限微米数，未知请留null")
        if thickness is not None and not str(row.get("source") or "").strip():
            raise ValueError("已知非铜层厚度必须注明来源")
        if row["kind"] == STIFFENER and not str(row.get("scope") or "").strip():
            raise ValueError("补强层需明确局部scope，不能冒充整板连续层")
        result.append(dict(row, thickness_um=thickness, source=str(row.get("source") or "叠构资料（来源待确认）"),
                           label=str(row.get("label") or MATERIAL_LABELS[row["kind"]]), material=str(row.get("material") or ""),
                           scope=str(row.get("scope") or ""), schematic=False,
                           status="confirmed" if row.get("confirmed") is True and thickness is not None else "supplied" if thickness is not None else "missing"))
    return result


def build_visual(rows, *, board_thickness_mm=None, surface_finish="", holes=None, board_type="rigid", material_stackup=None):
    """rows 为 copper_layers() 结果；返回可测试的纯数据剖面。"""
    rows = list(rows or [])
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("叠构行必须是映射")
    count = len(rows)
    if board_type not in BOARD_LABELS:
        raise ValueError("叠构剖面board_type需为rigid或flex；多区域叠构需单独确认")
    materials = material_layers(material_stackup, count)
    holes = holes or {}
    bands = []
    finish = str(surface_finish or "").strip()
    if finish:
        bands.append(dict(kind=FINISH, label="表面处理 " + finish, thickness_um=None, source="已确认表面处理"))
    def exterior(side):
        explicit = [dict(row) for row in materials if row.get("side") == side]
        if not any(row["kind"] in (MASK, COVERLAY) for row in explicit):
            kind = COVERLAY if board_type == "flex" else MASK
            placeholder = dict(kind=kind, label="覆盖膜 / 保护层（待确认）" if board_type == "flex" else "阻焊（外层）",
                               side=side, thickness_um=None, source="层身份/材料/厚度需板厂叠构资料确认" if board_type == "flex" else "厚度需板厂叠层资料",
                               status="missing", schematic=True, material="", scope="")
            if side == "TOP":
                explicit.insert(0, placeholder)
            else:
                explicit.append(placeholder)
        return explicit

    bands.extend(exterior("TOP"))
    for index, row in enumerate(rows, 1):
        copper = _number(row.get("copper_um"))
        design = _number(row.get("design_copper_um"))
        confirmed = row.get("confirmed") is True or "成品已确认" in str(row.get("source") or "")
        label = layer_label(int(row.get("index") or index), row.get("name"))
        bands.append(dict(kind=COPPER, index=int(row.get("index") or index), name=str(row.get("name") or f"L{index}"),
            label=label,
            thickness_um=copper, design_thickness_um=design, outer=bool(row.get("outer")),
            source=str(row.get("source") or "叠构输入"),
            status="confirmed" if confirmed and copper is not None else "brd" if copper is not None else "missing"))
        if index < count:
            gap = [dict(m) for m in materials if m.get("after_layer") == int(row.get("index") or index)]
            bands.extend(gap)
            if not any(m["kind"] == DIELECTRIC for m in gap):
                bands.append(dict(kind=DIELECTRIC, label="柔性介质（材料待确认）" if board_type == "flex" else "介质 / 芯板", after_layer=int(row.get("index") or index), thickness_um=None,
                    source="未提供逐层介质厚度；仅等分示意，不参与判定", schematic=True, status="missing", material="", scope=""))
    bands.extend(exterior("BOTTOM"))
    # 剖面自下而上：外层铜之后仍是阻焊/表面处理；这里保持与板厂叠层表相同的阅读顺序。
    if finish:
        bands.append(dict(kind=FINISH, label="表面处理 " + finish, thickness_um=None, source="已确认表面处理"))
    total_copper = sum(row["thickness_um"] for row in bands if row["kind"] == COPPER and row["thickness_um"] is not None)
    missing = [row["name"] for row in bands if row["kind"] == COPPER and row["thickness_um"] is None]
    thickness = _number(board_thickness_mm)
    notes = []
    if thickness is not None and total_copper and total_copper / 1000 > thickness:
        notes.append(f"铜层合计 {total_copper / 1000:.3f} mm 已超过板厚 {thickness:.3f} mm，请核对成品/设计铜厚")
    if not count:
        notes.append("尚未取得铜层叠构")
    if missing:
        notes.append("缺铜厚层：" + "、".join(missing) + "；不套用外层铜厚")
    if board_type == "flex":
        notes.append("覆盖膜/胶层按明确叠构显示；补强仅在已提供的局部范围绘制，不推定整板都有补强")
        if count == 1 and not any(b["kind"] == DIELECTRIC for b in bands):
            notes.append("单层软板基膜位置未提供；需明确TOP/BOTTOM介质层，不以铜层数量推定基膜位置")
    unknown_materials = [band["label"] for band in bands if band["kind"] not in (COPPER, FINISH) and band.get("schematic")]
    if unknown_materials:
        notes.append("保护层/介质为待确认示意，不表示已从BRD取得完整材料叠构")
    drills = []
    if int(holes.get("pth_span_count") or 0):
        drills.append(dict(kind="PTH", spans=int(holes["pth_span_count"]), top=1, bottom=count,
                           label="通孔跨度（快照给出跨度，不绘位置）"))
    if int(holes.get("npth_span_count") or 0):
        drills.append(dict(kind="NPTH", spans=int(holes["npth_span_count"]), top=1, bottom=count,
                           label="无镀铜孔跨度（跨度未逐孔确认，示意贯穿）"))
    return dict(layer_count=count, bands=bands, drills=drills, total_copper_um=total_copper,
                board_type=board_type, board_type_label=BOARD_LABELS[board_type], material_stackup=materials,
                board_thickness_mm=thickness, missing_copper=missing, notes=notes,
                scale_note="铜层高度按已知厚度近似比例（设最小显示高度）；非铜层仅示意，未知材料/厚度不补默认值")
