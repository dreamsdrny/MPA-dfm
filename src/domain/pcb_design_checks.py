"""内部 PCB 设计规则几何检查（pcb_design_rules.yaml 驱动，选择板厂后默认执行）。

内部基线 -> warn_limit（建议复核）；显式 design_rules 覆盖 -> fail。
跨文件比较只使用明确 mm/Gerber 对齐的数据；缺数据记录覆盖缺口，绝不视为通过。
器件本体/封装/保护胶带/镭雕白油块/拼版流板标识均要求显式声明，不从几何猜测。
"""
from math import isfinite

from shapely.geometry import Point, Polygon
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

from src.domain.pcb_rules import _to_mm
from src.domain.layout_geometry import polygons

TOLERANCE = .004

# 扁平规则键 -> (YAML 节, 条目, 取值字段)。布尔策略键取 value。
_MM_SOURCES = {
    "component_pad_spacing_mm": ("spacing", "different_device_pad", "min"),
    "ic_body_spacing_mm": ("component_spacing", "ic_body_to_body", "min"),
    "ic_chip_body_spacing_mm": ("component_spacing", "ic_body_to_chip", "min"),
    "chip_body_spacing_mm": ("component_spacing", "chip_body_to_chip", "min"),
    "test_pad_diameter_mm": ("test_point", "diameter", "min"),
    "test_pad_spacing_mm": ("test_point", "edge_to_edge", "min"),
    "mask_to_edge_mm": ("edge_clearance", "mask_to_edge", "min"),
    "silk_to_edge_mm": ("edge_clearance", "silk_to_edge", "min"),
    "paste_to_edge_mm": ("edge_clearance", "paste_to_edge", "min"),
    "copper_outer_to_edge_mm": ("board_edge", "outer_copper_to_edge", "min"),
    "copper_inner_to_edge_mm": ("board_edge", "inner_copper_to_edge", "min"),
    "pad_gap_0201_min_mm": ("package_0201", "pad_gap_ipc", "min"),
    "pad_gap_0201_max_mm": ("package_0201", "pad_gap_ipc", "max"),
}
_BOOL_SOURCES = {
    "smd_pad_hole_review": ("smd_pad_hole", "review_required"),
    "silk_on_pad_forbidden": ("silk_on_pad", "forbidden"),
    "protective_tape_required": ("protective_tape", "required_for_critical_pads"),
    "laser_mark_blind_forbidden": ("laser_mark_blind_via", "forbidden"),
    "panel_flow_mark_required": ("panel_flow_mark", "required"),
}


def _rule_mm(value, field):
    """Normalize a rule value without leaking converter errors to callers."""
    message = f"{field} 必须为非负有限毫米数"
    try:
        if isinstance(value, bool):
            raise ValueError(message)
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if not isfinite(number) or number < 0:
        raise ValueError(message)
    return number


def validate_design_rules(doc, overrides=None):
    if not isinstance(doc, dict):
        raise ValueError("内部 PCB 设计规则 YAML 合同无效")
    rules = {}
    for key, (section, entry, field) in _MM_SOURCES.items():
        node = doc.get(section, {}).get(entry) if isinstance(doc.get(section), dict) else None
        if not isinstance(node, dict) or node.get("unit") != "mm":
            raise ValueError(f"设计规则 {section}.{entry} 需要明确 mm 单位")
        rules[key] = _rule_mm(node.get(field), f"设计规则 {section}.{entry}.{field}")
    for key, (section, entry) in _BOOL_SOURCES.items():
        node = doc.get(section, {}).get(entry) if isinstance(doc.get(section), dict) else None
        if not isinstance(node, dict) or not isinstance(node.get("value"), bool):
            raise ValueError(f"设计规则 {section}.{entry}.value 必须为布尔策略")
        rules[key] = node["value"]
    if overrides is not None and not isinstance(overrides, dict):
        raise ValueError("design_rules 必须是对象")
    if set(overrides or {}) - set(rules):
        raise ValueError("未知 design_rules 键: " + ", ".join(sorted(set(overrides) - set(rules))))
    for key, value in (overrides or {}).items():
        if key in _BOOL_SOURCES:
            if not isinstance(value, bool):
                raise ValueError(f"{key} 必须为布尔值")
        else:
            value = _rule_mm(value, key)
        rules[key] = value
    if rules["pad_gap_0201_max_mm"] < rules["pad_gap_0201_min_mm"]:
        raise ValueError("pad_gap_0201_max_mm 不得小于 pad_gap_0201_min_mm")
    return rules, set(overrides or {})


def _polygon(coords, label):
    try:
        if not isinstance(coords, (list, tuple)) or any(
                not isinstance(p, (list, tuple)) or len(p) != 2 or
                any(isinstance(v, bool) or not isfinite(float(v)) for v in p) for p in coords):
            raise ValueError("轮廓坐标无效")
        shape = Polygon(coords)
        if shape.is_empty or not shape.is_valid or shape.area <= 0:
            raise ValueError("轮廓多边形无效")
        return shape
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: 需要有效毫米 outline 多边形") from exc


def _aligned(data, label):
    if not isinstance(data, dict):
        raise ValueError(f"{label} 必须为对象")
    return (data.get("unit") == "mm" and data.get("coordinate_system") == "gerber"
            and data.get("alignment_confirmed") is True)


def scan_design_rule_checks(available, hole_records, outline, capability, layers, options, limits,
                            emit, pairs, coverage, errors, *, design_rule_bundle, pads=(), pad_complete=False,
                            object_pad_spacing_active=False):
    """pads 为上层已验证对齐的逐焊盘对象（含 geometry/layer/refdes/smd）。"""
    rules, rule_file, explicit, rule_sha256, effective_sha256 = design_rule_bundle
    provenance = dict(rule_source=rule_file, rule_sha256=effective_sha256)
    candidates = 0
    budget_exhausted = False

    def covered(rule, status, note, need="", **attrs):
        coverage.append(dict(rule=rule, status=status, note=note, required_data=need, **attrs))

    def spend():
        nonlocal candidates, budget_exhausted
        candidates += 1
        if candidates > limits.max_candidates and not budget_exhausted:
            budget_exhausted = True
            errors.append("内部设计规则候选超过扫描预算，检查未完成")
            covered("design_rule_budget", "incomplete", "候选预算耗尽", "提高扫描预算后重新分析")
        return not budget_exhausted

    def report(film, point, label, field, actual, required, key, note, comparison="min", unit="mm", confirmed=True, **attrs):
        status = "fail" if key in explicit and confirmed else "warn_limit"
        emit(film, point, label, field, actual, required, status,
             note + ("；显式规则" if key in explicit else "；内部基线，非板厂硬性能力"),
             comparison=comparison, unit=unit, **provenance, **attrs)

    def minimum(film, point, label, field, key, actual, note, **attrs):
        required = rules.get(key)
        if required is None or actual >= required + TOLERANCE:
            return
        report(film, point, label, field, actual, required, key, note, **attrs)

    outer_indices = {row["index"] for row in layers if row.get("outer")}
    total_layers = max((row["index"] for row in layers), default=0)

    # ---- 4. 各图形到单板边框间距（封闭板框才授权；板厂已有硬限值时不重复内部基线） ----
    edge_pieces = polygons(outline) if outline is not None else []
    edge = unary_union(edge_pieces) if edge_pieces else None
    edge_ok = edge is not None and not edge.is_empty and edge.geom_type in ("Polygon", "MultiPolygon")
    edge_checked = edge_missing = 0
    supplier_edge = _to_mm(capability.get("trace", {}).get("trace_to_board_edge"))
    supplier_silk_edge = _to_mm(capability.get("silkscreen", {}).get("min_to_outline"))
    for role, film in sorted(available.items()):
        if role.startswith("copper"):
            index = film.get("copper_index")
            outer = index in outer_indices if index else role in ("copper_top", "copper_bottom")
            key = "copper_outer_to_edge_mm" if outer else "copper_inner_to_edge_mm"
            if supplier_edge is not None:
                continue  # gerber_copper_edge 已按板厂硬限值执行
            label = "内部基线铜箔到板边"
        elif role.startswith(("mask", "coverlay")):
            key, label = "mask_to_edge_mm", "内部基线阻焊/覆盖膜图形到板边"
        elif role.startswith("silkscreen"):
            if supplier_silk_edge is not None:
                continue  # gerber_silk_edge 已按板厂硬限值执行
            key, label = "silk_to_edge_mm", "内部基线丝印到板边"
        elif role.startswith("paste"):
            key, label = "paste_to_edge_mm", "内部基线锡膏图形到板边"
        else:
            continue
        required = rules.get(key)
        if required is None:
            continue
        if not edge_ok:
            edge_missing += len(polygons(film["geometry"]))
            continue
        for piece in polygons(film["geometry"]):
            if not spend():
                edge_missing += 1
                continue
            edge_checked += 1
            actual = piece.distance(edge.boundary) if edge.covers(piece) else 0
            minimum(film, piece.representative_point(), label, "design_" + (
                "copper_edge" if role.startswith("copper") else "mask_edge" if role.startswith(("mask", "coverlay"))
                else "silk_edge" if role.startswith("silkscreen") else "paste_edge"),
                key, actual, "实际图形到封闭板框中心线；图形越界按 0 计", layer_role=role)
    covered("design_edge_clearance", "measured" if edge_checked and not edge_missing else
            "partial" if edge_checked else "missing",
            f"已测量 {edge_checked} 个图形；未判定 {edge_missing} 个；板厂硬限值存在时铜/丝印板边由板厂规则执行",
            "封闭板框 Gerber + 各图形底片；铜/丝印板厂限值缺失时按内部基线", checked=edge_checked, missing=edge_missing)

    # ---- 5. 丝印在焊盘上（丝印与同面阻焊开窗相交；缺阻焊时用已对齐焊盘） ----
    silk_checked = silk_missing = 0
    for side in ("top", "bottom"):
        silk = available.get("silkscreen_" + side)
        if silk is None:
            silk_missing += 1
            continue
        mask = available.get("mask_" + side)
        if mask is not None:
            openings = polygons(mask["geometry"])
            anchor = mask
        else:
            openings = [p["geometry"] for p in pads if p["layer"] == "copper_" + side]
            anchor = available.get("copper_" + side)
        if not openings or anchor is None:
            silk_missing += 1
            continue
        tree = STRtree(openings)
        for piece in polygons(silk["geometry"]):
            if not spend():
                silk_missing += 1
                continue
            silk_checked += 1
            for j in tree.query(piece, predicate="intersects"):
                overlap = piece.intersection(openings[int(j)])
                if overlap.area > .002 ** 2:
                    report(silk, overlap.representative_point(), "丝印压焊盘开窗", "design_silk_on_pad",
                           0, 0, "silk_on_pad_forbidden",
                           "丝印图形与同面焊盘开窗实际相交，影响焊接/外观；需移开丝印或确认工艺豁免",
                           other_source=anchor["path"])
    covered("design_silk_on_pad", "measured" if silk_checked and not silk_missing else
            "partial" if silk_checked else "missing",
            f"已检查 {silk_checked} 个丝印图形；缺面/缺开窗 {silk_missing} 项",
            "同面丝印 + 阻焊开窗（或已对齐逐焊盘）；缺数据不等于无丝印压盘")

    # ---- 2. SMD 焊盘上有孔（钻孔轮廓与 SMD 焊盘相交；需对齐钻孔） ----
    smd_pads = [p for p in pads if p.get("smd") is True]
    hole_shapes = [(drill, hole) for drill, hole in hole_records if hole.get("alignment_confirmed")]
    hole_checked = hole_missing = 0
    if smd_pads and not hole_shapes:
        hole_missing = len(smd_pads)
    elif smd_pads:
        tree = STRtree([hole["geometry"] for _, hole in hole_shapes])
        for pad in smd_pads:
            if not spend():
                hole_missing += 1
                continue
            hole_checked += 1
            for j in tree.query(pad["geometry"], predicate="intersects"):
                drill, hole = hole_shapes[int(j)]
                # A blind/buried hole elsewhere in the stack cannot drain this
                # surface land. Unknown spans remain candidates, not proof.
                copper_index = available[pad["layer"]].get("copper_index")
                if copper_index is None:
                    copper_index = 1 if pad["layer"] == "copper_top" else total_layers if pad["layer"] == "copper_bottom" else None
                start, end = hole.get("start_layer"), hole.get("end_layer")
                if copper_index and start is not None and end is not None and not start <= copper_index <= end:
                    continue
                # Actual filled/capped process evidence avoids repeating an
                # unsupported "open hole drains solder" allegation for this pin.
                if hole.get("resin_filled") is True and hole.get("capped") is True and hole.get("process_source"):
                    continue
                if hole["geometry"].intersection(pad["geometry"]).area > .002 ** 2:
                    report(available[pad["layer"]], hole["geometry"].representative_point(),
                           "SMD 焊盘上存在孔", "design_smd_pad_hole", 0, 0, "smd_pad_hole_review",
                           f"焊盘 {pad.get('id', '')}；孔索引 {hole['index']}；工艺 {hole.get('process') or '未声明'}；"
                           "需确认塞孔/盖孔/树脂填孔工艺，防止锡膏流失与虚焊", drill_source=drill["path"],
                            refdes=pad.get("refdes", ""), pin=pad.get("pin", ""), object_id=pad.get("id", ""),
                             other_object_id=hole.get("id", hole["index"]),
                             confirmed=bool(copper_index and start is not None and end is not None),
                            pad_geometry_wkb=pad["geometry"].wkb_hex, hole_geometry_wkb=hole["geometry"].wkb_hex,
                            measurement_basis="smd_pad_hole_intersection", start_layer=start, end_layer=end)
    covered("design_smd_pad_hole", "measured" if hole_checked and not hole_missing and pad_complete else
            "partial" if hole_checked else "missing",
            f"已检查 {hole_checked} 个 SMD 焊盘；未判定 {hole_missing} 个",
            "已对齐逐焊盘(smd:true) + 同版本对齐 Excellon；缺钻孔资料不等于无孔")

    # ---- 1. 器件之间间距：焊盘边沿（对象规则未启用时）+ 显式器件本体轮廓 ----
    pad_pair_checked = 0
    if rules.get("component_pad_spacing_mm") is not None and not object_pad_spacing_active:
        by_layer = {}
        for pad in pads:
            if pad.get("refdes"):
                by_layer.setdefault(pad["layer"], []).append(pad)
        for role, objects in by_layer.items():
            for i, j in pairs([p["geometry"] for p in objects], rules["component_pad_spacing_mm"] + TOLERANCE,
                              "design_component_pad_spacing"):
                a, b = objects[i], objects[j]
                if a["refdes"] == b["refdes"]:
                    continue
                pad_pair_checked += 1
                p, q = nearest_points(a["geometry"], b["geometry"])
                minimum(available[role], Point((p.x + q.x) / 2, (p.y + q.y) / 2),
                        "不同器件焊盘边沿间距（内部基线）", "design_component_pad_spacing",
                        "component_pad_spacing_mm", p.distance(q),
                        f"{a.get('id', '')} / {b.get('id', '')}", refdes=a.get("refdes", ""),
                        other_refdes=b.get("refdes", ""), object_id=a.get("id", ""), other_object_id=b.get("id", ""))
        covered("design_component_pad_spacing", "partial" if pad_pair_checked else "missing",
                f"内部基线焊盘间距比较 {pad_pair_checked} 对", "已对齐逐焊盘 + 位号")
    else:
        covered("design_component_pad_spacing", "partial",
                "不同器件焊盘间距已由 object_pad_spacing 按对象规则执行，内部基线不重复报告"
                if object_pad_spacing_active else "内部基线未启用", "对象规则 pad_to_pad_mm 或内部基线")
    bounds_data = options.get("component_bounds", {})
    if not isinstance(bounds_data, dict):
        raise ValueError("component_bounds 必须为对象")
    bounds = bounds_data.get("bounds", [])
    if not isinstance(bounds, list):
        raise ValueError("component_bounds.bounds 必须为数组")
    body_checked = body_missing = 0
    if bounds and not _aligned(bounds_data, "component_bounds"):
        errors.append("器件本体轮廓未确认 mm/Gerber 对齐，未进行本体间距检查")
        body_missing = len(bounds)
    elif bounds:
        bodies = []
        for row in bounds:
            if not isinstance(row, dict) or not row.get("refdes") or row.get("side") not in ("top", "bottom"):
                raise ValueError("器件本体需要 refdes 和明确 top/bottom 面别")
            if row.get("class") not in ("ic", "chip"):
                body_missing += 1  # 不猜测器件类别
                continue
            bodies.append(dict(refdes=row["refdes"], side=row["side"], cls=row["class"],
                               geometry=_polygon(row.get("outline"), f"器件 {row['refdes']}")))
        for side in ("top", "bottom"):
            group = [b for b in bodies if b["side"] == side]
            film = available.get("copper_" + side)
            if film is None:
                body_missing += len(group)
                continue
            for i, j in pairs([b["geometry"] for b in group],
                              max(rules["ic_body_spacing_mm"], rules["ic_chip_body_spacing_mm"],
                                  rules["chip_body_spacing_mm"]) + TOLERANCE, "design_component_body_spacing"):
                a, b = group[i], group[j]
                if a["refdes"] == b["refdes"]:
                    continue
                key = ("ic_body_spacing_mm" if a["cls"] == b["cls"] == "ic" else
                       "chip_body_spacing_mm" if a["cls"] == b["cls"] == "chip" else "ic_chip_body_spacing_mm")
                body_checked += 1
                p, q = nearest_points(a["geometry"], b["geometry"])
                minimum(film, Point((p.x + q.x) / 2, (p.y + q.y) / 2), "器件本体间距",
                        "design_component_body_spacing", key, p.distance(q),
                        f"{a['refdes']} / {b['refdes']}；类别 {a['cls']}/{b['cls']}；显式本体轮廓",
                        refdes=a["refdes"], other_refdes=b["refdes"])
    covered("design_component_body_spacing", "measured" if body_checked and not body_missing and bounds_data.get("complete") is True
            else "partial" if body_checked else "missing",
            f"本体间距比较 {body_checked} 对；未判定 {body_missing} 个",
            "显式器件本体轮廓(mm/Gerber 对齐) + 明确 ic/chip 类别；不从焊盘包围盒猜测本体")

    # ---- 3. 审核所有焊盘测试点尺寸（显式测试点清单，内部直径/间距基线） ----
    test_data = options.get("test_pad_geometry", {})
    if not isinstance(test_data, dict):
        raise ValueError("test_pad_geometry 必须为对象")
    test_rows = test_data.get("pads", [])
    if not isinstance(test_rows, list):
        raise ValueError("test_pad_geometry.pads 必须为数组")
    test_checked = test_missing = 0
    test_shapes = []
    if test_rows and not _aligned(test_data, "test_pad_geometry"):
        errors.append("测试点资料未确认 mm/Gerber 对齐，未进行内部尺寸审核")
        test_missing = len(test_rows)
    else:
        for row in test_rows:
            if not isinstance(row, dict) or not row.get("id") or row.get("method") not in ("2wire", "4wire"):
                raise ValueError("测试焊盘必须有 id 及明确 2wire/4wire 测试方式")
            role = {"TOP": "copper_top", "BOTTOM": "copper_bottom"}.get(row.get("side"))
            film = available.get(role)
            shape = _polygon(row.get("outline"), f"测试点 {row['id']}")
            if film is None or not film["geometry"].buffer(.002).covers(shape):
                test_missing += 1
                continue
            test_checked += 1
            test_shapes.append((film, shape, row))
            rect = list(shape.minimum_rotated_rectangle.exterior.coords)
            short = min(Point(a).distance(Point(b)) for a, b in zip(rect, rect[1:]))
            minimum(film, shape.representative_point(), "测试点直径（内部基线）", "design_test_pad_diameter",
                    "test_pad_diameter_mm", short, f"测试点 {row['id']}；{row['method']}；旋转矩形短边",
                    object_id=row["id"])
        if len(test_shapes) > 1 and rules.get("test_pad_spacing_mm") is not None:
            for i, j in pairs([s for _, s, _ in test_shapes], rules["test_pad_spacing_mm"] + TOLERANCE,
                              "design_test_pad_spacing"):
                (fa, sa, ra), (_fb, sb, rb) = test_shapes[i], test_shapes[j]
                p, q = nearest_points(sa, sb)
                minimum(fa, Point((p.x + q.x) / 2, (p.y + q.y) / 2), "测试点边沿间距（内部基线）",
                        "design_test_pad_spacing", "test_pad_spacing_mm", p.distance(q),
                        f"测试点 {ra['id']} / {rb['id']}", object_id=ra["id"], other_object_id=rb["id"])
    covered("design_test_pad_size", "measured" if test_checked and not test_missing else
            "partial" if test_checked else "missing",
            f"已审核 {test_checked} 个测试点；未判定 {test_missing} 个；板厂 test/min_pad_* 另行执行",
            "显式测试点清单(id/method/side/outline) + mm/Gerber 对齐；不以锡膏圆形猜测试点")

    # ---- 8. 0201 焊盘间距（封装属性必须显式，不按焊盘尺寸猜测封装） ----
    packages = options.get("component_packages", {})
    if not isinstance(packages, dict) or any(not isinstance(v, str) for v in packages.values()):
        raise ValueError("component_packages 必须为位号到封装字符串的映射")
    groups = {}
    attributed = 0
    for pad in pads:
        package = pad.get("package") or packages.get(pad.get("refdes", ""))
        if not package:
            continue
        attributed += 1
        if "0201" in package.upper():
            groups.setdefault((pad.get("refdes"), pad["layer"]), []).append(pad)
    gap_checked = gap_missing = 0
    if not attributed:
        gap_missing = len(pads)
    for (refdes, role), group in sorted(groups.items()):
        film = available.get(role)
        if film is None or len(group) != 2:
            gap_missing += 1  # 多焊盘/缺铜层不猜测两焊盘间距
            continue
        gap_checked += 1
        a, b = group
        gap = a["geometry"].distance(b["geometry"])
        note = f"{refdes} 封装 0201；两焊盘内缘间距；IPC 基线区间"
        if gap > rules["pad_gap_0201_max_mm"] - TOLERANCE:
            report(film, a["geometry"].representative_point(), "0201 焊盘间距过大", "design_0201_pad_gap",
                   gap, rules["pad_gap_0201_max_mm"], "pad_gap_0201_max_mm", note, comparison="max",
                   refdes=refdes, object_id=a.get("id", ""), other_object_id=b.get("id", ""))
        elif gap < rules["pad_gap_0201_min_mm"] + TOLERANCE:
            report(film, a["geometry"].representative_point(), "0201 焊盘间距过小", "design_0201_pad_gap",
                   gap, rules["pad_gap_0201_min_mm"], "pad_gap_0201_min_mm", note,
                   refdes=refdes, object_id=a.get("id", ""), other_object_id=b.get("id", ""))
    covered("design_0201_pad_gap", "measured" if gap_checked and not gap_missing else
            "partial" if gap_checked else "missing",
            f"已审核 {gap_checked} 个 0201 器件；未判定 {gap_missing} 项；封装来自显式属性",
            "component_packages 位号封装映射或逐焊盘 package + 已对齐焊盘；不按焊盘尺寸猜封装")

    # ---- 6. 关键焊盘保护胶带（显式关键焊盘清单 + 胶带覆盖区域声明） ----
    tape = options.get("protective_tape")
    if isinstance(tape, dict) and not tape.get("critical_pads") and not tape.get("regions"):
        tape = None  # 模板空默认值 = 未声明，不是对齐错误
    tape_checked = tape_missing = 0
    if tape is None:
        covered("design_protective_tape", "missing", "关键焊盘清单/保护胶带区域未声明，未检查",
                "protective_tape: critical_pads 清单 + regions 覆盖区域(mm/Gerber 对齐)")
    else:
        if not isinstance(tape, dict) or not isinstance(tape.get("critical_pads", []), list) \
                or not isinstance(tape.get("regions", []), list):
            raise ValueError("protective_tape 需要 critical_pads 与 regions 数组")
        if not _aligned(tape, "protective_tape"):
            errors.append("保护胶带资料未确认 mm/Gerber 对齐，未进行覆盖检查")
            tape_missing = len(tape["critical_pads"])
        else:
            regions = []
            for row in tape["regions"]:
                if not isinstance(row, dict) or row.get("side") not in ("top", "bottom"):
                    raise ValueError("保护胶带区域需要明确 top/bottom 面别")
                regions.append((row["side"], _polygon(row.get("outline"), "保护胶带区域")))
            by_id = {p.get("id"): p for p in pads}
            for ident in tape["critical_pads"]:
                pad = by_id.get(ident)
                side = {"copper_top": "top", "copper_bottom": "bottom"}.get(pad["layer"]) if pad else None
                if pad is None or side is None:
                    tape_missing += 1
                    continue
                if not any(s == side for s, _ in regions):
                    tape_missing += 1  # 该面胶带区域未声明，缺数据不判缺失
                    continue
                tape_checked += 1
                if not any(shape.buffer(.002).covers(pad["geometry"]) for s, shape in regions if s == side):
                    report(available[pad["layer"]], pad["geometry"].representative_point(),
                           "关键焊盘无保护胶带覆盖", "design_protective_tape_missing", 0, 1,
                           "protective_tape_required", f"关键焊盘 {ident} 未被声明的保护胶带区域覆盖；需补胶带或确认豁免",
                           unit="count", refdes=pad.get("refdes", ""), object_id=ident)
        covered("design_protective_tape", "measured" if tape_checked and not tape_missing else
                "partial" if tape_checked else "missing",
                f"已核对 {tape_checked} 个关键焊盘；未判定 {tape_missing} 个",
                "显式关键焊盘清单 + 同面胶带覆盖区域 + 已对齐焊盘")

    # ---- 7. T面镭雕白油块上的盲孔（白油块区域显式声明 + 钻孔跨度元数据） ----
    laser = options.get("laser_mark_regions")
    if isinstance(laser, dict) and not laser.get("regions"):
        laser = None  # 模板空默认值 = 未声明
    laser_checked = laser_missing = 0
    if laser is None:
        covered("design_laser_mark_blind_via", "missing", "镭雕白油块区域未声明，未检查",
                "laser_mark_regions: T面白油块区域(mm/Gerber 对齐) + 钻孔跨度/对齐元数据")
    else:
        if not isinstance(laser, dict) or not isinstance(laser.get("regions", []), list):
            raise ValueError("laser_mark_regions 需要 regions 数组")
        if not _aligned(laser, "laser_mark_regions"):
            errors.append("镭雕白油块区域未确认 mm/Gerber 对齐，未检查")
            laser_missing = len(laser["regions"])
        else:
            blocks = []
            for row in laser["regions"]:
                if not isinstance(row, dict) or row.get("side") != "top":
                    raise ValueError("镭雕白油块检查仅接受显式 T面(top) 区域")
                blocks.append(_polygon(row.get("outline"), "镭雕白油块"))
            block_union = unary_union(blocks) if blocks else None
            for drill, hole in hole_records:
                if not hole.get("alignment_confirmed") or hole.get("start_layer") != 1 \
                        or hole.get("end_layer") is None or not total_layers:
                    laser_missing += 1
                    continue
                laser_checked += 1
                if hole["end_layer"] >= total_layers:
                    continue  # 通孔不是盲孔；本规则仅针对 T面盲孔
                if block_union is not None and hole["geometry"].intersects(block_union) \
                        and hole["geometry"].intersection(block_union).area > .002 ** 2:
                    film = available.get("copper_top") or drill
                    report(film, hole["geometry"].representative_point(), "镭雕白油块上存在盲孔",
                           "design_laser_mark_blind_via", 0, 0, "laser_mark_blind_forbidden",
                           f"孔索引 {hole['index']}；跨度 L1–L{hole['end_layer']}；盲孔破坏白油块完整性，"
                           "影响二维码镭雕等级；需移孔或调整白油块", drill_source=drill["path"])
        covered("design_laser_mark_blind_via", "measured" if laser_checked and not laser_missing else
                "partial" if laser_checked else "missing",
                f"已核对 {laser_checked} 个 T面孔（通孔已排除）；缺跨度/对齐 {laser_missing} 个",
                "显式 T面白油块区域 + 逐孔 start/end_layer 与对齐确认；不从孔径猜盲孔")

    # ---- 9. 拼版流板标识（拼版状态与标识必须显式声明） ----
    panel = options.get("panel_declaration")
    if panel is None:
        covered("design_panel_flow_mark", "missing", "拼版状态未声明，不从板框尺寸猜测拼版",
                "panel_declaration: is_panel + flow_marks 清单及来源")
    else:
        if not isinstance(panel, dict) or not isinstance(panel.get("is_panel"), bool) \
                or not isinstance(panel.get("flow_marks", []), list):
            raise ValueError("panel_declaration 需要布尔 is_panel 与 flow_marks 数组")
        if not panel["is_panel"]:
            covered("design_panel_flow_mark", "measured", "显式声明非拼版，无需流板标识", "拼版声明来源")
        else:
            count = len(panel["flow_marks"])
            film = available.get("outline") or next(iter(available.values()), None)
            if film is None:
                covered("design_panel_flow_mark", "missing", "拼版已声明但无底片可定位", "拼版声明 + 外形底片")
            elif count < 1:
                report(film, film["geometry"].representative_point() if not film["geometry"].is_empty else Point(0, 0),
                       "拼版无流板标识", "design_panel_flow_mark_missing", count, 1,
                       "panel_flow_mark_required", "拼版声明缺少流板方向标识；过炉方向无法确认，需补标识", unit="count")
                covered("design_panel_flow_mark", "measured", f"拼版流板标识 {count} 个", "拼版声明来源")
            else:
                covered("design_panel_flow_mark", "measured", f"拼版流板标识 {count} 个（位置正确性需工艺复核）",
                        "拼版声明来源")
