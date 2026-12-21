"""Run existing pure manufacturing scans on one parsed IPC/ODB coordinate owner."""
from copy import deepcopy
from pathlib import Path

from shapely import from_wkb
from shapely.geometry import GeometryCollection
from shapely.ops import nearest_points

from src.domain.layout_geometry import ScanLimits, nearby_pairs, polygons, ScanBudgetExceeded
from src.domain.pcb_rules import get_line_spacing_capability, get_sm_bridge_capability, _to_mm
from src.domain.stackup import copper_layers
from src.domain.layout_checks import scan_layout_checks
from src.adapters.object_configuration import object_rules
from src.domain.feature_ownership import surviving_features


def scan_normalized_layout(layout, design, capability, options=None):
    options=deepcopy(options or {})
    from src.adapters.design_configuration import design_rules
    from src.infrastructure.snapshots import verify_sources
    design_bundle=design_rules(options.get("design_rules"))
    rule_sources=[dict(path=design_bundle[1],sha256=design_bundle[3],type="file")]
    layers=copper_layers(design,design.get("copper_um"))
    limits=ScanLimits(**options.get("scan_limits",{}))
    films, copper_checks, mask_checks, drill_records, extra = [], [], [], [], []
    class Findings(list):
        def append(self, value):
            if len(self)>=limits.max_findings:
                raise ScanBudgetExceeded("归一化制造发现数超预算，分析未完成")
            super().append(value)
    extra=Findings()
    count=layout.get("copper_layer_count") or len(layers)
    used_roles=set()
    for original in layout["films"]:
        if original.get("status")!="parsed":
            continue
        role=original["role"]
        index=original.get("copper_index")
        if role=="copper":
            role="copper_top" if index==1 else "copper_bottom" if index==count else f"copper_L{index}"
        elif role in ("mask","paste","silkscreen","coverlay"):
            if original.get("side") not in ("TOP","BOTTOM"):
                continue
            role+="_"+original["side"].lower()
        if role in used_roles and role not in ("drill","unknown"):
            raise ValueError("同一制造角色存在多个层，拒绝覆盖："+role)
        used_roles.add(role)
        film=dict(role=role,path=original["source"],geometry=from_wkb(original["geometry_wkb"]),
                  copper_index=index,brd_alignment=False)
        films.append(film)
        thickness=next((r["copper_um"] for r in layers if r["index"]==index),None)
        if role.startswith("copper"):
            width,space=get_line_spacing_capability(capability,thickness)
            copper_checks.append(dict(layer=role,index=index,copper_um=thickness,checked=width is not None and space is not None,
                width_limit_mm=width/1000 if width is not None else None,spacing_limit_mm=space/1000 if space is not None else None,
                source=film["path"],scope="当前解析最终铜；非连续骨架全局证明"))
            if space is not None:
                pieces=polygons(film["geometry"])
                required=space/1000
                for i,j in nearby_pairs(pieces,required+.004,limits):
                    gap=pieces[i].distance(pieces[j])
                    p,q=nearest_points(pieces[i],pieces[j])
                    extra.append(dict(item="最终铜独立铜块间距",field="gerber_copper_spacing",layer=role,source=film["path"],
                        measured=gap,capability=required,status="fail" if gap<required-.004 else "warn_limit",unit="mm",
                        x_mm=(p.x+q.x)/2,y_mm=(p.y+q.y)/2,brd_alignment=False,note="独立最终铜分量边沿距离，不替代异网拓扑DRC"))
        if role.startswith("mask"):
            idx=1 if role.endswith("top") else count
            th=next((r["copper_um"] for r in layers if r["index"]==idx),None)
            bridge=get_sm_bridge_capability(capability,th,options.get("solder_mask_color",design.get("solder_mask_color")))
            pieces=polygons(film["geometry"])
            mask_checks.append(dict(layer=role,capability=bridge,copper_um=th,copper_layer=f"L{idx}",checked=bridge is not None and bool(pieces)))
            if bridge is not None:
                for i,j in nearby_pairs(pieces,bridge+.004,limits):
                    gap=pieces[i].distance(pieces[j])
                    if gap<bridge+.004:
                        from src.domain.pcb_rules import sm_bridge_failure_status
                        failure_status=sm_bridge_failure_status(capability,th,options.get("solder_mask_color",design.get("solder_mask_color")),gap,.004)
                        point=pieces[i].representative_point()
                        extra.append(dict(item="独立开窗阻焊桥",field="gerber_mask_bridge",layer=role,source=film["path"],
                            measured=gap,capability=bridge,status=failure_status if gap<bridge-.004 else "warn_limit",unit="mm",
                            x_mm=point.x,y_mm=point.y,brd_alignment=False,note="当前来源独立开窗桥宽"))
    hole_overrides=options.get("hole_attributes",{})
    if not isinstance(hole_overrides,dict):
        raise ValueError("hole_attributes需逐孔ID对象")
    allowed_hole={"process","plated","resin_filled","is_large","diameter_compensation_mm","capped","process_source","kind"}
    if any(not isinstance(v,dict) or set(v)-allowed_hole for v in hole_overrides.values()):
        raise ValueError("逐孔策略不能改写坐标/孔径/跨度；仅支持明确工艺属性")
    for original in layout.get("holes",[]):
        override=hole_overrides.get(original["id"],{})
        if original.get("plated") is not None and "plated" in override and override["plated"]!=original["plated"]:
            raise ValueError("逐孔镀覆策略与原始文件声明冲突")
        row={**original,**hole_overrides.get(original["id"],{})}
        row["geometry"]=from_wkb(row.pop("geometry_wkb"))
        row.setdefault("index",len(drill_records))
        row.setdefault("process",None)
        row.setdefault("alignment_confirmed",True)
        drill_records.append(row)
    if layout.get("format")!="ipc2581":
        # ODB hole_process_inputs retains EDA FID and explicit per-hole policy.
        from src.adapters.hole_process_inputs import odb_process_inputs
        holes,_,_,_=odb_process_inputs(layout["source_path"],layout,options)
        drill_records=[]
        for i,h in enumerate(holes):
            row={**h,**hole_overrides.get(h["id"],{})}
            row.setdefault("index",i)
            row.setdefault("plated",None)
            row.setdefault("process",None)
            drill_records.append(row)
    actual_holes={h["id"] for h in drill_records}
    if set(hole_overrides)-actual_holes:
        raise ValueError("逐孔策略未命中原始孔ID："+", ".join(sorted(set(hole_overrides)-actual_holes)))
    for h in drill_records:
        if h.get("process") not in (None,"mechanical","laser"):
            raise ValueError("孔工艺仅允许明确mechanical/laser")
        if h.get("plated") is not None and type(h["plated"]) is not bool:
            raise ValueError("孔镀覆属性必须是布尔值")
        if h.get("kind") not in (None,"via","pin","VIA","PIN"):
            raise ValueError("孔对象kind仅支持via/pin，不从孔径猜用途")
        for key in ("resin_filled","capped"):
            if h.get(key) is not None and type(h[key]) is not bool:raise ValueError(key+"必须是明确布尔值")
        if h.get("process_source") is not None and not isinstance(h["process_source"],str):raise ValueError("逐孔工艺来源必须为字符串")
    drills=[dict(path=layout["source_path"],holes=drill_records,warnings=[],brd_alignment=False)] if drill_records else []
    outline=from_wkb(layout["profile"]["geometry_wkb"]) if layout.get("profile",{}).get("status")=="parsed" else GeometryCollection()
    # Geometry identity is available, but process intent (open/SMD/tented/test
    # method/coverlay exposure) is accepted only through explicit object policy.
    policy=options.get("pad_policies",{})
    if not isinstance(policy,dict) or any(not isinstance(v,dict) or set(v)-{"mask_required","mask_policy","smd","coverlay_open_required"} for v in policy.values()):
        raise ValueError("pad_policies仅支持明确开窗/贴装/露铜策略，不能改写几何身份")
    pads=[];native_test_pads=[]
    traces=[]
    if not isinstance(options.get("trace_policies",{}),dict) or any(not isinstance(v,dict) or
            set(v)-{"coverlay_open_required"} for v in options.get("trace_policies",{}).values()):
        raise ValueError("trace_policies仅支持明确露铜策略")
    for f in layout["films"]:
        if f["role"]!="copper" or f.get("status")!="parsed":
            continue
        for r,surviving in surviving_features(f):
            for i,stroke in enumerate(r.get("strokes",[]) or ([r] if r.get("width_mm") else [])):
                shape=from_wkb(stroke["geometry_wkb"]).intersection(surviving)
                if shape.geom_type=="Polygon":
                    ident=f["name"]+":"+str(r["index"])+":"+str(i)
                    traces.append(dict(id=ident,layer=f["copper_index"],outline=list(shape.exterior.coords),
                        coverlay_open_required=options.get("trace_policies",{}).get(ident,{}).get("coverlay_open_required")))
            if not r.get("refdes") or not r.get("pin") or r.get("polarity")!="P":
                continue
            ident=r["refdes"]+"."+r["pin"]
            shape=surviving
            if shape.geom_type!="Polygon":
                continue
            if shape.interiors:
                # The existing object schema only carries an exterior ring.
                # Do not fill holes/cutouts while projecting it into that schema.
                continue
            allowed=policy.get(ident,{})
            attrs=r.get("attributes",{})
            explicit_smd=attrs.get(".smd")
            if type(explicit_smd) is bool:
                if "smd" in allowed and allowed["smd"] != explicit_smd:
                    raise ValueError("焊盘SMD策略与ODB原始声明冲突："+ident)
                allowed=dict(allowed,smd=explicit_smd)
            if any(k in allowed and type(allowed[k]) is not bool for k in ("mask_required","smd","coverlay_open_required")):
                raise ValueError("焊盘工艺策略必须使用明确布尔值")
            if allowed.get("mask_policy") not in (None,"","open","smd","required","tented"):
                raise ValueError("未知焊盘阻焊策略")
            pads.append(dict(id=ident,layer=f["copper_index"],outline=list(shape.exterior.coords),net=r.get("net",""),
                refdes=r["refdes"],pin=r["pin"],**allowed))
            if type(attrs.get('.test_point')) is bool and attrs.get('.test_point') is True and f.get('copper_index') in (1,count):
                native_test_pads.append(dict(refdes=r['refdes'],pin=r['pin'],id=ident,net=r.get('net',''),outline=list(shape.exterior.coords),
                    side='TOP' if f['copper_index']==1 else 'BOTTOM',source=f['source']))
    if set(policy)-{p["id"] for p in pads}:
        raise ValueError("焊盘策略未命中原始引脚身份；不按最近坐标猜匹配")
    options.setdefault("pad_geometry",dict(unit="mm",coordinate_system="gerber",alignment_confirmed=True,complete=False,pads=pads))
    options.setdefault("trace_geometry",dict(unit="mm",coordinate_system="gerber",alignment_confirmed=True,complete=False,traces=traces))
    options["pcba_actual"] = dict(test_pads=native_test_pads,alignment_confirmed=True,source=layout['source_path'],packages={r["refdes"]: r.get("package") or r.get("footprint")
        for r in layout.get("component_records", layout.get("components", []))
        if r.get("refdes") and (r.get("package") or r.get("footprint"))})
    result=scan_layout_checks(str(Path(layout["source_path"]).parent),films,set(),copper_checks,mask_checks,outline,
        capability,layers,options,limits,drills=drills,object_rule_bundle=object_rules(options.get("object_rules")),
        design_rule_bundle=design_bundle)
    available={f["role"]:f for f in films}
    for film in films:
        if not film["role"].startswith("silkscreen"):
            continue
        from src.domain.pcb_rules import silkscreen_capability,silk_failure_status
        required_width=_to_mm(silkscreen_capability(capability,options.get("silkscreen_method",design.get("silkscreen_method"))).get("min_line_width"))
        original=next(f for f in layout["films"] if f["source"]==film["path"] and f.get("role")=="silkscreen" and f.get("side","").lower()==film["role"].split("_")[-1])
        if required_width is not None:
            for record, surviving in surviving_features(original):
                for stroke in record.get("strokes",[]) or ([record] if record.get("width_mm") else []):
                    width=stroke["width_mm"]
                    shape=from_wkb(stroke["geometry_wkb"]).intersection(surviving)
                    if width<required_width-.004 and not shape.is_empty:
                        p=shape.representative_point()
                        extra.append(dict(item="丝印描画线宽",field="gerber_silk_width",measured=width,capability=required_width,
                            status=silk_failure_status(capability,"min_line_width",options.get("silkscreen_method",design.get("silkscreen_method")),width,.004),
                            x_mm=p.x,y_mm=p.y,layer=film["role"],source=film["path"],note="同源明确描画线宽；工艺未知需区分丝印/喷印；非完整字符笔画",unit="mm",brd_alignment=False))
        for rule,target,label in (("min_to_solder_mask","mask_"+film["role"].split("_")[-1],"丝印到阻焊"),
                                  ("min_to_outline","outline","丝印到板边")):
            required=_to_mm(capability.get("silkscreen",{}).get(rule))
            other=outline.boundary if target=="outline" else available.get(target,{}).get("geometry")
            if required is None or other is None or other.is_empty:
                continue
            for piece in polygons(film["geometry"]):
                distance=piece.distance(other)
                if distance<required+.004:
                    p=piece.representative_point()
                    extra.append(dict(item=label,field="gerber_silk_edge" if target=="outline" else "gerber_silk_mask",
                        measured=distance,capability=required,status="fail" if distance<required-.004 else "warn_limit",
                        x_mm=p.x,y_mm=p.y,layer=film["role"],source=film["path"],note="同源实际丝印轮廓距离",unit="mm",brd_alignment=False))
    result["checks"].extend(extra)
    verify_sources(rule_sources)
    return dict(result,input_fingerprints=rule_sources,films=films,copper_layer_checks=copper_checks,mask_bridge_checks=mask_checks,
                geometry_coverage=result["coverage"],
                parsed_layers=[dict(path=f["path"],role=f["role"],objects=0) for f in films],folder=layout["source_path"],
                source_label="IPC-2581" if layout.get("format")=="ipc2581" else "ODB++",copper_um=design.get("copper_um"),
                geometry_complete=False,geometry_requirements=result["coverage"],rule_sha256=None)
