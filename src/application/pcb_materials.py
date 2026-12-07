"""PCB route two: independent manufacturing sources + explicit auxiliary files.

ODB/BOM comparison is intentionally separate from current-BRD identity checking.
No CMP/IPC/XY record is used to fabricate geometry or customer design changes.
"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory,mkdtemp
import json

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.snapshots import capture_sources,verify_sources


def import_supplement(path,kind,step=None):
    sources=capture_sources([path])
    if kind in ("gerber","odb","ipc2581"):
        from src.application.deep_manufacturing import import_deep_source
        return import_deep_source(path,kind,step)
    from src.adapters.pcb_supplements import read_coordinates,read_ipc356
    data={"coordinates":read_coordinates,"ipc356":read_ipc356}.get(kind)
    if data is None:raise ValueError("未知PCB补充资料类型")
    parsed=data(path);verify_sources(sources)
    return dict(kind=kind,source=sources[0]["path"],sources=sources,data=parsed)


def detect_primary_kind(path):
    from src.application.source_bundle import is_odb_source
    p=Path(path)
    if p.suffix.lower()==".brd":return "brd"
    if p.suffix.lower()==".rar":
        from src.infrastructure.rar_input import is_rar
        if not is_rar(p):raise ValueError("RAR文件头无效；请提供有效Gerber压缩包")
        return "gerber"  # do not decompress a whole solid archive on the UI thread
    if p.is_dir() or p.suffix.lower() in (".zip",".rar",".tgz",".tar",".gz",".odb",".odb++"):
        return "odb" if is_odb_source(p) else "gerber"
    with p.open("rb") as handle:header=handle.read(20000)
    if b"<IPC-2581" in header:return "ipc2581"
    if b"%FS" in header.upper() or b"%ADD" in header.upper():return "gerber"
    if p.suffix.lower()==".ipc":raise ValueError("IPC356是补充电气网表，请先导入ODB++/Gerber主来源，再用补充资料入口导入")
    return None


def import_gerber_set(paths,*,include_nc=False):
    """Stage only explicitly selected .art files; retain original file hashes."""
    from src.application.deep_manufacturing import import_deep_source
    paths=[Path(p).resolve() for p in paths]
    if not paths or len(paths)>2000 or len({p.name.casefold() for p in paths})!=len(paths):
        raise ValueError("Gerber选择为空、超过2000文件或存在同名文件；不覆盖/混合")
    sources=capture_sources(paths)
    total=sum(p.stat().st_size for p in paths)
    if total>512*1024*1024 or any(p.stat().st_size>128*1024*1024 for p in paths):raise ValueError("所选Gerber总量/单文件超过读取预算")
    from src.adapters.gerber_export import _has_gerber_header
    for p in paths:
        if not _has_gerber_header(p):
            if not include_nc:raise ValueError("所选文件不是明确Gerber："+p.name)
            from src.adapters.pcb_input_detection import detect_input
            if detect_input(p)!="nc_file":raise ValueError("所选文件不是明确Gerber/NC："+p.name)
    folder=Path(mkdtemp(prefix="mpa-selected-films-"))
    import shutil
    from src.infrastructure.snapshots import fingerprint
    try:
        for p,source in zip(paths,sources):
            checkpoint();target=folder/p.name;shutil.copy2(p,target)
            if fingerprint(target)["sha256"]!=source["sha256"]:raise ValueError("Gerber复制期间来源变化")
        payload=import_deep_source(folder,"gerber")
        verify_sources(sources);payload["sources"].extend(sources)
    except BaseException:
        shutil.rmtree(folder)  # only this function's private staging directory
        raise
    payload["selected_paths"]=[str(p) for p in paths]
    return payload


def _component_inventory(imported):
    data=imported["data"]
    if imported["kind"]=="odb":
        return [dict(r,footprint=r.get("package", "")) for r in data.get("component_records",[])],data.get("component_complete") is True
    if imported["kind"]=="ipc2581":
        return [dict(r,footprint=r.get("package",""),side="") for r in data.get("components",[])],False
    if imported["kind"]=="coordinates":return deepcopy(data["rows"]),False
    return [],False


def _bom_manufacturing(result,bom,imported):
    from src.domain.pcb_materials import compare_components
    from src.domain.bom_association import nonplacement_association,association_graph
    from src.application.source_identity import register_geometry
    frame=register_geometry(result,imported["source"],imported["kind"],[])
    actual,complete=_component_inventory(imported)
    rows=compare_components(bom["rows"],actual,label="BOM/"+imported["kind"].upper()+" 制造器件核对",complete=complete)
    rows.extend(dict(nonplacement_association(row),item="BOM非贴装物料") for row in bom.get("nonplacement_rows",[]))
    for row in rows:
        row.update(comparison_source=imported["source"],selected_step=imported.get("data",{}).get("selected_step"),
                   coordinate_frame_id=frame,source_id=frame)
    quality=[]
    for warning in bom.get("warnings",[]):quality.append(dict(rule="BOM数据质量",reason=warning,status="review",source=bom["input_fingerprints"][0]["path"]))
    findings=[dict(rule=row["item"],reason="；".join(row["issues"]),refdes=row["refdes"],
        status="fail" if row["status"]=="conflict" else "review",severity="high" if row["status"]=="conflict" else "medium",
        x_mm=row.get("x_mm"),y_mm=row.get("y_mm"),side=row.get("side",""),source=bom["input_fingerprints"][0]["path"])
        for row in rows if row["status"] in ("review","conflict")]+quality
    result["manufacturing_bom_analysis"]=dict(rows=rows,findings=findings,total=len(bom["rows"]),manufacturing_total=len(actual),
        association_graph=association_graph(rows,bom["input_fingerprints"][0]["path"]+"!"+imported["source"]),
        inventory_kind=imported["kind"]+"_components",inventory_complete=complete,brd_identity_verified=False,
        comparison_source=imported["source"],selected_step=imported.get("data",{}).get("selected_step"),
        refdes_matched=sum(r.get("refdes_status")=="associated" for r in rows),
        placement_total=sum(r.get("placement_applicable",True) and bool(r.get("supplied_records")) for r in rows),
        nonplacement_total=sum(r["status"]=="not_applicable" for r in rows),
        path=bom["input_fingerprints"][0]["path"],scope="精确位号/明确属性对照；无需Gerber几何；物料、装配和物理模型分层记录；未证明跨文件同版身份；不是SMT验证")
    for check in bom.get("stats",{}).get("quantity_checks",[]):
        if check.get("status") in ("invalid","conflict"):
            result.setdefault("items",[]).append(dict(category="BOM自身数据质量",item="数量与展开位号不一致",field="bom_quantity",status="fail",design=check.get("expanded_count"),capability=check.get("declared"),unit="count",source="BOM",message=f"原始行{check.get('source_row')}；数量声明与展开位号不一致"))
    for ref in bom.get("stats",{}).get("duplicate_refdes",[]):
        result.setdefault("items",[]).append(dict(category="BOM自身数据质量",item="BOM重复位号",field="bom_duplicate_refdes",status="fail",design=None,capability=None,unit="",source="BOM",message=str(ref)+"重复用料；未选择任何一条作为已核实"))
    from src.domain.pcb_issues import make_issue
    for check in result.get("items",[]):
        if check.get("category")=="BOM自身数据质量" and check.get("status")=="fail":
            issue=make_issue("MBOM-"+str(len(result.get("issues",[]))+1),"BOM自身数据质量",check["item"],"高",check["message"],count=1)
            issue.update(status="fail",picture=False,source_detail=bom["input_fingerprints"][0]["path"])
            result.setdefault("issues",[]).append(issue)
    for finding in findings:
        result.setdefault("items",[]).append(dict(category="制造资料核对",item=finding["rule"],field="manufacturing_bom",status="fail" if finding["status"]=="fail" else "warn_limit",design=None,capability=None,
            unit="",source="BOM/制造资料",message=finding["reason"],refdes=finding.get("refdes",""),x_mm=finding.get("x_mm"),y_mm=finding.get("y_mm")))
        from src.domain.finding_identity import identity,tag_finding
        point=tag_finding(dict(finding,item=finding["rule"],field="manufacturing_bom",unit="",required=None,
            comparison_source=imported["source"],note=finding["reason"],
            rule_id=identity("rule-",[finding["rule"],finding["reason"],imported["source"],imported.get("data",{}).get("selected_step")]),
            coordinate_system=imported["kind"],coordinate_source=imported["source"],
            coordinate_frame_id=frame,source_id=frame))
        result.setdefault("problem_locations",[]).append(point)
        issue=make_issue("MBOM-"+str(len(result.get("issues",[]))+1),"制造资料核对",finding["rule"],"高" if finding["status"]=="fail" else "中",finding["reason"],
            suggestion="分别核对BOM与所选制造step位号/属性、DNP；非贴装物料无板上位置；核实同版，不与BRD坐标混用",status=finding["status"])
        issue.update(rule_id=point["rule_id"],member_ids=[point["finding_id"]],picture=False,
            refdes=finding.get("refdes",""),source_detail=point["source"],source_id=frame,
            coordinate_frame_id=frame,comparison_source=imported["source"])
        result.setdefault("issues",[]).append(issue)
    result.setdefault("input_fingerprints",[]).extend(bom["input_fingerprints"])
    result.setdefault("release_blockers",[]).append("BOM/制造器件核对已执行；未证明BRD身份、同版声明或完整装配几何")
    result.setdefault("geometry_coverage",[]).append(dict(rule="manufacturing_bom_inventory",status="partial",checked=len(rows),note="无需BRD即可对照所选制造step器件；同版身份仍需确认"))


def attach_materials(payload,imported,settings,bom_path="",progress=None,*,analyze_geometry=True):
    """Keep each geometry frame/model separate; compare identities, not proximity."""
    from src.application.deep_manufacturing import analyze_deep_source,DeepRequest
    from src.domain.pcb_materials import compare_components,compare_terminal_nets
    from src.application.smt_bom import inspect_bom
    progress=progress or (lambda _:None);result=payload["result"]
    supplements=deepcopy(settings.get("supplements",[]));all_sources=[]
    # Route one consumes its exported text/netlist as evidence as well.
    auxiliary=result.get("brd_auxiliary_export",{})
    if imported["kind"]=="brd":
        verify_sources(auxiliary.get("artifacts",[]))
        for stage_name,kind in (("component_coordinates","coordinates"),("ipc356","ipc356")):
            stage=auxiliary.get("stages",{}).get(stage_name,{})
            if stage.get("status")=="exported" and stage.get("path") and not any(r["source"]==stage["path"] for r in supplements):
                record=import_supplement(stage["path"],kind)
                record["native_run_brd_sha256"]=auxiliary.get("source_brd_sha256")
                supplements.append(record)
    for record in supplements:all_sources.extend(record["sources"])
    verify_sources(all_sources)
    actual,complete=_component_inventory(imported) if imported["kind"]!="brd" else (result.get("native_extraction",{}).get("components",[]),result.get("native_extraction",{}).get("components_complete") is True)
    models=payload.setdefault("models",[])
    if payload.get("model") and not models:models.append(dict(label=imported["kind"].upper()+"："+Path(imported["source"]).name,model=payload["model"]))
    if imported["kind"]=="brd" and not any(r["model"].get("source")==imported["source"] for r in models):
        from src.application.native_board_view import native_board_model
        native_model=native_board_model(result)
        if native_model:models.append(dict(label="BRD原生器件："+Path(imported["source"]).name,model=native_model))
    ledger=[];comparisons=[];net_rows=[]
    primary_network=deepcopy(result.get("net_inventory") or {})
    inventories=deepcopy(primary_network.get("alternatives") or ([primary_network] if primary_network else []))
    original_manufacturing=next((r for r in [imported,*supplements] if r["kind"]=="odb"),None) or next((r for r in [imported,*supplements] if r["kind"]=="ipc2581"),None)
    bom_inventory=original_manufacturing or next((r for r in supplements if r["kind"]=="coordinates" and not r.get("native_run_brd_sha256")),None)
    if bom_path:
        if bom_inventory:_bom_manufacturing(result,inspect_bom(bom_path),bom_inventory)
        elif imported["kind"]!="brd":
            from src.application.source_bundle import attach_bom
            attach_bom(result,bom_path,{})
    if not actual and original_manufacturing:actual,complete=_component_inventory(original_manufacturing)
    if imported["kind"]=="odb" and actual and not result.get("component_coordinates"):
        result["component_coordinates"]=deepcopy(actual)
    for supplement in supplements:
        checkpoint();kind=supplement["kind"];progress("PCB补充资料："+kind+" "+Path(supplement["source"]).name)
        if kind in ("gerber","odb","ipc2581"):
            if not analyze_geometry:continue
            options=deepcopy(settings.get("options",{}))
            options["configuration_sources"]=list(options.get("configuration_sources",[]))+list(settings.get("stackup_sources",[]))
            options.setdefault("scan_limits",dict(max_candidates=10_000,max_findings=2_000))
            request=DeepRequest(supplement["source"],kind,step=supplement["data"].get("selected_step"),factory=settings["factory"],board_type=settings["board_type"],level=settings["level"],design=deepcopy(settings.get("design",{})),options=options)
            if imported["kind"] == "brd":
                from src.application.brd_stackup_reference import reference_from_result
                reference = reference_from_result(result)
                if reference and reference.get("status") != "conflict":
                    request.design["_selected_brd_stackup_reference"] = reference
            try:extra=analyze_deep_source(supplement,request,progress)
            except ValueError as exc:
                if not any(token in str(exc) for token in ("预算","MemoryError","资源不足")):raise
                ledger.append(dict(kind=kind,path=supplement["source"],status="incomplete",note="补充来源检查未完成："+str(exc)))
                continue
            _merge(result,extra["result"])
            models.append(dict(label=kind.upper()+"："+Path(supplement["source"]).name,model=extra["model"]))
            inv=extra["result"].get("net_inventory")
            if inv:inventories.append(inv)
            ledger.append(dict(kind=kind,path=supplement["source"],status="partial",note="独立来源检查；未跨原点叠加或替换主来源阈值"))
        elif kind=="coordinates":
            data=supplement["data"];rows=data["rows"]
            current_rows=compare_components(rows,actual,label="坐标TXT/制造器件核对",complete=complete)
            for row in current_rows:row["comparison_source"]=supplement["source"]
            comparisons.extend(current_rows)
            result.setdefault("placement_inventories",[]).append(dict(source=supplement["source"],rows=rows,scope=data["scope"]))
            if not result.get("component_coordinates"):result["component_coordinates"]=deepcopy(rows)
            ledger.append(dict(kind=kind,path=supplement["source"],status="partial",note=f"{len(rows)}个原始器件坐标；仅身份/属性数值对照，不叠加到未确认底图"))
        elif kind=="ipc356":
            inv=deepcopy(supplement["data"]["inventory"]);inventories.append(inv)
            manufacturing=[]
            data=imported.get("data",{})
            if original_manufacturing:data=original_manufacturing["data"]
            for c in data.get("component_records",[]):
                manufacturing.extend(dict(p,refdes=c["refdes"]) for p in c.get("pins",[]))
            if not manufacturing:
                objects=(result.get("native_extraction") or {}).get("objects",{})
                manufacturing=objects.get("pins",[])
            net_rows.extend(compare_terminal_nets(supplement["data"]["rows"],manufacturing))
            ledger.append(dict(kind=kind,path=supplement["source"],status="partial",note=f"{len(supplement['data']['rows'])}条电气测试点；端子身份核对，不用于按XY猜铜网络"))
    result.setdefault("input_fingerprints",[]).extend(all_sources)
    # Rule/data fingerprints from every independent object analysis are also
    # required at export/locate time, not just the primary board's rule file.
    from src.infrastructure.snapshots import fingerprint
    for analysis in [result,*result.get("supplementary_analyses",[])]:
        objects=analysis.get("odb_object_result") or {}
        if objects.get("rule_file"):
            actual_rule=fingerprint(objects["rule_file"])
            if actual_rule["sha256"]!=objects.get("rule_sha256"):raise ValueError("ODB对象规则在合并期间变化")
            result["input_fingerprints"].append(actual_rule)
    result["pcb_material_ledger"]=ledger
    result["placement_comparison"]=comparisons;result["ipc_terminal_comparison"]=net_rows
    for label,rows in (("坐标与制造资料",comparisons),("IPC端子网络与制造资料",net_rows)):
        if rows:
            conflicts=sum(row["status"]=="conflict" for row in rows)
            result.setdefault("items",[]).append(dict(category="制造资料核对",item=label,field="pcb_material_consistency",status="warn_limit",design=conflicts,capability=0,unit="count",source="显式导入资料",message=f"逐身份核对{len(rows)}项，字段差异{conflicts}项；不证明跨来源同版/坐标配准"))
    for row in ledger:
        result.setdefault("geometry_coverage",[]).append(dict(rule="pcb_input_"+row["kind"],status=row["status"],note=row["note"],source=row["path"],required_data="核实版本、单位与同源坐标合同；不能用缺失资料自动放行"))
    if supplements:result.setdefault("release_blockers",[]).append("资料分别核对；原生同轮文件按BRD哈希绑定，外部文件同版/坐标配准未确认；不按接近坐标拼接铜层或猜网")
    if len(models)>1:result["analysis_mode"]="pcb_materials"
    if inventories:
        chosen=deepcopy(next((i for i in inventories if i.get("has_geometry")),inventories[0]));chosen["alternatives"]=inventories
        result["net_inventory"]=chosen
    verify_sources(all_sources);verify_sources(settings.get("bom_sources",[]))
    verify_sources(imported["sources"])
    verify_sources(settings.get("options",{}).get("configuration_sources",[]))
    verify_sources(settings.get("stackup_sources",[]))
    from src.application.source_bundle import finalize_bundle
    finalize_bundle(result)
    from src.application.parameter_snapshot import attach_parameter_snapshot
    attach_parameter_snapshot(result,result.get("analyzed_design",{}))
    if settings.get("output_dir"):
        _save_run(result,settings["output_dir"])
    return payload


def _merge(target,extra):
    for key in ("items","issues","problem_locations","geometry_coverage","inspection_evidence","geometry_scan_stats","manufacturing_measurements","observed_measurements","release_blockers","input_fingerprints"):
        target.setdefault(key,[]).extend(deepcopy(extra.get(key,[])))
    for key in ("geometry_sources","report_geometry_sources"):target.setdefault(key,{}).update(deepcopy(extra.get(key,{})))
    for key in ("inspection_states","hole_measurements","copper_density","copper_balance"):
        target.setdefault(key,[]).extend(deepcopy(extra.get(key,[])))
    target.setdefault("supplementary_analyses",[]).append(extra)


def _save_run(result,output):
    from src.infrastructure.publication import publish_files
    # Output is never allowed inside an input job/film directory.
    folder=Path(output).resolve()
    for source in result.get("input_fingerprints",[]):
        path=Path(source["path"]).resolve()
        if path==folder or path.is_dir() and folder.is_relative_to(path):raise ValueError("分析输出不能写入输入资料目录")
    folder.mkdir(parents=True,exist_ok=True);run=Path(mkdtemp(prefix="pcb-run-",dir=folder))
    result["pcb_run_snapshot"]=str(run/"pcb_analysis.json")
    with TemporaryDirectory(prefix=".pcb-save-",dir=run) as temp:
        file=Path(temp)/"pcb_analysis.json";checkpoint()
        file.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,default=str,indent=2),encoding="utf-8")
        verify_sources(result.get("input_fingerprints",[]));publish_files([(file,run/file.name)])
