"""共享制造数据库几何规则编排；所有缺数据/预算耗尽保留在覆盖记录。"""
from math import isfinite

from shapely.geometry import Point
from shapely.strtree import STRtree

from src.domain.pcb_rules import get_annular_ring_capability
from src.domain.layout_geometry import (ScanBudgetExceeded, annular_ring, copper_density,
                                 nearby_pairs, polygons, topology_candidates)


def scan_layout_checks(folder, films, ambiguous, copper_checks, mask_checks, outline,
                       capability, layers, options, limits, *, drills=(), drill_errors=(), object_rule_bundle,
                       design_rule_bundle):
    checks, errors, stats, coverage, densities, balance, drill_layers = [], [], [], [], [], [], []
    truncated = False

    def emit(film, point, item, field, measured, required, status, note, unit="mm", **attrs):
        nonlocal truncated
        if len(checks) >= limits.max_findings:
            if not truncated:
                errors.append("制造几何问题数量超过预算，结果截断，检查未完成")
                truncated = True
            return
        exact = attrs.get("measurement_basis") == "exact_tool_diameter"
        checks.append(dict(item=item, field=field, measured=round(measured, 6),
                           capability=required, status=status,
                           severity="高" if status == "fail" else "中", unit=unit,
                           x_mm=round(point.x, 6), y_mm=round(point.y, 6), layer=film["role"],
                           source=film["path"], brd_alignment=film["brd_alignment"],
                           note=note + ("" if exact else "; 轮廓离散近似误差 ≤0.002mm/边"), **attrs))

    def pairs(shapes, distance, rule):
        scan = dict(rule=rule)
        stats.append(scan)
        try:
            yield from nearby_pairs(shapes, distance, limits, scan)
        except ScanBudgetExceeded as exc:
            errors.append(f"{rule}: {exc}")

    available = {film["role"]: film for film in films if film["role"] not in ambiguous}
    rows = {row["layer"]: row for row in copper_checks}
    mask_rows = {row["layer"]: row for row in mask_checks}
    for role, film in available.items():
        copper = role.startswith("copper")
        mask = role.startswith("mask")
        if not copper and not mask:
            continue
        row = rows.get(role, {}) if copper else mask_rows.get(role, {})
        width = row.get("width_limit_mm") if copper else None
        gap = row.get("spacing_limit_mm") if copper else row.get("capability")
        scan = dict(layer=role, rule="boundary_topology", complete=False)
        stats.append(scan)
        if width or gap:
            try:
                for candidate in topology_candidates(film["geometry"], width, gap, limits=limits, stats=scan):
                    is_width = candidate["kind"] == "width"
                    field = ("gerber_copper_neck" if is_width else "gerber_copper_slot") if copper else "gerber_mask_web"
                    item = ("Gerber 铜皮窄颈候选" if is_width else "Gerber 铜皮窄槽候选") if copper else "Gerber 连通开窗阻焊桥候选"
                    emit(film, candidate["point"], item, field, candidate["measured"],
                         candidate["required"], "warn_limit",
                         "实际相向边界距离；包含同一连通区域凹槽/孔洞；非完整骨架测量，需 CAM 复核")
            except ScanBudgetExceeded as exc:
                errors.append(f"{role}: {exc}")
        coverage.append(dict(rule="boundary_topology", layer=role,
                             status="partial" if scan["complete"] else "incomplete",
                             note="已扫描边界候选，非完整最小线宽/槽宽证明"))

    density_options = options.get("copper_balance", {})
    if not isinstance(density_options, dict):
        raise ValueError("copper_balance 配置必须为对象")
    cell_mm = float(density_options.get("cell_mm", 10))
    max_delta = density_options.get("max_delta_percent")
    if not isfinite(cell_mm) or cell_mm <= 0:
        raise ValueError("cell_mm 必须为正有限数")
    if max_delta is not None:
        max_delta = float(max_delta)
        if not isfinite(max_delta) or not 0 <= max_delta <= 100:
            raise ValueError("max_delta_percent 必须在 0～100（百分点）")
    for role, film in available.items():
        if not role.startswith("copper"):
            continue
        if outline.is_empty:
            coverage.append(dict(rule="copper_density", layer=role, status="missing",
                                 note="缺有效封闭板框，未使用铜包围盒估算"))
            continue
        try:
            density = copper_density(film["geometry"], outline, cell_mm, limits)
            density.update(layer=role, index=film.get("copper_index") or rows.get(role, {}).get("index"),
                           source=film["path"])
            densities.append(density)
            coverage.append(dict(rule="copper_density", layer=role, status="measured",
                                 note="总面积/网格实际布尔裁切；铜厚/压合翘曲模型不在本规则内"))
        except ScanBudgetExceeded as exc:
            errors.append(f"{role} 铜平衡: {exc}")
            coverage.append(dict(rule="copper_density", layer=role, status="incomplete", note=str(exc)))
    by_index = {row["index"]: row for row in densities if row["index"]}
    # Require the stackup to establish mirror pairs. Do not infer from imported file count.
    if layers:
        count = max(row["index"] for row in layers)
        for i in range(1, count // 2 + 1):
            j = count + 1 - i
            first, second = by_index.get(i), by_index.get(j)
            if not first or not second:
                errors.append(f"L{i}/L{j}: 镜像铜层密度缺失，铜平衡未完成")
                continue
            delta = abs(first["density_percent"] - second["density_percent"])
            second_cells = {(c["ix"], c["iy"]): c for c in second["cells"]}
            cell_deltas = []
            for cell in first["cells"]:
                other = second_cells[(cell["ix"], cell["iy"])]
                value = abs(cell["density_percent"] - other["density_percent"])
                cell_deltas.append(value)
                if max_delta is not None and value > max_delta:
                    emit(available[first["layer"]], Point(cell["x_mm"], cell["y_mm"]),
                         "Gerber 镜像层局部铜平衡", "gerber_copper_balance", value, max_delta, "warn_limit",
                         f"L{i}/L{j} 同一网格铺铜率差值超过显式配置；需板厂评估翘曲，不自行设通用下限",
                         unit="百分点", comparison="max")
            balance.append(dict(first_layer=first["layer"], second_layer=second["layer"],
                                delta_percent=delta, max_cell_delta_percent=max(cell_deltas, default=0),
                                capability=max_delta, status="measured" if max_delta is None else
                                "warn_limit" if max([delta, *cell_deltas]) > max_delta else "pass"))
            if max_delta is not None and delta > max_delta:
                emit(available[first["layer"]], outline.representative_point(), "Gerber 镜像层总铜平衡",
                     "gerber_copper_balance_total", delta, max_delta, "warn_limit",
                     f"L{i}/L{j} 总铺铜率差值；按显式配置评估，不能替代压合/翘曲模型",
                     unit="百分点", comparison="max")
    coverage.append(dict(rule="copper_balance", status="measured" if balance else "missing",
                         note="未配置 max_delta_percent 仅统计，不作制造 PASS/FAIL；需板厂确认"))

    metadata = options.get("drills", {})
    if not isinstance(metadata, dict):
        raise ValueError("drills 配置必须为文件相对路径映射")
    drill_checks = options.get("drill_checks", bool(options.get("drill_directory") or metadata)) is True
    hole_records = []
    errors.extend(drill_errors)
    for drill in drills:
        drill_layers.append(dict(path=drill["path"], role="drill", objects=len(drill["holes"]), warnings=drill["warnings"]))
        if not drill["holes"]:
            errors.append(f"{drill['path']}: 钻孔文件为空，不能确认钻孔覆盖")
        hole_records.extend((drill, hole) for hole in drill["holes"])
    if not hole_records:
        if drill_checks:
            errors.append("缺可用 Excellon 孔图形，孔环/钻孔重叠未检查；BRD Artwork 不自动包含 NC Drill")
            coverage.append(dict(rule="drill_geometry", status="missing", note="需要同版本 Excellon 及孔元数据"))
        else:
            coverage.append(dict(rule="drill_geometry", status="not_applicable",
                                 note="Gerber 独立分析未要求 Excellon 钻孔检查；未读取钻孔，不列为缺陷或资料缺口"))
    else:
        coverage.append(dict(rule="drill_geometry", status="partial", note="钻孔图形已读取；跨层和对齐按显式元数据"))
    shapes = [hole["geometry"] for _, hole in hole_records]
    for i, j in pairs(shapes, .004, "drill_overlap"):
        first, a = hole_records[i]
        second, b = hole_records[j]
        if first["path"] != second["path"] and not (a["alignment_confirmed"] and b["alignment_confirmed"]):
            continue  # No unverified cross-file coordinate comparisons.
        spans_known = all(hole["start_layer"] is not None for hole in (a, b))
        if spans_known and max(a["start_layer"], b["start_layer"]) >= min(a["end_layer"], b["end_layer"]):
            continue  # Stacked blind vias meeting at a layer are not overlapping drill volumes.
        if not a["geometry"].intersects(b["geometry"]):
            continue
        duplicate = a["geometry"].equals(b["geometry"])
        overlap = a["geometry"].intersection(b["geometry"])
        total_layers = max((row["index"] for row in layers), default=0)
        through = spans_known and total_layers and all(h["start_layer"] == 1 and h["end_layer"] == total_layers for h in (a,b))
        explicit_forbid = (options.get("hole_process_rules") or {}).get("overlap_policy") == "forbid_shared_volume"
        fail = spans_known and (through or explicit_forbid) and not duplicate and overlap.area > .004 ** 2
        emit(first, overlap.representative_point(), "Excellon 钻孔重叠" if not duplicate else "Excellon 重复孔候选",
             "gerber_drill_overlap", 0, 0, "fail" if fail else "warn_limit",
             f"实际圆孔/槽孔轮廓相交；孔索引 {a['index']}/{b['index']}；"
             + ("跨层范围相交" if spans_known else "跨层未知，只作候选")
              + "; 盲埋孔交叠缺文件政策只作候选；重复孔/工艺重钻需要 CAM 复核", other_source=second["path"])

    copper_by_index = {}
    for role, film in available.items():
        if role.startswith("copper"):
            index = film.get("copper_index") or rows.get(role, {}).get("index")
            if index:
                pieces = polygons(film["geometry"])
                copper_by_index[index] = (film, pieces, STRtree(pieces))
    unknown, processed = 0, 0
    annular_by_scope = {}
    for drill, hole in hole_records:
        if hole["plated"] is False:
            continue
        if (hole["plated"] is not True or hole["process"] is None or hole["start_layer"] is None
                or not hole["alignment_confirmed"]):
            unknown += 1
            continue
        # Inner non-functional pads can be deliberately removed. Without pad/net
        # attribution only the drill-span endpoint pads are mandatory here.
        for index in (hole["start_layer"], hole["end_layer"]):
            thickness = next((row.get("copper_um") for row in layers if row["index"] == index), None)
            required = get_annular_ring_capability(capability, hole["process"], thickness)
            if required is None:
                unknown += 1
                continue
            if index not in copper_by_index:
                unknown += 1
                continue
            film, pieces, tree = copper_by_index[index]
            measured, point = annular_ring(hole["geometry"], film["geometry"], required,
                                           tree=tree, pieces=pieces)
            processed += 1
            identity = (hole["process"], index, film["path"])
            if identity not in annular_by_scope:
                annular_by_scope[identity] = dict(check_key="min_annular_ring" if hole["process"] == "mechanical" else "min_annular_ring_laser",
                    label="机械孔单边孔环" if hole["process"] == "mechanical" else "激光孔单边孔环", scope=f"L{index}",
                    inspected=True, complete=False, source=film["path"], available=True, measured=measured, measured_endpoints=0,
                    required_data="明确镀孔跨度端点铜盘+工具孔轮廓；不包含制造公差与未确认内层功能盘")
            record = annular_by_scope[identity]
            record["measured_endpoints"] += 1
            record["measured"] = min(record["measured"], measured)
            if measured < required + .004:
                fail = measured < required - .004
                emit(film, point, "Gerber/Excellon 实际单边孔环", "gerber_annular_ring", measured,
                     required, "fail" if fail else "warn_limit",
                     f"孔壁到最终铜边界；孔索引 {hole['index']}；钻孔跨度端点 L{index}；"
                     "采用工具孔径（非成品孔推算），不计制造位置公差", drill_source=drill["path"],
                     check_key="min_annular_ring" if hole["process"] == "mechanical" else "min_annular_ring_laser")
    if unknown:
        errors.append(f"{unknown} 个孔/端点缺镀孔属性、工艺、跨层、对齐确认或铜层/能力，孔环未检查")
    if any(not hole["alignment_confirmed"] for _, hole in hole_records):
        errors.append("部分 Excellon 未确认坐标对齐，跨文件钻孔重叠未检查")
    coverage.append(dict(rule="annular_ring", status="partial" if processed else "missing",
                         measured_endpoints=processed, missing=unknown,
                          note="仅明确镀孔跨度端点；内层功能盘/非功能盘依赖焊盘栈和网络属性"))
    from src.domain.pcb_geometry import supplemental_checks
    supplemental_checks(available, hole_records, outline, capability, layers, options, limits,
                         emit, pairs, coverage, errors, object_rule_bundle=object_rule_bundle,
                         design_rule_bundle=design_rule_bundle)
    from src.domain.hole_manufacturing import scan_hole_manufacturing
    process_holes = [dict(hole, source=drill["path"], brd_alignment=drill.get("brd_alignment", False))
                     for drill, hole in hole_records]
    # Same-BRD native identities are additional evidence only when native
    # alignment is established. Do not double count raw and matched NC holes.
    native_data = options.get("manufacturing_holes") or {}
    if native_data.get("holes") and (native_data.get("unit") != "mm" or native_data.get("coordinate_system") != "gerber"
                                    or native_data.get("alignment_confirmed") is not True):
        errors.append("BRD 孔对象与制造底片未确认毫米对齐，未合并孔工艺测量")
    for native in native_data.get("holes", []) if (native_data.get("unit") == "mm" and native_data.get("coordinate_system") == "gerber"
                                                 and native_data.get("alignment_confirmed") is True) else []:
        from shapely.geometry import Polygon
        obj = dict(native, geometry=Polygon(native["outline"]))
        matches = [h for h in process_holes if h.get("start_layer") == obj.get("start_layer")
            and h.get("end_layer") == obj.get("end_layer") and h["geometry"].hausdorff_distance(obj["geometry"]) <= .002
            and h["geometry"].centroid.distance(obj["geometry"].centroid) <= .00001]
        if len(matches) == 1:
            match = matches[0]
            for key in ("resin_filled","is_large","net"):
                if match.get(key) not in (None, "") and obj.get(key) not in (None, "") and match[key] != obj[key]:
                    raise ValueError("原生孔属性与NC逐孔属性冲突："+key)
            match.update({k:v for k,v in obj.items() if v is not None and v != ""})
        elif len(matches) > 1:
            errors.append("原生孔匹配多个NC孔，保留缺口，不按最近孔猜身份")
        else:
            process_holes.append(obj)
    from src.domain.pcba_reference import scan_pcba_reference, PCBABudgetExceeded, CHECKS as PCBA_CHECKS
    pcba_holes = [(dict(path=h.get("source", "原生孔")), h) for h in process_holes]
    try:
        scan_pcba_reference(available, pcba_holes, dict(options, _pcba_board_outline=outline), layers, emit, pairs, coverage, errors, limits)
    except PCBABudgetExceeded as exc:
        errors.append(str(exc))
        for key, (label, need) in PCBA_CHECKS.items():
            coverage.append(dict(rule="pcba_"+key, label=label, status="incomplete", checked=0,
                note=str(exc)+"；此前已发现的问题保留，本类检查未完成", required_data=need))
        from src.domain.pcba_assembly import CHECKS as ASSEMBLY_CHECKS
        for key, (label, need) in ASSEMBLY_CHECKS.items():
            coverage.append(dict(rule="assembly_"+key, label=label, status="incomplete", checked=0,
                note=str(exc)+"；此前已发现的问题保留，本类检查未完成", required_data=need))
        from src.domain.pcba_739 import CHECKS as EXTRA_CHECKS
        for key,(label,need) in EXTRA_CHECKS.items():
            coverage.append(dict(rule='assembly_'+key,label=label,status='incomplete',checked=0,note=str(exc),required_data=need))
    process = scan_hole_manufacturing(process_holes, list(available.values()),
        max((r["index"] for r in layers), default=0), options, outline, limits)
    remaining = max(0, limits.max_findings-len(checks))
    checks.extend(process["checks"][:remaining])
    if len(process["checks"]) > remaining:
        truncated = True
        errors.append("孔工艺与制造发现总量超过预算，报告未完整")
    coverage.extend(process["coverage"])
    errors.extend(process["errors"])
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    try:
        feature = scan_manufacturing_features(available, hole_records, outline, capability, layers, options, limits, emit)
    except ScanBudgetExceeded as exc:
        feature = dict(measurements=[], evidence=[])
        errors.append(str(exc))
        coverage.append(dict(rule="manufacturing_features", status="incomplete", note=str(exc), required_data="提高预算并重新执行；未完成不放行"))
    if truncated:
        coverage.append(dict(rule="finding_budget", status="incomplete", note="问题报告截断，不能自动放行"))
    from src.domain.capability_inspection import evaluate_capabilities
    capability_rows = evaluate_capabilities(capability, inputs=options.get("capability_inputs")) if "capability_inputs" in options else []
    supplied_paths = {r["capability_path"] for r in options.get("capability_inputs", [])}
    capability_rows = [r for r in capability_rows if r["capability_path"] in supplied_paths]
    from src.domain.capability_inspection import guard_reference_measurements
    guard_reference_measurements(capability,checks,options.get("capability_inputs",[]))
    guard_reference_measurements(capability,feature["measurements"],options.get("capability_inputs",[]))
    from src.domain.pcb_rules import silk_failure_status
    for collection in (checks,feature["measurements"]):
        for row in collection:
            if row.get("capability_path")=="silkscreen/min_clearance" and row.get("status")=="fail":
                row["status"]=silk_failure_status(capability,"min_clearance",options.get("silkscreen_method"),row["measured"],.004)
    if not drill_checks:
        drill_rules = {"drill_geometry", "annular_ring", "drill_tool_diameter",
                       "npth_to_edge", "npth_to_copper", "different_net_hole_spacing"}
        for row in coverage:
            if row.get("rule") in drill_rules or str(row.get("rule", "")).startswith("hole_process_"):
                row.update(status="not_applicable", checked=row.get("checked", 0), missing=0,
                           note="Gerber 独立分析未要求 Excellon 钻孔检查；未作为缺陷或资料缺口")
    return dict(checks=checks, errors=errors, scan_stats=stats, coverage=coverage, capability_input_rows=capability_rows,
                copper_density=densities, copper_balance=balance, drill_layers=drill_layers,
                hole_measurements=process["measurements"], hole_process_rules=process["rules"],
                manufacturing_measurements=feature["measurements"], inspection_evidence=list(annular_by_scope.values())+feature["evidence"])
