"""Different-net plated through-hole wall measurements, never constraint values.

Only explicit round diameters and full copper spans qualify. Blind/buried holes,
slots and unknown networks are retained as missing scope, not guessed.
"""
import math
from shapely.geometry import box

from src.domain.layout_geometry import ScanLimits, ScanBudgetExceeded, nearby_pairs
from src.domain.finding_identity import tag_finding


def scan_hole_walls(holes, layers, required, *, complete=False, limits=None, checkpoint=lambda: None):
    limits = limits or ScanLimits()
    names = [str(r.get("name", "")) if isinstance(r, dict) else str(r) for r in layers]
    indices = {name.upper(): i for i, name in enumerate(names, 1)}
    indices.update(TOP=1, BOTTOM=len(names))
    eligible, missing = [], 0
    def number(value):
        return not isinstance(value, bool) and isinstance(value, (float, int)) and math.isfinite(value)
    valid_limit = number(required) and required >= 0
    seen = {}
    for index, hole in enumerate(holes):
        checkpoint()
        x, y, d = hole.get("x_mm"), hole.get("y_mm"), hole.get("drill_mm", hole.get("diameter_mm"))
        start, end = hole.get("start_layer"), hole.get("end_layer")
        start = indices.get(str(start).strip().upper(), start)
        end = indices.get(str(end).strip().upper(), end)
        if (not all(number(v) for v in (x, y, d)) or d <= 0 or hole.get("plated") is not True
                or not str(hole.get("net") or "").strip() or len(names) < 2
                or type(start) is not int or type(end) is not int or start != 1 or end != len(names)
                or hole.get("slot_length_mm") is not None):
            missing += 1
            continue
        key = (x, y, d, start, end)
        row = dict(hole, id=hole.get("id") or f"native-hole-{index}", diameter_mm=d,
                   start_layer=start, end_layer=end)
        if key in seen:
            if seen[key]["net"] != row["net"]:
                seen[key]["ambiguous_net"] = True
                missing += 1
            continue
        seen[key] = row
    eligible = [h for h in seen.values() if not h.get("ambiguous_net")]
    findings, measurements, candidates, exhausted = [], [], 0, False
    shapes = [box(h["x_mm"]-h["diameter_mm"]/2,h["y_mm"]-h["diameter_mm"]/2,
                  h["x_mm"]+h["diameter_mm"]/2,h["y_mm"]+h["diameter_mm"]/2) for h in eligible]
    if valid_limit:
        try:
            # If no hole pair violates the threshold, retain the true closest
            # different-net pair as positive measurement evidence. Expand the
            # search radius, never substitute the BRD constraint as a distance.
            radius=max(required+.004,.004)
            selected=[];search_stats={};total_candidates=0
            for _ in range(24):
                selected=[]
                for i,j in nearby_pairs(shapes,radius,limits,search_stats):
                    checkpoint()
                    total_candidates+=1
                    if total_candidates>limits.max_candidates:
                        raise ScanBudgetExceeded("孔壁最小值候选超预算")
                    if eligible[i]["net"]!=eligible[j]["net"]:selected.append((i,j))
                if selected:
                    # Bounding boxes are a conservative broad phase. Expand
                    # again unless an actual circular gap is inside the radius.
                    exact_min=min(max(0.,math.hypot(eligible[i]["x_mm"]-eligible[j]["x_mm"],
                        eligible[i]["y_mm"]-eligible[j]["y_mm"])-(eligible[i]["diameter_mm"]+eligible[j]["diameter_mm"])/2) for i,j in selected)
                    if exact_min<=radius:break
                if len({h["net"] for h in eligible})<2:break
                radius*=2
            else:
                raise ScanBudgetExceeded("孔壁最小值搜索范围耗尽")
            if selected and radius>required+.004:
                selected=[min(selected,key=lambda pair:max(0.,math.hypot(
                    eligible[pair[0]]["x_mm"]-eligible[pair[1]]["x_mm"],eligible[pair[0]]["y_mm"]-eligible[pair[1]]["y_mm"])
                    -(eligible[pair[0]]["diameter_mm"]+eligible[pair[1]]["diameter_mm"])/2))]
            for i, j in selected:
                checkpoint()
                a, b = eligible[i], eligible[j]
                if a["net"] == b["net"]:
                    continue
                candidates += 1
                dx, dy = b["x_mm"]-a["x_mm"], b["y_mm"]-a["y_mm"]
                center_distance = math.hypot(dx, dy)
                ra, rb = a["diameter_mm"]/2, b["diameter_mm"]/2
                measured = max(0., center_distance-ra-rb)
                if radius<=required+.004 and measured>=required+.004:continue
                if len(findings) >= limits.max_findings:
                    raise ScanBudgetExceeded("孔壁间距位置数超预算")
                ux, uy = (dx/center_distance, dy/center_distance) if center_distance else (1., 0.)
                p = [a["x_mm"]+ux*ra, a["y_mm"]+uy*ra]
                q = [b["x_mm"]-ux*rb, b["y_mm"]-uy*rb]
                if measured == 0:
                    p = q = [(a["x_mm"]+b["x_mm"])/2, (a["y_mm"]+b["y_mm"])/2]
                span = f"L1–L{len(names)}（{len(names)}铜层通孔；{names[0]}→{names[-1]}）"
                row = dict(item="不同网络通孔孔壁间距（几何实测）", field="native_pth_wall_spacing",
                    check_key="pth_to_pth_spacing", layer=span, start_layer=1, end_layer=len(names),
                    layers=names, status="fail" if measured < required-.004 else "warn_limit" if measured<required+.004 else "pass",
                    measured=measured, capability=required, required=required, unit="mm",
                    x_mm=(p[0]+q[0])/2, y_mm=(p[1]+q[1])/2, witness_mm=[p, q],
                    witness_layers=["through-hole-wall"], object_id=a["id"], other_object_id=b["id"],
                    net=a["net"], other_net=b["net"], refdes=a.get("refdes", ""), pin=a.get("pin", ""),
                    other_refdes=b.get("refdes", ""), other_pin=b.get("pin", ""),
                    source=a.get("source", ""), coordinate_system="brd", brd_alignment=True,
                    measurement_basis="round_hole_wall", center_distance_mm=center_distance,
                    hole_pair=[{k: h.get(k) for k in ("id", "x_mm", "y_mm", "diameter_mm", "net", "refdes", "pin")} for h in (a,b)],
                    note="原生逐孔网络/圆孔径/全跨度；圆孔壁净距=中心距−两孔半径，非焊盘边距或SpacingCSet约束；非成品孔公差/CAF可靠性认证")
                measurements.append(tag_finding(row))
                if row["status"]!="pass":findings.append(row)
        except ScanBudgetExceeded:
            exhausted = True
    return dict(findings=findings, measurements=measurements, coverage=dict(rule="different_net_hole_spacing",
        status="incomplete" if exhausted else "measured" if valid_limit and eligible and complete and not missing else "partial" if valid_limit and eligible else "missing",
        checked=candidates, eligible_holes=len(eligible), missing=missing,
        note=f"圆形异网通孔候选对 {candidates}；合格逐孔资料 {len(eligible)}；缺数据 {missing}；盲埋/槽孔不使用通孔能力" + ("；预算耗尽，未完成" if exhausted else ""),
        required_data="同源逐孔网名/镀覆/明确圆孔径/铜层跨度；盲埋孔需专用能力", full_board_complete=False))
