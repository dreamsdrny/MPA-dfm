"""Located layer measurements on final copper, bounded polygon-boundary scope.

This is not a continuous medial-axis proof. Orthogonal cross-sections avoid
calling endpoint/corner distances a trace width; limits and scope stay explicit.
"""
import math
import numpy as np
from shapely.geometry import LineString
from shapely.strtree import STRtree

from src.domain.layout_geometry import boundary_segments, polygons, _witness, ScanBudgetExceeded, ScanLimits


def measure_layer_width(solid, declared=(), limits=None, checkpoint=None):
    limits = limits or ScanLimits()
    stats = dict(candidates=0, complete=False, boundary_segments=0)
    measured, necks, warnings = [], [], []
    checkpoint=checkpoint or (lambda:None)
    try:
        for component in polygons(solid):
            segments, coords, rings, positions, sizes = boundary_segments(component)
            stats["boundary_segments"] += len(segments)
            if len(segments) > limits.max_candidates:
                raise ScanBudgetExceeded("单层边界数超过预算")
            if not len(segments):
                continue
            x0,y0,x1,y1 = component.bounds
            radius = min(x1-x0,y1-y0)
            tree = STRtree(segments)
            best = None
            sections={}
            for i, segment in enumerate(segments):
                if i % 64 == 0:
                    checkpoint()
                for j in tree.query(segment, predicate="dwithin", distance=radius):
                    j = int(j)
                    if j <= i:
                        continue
                    stats["candidates"] += 1
                    if stats["candidates"] % 512 == 0:
                        checkpoint()
                    if stats["candidates"] > limits.max_candidates:
                        raise ScanBudgetExceeded("逐层宽度边界候选超过预算，未完成")
                    if rings[i] == rings[j]:
                        delta = abs(positions[i]-positions[j])
                        if min(delta,sizes[rings[i]]-delta) <= 1:
                            continue
                    p,q = _witness(segment,segments[j],coords[i],coords[j])
                    distance = p.distance(q)
                    if distance <= 1e-9 or distance > radius+1e-9:
                        continue
                    direction = np.array([q.x-p.x,q.y-p.y])/distance
                    facing=[]
                    for index, vector in ((i,direction),(j,-direction)):
                        tangent=coords[index,1]-coords[index,0]
                        normal=np.array([-tangent[1],tangent[0]])/np.linalg.norm(tangent)
                        facing.append(float(np.dot(normal,vector)))
                    if min(facing) < .98:
                        continue
                    # Reject corner-only minima; both contact points must sit
                    # inside their boundary segments, not terminate on a tip.
                    fractions=[segments[k].project(pt,normalized=True) for k,pt in ((i,p),(j,q))]
                    if any(t < .01 or t > .99 for t in fractions):
                        continue
                    chord=LineString([(p.x*.999+q.x*.001,p.y*.999+q.y*.001),
                                      (p.x*.001+q.x*.999,p.y*.001+q.y*.999)])
                    if not component.covers(chord):
                        continue
                    row=dict(measured=distance,x_mm=(p.x+q.x)/2,y_mm=(p.y+q.y)/2,
                             witness_mm=[[p.x,p.y],[q.x,q.y]],basis="opposing_boundary_cross_section")
                    if best is None or distance < best["measured"]:
                        best=row
                    key=round(distance,8)
                    sections.setdefault(key,[]).append(row)
            if best:
                measured.append(best)
                component_neck_found=False
                # The narrowest section can be a dead-end trace, not the
                # narrowest neck. Test subsequent section widths as well.
                for attempt,section_key in enumerate(sorted(sections)):
                    checkpoint()
                    if attempt>=256:
                        raise ScanBudgetExceeded("颈宽侵蚀阈值超过256次预算；未完成全部候选")
                    section=sections[section_key][0]
                    r=section["measured"]/2
                    eps=max(1e-7,r*1e-4)
                    before=polygons(component.buffer(-max(0,r-eps)))
                    after=polygons(component.buffer(-(r+eps)))
                    # Count descendants per surviving pre-erosion region; total
                    # component counts can hide a split when a small tip dies.
                    split=any(sum(part.intersection(parent).area>0 for part in after)>1 for parent in before)
                    if split:
                        # A split elsewhere at the same erosion radius does not
                        # establish that this particular section is the neck.
                        # Confirm a local complete cross-cut actually splits
                        # this component and touches >=2 surviving lobes.
                        for candidate in sections[section_key]:
                            checkpoint()
                            stats["candidates"]+=1
                            if stats["candidates"]>limits.max_candidates:
                                raise ScanBudgetExceeded("颈宽局部见证核对超过预算")
                            a,b=candidate["witness_mm"]
                            delta=np.asarray(b)-np.asarray(a)
                            length=float(np.linalg.norm(delta))
                            direction=delta/length
                            line=LineString([np.asarray(a)-direction*eps*4,np.asarray(b)+direction*eps*4])
                            cut_parts=polygons(component.difference(line.buffer(eps*2,cap_style="flat")))
                            surviving=[part for part in cut_parts if sum(part.intersection(lobe).area>0 for lobe in after)>0]
                            if len(surviving)>1:
                                necks.append(dict(candidate,basis="erosion_split_neck",local_split_verified=True))
                                component_neck_found=True
                                break
                        if component_neck_found:
                            break
        stats["complete"]=True
    except ScanBudgetExceeded as exc:
        warnings.append(str(exc))
    widths=[]
    for row in declared:
        value=row.get("width_mm")
        if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>0:
            widths.append(row)
    return dict(min_declared_width=min(widths,key=lambda r:r["width_mm"]) if widths else None,
                min_boundary_width=min(measured,key=lambda r:r["measured"]) if measured else None,
                min_neck_width=min(necks,key=lambda r:r["measured"]) if necks else None,
                stats=stats,warnings=warnings,full_board_complete=False,
                scope=("已扫描子集；非整层最小值；" if not stats["complete"] else "")+
                      "最终铜相向边界横截面与侵蚀分裂颈宽；不证明连续骨架全局极小值；圆弧按解析误差离散")


def measure_layer_spacing(solid,limits=None,checkpoint=None):
    """Minimum distance between distinct final copper components, not net DRC."""
    from shapely.ops import nearest_points
    limits=limits or ScanLimits()
    checkpoint=checkpoint or (lambda:None)
    parts=polygons(solid)
    stats=dict(objects=len(parts),candidates=0,complete=False)
    best=None
    warnings=[]
    try:
        if len(parts)>limits.max_candidates:
            raise ScanBudgetExceeded("独立铜分量数量超预算")
        tree=STRtree(parts)
        for i,part in enumerate(parts):
            if i%64==0:checkpoint()
            for j in tree.query_nearest(part,exclusive=True,all_matches=True):
                j=int(j)
                if i==j:continue
                stats["candidates"]+=1
                if stats["candidates"]>limits.max_candidates:
                    raise ScanBudgetExceeded("逐层独立铜间距候选超预算")
                gap=part.distance(parts[j])
                if best is None or gap<best["measured"]:
                    a,b=nearest_points(part,parts[j])
                    best=dict(measured=gap,x_mm=(a.x+b.x)/2,y_mm=(a.y+b.y)/2,
                              witness_mm=[[a.x,a.y],[b.x,b.y]],basis="distinct_final_copper_components")
        stats["complete"]=True
    except ScanBudgetExceeded as exc:
        warnings.append(str(exc))
    return dict(min_component_spacing=best,stats=stats,warnings=warnings,
                scope="独立最终铜分量最短距离；不含同一分量内部槽、网络例外或跨层DRC")
