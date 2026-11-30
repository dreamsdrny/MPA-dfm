"""File-evidence manufacturing measurements and missing-rule/input explanations.

Only checks with actual geometry or explicitly confirmed measurements run.
Observed design geometry is not evidence of as-built production tolerances.
"""
from math import isfinite

from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree

from src.domain.pcb_rules import _to_mm
from src.domain.layout_geometry import polygons, nearby_pairs, ScanBudgetExceeded

TOLERANCE = .004

# path -> (canonical check, Chinese label, unit, comparison). These are FILE
# capability paths, not embedded guessed fabrication thresholds.
MEASURED_RULES = {
    "panel/max_working_panel": ("max_working_panel", "最大工作板尺寸", "mm", "max_pair"),
    "panel/max_set": ("max_set", "最大SET尺寸", "mm", "max_pair"),
    "panel/min_set": ("min_set", "最小SET尺寸", "mm", "min_pair"),
    "panel/max_array": ("max_array", "最大阵列尺寸", "mm", "max"),
    "panel/min_pcs": ("panel_min_pcs", "最小拼板数量", "count", "min"),
    "panel/set_to_set_min_gap": ("set_to_set_min_gap", "SET间距", "mm", "min"),
    "panel/set_min_tooling_rail": ("set_min_tooling_rail", "SET定位工艺边", "mm", "min"),
    "panel/set_min_waste_rail": ("set_min_waste_rail", "SET废料边", "mm", "min"),
    "panel/panel_waste_rail": ("panel_waste_rail", "工作板废料边", "mm", "min"),
    "panel/min_breakaway_rail": ("process_edge_mm", "最小工艺边", "mm", "min"),
    "routing/min_routing_width": ("min_routing_width", "最小锣槽宽", "mm", "min"),
    "routing/min_waste_width": ("min_waste_width", "最小废料宽", "mm", "min"),
    "routing/outline_tolerance": ("outline_tolerance", "外形尺寸偏差", "mm", "max"),
    "coverlay/min_drill": ("coverlay_drill", "覆盖膜最小钻孔", "mm", "min"),
    "coverlay/min_window_rect": ("coverlay_window", "覆盖膜矩形开窗", "mm", "min_pair"),
    "coverlay/min_window_spacing": ("coverlay_spacing", "覆盖膜开窗间距", "mm", "min"),
    "coverlay/window_to_pad": ("coverlay_to_pad", "覆盖膜开窗到焊盘", "mm", "min"),
    "coverlay/window_to_trace": ("coverlay_to_trace", "覆盖膜开窗到线路", "mm", "min"),
    "coverlay/alignment_tol": ("coverlay_alignment", "覆盖膜对准偏差", "mm", "max"),
    "coverlay/squeeze_per_side": ("squeeze_per_side", "覆盖膜单边溢胶量", "mm", "max"),
    "coverlay/max_glue_copper_ratio": ("max_glue_copper_ratio", "胶厚与铜厚比", "ratio", "max"),
    "lamination/rigid_flex_squeeze/pi_process": ("pi_process", "PI工艺溢胶量", "mm", "max"),
    "lamination/rigid_flex_squeeze/non_pi_process": ("non_pi_process", "非PI工艺溢胶量", "mm", "max"),
    "lamination/rigid_flex_squeeze/cvl_camera_module": ("cvl_camera_module", "摄像模组覆盖膜溢胶量", "mm", "max"),
    "lamination/layer_registration": ("layer_registration", "层间对准偏差", "mm", "max"),
    "drill/laser_registration": ("laser_registration", "激光钻孔对准偏差", "mm", "max"),
    "drill/hole_wall_roughness": ("hole_wall_roughness", "孔壁粗糙度", "mm", "max"),
    "plating/blind_via_fill_aspect": ("blind_via_fill_aspect", "盲孔填孔深径比", "ratio", "max"),
    "plating/blind_via_fill_rate": ("blind_via_fill_rate", "盲孔填孔率", "percent", "min"),
    "plating/blind_via_fill_dimple": ("blind_via_fill_dimple", "盲孔凹陷深度", "mm", "max"),
    "plating/plating_uniformity": ("plating_uniformity", "镀层不均匀量", "capability_unit", "max"),
    "plating/pth_aspect_ratio": ("pth_aspect_ratio", "通孔深径比", "ratio", "max"),
    "plug_hole/ink_plug_depth": ("ink_plug_depth_percent", "油墨塞孔深度", "percent", "min"),
    "plug_hole/resin_plug_depth": ("resin_plug_depth_percent", "树脂塞孔深度", "percent", "min"),
    "plug_hole/resin_plug_cap_copper": ("resin_plug_cap_copper", "树脂塞孔盖铜厚度", "mm", "min"),
    "plug_hole/plug_aspect_ratio": ("plug_hole_aspect_ratio", "塞孔深径比", "ratio", "max"),
    "plug_hole/plug_alignment": ("plug_alignment", "塞孔对准偏差", "mm", "max"),
    "silkscreen/ink_max_thickness": ("silkscreen_ink_max", "丝印油墨最大厚度", "mm", "max"),
    "silkscreen/ink_min_thickness": ("silkscreen_ink_min", "丝印油墨最小厚度", "mm", "min"),
    "stiffener/steel_alignment_tol": ("steel_alignment_tol", "钢片补强对准偏差", "mm", "max"),
    "stiffener/pi_alignment_tol": ("pi_alignment_tol", "PI补强对准偏差", "mm", "max"),
}


def _node(capability, path):
    value = capability
    for part in path.split("/"):
        value = value.get(part, {}) if isinstance(value, dict) else {}
    return value


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
        raise ValueError("实测值必须为非负有限数")
    return float(value)


def _polygon(value, label):
    if not isinstance(value, (list, tuple)) or len(value) < 3 or any(not isinstance(p, (list, tuple)) or len(p) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) for v in p) for p in value):
        raise ValueError(label+"需要有限毫米二维轮廓")
    shape = Polygon(value)
    if shape.is_empty or not shape.is_valid or shape.area <= 0:
        raise ValueError(label+"轮廓无效")
    return shape


def scan_manufacturing_features(available, holes, outline, capability, layers, options, limits, emit):
    measurements, evidence = [], []

    def checkpoint():
        if len(evidence) >= limits.max_findings * 2:
            raise ScanBudgetExceeded("制造检查证据数量超预算，检查未完成")

    def record(key, label, film, actual, required, unit="mm", comparison="min", scope="", complete=False,
               point=None, note="", path="", source=""):
        checkpoint()
        if len(measurements) >= limits.max_findings:
            raise ScanBudgetExceeded("制造量测记录超预算，检查未完成")
        # Only reconstructed polygon geometry has the ±0.004 mm comparison
        # band. Do not assign that tolerance to a declared production sample.
        tolerance = TOLERANCE if unit == "mm" and (film is not None or point is not None) else 1e-9
        status = "review" if required is None else ("fail" if (actual < required-tolerance if comparison == "min" else actual > required+tolerance)
            else "warn_limit" if abs(actual-required) <= tolerance else "pass")
        # Measurement documents do not imply a board coordinate. Never invent
        # (0,0) as the defect location for a physical/process sample.
        has_point = point is not None or film is not None and not film["geometry"].is_empty
        point = point if point is not None else film["geometry"].representative_point() if has_point else None
        source = source or (film or {}).get("path", "")
        measurements.append(dict(check_key=key, item=label, layer=scope or (film or {}).get("role", ""),
            measured=actual, capability=required, unit=unit, status=status, source=source, note=note,
            capability_path=path, x_mm=point.x if point is not None else None, y_mm=point.y if point is not None else None, comparison=comparison))
        evidence.append(dict(check_key=key, label=label, scope=scope or (film or {}).get("role", ""), inspected=required is not None,
            available=True, complete=complete and required is not None, source=source, measured=actual,
            required_data="" if required is not None else "缺少板厂文件中明确数值/单位规则", note=note, capability_path=path))
        if required is not None and status in ("fail", "warn_limit") and has_point:
            witness = film or dict(role=scope or "文件实测", path=source, brd_alignment=False)
            emit(witness, point, label, "measured_"+key, actual, required, status, note, unit=unit,
                 check_key=key, comparison="max" if comparison == "max" else "min")

    def absent(key, label, need, scope="", source=""):
        checkpoint()
        evidence.append(dict(check_key=key, label=label, scope=scope, inspected=False, complete=False,
                             source=source, required_data=need, note=need))

    # Tool diameter and ring checks already exist, but used to emit only defects.
    # Supply distinct mechanical/laser evidence even when nothing fails.
    for process, key, label, capkey in (("mechanical", "min_mech_drill", "最小机械工具孔径", "min_mech_drill"),
        ("mechanical", "max_mech_drill", "最大机械工具孔径", "max_mech_drill"),
        ("laser", "min_laser_via", "最小激光工具孔径", "min_laser_via")):
        candidates = [(d, h) for d, h in holes if h.get("process") == process]
        if candidates:
            drill, hole = (max if key.startswith("max") else min)(candidates, key=lambda r: r[1]["diameter_mm"])
            # Existing scanner emits failures; this evidence is non-duplicating.
            actual, required = hole["diameter_mm"], _to_mm(capability.get("drill", {}).get(capkey))
            evidence.append(dict(check_key=key, label=label, scope="明确"+process+"孔", inspected=required is not None,
                complete=not any(h.get("process") is None for _, h in holes), available=True, source=drill["path"],
                measured=actual, required_data="NC工具孔径+明确mechanical/laser工艺；不证明成品孔公差"))
            measurements.append(dict(check_key=key, item=label, measured=actual, capability=required, source=drill["path"],
                layer="drill", unit="mm", status="measured", note="已读取并比较的工具孔径；判定见原始问题", capability_path="drill/"+capkey))
        else:
            absent(key, label, "需NC Drill及明确钻孔工艺；不以孔径/名字猜机械或激光")
    # Explicit blind-via process is separate from generic laser-via diameter.
    total_layers = max((r["index"] for r in layers), default=0)
    laser_blind = [(d, h) for d, h in holes if h.get("process") == "laser" and total_layers
        and type(h.get("start_layer")) is int and type(h.get("end_layer")) is int
        and 1 <= h["start_layer"] < h["end_layer"] <= total_layers
        and (h["start_layer"] == 1) != (h["end_layer"] == total_layers)]
    if laser_blind:
        drill, hole = min(laser_blind, key=lambda r: r[1]["diameter_mm"])
        record("min_laser_blind", "最小激光盲孔工具孔径", drill, hole["diameter_mm"],
            _to_mm(capability.get("drill", {}).get("min_laser_blind")), point=hole["geometry"].centroid,
            note="明确laser工艺+已确认总层数与表面起止跨度；不把所有盲埋孔当激光", path="drill/min_laser_blind")
    else:
        absent("min_laser_blind", "最小激光盲孔", "需明确laser工艺及到表面的盲孔跨度；无数据不声称无盲孔")

    # Through/blind and blind/blind wall distances need BOTH explicit nets and
    # a common depth interval. Separate depth spans and same-net connections
    # are not manufacturing shorts.
    classified = []
    for drill, hole in holes:
        a, b = hole.get("start_layer"), hole.get("end_layer")
        if (not total_layers or hole.get("plated") is not True or not hole.get("net")
                or hole.get("alignment_confirmed") is not True or type(a) is not int or type(b) is not int
                or not 1 <= a < b <= total_layers):
            continue
        kind = "through" if a == 1 and b == total_layers else "blind" if (a == 1) != (b == total_layers) else "buried"
        classified.append((drill, hole, kind))
    for key, label, capkey, allowed in (("pth_to_blind_spacing", "通孔到盲孔孔壁间距", "pth_to_blind", {"through", "blind"}),
        ("blind_to_blind_spacing", "盲孔到盲孔孔壁间距", "blind_to_blind", {"blind"})):
        required = _to_mm(capability.get("trace", {}).get("hole_to_hole_spacing", {}).get(capkey))
        eligible = [r for r in classified if r[2] in allowed]
        if required is not None and eligible:
            evidence.append(dict(check_key=key, label=label, scope="明确网络/共同层段的孔对", inspected=True,
                complete=False, source="NC+孔元数据", required_data="仅明确类别/网络/跨度孔对；未知类别与未配准资料仍需复核"))
            for i, j in nearby_pairs([h[1]["geometry"] for h in eligible], required+TOLERANCE, limits):
                d, a, akind = eligible[i]
                _, b, bkind = eligible[j]
                if ({akind,bkind} != allowed or a["net"] == b["net"]
                        or max(a["start_layer"],b["start_layer"]) >= min(a["end_layer"],b["end_layer"])):
                    continue
                record(key, label, d, a["geometry"].distance(b["geometry"]), required, point=a["geometry"].centroid,
                    note="孔壁距离；不同明确网络且实际钻孔层段相交，不是中心距", path="trace/hole_to_hole_spacing/"+capkey)
        else:
            absent(key, label, "需明确镀孔类型、网络、起止层、总层数、配准与该类别板厂规则")

    # Test pads are explicitly identified objects, never inferred from circular
    # paste or similar-looking copper. Verify identity geometry against copper.
    test_data = options.get("test_pad_geometry", {})
    if not isinstance(test_data, dict):
        raise ValueError("test_pad_geometry必须为对象")
    test_pads = test_data.get("pads", [])
    if not isinstance(test_pads, list) or len(test_pads) > 100000:
        raise ValueError("test_pad_geometry.pads数量/格式无效")
    if (test_data.get("unit") == "mm" and test_data.get("coordinate_system") == "gerber"
            and test_data.get("alignment_confirmed") is True):
        for row in test_pads:
            if not isinstance(row, dict) or not row.get("id") or row.get("method") not in ("2wire", "4wire"):
                raise ValueError("测试焊盘必须有id及明确2wire/4wire测试方式")
            role = {"TOP":"copper_top", "BOTTOM":"copper_bottom"}.get(row.get("side"))
            film = available.get(role)
            key = "test_pad_2wire" if row["method"] == "2wire" else "test_pad_4wire"
            shape = _polygon(row.get("outline"), "测试焊盘")
            if not film or not film["geometry"].buffer(.002).covers(shape):
                absent(key, "电测焊盘", "BRD明确测试焊盘与本轮最终铜形状/面别不一致，未判定", role or "未知面")
                continue
            rect = list(shape.minimum_rotated_rectangle.exterior.coords)
            sides = sorted(Point(a).distance(Point(b)) for a,b in zip(rect,rect[1:]))
            capnode = capability.get("test", {}).get("min_pad_"+row["method"], {})
            cap = capnode.get("value")
            targets = cap if isinstance(cap, (list, tuple)) else [cap]
            if row["method"] == "4wire" and len(targets) == 2:
                for axis, actual, target in zip(("短边","长边"), (sides[0],sides[-1]),sorted(targets)):
                    record(key, "四线测试焊盘"+axis, film, actual, _to_mm(dict(value=target,unit=capnode.get("unit"))),
                        point=shape.centroid, note="明确四线测试对象，旋转矩形尺寸；不证明探针可达性", path="test/min_pad_4wire")
            elif row["method"] == "2wire":
                record(key, "二线测试焊盘短边", film, sides[0], _to_mm(capnode), point=shape.centroid,
                    note="明确二线测试对象；异形轮廓/探针可达性另行复核", path="test/min_pad_2wire")
            else:
                absent(key, "四线测试焊盘", "板厂规则没有有效二维四线焊盘尺寸，未套二线规则", role)
    for key, label in (("test_pad_2wire", "二线测试焊盘"),("test_pad_4wire","四线测试焊盘")):
        if not any(r["check_key"] == key for r in evidence):
            absent(key, label, "需BRD明确测试属性、测试方式、真实外层铜盘、尺寸及坐标对齐；不以锡膏圆形猜测试点")

    # Minimum standalone mask opening and silk component gap are real geometry,
    # not fabricated character identity or finished-process measurements.
    for role, film in available.items():
        if role in ("mask_top", "mask_bottom"):
            pieces = polygons(film["geometry"])
            required = _to_mm(capability.get("solder_mask", {}).get("min_opening"))
            if not pieces:
                absent("solder_mask_opening", "最小阻焊开窗", "该面开窗图形缺失/为空", role)
            for piece in pieces:
                rect = piece.minimum_rotated_rectangle
                coords = list(rect.exterior.coords)
                width = min(Point(a).distance(Point(b)) for a, b in zip(coords, coords[1:]))
                record("solder_mask_opening", "Gerber最小阻焊开窗短边", film, width, required, point=piece.representative_point(),
                    complete=False, note="独立开窗最小旋转矩形短边；异形/连通开窗窄颈仍需拓扑复核，不证明全局最小宽度", path="solder_mask/min_opening")
        if role in ("silkscreen_top", "silkscreen_bottom"):
            pieces = polygons(film["geometry"])
            required = _to_mm(capability.get("silkscreen", {}).get("min_clearance"))
            if pieces and required is not None:
                evidence.append(dict(check_key="silkscreen_clearance", label="丝印独立图形间隙", scope=role,
                    inspected=True, complete=False, source=film["path"], required_data="只检查独立图形，需字符身份才能证明文字间隙"))
                for i, j in nearby_pairs(pieces, required+TOLERANCE, limits):
                    record("silkscreen_clearance", "Gerber独立丝印图形间隙", film, pieces[i].distance(pieces[j]), required,
                        point=pieces[i].representative_point(), note="独立丝印图形边缘间隙；不是字符分割或笔画宽度", path="silkscreen/min_clearance")

    # Explicitly mapped coverlay is NOT ordinary soldermask. File identity and
    # side must be supplied (or X2 Coverlay); a similar filename is insufficient.
    for side in ("top", "bottom"):
        film = available.get("coverlay_"+side)
        if film is None:
            continue
        pieces = polygons(film["geometry"])
        node = capability.get("coverlay", {}).get("min_window_rect", {})
        dimensions = node.get("value")
        if pieces:
            for piece in pieces:
                rect = list(piece.minimum_rotated_rectangle.exterior.coords)
                sides = sorted(Point(a).distance(Point(b)) for a,b in zip(rect, rect[1:]))
                targets = sorted(dimensions) if isinstance(dimensions, (list, tuple)) and len(dimensions)==2 and node.get("unit")=="mm" else (None,None)
                for axis, actual, target in zip(("短边", "长边"), (sides[0],sides[-1]), targets):
                    record("coverlay_window", "覆盖膜开窗"+axis, film, actual, target, point=piece.representative_point(),
                        note="文件明确Coverlay层；最小旋转矩形尺寸，异形开窗实际窄颈未证明", path="coverlay/min_window_rect")
            required = _to_mm(capability.get("coverlay", {}).get("min_window_spacing"))
            if required is not None:
                evidence.append(dict(check_key="coverlay_spacing", label="覆盖膜独立开窗间距", scope=film["role"], inspected=True,
                    complete=False, source=film["path"], required_data="独立开窗图形；连通开窗内部狭缝/字符轮廓另行复核"))
                for i,j in nearby_pairs(pieces, required+TOLERANCE, limits):
                    record("coverlay_spacing", "覆盖膜开窗边沿间距", film, pieces[i].distance(pieces[j]), required,
                        point=pieces[i].representative_point(), note="已明确Coverlay层的独立开窗边沿，不借用阻焊桥阈值", path="coverlay/min_window_spacing")
        else:
            absent("coverlay_window", "覆盖膜开窗", "明确Coverlay层为空，不证明无开窗", film["role"])
        # Pad and trace identities must be present in this aligned input; nearest
        # copper islands alone do not establish component/trace function.
        for data_key, list_key, check, label, rule in (
            ("pad_geometry", "pads", "coverlay_to_pad", "覆盖膜开窗到焊盘", "window_to_pad"),
            ("trace_geometry", "traces", "coverlay_to_trace", "覆盖膜开窗到线路", "window_to_trace")):
            objects = options.get(data_key, {})
            if not isinstance(objects, dict):
                raise ValueError(data_key+"必须为对象")
            aligned = objects.get("unit")=="mm" and objects.get("coordinate_system")=="gerber" and objects.get("alignment_confirmed") is True
            outlines = objects.get(list_key, [])
            if not isinstance(outlines, list) or len(outlines) > 100000 or any(not isinstance(obj, dict) for obj in outlines):
                raise ValueError(data_key+"对象列表无效")
            required = _to_mm(capability.get("coverlay", {}).get(rule))
            copper = available.get("copper_"+side)
            if not aligned or not copper or not pieces or required is None:
                absent(check, label, "需Coverlay层、同面最终铜、明确对象/毫米对齐及板厂规则", film["role"])
                continue
            tree = STRtree(pieces)
            checked = 0
            for obj in outlines:
                checkpoint()
                # Internal objects do not belong to either exterior coverlay.
                layer = obj.get("layer")
                outer_index = 1 if side=="top" else total_layers
                if type(layer) is not int or layer != outer_index:
                    continue
                if not isinstance(obj.get("id"), str) or not obj["id"].strip():
                    raise ValueError("覆盖膜关联对象必须有有效id/layer/outline")
                shape = _polygon(obj.get("outline"), "覆盖膜关联对象")
                if not copper["geometry"].buffer(.002).covers(shape):
                    absent(check, label, "对象轮廓与同面最终铜不一致，未按最近图形猜身份", film["role"])
                    continue
                # A wholly covered pad cannot be assumed to require exposure.
                # Callers must identify expected exposure (SMD/fixture policy).
                if obj.get("coverlay_open_required") is not True:
                    absent(check,label,"缺对象coverlay_open_required明确工艺，不猜覆盖/露铜意图",film["role"])
                    continue
                indices=list(tree.query(shape, predicate="intersects"))
                if not indices:
                    record(check,label,film,0,required,point=shape.centroid,note="明确要求露铜的对象没有相交覆盖膜开窗，需复核遗漏/版本",path="coverlay/"+rule)
                else:
                    opening=pieces[int(indices[0])] if len(indices)==1 else None
                    if opening is None:
                        absent(check,label,"对象跨多个开窗，未猜正确开窗，需复核",film["role"])
                        continue
                    gap=shape.distance(opening.boundary) if opening.covers(shape) else 0
                    record(check,label,film,gap,required,point=shape.centroid,
                        note="明确要求露铜对象到对应Coverlay开窗边界的放大量；不是油墨阻焊规则",path="coverlay/"+rule)
                checked+=1
            if not checked:
                absent(check,label,"无明确属于该外层且要求露铜的对象，不能证明已全板检查",film["role"])

    if not outline.is_empty:
        routing = capability.get("routing", {})
        sizes = routing.get("min_board_size", {}).get("value")
        if options.get("outline_role") != "single_board":
            absent("min_board_size", "最小单板尺寸", "需outline_role:single_board确认成型轮廓是单板，不把拼板Profile当单板")
        elif isinstance(sizes, (list, tuple)) and len(sizes) == 2 and routing["min_board_size"].get("unit") == "mm":
            rect = list(outline.minimum_rotated_rectangle.exterior.coords)
            actuals = sorted({round(Point(a).distance(Point(b)), 9) for a, b in zip(rect, rect[1:])})
            if len(actuals) == 1:
                actuals *= 2
            for axis, actual, required in zip(("短边", "长边"), (actuals[0], actuals[-1]), sorted(sizes)):
                record("min_board_size", "最小单板尺寸"+axis, None, actual, _number(required), scope="封闭成型轮廓",
                    source="Gerber Profile", point=outline.representative_point(), note="单板封闭轮廓旋转包围尺寸，不当作SET或工作板尺寸", path="routing/min_board_size")
        else:
            absent("min_board_size", "最小单板尺寸", "板厂缺少有效二维单板尺寸规则")
        hole_edge = _to_mm(routing.get("min_hole_to_edge"))
        for drill, hole in holes:
            if hole.get("alignment_confirmed") is not True:
                continue
            actual = hole["geometry"].distance(outline.boundary) if outline.covers(hole["geometry"]) else 0
            record("min_hole_to_edge", "锣型孔壁到成型边", drill, actual, hole_edge, point=hole["geometry"].centroid,
                note="明确对齐的孔壁到最终封闭轮廓；独立于NPTH专用规则", path="routing/min_hole_to_edge")
        if not any(row["check_key"] == "min_hole_to_edge" for row in evidence):
            absent("min_hole_to_edge", "孔壁到成型边", "需明确已与Profile对齐的实际孔轮廓")
    # Known geometric paths must remain visible with the actual missing input,
    # including clean scans with no findings, not only defect-triggered rows.
    if outline.is_empty:
        absent("min_board_size", "最小单板尺寸", "缺少封闭Profile成型轮廓；不以铜包围盒代替板尺寸")
        absent("min_hole_to_edge", "孔壁到成型边", "需封闭Profile及明确对齐孔轮廓")
    for key, label in (("solder_mask_opening", "最小阻焊开窗"), ("silkscreen_clearance", "丝印独立图形间隙")):
        if not any(r["check_key"] == key for r in evidence):
            absent(key, label, "缺对应Gerber图层或板厂明确数值规则，未执行此项")

    # For panel, coverlay, fixtures and physical production measurements the
    # evidence must be explicit in the input file with source/unit/confirmation.
    rows = options.get("manufacturing_measurements", [])
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("manufacturing_measurements必须为不超过10000条的数组")
    observed = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("capability_path") not in MEASURED_RULES:
            raise ValueError("制造量测需要受支持的capability_path")
        path = row["capability_path"]
        key, label, unit, comparison = MEASURED_RULES[path]
        if row.get("confirmed") is not True or not isinstance(row.get("source"), str) or not row["source"].strip():
            raise ValueError("制造量测必须确认且提供真实文件/量测来源")
        node = _node(capability, path)
        if not isinstance(node, dict):
            absent(key, label, "板厂规则不是数值/单位节点，未执行比较")
            continue
        if path == "stiffener/pi_alignment_tol":
            method = row.get("process")
            if method not in ("machine", "manual"):
                absent(key, label, "需明确machine/manual贴合工艺才能选择对准规则")
                continue
            node = dict(value=node.get(method), unit=node.get("unit"))
        if path == "panel/min_pcs" and node.get("unit") not in ("count", "pcs"):
            absent(key, label, "板厂PCS规则单位不是count/pcs，原文件单位异常需确认")
            continue
        if unit == "capability_unit":
            unit = node.get("unit")
        if row.get("unit") != unit:
            raise ValueError(f"{path}量测单位必须为{unit}，不自动猜单位")
        if not isinstance(row.get("scope"), str) or not row["scope"].strip():
            raise ValueError("制造量测必须填写scope，明确样本/板区/工艺范围")
        value, cap = row.get("value"), node.get("value")
        observed.add(key)
        if comparison.endswith("pair"):
            if not isinstance(value, list) or len(value) != 2:
                raise ValueError("尺寸量测需要两个数值")
            if not isinstance(cap, (list, tuple)) or len(cap) != 2 or node.get("unit") != "mm":
                absent(key, label, "缺少板厂二维尺寸/单位规则")
                continue
            values, targets = [_number(v) for v in value], [_number(c) for c in cap]
            if row.get("allow_rotation") is True:
                values, targets = sorted(values), sorted(targets)
            for i, (v, c) in enumerate(zip(values, targets)):
                record(key, label, None, v, c, unit, "max" if comparison.startswith("max") else "min",
                    scope=row.get("scope", "文件确认")+f"/轴{i+1}", complete=True, source=row["source"], path=path, note="文件明确尺寸测量，不从板框猜拼板")
        else:
            value = _number(value)
            if unit == "percent" and value > 100:
                raise ValueError("百分比制造量测必须为0至100")
            if unit == "count" and not value.is_integer():
                raise ValueError("制造数量必须为整数")
            required = _to_mm(node) if unit == "mm" else _number(cap) if isinstance(cap, (int, float)) else None
            if key == "blind_via_fill_aspect":
                # Supplier scalar says only "aspect"; existing engine correctly
                # refuses to guess depth/diameter versus diameter/depth or ≥/≤.
                absent(key, label, "板厂纵横比定义与比较方向未明确，量测可保存但不能按猜测上限判定")
                required = None
            if unit not in ("mm", "ratio") and node.get("unit") not in (unit, "pcs" if unit == "count" else unit):
                required = None
            # Thickness-dependent glue ratio needs the explicit finished copper.
            if key == "max_glue_copper_ratio" and node.get("thick_copper_value") is not None:
                copper = row.get("finished_copper_um")
                required = None if copper is None or _number(copper) <= 0 else _number(node["thick_copper_value"] if copper > 55 else cap)
            record(key, label, None, value, required, unit, comparison, scope=row.get("scope", "文件确认"),
                complete=True, source=row["source"], path=path, note="文件明确实测；仅所列样本/范围，不能代表整板生产验收")
    for path, (key, label, unit, comparison) in MEASURED_RULES.items():
        if _node(capability, path) and key not in observed and not any(r["check_key"] == key for r in evidence):
            absent(key, label, "需文件明确的"+label+"测量值/范围/单位和来源；不能从普通BRD/Gerber反推生产实测")
    return dict(measurements=measurements, evidence=evidence)
