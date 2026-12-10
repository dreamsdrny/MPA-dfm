"""PCB-route assembly checks; requirements bind to current geometry/Datasheet.

The 000482 report is a checklist, not a universal supplier capability. Missing
hole inventories, part heights or X-ray evidence can never authorize PASS.
"""
import math
from collections import defaultdict

from shapely.geometry import Point
from shapely.ops import nearest_points
from shapely.strtree import STRtree

from src.domain.pcba_reference import _number, _shape, TOLERANCE

CHECKS = {
    "laser_design": ("二维码镭射框设计", "明确镭射框/尺寸、禁孔禁走线策略、测试点净距及表面平整度证据"),
    "thermal_ground_pad": ("散热接地焊盘焊接风险", "当前器件真实接地盘、孔跨度/孔径/开孔或填孔工艺；空洞率需X-ray证据"),
    "component_edge": ("零件距离板边过近", "确认器件本体及当前板框/挖空；本器件edge_min_mm"),
    "test_pad_clearance": ("测试点盘到器件焊盘边沿间距", "同面测试铜盘/开窗、器件SMD盘、网络及同/异网净距；适用时需器件高度"),
    "panel_marks": ("Panel板Mark点信息", "确认Panel板框、每面Mark完整清单、数量/距板边/不对称要求"),
    "silk_smd": ("丝印到SMD焊盘间距", "明确SMD铜盘及同面丝印；定量净距需silk_smd.min_clearance_mm"),
}


def scan_assembly_reference(raw, available, holes, outline, layers, pads, pad_map,
                            ready, spend, local_copper, emit, coverage):
    checked, missing = defaultdict(int), defaultdict(int)
    count = max((r["index"] for r in layers), default=0)
    def number(value, label, positive=False):
        result = _number(value, label, positive)
        if result < 0:raise ValueError(label+" 不能为负")
        return result
    def film(side):
        return available.get("copper_"+str(side).lower()) if side in ("TOP", "BOTTOM") else None
    def evidence(shape, role, refdes="", pin=""):
        return dict(role=role, geometry_wkb=shape.wkb_hex,refdes=refdes,pin=str(pin))
    def report(key, row, shape, actual, limit, note, status="warn_limit", unit="mm", **attrs):
        target = film(row.get("side"))
        if not target:
            missing[key] += 1
            return
        emit(target, shape.representative_point(), CHECKS[key][0], "assembly_"+key,
             actual, limit, status, note, unit=unit, refdes=str(row.get("refdes") or row.get("id") or ""),
             pin=str(row.get("pin") or ""), requirement_source=row.get("source") or raw.get("source", ""),
             **attrs)
    def objects(name):
        rows=raw.get(name, [])
        if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
            raise ValueError("pcba_requirements."+name+" 必须为对象数组")
        return rows
    for name in ("test_pads","laser_regions","thermal_pads","traces"):
        objects(name)  # Reject malformed lists even when a policy is not active.
    complete=raw.get("complete", {})
    if not isinstance(complete,dict):raise ValueError("pcba_requirements.complete 必须为对象")
    for key in ("holes", "traces", "test_pads"):
        if key in complete and type(complete[key]) is not bool:
            raise ValueError("PCBA完整性标识必须为布尔值："+key)
    actual_pads=[]
    for row,shape in pads:
        spend()
        target=film(row["side"])
        if target and local_copper(target,shape).buffer(.002).covers(shape):
            actual_pads.append((row,shape))
    smd=[(r,s) for r,s in actual_pads if r.get("smd") is True]
    by_side={side:[(r,s) for r,s in smd if r["side"]==side] for side in ("TOP","BOTTOM")}
    indexes={side:STRtree([s for _,s in rows]) for side,rows in by_side.items()}
    hole_tree=STRtree([h["geometry"] for _,h in holes])
    def reaching(hole, side):
        if hole.get("alignment_confirmed") is not True:return None
        a,b=hole.get("start_layer"),hole.get("end_layer")
        if a is None or b is None or not count:return None
        return a <= (1 if side=="TOP" else count) <= b
    def test_shape(row):
        if not ready(row) or row.get("side") not in ("TOP","BOTTOM") or not film(row["side"]):return None
        shape=_shape(row.get("outline"))
        if not local_copper(film(row["side"]),shape).buffer(.002).covers(shape):return None
        return shape
    tests=[]
    for row in objects("test_pads"):
        spend();shape=test_shape(row)
        if shape is None:missing["test_pad_clearance"]+=1;continue
        tests.append((row,shape))
    components={str(r.get("refdes", "")).upper():r for r in raw.get("components", []) if ready(r)}
    # Real body to actual board edge, including internal cutouts, not its bbox.
    for row in raw.get("bodies", []):
        if row.get("edge_min_mm") is None:continue
        spend()
        if not ready(row) or not film(row.get("side")) or outline is None or outline.is_empty:
            missing["component_edge"]+=1;continue
        body=_shape(row.get("outline"));limit=number(row["edge_min_mm"],"器件到板边限值")
        actual=body.distance(outline.boundary) if outline.covers(body) else 0
        checked["component_edge"]+=1
        if actual < limit+TOLERANCE:
            p,q=nearest_points(body,outline.boundary)
            report("component_edge",row,body,actual,limit,"确认器件本体到实际板框/挖空的最小边沿净距；非器件原点或焊盘包围盒",
                "fail" if actual<limit-TOLERANCE else "warn_limit", witness_mm=[list(p.coords)[0],list(q.coords)[0]],
                evidence_geometry=[evidence(body,"component_body")])
    # Test opening edge is distinct from copper/exposed-copper edge.
    for row,copper in tests:
        basis=row.get("measurement_basis")
        if basis=="copper_edge":shape=copper
        elif basis=="mask_opening_edge":
            mask=available.get("mask_"+row["side"].lower())
            if not mask or not row.get("opening_outline"):
                missing["test_pad_clearance"]+=1;continue
            shape=_shape(row["opening_outline"])
            if not mask["geometry"].buffer(.002).covers(shape) or shape.intersection(copper).area<=.002**2:
                missing["test_pad_clearance"]+=1;continue
        else:
            missing["test_pad_clearance"]+=1;continue
        limits=[number(row[k],k) for k in ("same_net_min_mm","different_net_min_mm") if row.get(k) is not None]
        if not limits:missing["test_pad_clearance"]+=1;continue
        if len(limits)!=2:missing["test_pad_clearance"]+=1
        for index in indexes[row["side"]].query(shape,predicate="dwithin",distance=max(limits)+TOLERANCE):
            spend();pad,pad_shape=by_side[row["side"]][int(index)]
            if row.get("refdes")==pad.get("refdes") and str(row.get("pin"))==str(pad.get("pin")):continue
            if not row.get("net") or not pad.get("net"):
                missing["test_pad_clearance"]+=1;continue
            height_max=row.get("component_height_max_mm")
            if height_max is not None:
                comp=components.get(str(pad.get("refdes", "")).upper(),{})
                if comp.get("height_mm") is None or not comp.get("height_source"):
                    missing["test_pad_clearance"]+=1;continue
                if number(comp["height_mm"],"器件高度",True)>=number(height_max,"适用器件高度",True):continue
            same=row["net"]==pad["net"]
            key="same_net_min_mm" if same else "different_net_min_mm"
            if row.get(key) is None:missing["test_pad_clearance"]+=1;continue
            limit=number(row[key],key);actual=shape.distance(pad_shape);checked["test_pad_clearance"]+=1
            if actual < limit+TOLERANCE:
                p,q=nearest_points(shape,pad_shape)
                report("test_pad_clearance",row,shape,actual,limit,
                    ("同网" if same else "异网")+"测试点"+("开窗边" if basis=="mask_opening_edge" else "铜边")+"到器件SMD铜盘边沿净距，非中心距",
                    "fail" if actual<limit-TOLERANCE else "warn_limit", other_refdes=pad.get("refdes"),other_pin=pad.get("pin"),
                    net_relation="same" if same else "different",measurement_basis=basis,
                    witness_mm=[list(p.coords)[0],list(q.coords)[0]],evidence_geometry=[evidence(shape,"test_pad",row.get("refdes") or row.get("id"),row.get("pin","")),evidence(pad_shape,"smd_pad",pad.get("refdes"),pad.get("pin",""))])
    # Laser frame policy is per product. Surface flatness is external evidence.
    for row in objects("laser_regions"):
        spend()
        if not ready(row) or not film(row.get("side")):
            missing["laser_design"]+=1;continue
        area=_shape(row.get("outline"));ev=[evidence(area,"laser_region")]
        if row.get("min_size_mm") is not None:
            limit=number(row["min_size_mm"],"镭射框最小尺寸",True)
            rect=area.minimum_rotated_rectangle
            if abs(rect.area-area.area)>TOLERANCE**2:missing["laser_design"]+=1
            else:
                coords=list(rect.exterior.coords);actual=min(math.dist(a,b) for a,b in zip(coords,coords[1:]));checked["laser_design"]+=1
                if actual<limit+TOLERANCE:report("laser_design",row,area,actual,limit,"当前确认矩形镭射框短边不足；不套用其它客户尺寸",
                    "fail" if actual<limit-TOLERANCE else "warn_limit",evidence_geometry=ev)
        for policy in ("no_via","no_trace"):
            if row.get(policy) is not None and type(row[policy]) is not bool:raise ValueError(policy+" 必须为布尔值")
        if row.get("no_via") is True:
            if complete.get("holes") is not True:missing["laser_design"]+=1
            for index in hole_tree.query(area,predicate="intersects"):
                spend();drill,hole=holes[int(index)];reach=reaching(hole,row["side"])
                if reach is False:continue
                if reach is None:missing["laser_design"]+=1
                checked["laser_design"]+=1
                report("laser_design",row,area.intersection(hole["geometry"]),0,0,
                    "明确禁孔镭射区与当前孔轮廓相交；跨度未知时仅作候选",
                    "fail" if reach is True else "warn_limit",other_object_id=hole.get("id",hole.get("index")),
                    evidence_geometry=ev+[evidence(hole["geometry"],"hole")],drill_source=drill.get("path"))
        if row.get("no_trace") is True:
            if complete.get("traces") is not True:missing["laser_design"]+=1
            for trace in objects("traces"):
                spend()
                if trace.get("side")!=row["side"]:continue
                if not ready(trace):missing["laser_design"]+=1;continue
                shape=_shape(trace.get("outline"))
                if not local_copper(film(row["side"]),shape).buffer(.002).covers(shape):
                    missing["laser_design"]+=1;continue
                checked["laser_design"]+=1
                if area.intersects(shape):report("laser_design",row,area.intersection(shape),0,0,
                    "确认镭射框内存在同面实际走线；不将任意铜皮猜为走线","fail",evidence_geometry=ev+[evidence(shape,"trace")])
        if row.get("test_clearance_mm") is not None:
            limit=number(row["test_clearance_mm"],"测试点到镭射框净距")
            if complete.get("test_pads") is not True:missing["laser_design"]+=1
            for test,shape in tests:
                spend()
                if test["side"]!=row["side"]:continue
                actual=area.distance(shape);checked["laser_design"]+=1
                if actual<limit+TOLERANCE:
                    p,q=nearest_points(area,shape)
                    report("laser_design",row,area,actual,limit,"测试点铜边到实际镭射框边沿净距不足",
                        "fail" if actual<limit-TOLERANCE else "warn_limit",other_refdes=test.get("refdes") or test.get("id"),
                        witness_mm=[list(p.coords)[0],list(q.coords)[0]],evidence_geometry=ev+[evidence(shape,"test_pad")])
        flat=row.get("flatness_assessment",{})
        if not isinstance(flat,dict):raise ValueError("平整度评审必须为对象")
        if flat.get("confirmed") is True and flat.get("source") and type(flat.get("conforms")) is bool:
            checked["laser_design"]+=1
            if flat["conforms"] is False:report("laser_design",row,area,0,1,"已确认的镭射面平整度评审不符合；几何无孔不能代替此证据","fail",unit="count",evidence_geometry=ev)
        else:missing["laser_design"]+=1
    # Thermal ground land: do not claim a via design guarantees <40% voids.
    for row in objects("thermal_pads"):
        spend();targets=pad_map.get((str(row.get("refdes", "")).upper(),str(row.get("pin", "")),row.get("side")),[])
        if not ready(row) or not film(row.get("side")) or len(targets)!=1:
            missing["thermal_ground_pad"]+=1;continue
        pad,area=targets[0]
        if not local_copper(film(row["side"]),area).buffer(.002).covers(area):missing["thermal_ground_pad"]+=1;continue
        if not row.get("ground_net") or not pad.get("net"):
            missing["thermal_ground_pad"]+=1;continue
        if row["ground_net"]!=pad["net"]:
            report("thermal_ground_pad",row,area,0,1,"所声明接地网络与当前实际铜盘网络不同，先核对身份/版本",unit="count",evidence_geometry=[evidence(area,"thermal_pad")]);continue
        policy=row.get("via_policy")
        if policy not in ("required_open","required_filled_capped","forbidden",None):raise ValueError("未知散热盘Via策略")
        hits=[];unknown=False
        for index in hole_tree.query(area,predicate="intersects"):
            spend();_,hole=holes[int(index)];reach=reaching(hole,row["side"])
            if reach is False:continue
            if reach is None or str(hole.get("kind", "")).lower()!="via" or hole.get("plated") is not True:
                unknown=True;continue
            hits.append(hole)
        if policy:
            checked["thermal_ground_pad"]+=1
            if unknown or complete.get("holes") is not True:missing["thermal_ground_pad"]+=1
            if policy=="forbidden" and hits:
                report("thermal_ground_pad",row,area,len(hits),0,"该器件确认工艺禁止盘内孔，不推广为所有散热盘通用禁孔","fail",unit="count",evidence_geometry=[evidence(area,"thermal_pad")])
            elif policy.startswith("required") and not hits:
                report("thermal_ground_pad",row,area,0,1,"本器件工艺要求散热/排气Via，但当前未取得；清单不完整不能断言无孔",
                    "fail" if complete.get("holes") is True and not unknown else "warn_limit",unit="count",evidence_geometry=[evidence(area,"thermal_pad")])
            for hole in hits if policy.startswith("required") else []:
                hole_ev=[evidence(area,"thermal_pad"),evidence(hole["geometry"],"hole")]
                diameter=hole.get("diameter_mm")
                if row.get("min_via_diameter_mm") is not None:
                    limit=number(row["min_via_diameter_mm"],"散热Via最小孔径",True)
                    if diameter is None:missing["thermal_ground_pad"]+=1
                    else:
                        actual=number(diameter,"实际孔径",True)
                        if actual<limit+TOLERANCE:report("thermal_ground_pad",row,hole["geometry"],actual,limit,"该器件散热/排气孔径不足；不是按Via命名猜孔径",
                            "fail" if actual<limit-TOLERANCE else "warn_limit",other_object_id=hole.get("id"),evidence_geometry=hole_ev)
                flags=(hole.get("resin_filled"),hole.get("capped"))
                known=all(type(v) is bool for v in flags) and bool(hole.get("process_source"))
                allowed=all(v is True for v in flags) if policy=="required_filled_capped" else all(v is False for v in flags)
                if not known or not allowed:
                    if not known:missing["thermal_ground_pad"]+=1
                    report("thermal_ground_pad",row,hole["geometry"],0,1,"散热Via开孔/填孔盖铜工艺未满足或未确认；不同器件工艺可能相反",
                        "fail" if known else "warn_limit",unit="count",other_object_id=hole.get("id"),evidence_geometry=hole_ev)
        else:missing["thermal_ground_pad"]+=1
        if row.get("void_ratio_max") is not None:
            limit=number(row["void_ratio_max"],"空洞率上限")
            if limit>1:raise ValueError("空洞率需0..1比例，不输入40代替0.40")
            ev=row.get("void_evidence",{})
            if not isinstance(ev,dict):raise ValueError("空洞率证据必须为对象")
            if ev.get("confirmed") is True and ev.get("source") and ev.get("method")=="xray" and ev.get("value") is not None:
                actual=number(ev["value"],"X-ray空洞率")
                if actual>1:raise ValueError("X-ray空洞率需0..1比例")
                checked["thermal_ground_pad"]+=1
                if actual>limit:report("thermal_ground_pad",row,area,actual,limit,"当前器件X-ray空洞率超过确认上限；Via布置不能替代实测","fail",unit="ratio",evidence_geometry=[evidence(area,"thermal_pad")],evidence_source=ev["source"])
            else:missing["thermal_ground_pad"]+=1
        else:missing["thermal_ground_pad"]+=1
    # Fiducials are panel-scoped, never inferred from arbitrary round pads.
    panel=raw.get("panel")
    if panel is not None and not isinstance(panel,dict):raise ValueError("PCBA panel必须为对象")
    if panel:
        for flag in ("is_panel","marks_complete","asymmetric_required"):
            if flag in panel and type(panel[flag]) is not bool:raise ValueError("Panel "+flag+"必须为布尔值")
    if panel and ready(panel) and type(panel.get("is_panel")) is bool:
        if panel["is_panel"] is False:checked["panel_marks"]+=1
        else:
            area=_shape(panel.get("outline"));sides=panel.get("assembly_sides",[]);marks=panel.get("marks",[])
            if not isinstance(sides,list) or not sides or any(s not in ("TOP","BOTTOM") for s in sides):raise ValueError("Panel需要明确装配面")
            if not isinstance(marks,list) or any(not isinstance(m,dict) for m in marks):raise ValueError("Panel Mark需要对象数组")
            if outline is None or outline.is_empty or outline.boundary.hausdorff_distance(area.boundary)>TOLERANCE:
                missing["panel_marks"]+=1
            else:
                limit=number(panel.get("min_count"),"Panel每面Mark数量",True)
                if not limit.is_integer():raise ValueError("Panel Mark数量必须为整数")
                edge_limit=number(panel.get("center_to_edge_mm"),"Mark中心到板边")
                if panel.get("marks_complete") is not True:missing["panel_marks"]+=1
                for side in sides:
                    row=dict(panel,side=side,id="PANEL");current=[];side_complete=panel.get("marks_complete") is True;ids=set()
                    for mark in marks:
                        spend()
                        if mark.get("side")!=side:continue
                        if mark.get("confirmed") is not True or not mark.get("id") or not (mark.get("source") or panel.get("source")):
                            missing["panel_marks"]+=1;side_complete=False;continue
                        if mark["id"] in ids:raise ValueError("Panel Mark ID重复，不能重复计数")
                        ids.add(mark["id"])
                        point=Point(_number(mark.get("x_mm"),"Mark X"),_number(mark.get("y_mm"),"Mark Y"));current.append((mark,point))
                        distance=point.distance(area.boundary) if area.covers(point) else 0;checked["panel_marks"]+=1
                        if distance<edge_limit-TOLERANCE:report("panel_marks",dict(row,id=mark["id"]),point,distance,edge_limit,"明确Panel Mark中心到实际板边距离不足","fail",evidence_geometry=[evidence(area,"panel_outline")])
                    checked["panel_marks"]+=1
                    if len(current)<limit:report("panel_marks",row,area,len(current),limit,"Panel该面Mark数量不足/无Mark信息；单板Mark不代替Panel Mark",
                        "fail" if side_complete else "warn_limit",unit="count",evidence_geometry=[evidence(area,"panel_outline")])
                    if panel.get("asymmetric_required") is True and len(current)==3:
                        distances=sorted(a[1].distance(b[1]) for i,a in enumerate(current) for b in current[i+1:])
                        if min(distances)<TOLERANCE or min(abs(distances[1]-distances[0]),abs(distances[2]-distances[1]))<TOLERANCE:
                            report("panel_marks",row,area,0,1,"三Panel Mark重复或构成对称三角形，方向识别需复核",unit="count",evidence_geometry=[evidence(area,"panel_outline")])
    else:missing["panel_marks"]+=1
    # Default overlap candidates + source-bound explicit nonzero clearance.
    policy=raw.get("silk_smd",{})
    if not isinstance(policy,dict):raise ValueError("silk_smd必须为对象")
    limit=number(policy["min_clearance_mm"],"丝印到SMD铜盘净距") if ready(policy) and policy.get("min_clearance_mm") is not None else None
    for side in ("TOP","BOTTOM"):
        silk=available.get("silkscreen_"+side.lower())
        if not silk or not by_side[side]:missing["silk_smd"]+=1;continue
        from src.domain.layout_geometry import polygons
        parts=polygons(silk["geometry"]);tree=STRtree(parts)
        for pad,shape in by_side[side]:
            for index in tree.query(shape,predicate="dwithin",distance=(limit or 0)+TOLERANCE):
                spend();stroke=parts[int(index)];actual=shape.distance(stroke);checked["silk_smd"]+=1
                overlap=shape.intersection(stroke).area>.002**2
                if overlap or limit is not None and actual<limit+TOLERANCE:
                    p,q=nearest_points(shape,stroke)
                    report("silk_smd",dict(pad,source=policy.get("source") or raw.get("source")),shape,actual,limit,
                        "同面丝印到明确SMD铜盘边缘净距；不能以丝印到阻焊开窗替代此检查",
                        "fail" if limit is not None and (overlap or actual<limit-TOLERANCE) else "warn_limit",
                        witness_mm=[list(p.coords)[0],list(q.coords)[0]],other_source=silk["path"],
                        evidence_geometry=[evidence(shape,"smd_pad"),evidence(stroke,"silkscreen")])
    for key,(label,need) in CHECKS.items():
        coverage.append(dict(rule="assembly_"+key,label=label,status="partial" if checked[key] else "missing",
            checked=checked[key],missing=missing[key],note=f"{label}：核查{checked[key]}项，资料缺口{missing[key]}项；仅当前确认范围，非生产签核",
            required_data=need))
