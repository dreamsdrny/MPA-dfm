"""Process-aware hole measurements; unknown semantics never create a PASS.

All coordinates and rules are mm. Resin spacing is explicitly CENTER-to-center
(15 mil requested by the user), not hole-wall spacing. No design is modified.
"""
from math import isfinite

from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

from src.domain.layout_geometry import polygons, nearby_pairs, ScanBudgetExceeded, ScanLimits

RESIN_CENTER_MIN_MM = 15 * .0254
TOLERANCE = .004
LABELS = {"resin_center": "树脂塞孔 via 到非塞孔大孔中心距",
          "inner_copper": "Via 孔壁到内层非连接铜",
          "span_overlap": "盲埋孔 / 钻孔跨层重叠",
          "profile_copper": "成型线避铜"}


def process_rules(options):
    rules = options.get("hole_process_rules") or {}
    if not isinstance(rules, dict):
        raise ValueError("hole_process_rules 必须是文件中的工艺规则对象")
    rules = dict(rules)
    for key in ("large_hole_min_mm", "large_hole_diameter_compensation_mm", "inner_copper_min_mm", "profile_copper_min_mm"):
        value = rules.get(key)
        if value is not None:
            if isinstance(value, bool) or not isfinite(float(value)) or float(value) < 0:
                raise ValueError(f"{key} 必须为非负有限毫米值；补偿值为直径增量")
            rules[key] = float(value)
    if rules.get("overlap_policy") not in (None, "forbid_shared_volume", "review"):
        raise ValueError("overlap_policy 仅支持 forbid_shared_volume / review")
    if rules.get("allow_stacked") is not None and not isinstance(rules["allow_stacked"], bool):
        raise ValueError("allow_stacked 必须为布尔值")
    allowed = rules.get("stacked_connection_layers", [])
    if not isinstance(allowed, list) or any(isinstance(i, bool) or not isinstance(i, int) or i < 1 for i in allowed):
        raise ValueError("stacked_connection_layers 必须为正整数铜层号数组")
    # Factory thresholds require a named document, not a hidden software default.
    if any(rules.get(key) is not None for key in (
            "large_hole_min_mm", "large_hole_diameter_compensation_mm", "inner_copper_min_mm",
            "profile_copper_min_mm", "overlap_policy", "allow_stacked")) and not rules.get("source"):
        raise ValueError("孔工艺规则缺 source：请记录原工艺文件/规则来源")
    return rules


def scan_hole_manufacturing(holes, films, layer_count, options=None, outline=None, limits=None):
    """Returns serializable measurements (including pass/review), findings and gaps."""
    options, limits = options or {}, limits or ScanLimits()
    rules = process_rules(options)
    rows, checks, coverage, errors = [], [], [], []
    counts = {key: [0, 0] for key in LABELS}
    source = rules.get("source", "未提供文件工艺规则")
    truncated = False

    def emit(key, a, b=None, actual=None, required=None, status="review", note="", layer="", **extra):
        nonlocal truncated
        if len(rows) >= limits.max_findings:
            truncated = True
            return
        p = a.get("witness") or a["geometry"].centroid
        row = dict(rule=key, item=LABELS[key], field=extra.pop("field", "hole_process_"+key),
                   object_id=a.get("id", ""), other_object_id=(b or {}).get("id", ""),
                   layer=layer or a.get("layer", "drill"), x_mm=p.x, y_mm=p.y,
                   measured=actual, capability=required, unit="mm", status=status,
                   source=a.get("source", ""), rule_source=extra.pop("rule_source", source),
                   brd_alignment=a.get("brd_alignment", False), note=note, **extra)
        rows.append(row)
        counts[key][0 if status in ("pass", "fail", "not_applicable") else 1] += 1
        if status in ("fail", "warn_limit", "review") and actual is not None:
            checks.append(dict(row, status="fail" if status == "fail" else "warn_limit"))

    eligible = []
    for original in holes:
        shape = original.get("geometry")
        if shape is None or shape.is_empty or not shape.is_valid:
            errors.append("孔轮廓无效："+str(original.get("id", "")))
            continue
        hole = dict(original)
        start, end = hole.get("start_layer"), hole.get("end_layer")
        hole["span_known"] = (isinstance(layer_count, int) and not isinstance(layer_count, bool)
            and all(isinstance(i, int) and not isinstance(i, bool) for i in (start, end))
            and 1 <= start < end <= layer_count)
        for flag in ("resin_filled", "is_large", "alignment_confirmed"):
            if hole.get(flag) is not None and not isinstance(hole[flag], bool):
                raise ValueError(flag+" 必须为 true/false，不按文本或名称猜测")
        eligible.append(hole)
    holes = eligible

    # Resin: nearest qualified non-resin large hole for each resin via. A
    # missing definition of 'large', fill state or alignment stays unresolved.
    threshold = rules.get("large_hole_min_mm")
    large = [h for h in holes if h.get("resin_filled") is False and h.get("alignment_confirmed") is True
             and (h.get("is_large") is True or (threshold is not None and h.get("diameter_mm") is not None
                                               and h["diameter_mm"] >= threshold))]
    tree = STRtree([h["geometry"].centroid for h in large]) if large else None
    for a in holes:
        if a.get("kind") != "via" or a.get("resin_filled") is not True:
            continue
        if tree is None or a.get("alignment_confirmed") is not True:
            emit("resin_center", a, required=RESIN_CENTER_MIN_MM, note="缺明确非塞孔大孔清单/大孔定义/坐标对齐；不从孔径猜塞孔")
            continue
        b = large[int(tree.nearest(a["geometry"].centroid))]
        actual = a["geometry"].centroid.distance(b["geometry"].centroid)
        nominal = a["geometry"].distance(b["geometry"])
        compensation = b.get("diameter_compensation_mm")
        if compensation is None:
            compensation = rules.get("large_hole_diameter_compensation_mm")
        if compensation is not None and (isinstance(compensation, bool) or not isfinite(float(compensation)) or float(compensation) < 0):
            raise ValueError("逐孔直径补偿必须为非负有限毫米值")
        compensated = a["geometry"].distance(b["geometry"].buffer(float(compensation)/2)) if compensation is not None else None
        status = "fail" if actual < RESIN_CENTER_MIN_MM-1e-9 else "pass"
        note = (f"中心距 {actual/.0254:.4f} mil；用户指定 min 15 mil（0.381 mm），不是孔边距；"
                f"原孔边距 {nominal:.6f} mm；补偿后孔边距 "
                + (f"{compensated:.6f} mm" if compensated is not None else "未取得直径补偿，未判定补偿风险")
                + "；仅建议工程评估移动 via，不自动改板；成型避铜另项检查")
        emit("resin_center", a, b, actual, RESIN_CENTER_MIN_MM, status, note,
             center_distance_mm=actual, nominal_wall_gap_mm=nominal,
             compensated_wall_gap_mm=compensated, diameter_compensation_mm=compensation,
             rule_source="用户要求：中心距至少15mil；补偿来源："+source)
        if compensated is not None and compensated <= TOLERANCE:
            # Separate physical collision criterion; never report a measured
            # center distance above 15mil as a failure of the center rule.
            emit("resin_center", a, b, compensated, 0, "fail" if compensated == 0 else "warn_limit",
                 "补偿后孔轮廓相交/临界；独立于15mil中心距规则，需工程/CAM复核",
                 field="hole_process_compensated_collision", comparison="no_intersection")
        if compensation is None:
            counts["resin_center"][1] += 1
    if not any(h.get("resin_filled") is True and h.get("kind") == "via" for h in holes):
        counts["resin_center"][1] += 1
    if any(h.get("resin_filled") is None or (h.get("resin_filled") is False and h.get("is_large") is None and threshold is None) for h in holes):
        counts["resin_center"][1] += 1

    # Inner clearance: never treat a connected functional via pad as an
    # unrelated short. Exclude only copper components with proven same-net
    # attribution covering the final polygon, not a guessed nearby pad.
    inner = {int(f["copper_index"]): f for f in films if str(f.get("role", "")).startswith("copper_") and f.get("copper_index")
             and layer_count and 1 < f["copper_index"] < layer_count}
    indices = {}
    for index, film in inner.items():
        pieces = polygons(film["geometry"])
        indices[index] = (pieces, STRtree(pieces))
    work = 0
    for a in holes:
        if a.get("kind") != "via":
            continue
        if not a["span_known"] or a.get("alignment_confirmed") is not True:
            emit("inner_copper", a, note="缺已确认孔跨度/总铜层数/坐标对齐，不能选取参与内层")
            continue
        for index in range(max(2, a["start_layer"]), min(layer_count-1, a["end_layer"])+1):
            film = inner.get(index)
            if film is None:
                emit("inner_copper", a, layer=f"L{index}", note="该内层最终铜图形缺失或未完整解析")
                continue
            pieces, copper_tree = indices[index]
            same_net = [r["geometry"] for r in film.get("net_regions", [])
                        if a.get("net") and r.get("net") == a["net"]]
            same = unary_union(same_net)
            # Expanding nearest queries stop once the distance is proven.
            # A known same-net region can be skipped without scanning the
            # entire board's polygons for each via.
            unconnected, ambiguous = [], False
            candidates = list(copper_tree.query(a["geometry"], predicate="intersects"))
            if not candidates and pieces:
                candidates = [int(copper_tree.nearest(a["geometry"]))]
            ignored = set()
            while candidates:
                piece_index = int(candidates.pop())
                if piece_index in ignored:
                    continue
                ignored.add(piece_index)
                piece = pieces[piece_index]
                work += 1
                if work > limits.max_candidates:
                    truncated = True
                    break
                conflicting = any(r.get("net") and r["net"] != a.get("net") and r["geometry"].intersection(piece).area > .000001
                                  for r in film.get("net_regions", []))
                if not conflicting and not same.is_empty and same.buffer(.000001).covers(piece):
                    # A proven connected island may be nearest; find the next
                    # island, bounded by the same explicit candidate budget.
                    if not candidates and not unconnected:
                        candidates = [i for i in range(len(pieces)) if i not in ignored]
                    continue
                attributed = any(r.get("net") and r["geometry"].buffer(.000001).covers(piece)
                                 for r in film.get("net_regions", []))
                ambiguous |= not attributed or not bool(a.get("net")) or conflicting and not same.is_empty and same.intersects(piece)
                unconnected.append(piece)
                distance = a["geometry"].distance(piece)
                candidates.extend(int(i) for i in copper_tree.query(a["geometry"],predicate="dwithin",distance=distance+TOLERANCE)
                                  if int(i) not in ignored)
                if len(candidates) > limits.max_candidates:
                    truncated = True
                    break
            if work > limits.max_candidates or truncated:
                break
            if not unconnected:
                emit("inner_copper", a, layer=f"L{index}", status="not_applicable" if pieces else "review",
                     note="当前层只有已证明同网连接铜" if pieces else "当前层无铜，不能填无限大距离或冒充全板证明")
                continue
            copper = unary_union(unconnected)
            actual = a["geometry"].distance(copper)
            required = rules.get("inner_copper_min_mm")
            status = "review" if ambiguous or required is None else (
                "fail" if actual < required-TOLERANCE else "warn_limit" if actual < required+TOLERANCE else "pass")
            p, q = nearest_points(a["geometry"], copper)
            emit("inner_copper", a, actual=actual, required=required, status=status, layer=f"L{index}",
                 note=("孔壁到最终铜边界；" + ("连接关系不全，只显示几何距离，不判硬性短路；" if ambiguous else "已排除有依据的同网连接铜；")
                       + ("缺文件内层孔铜规则" if required is None else "采用文件内层孔铜规则")),
                 witness_mm=[[p.x,p.y],[q.x,q.y]], net=a.get("net", ""))
    if not any(h.get("kind") == "via" for h in holes):
        counts["inner_copper"][1] += 1
    if any(h.get("kind") not in ("via", "pin", "mounting") for h in holes):
        counts["inner_copper"][1] += 1

    # XY intersections are interpreted in Z by explicit copper-layer span.
    try:
        for i, j in nearby_pairs([h["geometry"] for h in holes], 0, limits):
            a, b = holes[i], holes[j]
            if not a["geometry"].intersects(b["geometry"]):
                continue
            aligned = a.get("alignment_confirmed") is True and b.get("alignment_confirmed") is True
            known = aligned and a["span_known"] and b["span_known"]
            lo = max(a["start_layer"],b["start_layer"]) if known else None
            hi = min(a["end_layer"],b["end_layer"]) if known else None
            if known and lo > hi:
                continue  # separate depth intervals, not a hole collision
            policy = rules.get("overlap_policy")
            status, note = "review", "投影相交；缺跨度/对齐或叠孔工艺，只列候选，不判定重叠缺陷"
            if known and lo < hi:
                status = "fail" if policy == "forbid_shared_volume" else "review"
                note = f"钻孔实体共享 L{lo}–L{hi} 层段；"+("文件禁止实体交叠" if status == "fail" else "缺文件实体交叠政策，待CAM复核")
            elif known and lo == hi:
                allowed = rules.get("allow_stacked")
                connection = (a.get("net") and a.get("net") == b.get("net") and
                              a["geometry"].centroid.distance(b["geometry"].centroid) <= .000001)
                status = ("pass" if allowed is True and connection and lo in rules.get("stacked_connection_layers", []) else
                          "fail" if allowed is False else "review")
                note = f"仅在 L{lo} 接续，无共同钻孔层段；按文件允许接续层/同网/同中心核对，不能仅因XY重叠报短路"
            emit("span_overlap", a, b, 0, None, status, note,
                 first_span=[a.get("start_layer"),a.get("end_layer")], second_span=[b.get("start_layer"),b.get("end_layer")])
    except ScanBudgetExceeded as exc:
        errors.append(str(exc));truncated = True
    if not holes or any(not h["span_known"] or h.get("alignment_confirmed") is not True for h in holes):
        counts["span_overlap"][1] += 1
    if rules.get("overlap_policy") is None:
        counts["span_overlap"][1] += 1
    elif not counts["span_overlap"][0] and holes and not counts["span_overlap"][1]:
        counts["span_overlap"][0] = 1  # completed scan with no intersecting pairs

    if outline is not None and not outline.is_empty:
        for film in films:
            if not str(film.get("role", "")).startswith("copper_") or not film.get("copper_index") or film["geometry"].is_empty:
                continue
            copper = film["geometry"]
            actual = copper.distance(outline.boundary) if outline.covers(copper) else 0
            required = rules.get("profile_copper_min_mm")
            status = "review" if required is None else "fail" if actual < required-TOLERANCE else "warn_limit" if actual < required+TOLERANCE else "pass"
            p,q = nearest_points(copper, outline.boundary)
            pseudo = dict(id="profile",geometry=outline,witness=p,source=film.get("path", ""))
            emit("profile_copper", pseudo, actual=actual, required=required, status=status, layer=film.get("role", ""),
                 note="最终成型边界（含挖空）到铜；不把树脂孔中心距当成型避铜"+("；缺文件成型避铜值" if required is None else ""))
    if not counts["profile_copper"][0] and not counts["profile_copper"][1]:
        counts["profile_copper"][1] += 1
    for key, (checked, missing) in counts.items():
        coverage.append(dict(rule="hole_process_"+key, status="incomplete" if truncated else
            "partial" if checked and missing else "measured" if checked else "missing",
            checked=checked, missing=missing, note=LABELS[key]+"；仅当前明确对象/规则范围",
            required_data="同版孔属性（塞孔/非塞孔/大孔）、跨度/对齐、内层铜/网络、文件工艺规则；未知不可放行"))
    if truncated:
        errors.append("孔工艺扫描达到预算，未完成；不以空结果放行")
    return dict(measurements=rows, checks=checks, coverage=coverage, errors=errors,
                rules=dict(rules, resin_center_min_mm=RESIN_CENTER_MIN_MM, resin_distance_basis="center"))
