"""Independent deep-format import and source-bound measurements for Qt clients.

Uses existing manufacturing/rule engines. New layer cross-sections and copper
connectivity never promote partial coverage to whole-board manufacturing PASS.
"""
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from datetime import datetime

from shapely import from_wkb

from src.infrastructure.snapshots import capture_sources, verify_sources
from src.infrastructure.cancellation import checkpoint
from src.domain.feature_ownership import surviving_features


@dataclass(frozen=True)
class DeepRequest:
    source: str
    kind: str
    step: str | None = None
    factory: str = "hongban"
    board_type: str = "rigid"
    level: str = "standard"
    design: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)


def import_deep_source(path, kind, step=None):
    sources=capture_sources([path])
    if kind=="ipc2581":
        from src.adapters.ipc2581_reader import parse_ipc2581
        data=parse_ipc2581(path,step)
    elif kind=="odb":
        from src.adapters.odb_reader import parse_odb
        data=parse_odb(path,step)
        data["source_path"]=str(Path(path).resolve())
    elif kind=="gerber":
        from src.application.gerber_analysis import import_gerber
        data=import_gerber(path)
    else:
        raise ValueError("未知制造格式")
    if data.get("status")=="needs_step":
        return dict(data,kind=kind,source=str(Path(path).resolve()),sources=sources)
    verify_sources(sources)
    return dict(kind=kind,source=str(Path(path).resolve()),sources=sources,data=data)


def _gerber_layout(source):
    from src.adapters.gerber_input import staged_gerbers
    from src.adapters.gerber_export import gerber_files
    from src.adapters.gerber_analysis import read_film
    from src.adapters.gerber_analysis import identify_layer
    films=[];parse_warnings=[];outline_lines=[];outline_count=0
    with staged_gerbers(source) as folder:
        for path in gerber_files(folder):
            checkpoint()
            with path.open(encoding="ascii",errors="replace") as handle:
                if identify_layer(path,handle.read(20000))=="unknown":
                    parse_warnings.append("未识别Gerber层角色，联合覆盖不完整："+path.name)
                    continue
            film=read_film(path)
            parse_warnings.extend(film.get("warnings", []))
            if film["role"] == "outline":
                outline_count += 1
                outline_lines.extend(o["centerline"] for o in film["objects"] if o["dark"] and o.get("centerline") is not None)
            records=[]
            for obj in film["objects"]:
                shape=obj["geometry"]
                center=obj.get("centerline")
                records.append(dict(index=obj["index"],geometry_wkb=shape.wkb_hex,polarity="P" if obj["dark"] else "N",
                    width_mm=obj.get("width"),net=obj.get("net", ""),refdes=obj.get("refdes", ""),pin=obj.get("pin", ""),
                    centerline_mm=list(center.coords) if center is not None else None))
            films.append(dict(name=path.relative_to(folder).as_posix(),role=film["role"],copper_index=film.get("copper_index"),feature_count=len(records),
                brd_alignment=film.get("brd_alignment") is True, original_unit=film.get("original_unit"),
                native_zero_transform=film.get("native_zero_transform") is True,
                source=f"{Path(source).resolve()}!/{path.relative_to(folder).as_posix()}",status="parsed",records=records,
                geometry_wkb=film["geometry"].wkb_hex))
    layout=dict(films=films,holes=[],logical_nets={},terminals=[],parse_warnings=parse_warnings,warnings=["Gerber X2属性不是完整逻辑网表；普通Gerber无法恢复真实网络"]+parse_warnings)
    if outline_count == 1:
        from src.domain.layout_geometry import board_area
        profile,error=board_area(outline_lines)
        if not error and not profile.is_empty:
            layout["profile"]=dict(geometry_wkb=profile.wkb_hex,status="parsed",source=str(source))
        else:
            layout["parse_warnings"].append("Gerber板框未形成有效闭合中心线："+str(error))
    elif outline_count > 1:
        layout["parse_warnings"].append("多个Gerber板框来源，联合板框不自动合并")
    return layout


def _connectivity_inputs(layout):
    films=layout["films"]
    copper=[f for f in films if f["role"].startswith("copper")]
    names={f["copper_index"]:f["name"] for f in copper
           if type(f.get("copper_index")) is int and f["copper_index"]>0}
    assigned=[f["copper_index"] for f in copper if f.get("copper_index")]
    if len(set(assigned))!=len(assigned):
        raise ValueError("多个制造层引用相同铜层序号；不猜跨层连接")
    # Physical anchors come from surviving positive records below. The parser's
    # raw PinRef list must not resurrect a terminal cleared and repainted by a
    # different net. LogicalNet retains the expected, now-missing terminal.
    terminals=[]
    logical=deepcopy(layout.get("logical_nets",{}))
    if "component_records" in layout:
        for component in layout["component_records"]:
            for pin in component.get("pins",[]):
                if pin.get("net"):
                    logical.setdefault(pin["net"],[]).append(dict(refdes=component["refdes"],pin=pin["pin"]))
    for film in copper:
        attributed = any(r.get("refdes") and r.get("pin") and r.get("net") for r in film.get("records", []))
        for record,shape in surviving_features(film, lambda r: bool(r.get("refdes") and r.get("pin") and r.get("net"))) if attributed else ():
            if record.get("refdes") and record.get("pin") and record.get("net") and record.get("polarity")=="P":
                terminals.append(dict(id=record["refdes"]+"."+record["pin"],refdes=record["refdes"],pin=record["pin"],
                    net=record["net"],layer=film["name"],geometry_wkb=shape.wkb_hex))
    holes=list(layout.get("holes",[]))
    for film in films:
        if film["role"]!="drill":
            continue
        has_widths=any(r.get("width_mm") is not None and r.get("polarity")=="P" for r in film.get("records",[]))
        for record,surviving in surviving_features(film, lambda r:r.get("width_mm") is not None) if has_widths else ():
            if record.get("geometry_wkb") and record.get("polarity")=="P":
                # Matrix DRILL alone doesn't establish plated/nonplated.
                plated={"plated":True,"non_plated":False,"via":True}.get(str(record.get("attributes",{}).get(".drill","")).lower())
                holes.append(dict(record,id=film["name"]+":"+str(record["index"]),plated=plated,geometry_wkb=surviving.wkb_hex,
                    start_layer=film.get("start_layer"),end_layer=film.get("end_layer")))
    barrels=[]
    declared_count=layout.get("copper_layer_count")
    layer_count=declared_count if type(declared_count) is int and declared_count>0 else max(names,default=0)
    for hole in holes:
        a,b=hole.get("start_layer"),hole.get("end_layer")
        valid=type(a) is int and type(b) is int and 1<=a<b<=layer_count
        # Absolute layer numbers do not shrink when inner artwork is missing.
        # Connect only actual copper contacts; absent layers remain a gap.
        span=[names[i] for i in sorted(names) if a<=i<=b] if valid else []
        barrels.append(dict(hole,layers=span,
            missing_span_layers=b-a+1-len(span) if valid else 0))
    return copper,terminals,barrels,logical


def analyze_deep_source(imported, request, progress=None):
    from src.infrastructure.isolated import isolated_call
    from src.infrastructure.cancellation import current_token
    token=current_token()
    # Preprocessing (polarity survival, graph anchors, view generation) can be
    # expensive too. Layer timeouts alone do not bound these GEOS operations.
    # Each nested stage has its own cancellable process/deadline too; the outer
    # Windows job owns descendants so cancellation cannot leak parser children.
    if token is not None and getattr(token,"isolate_parsers",False):
        if progress:progress("深度制造整体检查（180秒阶段预算；超时保留未完成，不作通过）")
        return isolated_call(__name__,"_analyze_deep_source",(imported,request),timeout=180)
    return _analyze_deep_source(imported,request,progress)


def _analyze_deep_source(imported, request, progress=None):
    from src.domain.layout_geometry import ScanLimits
    from src.domain.geometry_view import build_view_model
    from src.application.parameter_snapshot import attach_parameter_snapshot
    from src.adapters.net_inventory import inventory
    from src.dfm_engine import analyze_design, load_capability, get_line_spacing_capability,capability_fingerprint
    from src.adapters.object_configuration import object_rules
    from src.adapters.design_configuration import design_rules
    verify_sources(imported["sources"])
    option_sources=request.options.get("configuration_sources",[])
    verify_sources(option_sources)
    rule_digest=capability_fingerprint(request.factory)
    object_bundle=object_rules(request.options.get("object_rules"))
    design_bundle=design_rules(request.options.get("design_rules"))
    design_sources=[dict(path=design_bundle[1],sha256=design_bundle[3],type="file")]
    if imported["source"]!=str(Path(request.source).resolve()) or imported["kind"]!=request.kind:
        raise ValueError("导入来源与分析请求不一致")
    progress=progress or (lambda _stage:None)
    progress("格式解析")
    layout=deepcopy(imported["data"]) if request.kind!="gerber" else _gerber_layout(request.source)
    if request.step and layout.get("selected_step")!=request.step:
        raise ValueError("请求Step与已导入Step不一致，请重新导入")
    design=deepcopy(request.design)
    from src.application.brd_stackup_reference import apply_reference
    stackup_assessment = apply_reference(design, layout)
    design.setdefault("copper_um",None)
    design.setdefault("board_name",Path(request.source).stem)
    if layout.get("copper_layer_count"):
        if design.get("layer_count") and int(design["layer_count"])!=layout["copper_layer_count"]:
            raise ValueError("确认叠构铜层数与实际制造层不一致")
        design.setdefault("layer_count",layout["copper_layer_count"])
    if layout.get("stackup") and not design.get("stackup"):
        design["stackup"]=layout["stackup"]
    if design.get("stackup"):
        from src.domain.stackup import copper_layers
        design["stackup"]=copper_layers(design,design.get("copper_um"))
    if request.kind=="odb" and layout.get("component_complete") is True:
        refs=[r.get("refdes") for r in layout.get("component_records",[])]
        if refs and all(refs) and len({str(ref).upper() for ref in refs})==len(refs):
            design.setdefault("comp_count",len(refs))
            design.setdefault("_sources",{})["comp_count"]=dict(source="ODB++所选step完整CMP器件清单",confidence="high")
    result=analyze_design(design,request.board_type,request.level,request.factory)
    if request.kind=="gerber":
        # Keep the established NC/mask/silk/coverlay/manufacturing checks.
        from src.application.gerber_analysis import GerberAnalysisRequest,run_gerber_analysis
        result=run_gerber_analysis(GerberAnalysisRequest(request.source,tuple(imported["sources"]),design,
                    request.factory,request.board_type,request.level,geometry_options=deepcopy(request.options)))
    elif request.kind=="odb":
        from src.odb_dfm import analyze_parsed_odb,attach_odb_result
        progress("ODB++ 已导入图元的对象/孔检查")
        try:objects=analyze_parsed_odb(request.source,layout,request.options)
        except ValueError as exc:
            if not any(token in str(exc) for token in ("预算","MemoryError","资源不足")):raise
            objects=None
            result.setdefault("release_blockers",[]).append("ODB对象扫描未完成："+str(exc))
            result.setdefault("geometry_coverage",[]).append(dict(rule="odb_object_scan",status="incomplete",note=str(exc),required_data="调整明确预算或分层复核"))
        # Scan final manufacturing geometry once through the normalized pipeline;
        # keep the existing FID object results as separate evidence.
        if objects:result=attach_odb_result(result,objects,"mm")
    capability=load_capability(request.board_type,request.level,request.factory)
    if stackup_assessment:
        result["stackup_reference_assessment"] = stackup_assessment
        result.setdefault("input_fingerprints", []).extend(stackup_assessment["sources"])
        result.setdefault("items", []).append(dict(category="BRD叠构参考", item="BRD层数/stack-up参考核对",
            field="stackup_reference", design=stackup_assessment["layer_count"], capability=None, unit="层",
            status="warn_limit" if stackup_assessment["status"] == "conflict" else "info",
            source=stackup_assessment["source"], message=stackup_assessment["note"], reference_only=True))
        if stackup_assessment["status"] in ("reference", "conflict", "partial"):
            result.setdefault("release_blockers", []).append(stackup_assessment["note"])
    if request.kind in ("ipc2581","odb"):
        from src.infrastructure.isolated import isolated_call
        from src.adapters.gerber_analysis import attach_gerber_result
        old_coverage=deepcopy(result.get("geometry_coverage",[]))
        old_evidence=deepcopy(result.get("inspection_evidence",[]))
        old_scans=deepcopy(result.get("geometry_scan_stats",[]))
        progress("逐层制造规则扫描")
        try:bundle=isolated_call("src.adapters.normalized_manufacturing","scan_normalized_layout",(layout,design,capability,request.options),timeout=180)
        except ValueError as exc:
            if not any(token in str(exc) for token in ("预算","MemoryError","资源不足")):raise
            bundle=None
            result.setdefault("release_blockers",[]).append("归一化制造扫描未完成："+str(exc))
            result.setdefault("geometry_coverage",[]).append(dict(rule="normalized_scan",status="incomplete",note=str(exc),required_data="调整预算后重新扫描；保留独立图形量测/资料核对"))
        if bundle and dict(path=design_bundle[1],sha256=design_bundle[3],type="file") not in bundle.get("input_fingerprints",[]):
            raise ValueError("归一化扫描内部设计规则与本轮快照不一致，结果已拒绝")
        if bundle:result=attach_gerber_result(result,bundle,"mm")
        result["geometry_coverage"]=old_coverage+result.get("geometry_coverage",[])
        result["inspection_evidence"]=old_evidence+result.get("inspection_evidence",[])
        result["geometry_scan_stats"]=old_scans+result.get("geometry_scan_stats",[])
    copper,terminals,barrels,logical=_connectivity_inputs(layout)
    for barrel in barrels:
        attributes=request.options.get("hole_attributes",{}).get(barrel.get("id"),{})
        if "plated" in attributes:
            barrel["plated"]=attributes["plated"]
    limits=ScanLimits(**request.options.get("scan_limits",{}))
    measurements=[]
    locations=[]
    for film in copper:
        checkpoint()
        progress("逐层宽度 / 颈宽："+film["name"])
        final=from_wkb(film["geometry_wkb"])
        declared=[]
        for record,surviving in surviving_features(film):
            if record.get("polarity")!="P" or record.get("width_mm") is None:
                continue
            strokes=record.get("strokes") or [record]
            for stroke in strokes:
                visible=from_wkb(stroke["geometry_wkb"]).intersection(surviving)
                if visible.is_empty:
                    continue
                point=visible.representative_point()
                declared.append(dict(width_mm=stroke["width_mm"],x_mm=point.x,y_mm=point.y,net=record.get("net","")))
        if film.get("status")!="parsed":
            measurements.append(dict(layer=film["name"],copper_index=film.get("copper_index"),source=film["source"],
                min_declared_width=None,min_boundary_width=None,min_neck_width=None,stats=dict(complete=False),
                warnings=["该层解析不完整，不报告子集为整层最小值"],scope="解析不完整；仅可查看子集"))
            continue
        from src.infrastructure.isolated import isolated_call
        try:
            observed=isolated_call("src.domain.layer_measurements","measure_layer_width",(final,declared,limits),timeout=20)
        except ValueError as exc:
            if not any(token in str(exc) for token in ("预算","内存","资源","异常退出")):raise
            observed=dict(min_declared_width=None,min_boundary_width=None,min_neck_width=None,
                stats=dict(complete=False),warnings=["宽度/颈宽未完成："+str(exc)],scope="宽度/颈宽时间或资源预算耗尽；不返回局部极值冒充全层")
        try:
            spacing=isolated_call("src.domain.layer_measurements","measure_layer_spacing",(final,limits),timeout=20)
        except ValueError as exc:
            if not any(token in str(exc) for token in ("预算","内存","资源","异常退出")):raise
            spacing=dict(min_component_spacing=None,stats=dict(complete=False),warnings=["铜间距未完成："+str(exc)],scope="铜间距时间或资源预算耗尽")
        observed["min_component_spacing"]=spacing["min_component_spacing"]
        observed["spacing_stats"]=spacing["stats"]
        observed["warnings"].extend(spacing["warnings"])
        row=dict(layer=film["name"],copper_index=film.get("copper_index"),source=film["source"],**observed)
        measurements.append(row)
        thickness=next((r.get("copper_um") for r in design.get("stackup",[]) if r.get("index")==film.get("copper_index")),None)
        width_limit,space_limit=get_line_spacing_capability(capability,thickness)
        for key,label in (("min_declared_width","描画线宽"),("min_boundary_width","最终铜横截面宽"),("min_neck_width","颈宽"),
                          ("min_component_spacing","独立铜间距")):
            value=row.get(key)
            if value:
                actual=value.get("measured",value.get("width_mm"))
                limit=space_limit if key=="min_component_spacing" else width_limit
                required=limit/1000 if limit is not None else None
                scan_complete=spacing["stats"]["complete"] if key=="min_component_spacing" else observed["stats"]["complete"]
                status=("info" if required is None else "warn_limit" if actual<required+.004 or not scan_complete else "pass")
                decision_note=("缺该层铜厚或板厂线宽档位，保留量测不作能力判定；" if required is None else
                               "满足当前量测/已列横截面范围，不代表整层连续最小值证明；" if status=="pass" else
                               "低于/接近当前档位或扫描未完成，作为需复核候选；")
                scope_note=spacing["scope"] if key=="min_component_spacing" else observed["scope"]
                location=dict(value,item=film["name"]+" "+label,layer=film["name"],measured=actual,capability=required,
                    status=status,unit="mm",source=film["source"],field="layer_min_spacing" if key=="min_component_spacing" else "layer_neck_width" if key=="min_neck_width" else "layer_min_line_width",
                    note=decision_note+scope_note,brd_alignment=False)
                locations.append(location)
    progress("物理铜连通 / 逻辑网表比对")
    declarations=deepcopy(request.options.get("connectivity",{}))
    if not isinstance(declarations,dict):
        raise ValueError("connectivity必须是明确完整性对象")
    for flag in ("logical_complete","geometry_complete","barrels_complete","net_ties_complete"):
        if flag in declarations and type(declarations[flag]) is not bool:
            raise ValueError("网络完整性标识必须为布尔值："+flag)
    for key in ("logical_complete","geometry_complete","barrels_complete","net_ties_complete"):
        if declarations.get(key) is True and not declarations.get("source"):
            raise ValueError("网络完整性确认必须记录依据source")
    # Parser flags are necessary, not sufficient, for full-network completeness.
    declarations["logical_complete"]=bool(logical) and (layout.get("logical_netlist_complete") is True or declarations.get("logical_complete") is True)
    declarations["geometry_complete"]=declarations.get("geometry_complete") is True and not layout.get("warnings") and all(
        f.get("status")=="parsed" for f in copper)
    if request.kind=="ipc2581" and layout.get("layer_order_complete") is not True:
        declarations["barrels_complete"]=False
    from src.infrastructure.isolated import isolated_call
    try:
        connectivity=isolated_call("src.domain.net_connectivity","check_connectivity",(copper,terminals,barrels,logical),
            dict(declarations=declarations,net_ties=request.options.get("net_ties",[]),limits=limits),timeout=30)
    except ValueError as exc:
        if not any(token in str(exc) for token in ("预算","内存","资源","异常退出")):raise
        connectivity=dict(findings=[],gaps=["物理铜连通检查未完成："+str(exc)],complete=False,net_summaries=[],nodes=0,
                          candidates=0,net_count=len(logical),scope="时间或资源预算耗尽，不声明全网通过")
    for row in connectivity["findings"]:
        locations.append(dict(row,field=row["check_key"],source=request.source,brd_alignment=False))
    result.setdefault("problem_locations",[]).extend(locations)
    for loc in locations:
        result.setdefault("items",[]).append(dict(category="深度制造检查",item=loc["item"],field=loc["field"],
            design=loc["measured"],capability=loc.get("capability"),unit=loc.get("unit",""),status=loc["status"],
            source="深度制造解析",layer=loc["layer"],message=loc["note"],note=loc["note"]))
    fingerprints=list(result.get("input_fingerprints",[]))+list(imported["sources"])+list(option_sources)
    result.update(layer_measurements=measurements,connectivity=connectivity,input_fingerprints=fingerprints,
        deep_format=request.kind,analysis_mode="ipc2581_only" if request.kind=="ipc2581" else result.get("analysis_mode","odb_only"),
        analyzed_design=design,geometry_complete=False,analyzed_at=datetime.now().isoformat(timespec="seconds"))
    if layout.get("profile",{}).get("status")=="parsed":
        profile=from_wkb(layout["profile"]["geometry_wkb"])
        if not profile.is_empty:
            x0,y0,x1,y1=profile.bounds
            result["observed_board_size"]=[x1-x0,y1-y0]
    for row in measurements:
        index=row.get("copper_index")
        outer=index in (1,layout.get("copper_layer_count") or design.get("layer_count")) if index else False
        for key,field_name in (("min_declared_width","min_line_width"),("min_boundary_width","min_line_width"),("min_neck_width","min_neck_width"),
                               ("min_component_spacing","min_spacing")):
            value=row.get(key)
            if not value:
                continue
            actual=value.get("measured",value.get("width_mm"))
            observation=dict(check_key=field_name,measured=actual,source=row["source"],scope=row["layer"],note=(
                "独立最终铜分量，不含连通槽和异网例外" if field_name=="min_spacing" else row["scope"]))
            result.setdefault("observed_measurements",[]).append(observation)
            if index and not outer and field_name in ("min_line_width","min_spacing"):
                result["observed_measurements"].append(dict(observation,check_key="inner_line_width" if field_name=="min_line_width" else "inner_spacing"))
        for warning in row.get("warnings",[]):
            result.setdefault("release_blockers",[]).append(row["layer"]+"宽度/颈宽扫描："+warning)
    result["input_fingerprints"].append(dict(path=object_bundle[1],sha256=object_bundle[3],type="file"))
    result["input_fingerprints"].extend(design_sources)
    if option_sources and any(not s.get("sha256") for s in option_sources):
        raise ValueError("工艺配置缺少内容指纹")
    result.setdefault("release_blockers",[]).extend(layout.get("warnings",[]))
    result["release_blockers"].extend(connectivity["gaps"])
    result["release_blockers"].append("逐层横截面/颈宽及网络图已检查；不证明完整连续骨架/全格式/生产实测")
    from src.domain.inspection_state import reconcile_inspections
    reconcile_inspections(result)
    from src.application.source_identity import register_geometry
    frame=register_geometry(result,request.source,request.kind,locations)
    result["geometry_sources"][frame]["step"]=layout.get("selected_step")
    result.setdefault("report_geometry_sources",{})[frame]=dict(coordinate_frame_id=frame,layers=[
        dict(name=f["name"],role=f["role"],side=f.get("side"),copper_index=f.get("copper_index"),
             start_layer=f.get("start_layer"),end_layer=f.get("end_layer"),geometry_wkb=f["geometry_wkb"],source=f["source"])
        for f in layout["films"] if f["role"]!="unknown"]+([
            dict(name="Profile",role="outline",geometry_wkb=layout["profile"]["geometry_wkb"],source=request.source)]
            if layout.get("profile",{}).get("status")=="parsed" else []))
    from src.domain.finding_identity import tag_finding
    from src.domain.pcb_issues import make_issue
    for loc in locations:
        tag_finding(loc)
        if loc["status"] not in ("fail","warn_limit"):
            continue
        issue=make_issue("DEEP-"+str(len(result.get("issues",[]))+1),"深度制造检查",loc["item"],
            "高" if loc["status"]=="fail" else "中",loc["note"],measured=loc["measured"],required=loc.get("capability"),
            unit=loc.get("unit",""),x=loc["x_mm"],y=loc["y_mm"],layer=loc["layer"],status=loc["status"])
        issue.update(field=loc["field"],source_id=loc["source_id"],coordinate_frame_id=loc["coordinate_frame_id"],
                     member_ids=[loc["finding_id"]])
        result.setdefault("issues",[]).append(issue)
    result["issue_summary"]={"高":sum(r.get("severity")=="高" for r in result.get("issues",[])),
                              "中":sum(r.get("severity")=="中" for r in result.get("issues",[])),"总计":len(result.get("issues",[]))}
    if stackup_assessment and stackup_assessment["status"] == "reference":
        # This is the selected BRD's *design reference*, not an approved final
        # copper contract for a possibly unrelated external CAM source.
        copper_fields = {"min_line_width", "min_spacing", "inner_line_width", "inner_spacing",
            "layer_min_line_width", "layer_min_spacing", "layer_neck_width", "gerber_trace_width",
            "gerber_copper_width", "gerber_copper_neck", "gerber_copper_spacing", "gerber_copper_slot"}
        for records in (result.get("items", []), result.get("issues", []), result.get("problem_locations", [])):
            for row in records:
                if row.get("field") in copper_fields:
                    row["reference_only"] = True
                    row["note"] = str(row.get("note") or "") + "；铜厚按当前BRD设计参考，外部同版/成品铜厚未确认"
                    if row.get("status") in ("fail", "pass"):
                        row["status"] = "warn_limit"
    from src.verdict import finalize_verdict
    finalize_verdict(result,geometry={"geometry_complete":False})
    if stackup_assessment:
        verify_sources(stackup_assessment["sources"])
    attach_parameter_snapshot(result,design)
    net_items=[]
    net_stats={}
    for f in copper:
        attributed=any(r.get("net") and r.get("polarity")=="P" for r in f.get("records",[]))
        if not attributed:
            continue
        cleared_after={}
        from shapely.geometry import GeometryCollection,LineString
        clears=GeometryCollection()
        for record in reversed(f.get("records",[])):
            if record.get("polarity")=="N":clears=clears.union(from_wkb(record["geometry_wkb"]))
            else:cleared_after[id(record)]=clears
        for r,shape in surviving_features(f, lambda r:bool(r.get("net"))) if attributed else ():
            if r.get("net") and r.get("polarity")=="P":
                if shape.is_empty:
                    continue
                x0,y0,x1,y1=shape.bounds
                net_items.append(dict(kind="PIN" if r.get("refdes") else "SHAPE",net=r["net"],layer=f["name"],
                    x_mm=(x0+x1)/2,y_mm=(y0+y1)/2,w_mm=x1-x0,h_mm=y1-y0,refdes=r.get("refdes",""),pin=r.get("pin",""),
                    geometry_wkb=shape.wkb_hex))
                stats=net_stats.setdefault(r["net"],dict(trace_count=0,length=0.0,widths=[],unclassified=0))
                strokes=r.get("strokes") or ([r] if r.get("centerline_mm") else [])
                if not strokes and not r.get("refdes"):stats["unclassified"]+=1
                for stroke in strokes:
                    coords=stroke.get("centerline_mm")
                    original=from_wkb(stroke["geometry_wkb"])
                    # Exact covers can reject a union's own source stroke due
                    # to GEOS floating-point boundary remnants. Allow only a
                    # 1e-10 mm numerical envelope AND tiny relative area loss;
                    # explicit later clears are still rejected on intersection.
                    intact=(not original.intersects(cleared_after[id(r)]) and
                            original.difference(shape).area<=max(1e-18,original.area*1e-12) and
                            shape.buffer(1e-10).covers(original))
                    if not coords or len(coords)<2 or not intact:
                        stats["unclassified"]+=1
                        continue
                    stats["trace_count"]+=1
                    stats["length"]+=LineString(coords).length
                    if stroke.get("width_mm") is not None:stats["widths"].append(stroke["width_mm"])
    result["net_inventory"]=inventory(logical.keys(),net_items,request.kind+" 明确网络属性")
    for net in result["net_inventory"]["nets"]:
        stats=net_stats.get(net["name"],{})
        net["traces"]=stats.get("trace_count",0)
        net["trace_length_mm"]=stats.get("length") if net["traces"] else None
        widths=stats.get("widths",[])
        net["width_min_mm"]=min(widths) if widths else None
        net["width_max_mm"]=max(widths) if widths else None
        net["unclassified_copper_shapes"]=stats.get("unclassified",0)
        net["trace_scope"]="仅明确且完整存活的描画中心线（布尔运算边界容差1e-10mm）；弧为离散近似，不含填充铜或与后续clear相交描画；不是网络电气总长证明"
        net["via_count_known"]=False  # copper flashes cannot identify physical vias
    result["net_inventory"]["warnings"].append("过孔未完整分类时数量显示未获取；走线仅统计明确描画，填充铜不能猜为走线")
    view_layers=[dict(name=f["name"],role=f["role"],geometry=from_wkb(f["geometry_wkb"]),path=f["source"],objects=f["feature_count"])
                 for f in layout["films"] if f["role"]!="unknown"]
    profile=layout.get("profile",{})
    if profile.get("status")=="parsed":
        view_layers.append(dict(name="Profile",role="outline",geometry=from_wkb(profile["geometry_wkb"])))
    model=build_view_model(view_layers,result.get("problem_locations",[]),source=request.source,
                           notes=["显示图形与检查同源；显示简化不参与量测"],warnings=layout.get("warnings",[]))
    model["input_fingerprints"]=result["input_fingerprints"]
    model["coordinate_frame_id"]=frame
    verify_sources(imported["sources"])
    verify_sources(option_sources)
    verify_sources(result["input_fingerprints"])
    if capability_fingerprint(request.factory)!=rule_digest or object_rules(request.options.get("object_rules"))!=object_bundle:
        raise ValueError("深度制造分析期间规则变化，结果已拒绝")
    from src.application.common import attach_summary
    attach_summary("pcb",result,result["input_fingerprints"])
    return dict(result=result,model=model)
