"""GUI-neutral source/import/PCB/SMT orchestration reused by the Qt workbench."""
from copy import deepcopy
from pathlib import Path

from src.infrastructure.snapshots import capture_sources, verify_sources
from src.application.deep_manufacturing import DeepRequest, import_deep_source, analyze_deep_source


def import_source(path,kind,step=None):
    if kind!="brd":
        return import_deep_source(path,kind,step)
    from src.application.board_inputs import extract_brd_design,import_brd
    info=import_brd(path,reader=extract_brd_design)
    return dict(kind=kind,source=str(Path(path).resolve()),data=info,sources=capture_sources([path]))


def analyze_source(imported,settings,bom_path="",smt_snapshot=None,progress=None):
    if smt_snapshot is not None:
        payload=analyze_source(imported,settings,bom_path,None,progress)
        from src.application.smt_current_source import analyze_current_smt
        from src.infrastructure.cancellation import TaskCancelled
        try:return analyze_current_smt(payload,imported,settings,smt_snapshot,progress)
        except TaskCancelled:raise
        except (ValueError,OSError,ArithmeticError) as exc:
            verify_sources(imported['sources'])
            payload['smt_error']=str(exc)
            return payload
    payload = _analyze_source(imported, settings, bom_path, smt_snapshot, progress)
    if not settings.get("multi_source") and not settings.get("_joint_child"):
        from src.application.pcb_joint_analysis import attach_joint_analysis
        from src.application.pcb_materials import _save_run
        payload = attach_joint_analysis(payload,[imported,*settings.get("supplements",[])],settings,bom_path,progress=progress)
        if settings.get("output_dir"):
            _save_run(payload["result"],settings["output_dir"])
    return payload


def _analyze_source(imported,settings,bom_path="",smt_snapshot=None,progress=None):
    if settings.get("multi_source"):
        if smt_snapshot is not None:raise ValueError("多来源资料集仅开放PCB检查，SMT未验证")
        from src.application.pcb_multi_source import analyze_sources
        return analyze_sources(imported,settings,bom_path,progress)
    verify_sources(imported["sources"])
    settings=deepcopy(settings)
    verify_sources(settings.get("stackup_sources",[]))
    verify_sources(settings.get("options",{}).get("configuration_sources",[]))
    verify_sources(settings.get("bom_sources",[]))
    for supplement in settings.get("supplements",[]):verify_sources(supplement["sources"])
    if imported["kind"]!="brd":
        if smt_snapshot is not None:
            raise ValueError("独立制造资料缺当前BRD，不能执行完整PCB+SMT")
        options=deepcopy(settings.get("options",{}))
        options.setdefault("scan_limits",dict(max_candidates=10_000,max_findings=2_000))
        options["configuration_sources"]=list(options.get("configuration_sources",[]))+list(settings.get("stackup_sources",[]))
        request=DeepRequest(imported["source"],imported["kind"],step=settings.get("step"),
            factory=settings["factory"],board_type=settings["board_type"],level=settings["level"],
            design=settings.get("design",{}),options=options)
        payload=analyze_deep_source(imported,request,progress)
        from src.application.pcb_materials import attach_materials
        payload=attach_materials(payload,imported,settings,bom_path,progress)
        verify_sources(imported["sources"])
        verify_sources(settings.get("stackup_sources",[]))
        verify_sources(settings.get("bom_sources",[]))
        verify_sources(settings.get("options",{}).get("configuration_sources",[]))
        return payload
    from src.application.pcb_inputs import brd_design_values
    from src.application.board_inputs import prepare_deferred_geometry
    from src.application.contracts import PCBAnalysisRequest
    from src.application.brd_pipeline import run_brd_pipeline
    info=imported["data"]
    design,sources=brd_design_values(info)
    design.update(settings.get("design",{}))
    design.update(_input_brd=imported["source"],_brd_signature=info["_import_signature"],_brd_sha256=info["_import_sha256"],
                  _sources=sources,board_name=info.get("board_name") or Path(imported["source"]).stem,
                  _via_kind_unknown=info.get("via_kind_unknown",[]),_via_process_unknown=info.get("via_process_unknown",[]))
    design=prepare_deferred_geometry(imported["source"],design)
    geometry_options=deepcopy(settings.get("options",{}))
    geometry_options.setdefault("scan_limits",dict(max_candidates=10_000,max_findings=2_000))
    if progress:progress("BRD交互扫描预算："+str(geometry_options["scan_limits"])+"；超预算明确列未完成，不作全板放行")
    request=PCBAnalysisRequest(imported["source"],design,board_type=settings["board_type"],factory=settings["factory"],
        capability_level=settings["level"],bom_path=bom_path,output_dir=settings["output_dir"],
        editor_path=settings.get("editor_path",""),odb_exporter=settings.get("odb_exporter",""),
        auto_manufacturing=True,allow_partial_sources=True,stackup_sources=tuple(settings.get("stackup_sources",[])),
        geometry_options=geometry_options,export_auxiliary=True)
    outcome=run_brd_pipeline(request,smt_snapshot=smt_snapshot,progress=progress)
    result=outcome["pcb"] if smt_snapshot is not None else outcome
    payload=dict(result=result,model=None,smt=outcome.get("smt") if smt_snapshot is not None else None)
    if smt_snapshot is not None:
        payload["smt_error"]=outcome.get("smt_error","")
    # Locate width/neck and connectivity on the exact current-run native output.
    stages=result.get("manufacturing_export",{}).get("stages",{})
    manufacture=stages.get("odb",{})
    kind="odb"
    path=manufacture.get("path") if manufacture.get("status")=="exported" else None
    if not path:
        manufacture=stages.get("gerber",{})
        path=manufacture.get("directory") if manufacture.get("status")=="exported" else None
        kind="gerber"
    if path:
        try:
            deep_import=import_deep_source(path,kind)
            if deep_import.get("status")=="needs_step":raise ValueError("制造输出包含多个Step，深度检查需明确选择")
            deep_design=deepcopy(result.get("analyzed_design",{}))
            # Independent manufacturing analysis must not masquerade as BRD
            # input. Primary result keeps the original native identity.
            for key in list(deep_design):
                if key.startswith("_brd") or key in ("_input_brd","_native_payload","_native_objects"):
                    deep_design.pop(key)
            deep=analyze_deep_source(deep_import,DeepRequest(path,kind,factory=settings["factory"],
                board_type=settings["board_type"],level=settings["level"],design=deep_design,
                options=geometry_options),progress)
            attach_brd_deep_result(result,deep["result"])
            from src.application.parameter_snapshot import attach_parameter_snapshot
            attach_parameter_snapshot(result,result.get("analyzed_design",{}))
            payload["model"]=deep["model"]
            result["release_blockers"].append("深度几何/网络检查为独立同轮制造来源；见deep_manufacturing_result，缺跨层证据不可全板放行")
            from src.verdict import finalize_verdict
            finalize_verdict(result,geometry={"geometry_complete":False})
        except (ValueError,OSError,ArithmeticError) as exc:
            # Optional deep-format parsing must not erase the completed native
            # design/BOM/manufacturing checks. Keep the exact missing scope.
            result.setdefault("release_blockers",[]).append("深度制造补充未完成："+str(exc))
            result.setdefault("geometry_coverage",[]).append(dict(rule="deep_manufacturing",status="incomplete",note=str(exc),required_data="核对本轮导出层语义/预算后重新执行"))
    if result.get("native_extraction"):
        from src.application.net_locate import attach_network_inventory
        result.setdefault("network_inventories",[]).extend((result.get("net_inventory") or {}).get("alternatives",[]))
        attach_network_inventory(result,imported["source"])
    if result.get("brd_auxiliary_export"):
        from src.application.ipc_net_inventory import attach_ipc_net_inventory
        attach_ipc_net_inventory(result)
    from src.application.pcb_workflow import verify_analysis_sources
    from src.verdict import finalize_verdict
    finalize_verdict(result,geometry={"geometry_complete":False})
    from src.application.common import attach_summary
    attach_summary("pcb",result,result.get("input_fingerprints",[]))
    verify_analysis_sources(result)
    from src.application.geometry_view import result_view
    if payload["model"] is not None:
        from src.application.common import attach_summary
        attach_summary("pcb",result,result["input_fingerprints"])
        verify_sources(imported["sources"])
        verify_sources(settings.get("stackup_sources",[]))
        verify_sources(settings.get("bom_sources",[]))
        from src.application.pcb_materials import attach_materials
        payload=attach_materials(payload,imported,settings,bom_path,progress=progress)
        return payload
    try:
        payload["model"]=result_view(result,"gerber")["model"]
    except (ValueError,OSError):
        try:
            payload["model"]=result_view(result,"odb")["model"]
        except (ValueError,OSError):
            pass
    if payload["model"] is None:
        from src.application.native_board_view import native_board_model
        payload["model"]=native_board_model(result)
    verify_sources(imported["sources"])
    verify_sources(settings.get("stackup_sources",[]))
    verify_sources(settings.get("bom_sources",[]))
    verify_sources(settings.get("options",{}).get("configuration_sources",[]))
    from src.application.pcb_materials import attach_materials
    payload=attach_materials(payload,imported,settings,bom_path,progress=progress)
    return payload


def attach_brd_deep_result(result, deep):
    """Attach only additional deep checks, retaining native/BOM and exact owners.

    Independent manufacturing scan issues already checked by the BRD pipeline
    are not copied again. Deep issue member IDs select their actual positions.
    """
    for key in ("layer_measurements","connectivity","net_inventory"):
        result[key]=deepcopy(deep[key])
    result["deep_manufacturing_result"]=deepcopy(deep)
    result.setdefault("input_fingerprints",[]).extend(deepcopy(deep["input_fingerprints"]))
    result.setdefault("items",[]).extend(deepcopy([r for r in deep["items"] if r.get("category")=="深度制造检查"]))
    issues=[r for r in deep.get("issues",[]) if r.get("category")=="深度制造检查"]
    result.setdefault("issues",[]).extend(deepcopy(issues))
    member_ids={ident for r in issues for ident in r.get("member_ids",[])}
    result.setdefault("problem_locations",[]).extend(deepcopy([r for r in deep.get("problem_locations",[])
        if r.get("field") in ("layer_neck_width","layer_min_line_width","layer_min_spacing","net_open","net_short")
        or r.get("finding_id") in member_ids]))
    for key in ("geometry_sources","report_geometry_sources"):
        result.setdefault(key,{}).update(deepcopy(deep.get(key,{})))
    result.setdefault("observed_measurements",[]).extend(deepcopy(deep.get("observed_measurements",[])))
    result["issue_summary"]={severity:sum(r.get("severity")==severity for r in result["issues"])
                             for severity in ("高","中")}
    result["issue_summary"]["总计"]=len(result["issues"])
    return result


def smt_profiles(factory="lijing"):
    from src.adapters.pcb_configuration import configuration_root
    from src.application.smt_analysis import load_smt_profile
    root=configuration_root()
    return (load_smt_profile(root/f"suppliers/smt/smt_capability_{factory}.yaml"),
            load_smt_profile(root/"internal/smt/smt_design_rules.yaml"))


def stackup_model(result):
    from src.domain.stackup_visual import build_visual
    return build_visual(result.get("stackup",[]),board_type=result.get("board_type","rigid"),
        board_thickness_mm=result.get("board_thickness_mm"),material_stackup=result.get("material_stackup",[]),
        surface_finish=result.get("surface_finish",""))


def network_view_model(inventory,net_name):
    from shapely import from_wkb
    from shapely.geometry import LineString,Point,box
    from shapely.ops import unary_union
    from src.domain.geometry_view import build_view_model
    from collections import defaultdict
    from src.infrastructure.cancellation import checkpoint
    net=next((n for n in (inventory or {}).get("nets",[]) if n["name"]==net_name),None)
    if net is None:
        raise ValueError("网络不存在")
    shapes=defaultdict(list)
    for item in net.get("items",[]):
        checkpoint()
        kind=item.get("kind")
        if item.get("geometry_wkb"):
            shape=from_wkb(item["geometry_wkb"])
        elif kind=="TRACE":
            shape=LineString([(item["x1_mm"],item["y1_mm"]),(item["x2_mm"],item["y2_mm"])])
        elif item.get("x_mm") is not None and item.get("y_mm") is not None:
            x,y=item["x_mm"],item["y_mm"]
            w,h=item.get("w_mm"),item.get("h_mm")
            shape=box(x-w/2,y-h/2,x+w/2,y+h/2) if w and h else Point(x,y).buffer(.08)
        else:
            continue
        shapes[item.get("layer") or kind].append(shape)
    layers=[dict(name=key,role="copper",geometry=unary_union(values)) for key,values in shapes.items()]
    exact=all(i.get("geometry_wkb") for i in net.get("items",[])) and bool(net.get("items"))
    checkpoint()
    return build_view_model(layers,source=inventory.get("name_source",""),
                            notes=[net_name+("；当前来源最终铜中的真实网络图元" if exact else "；含中心点/包络示意，缺真实轮廓的对象不作为铜盘形状证明")])
