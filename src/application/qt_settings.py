"""Read confirmed optional settings; no GUI and no unrestricted execution."""
import json
from copy import deepcopy

from src.infrastructure.resources import read_bounded
from src.infrastructure.snapshots import capture_sources,verify_sources


def save_diagnostic(path,result):
    from pathlib import Path
    Path(path).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")


def third_party_notices():
    from src.adapters.pcb_configuration import configuration_root
    root=configuration_root().parent
    if (root/"THIRD_PARTY_NOTICES.txt").is_file():return read_bounded(root/"THIRD_PARTY_NOTICES.txt",8*1024*1024).decode("utf-8")
    from src.application.release_notices import notices_text
    return notices_text()


def read_options(path):
    sources=capture_sources([path])
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError("工艺JSON字段重复："+key)
            result[key]=value
        return result
    def finite(value):
        import math
        number=float(value)
        if not math.isfinite(number):raise ValueError("工艺JSON不能包含非有限数值")
        return number
    def constant(value):raise ValueError("工艺JSON不能包含非有限数值："+value)
    data=json.loads(read_bounded(path,16*1024*1024).decode("utf-8-sig"),object_pairs_hook=unique,
                    parse_float=finite,parse_constant=constant)
    if not isinstance(data,dict):
        raise ValueError("工艺配置必须是JSON对象")
    verify_sources(sources)
    options=data.get("geometry_options",data)
    if not isinstance(options,dict) or data.get("brd_sha256") or options.get("brd_sha256"):
        raise ValueError("此入口需独立制造工艺对象；BRD绑定配置不能用于其他来源")
    from pathlib import Path
    for key in ('smt_evidence_path','smt_assembly_rules_path'):
        if options.get(key):
            child=Path(options[key]);child=child if child.is_absolute() else Path(path).resolve().parent/child
            options[key]=str(child.resolve());sources+=capture_sources([child])
    if "joint_analysis" in options:
        from src.domain.pcb_registration import validate_contract
        validate_contract(options["joint_analysis"])
    return dict(options,configuration_sources=sources)


def parse_smt_overrides(text):
    data=json.loads(text) if text.strip() else []
    if not isinstance(data,list) or len(data)>1000:
        raise ValueError("SMT实测需要不超过1000条的JSON数组")
    result={}
    for row in data:
        if not isinstance(row,dict) or row.get("scope") not in ("process","design") or any(
                not isinstance(row.get(key),str) or not row[key].strip() for key in ("field","source","unit")):
            raise ValueError("SMT实测需明确scope/field/value/unit/source")
        from src.domain.smt_rules import number
        key=row["scope"],row["field"]
        if key in result:
            raise ValueError("SMT实测字段重复")
        result[key]=dict(value=number(row.get("value"),row["field"]),unit=row["unit"],source=row["source"])
    return result


def run_smt_only(imported,settings,snapshot,progress):
    from src.application.qt_workbench import analyze_source
    payload=analyze_source(imported,settings,snapshot.get('bom_path',''),snapshot,progress)
    if not payload.get('smt'):raise ValueError('SMT分析未完成：'+str(payload.get('smt_error') or '未取得结果'))
    payload['result']=None
    return payload


def _legacy_run_smt_native(imported,settings,snapshot,progress):
    from src.application.pcb_inputs import brd_design_values
    from src.application.board_inputs import prepare_deferred_geometry
    from src.application.brd_extraction import prepare_brd_data,enrich_design
    from src.application.overall_analysis import compute_smt_snapshot
    verify_sources(imported["sources"])
    verify_sources(settings.get("stackup_sources",[]))
    verify_sources(settings.get("bom_sources",[]))
    if imported.get("kind")!="brd":raise ValueError("SMT原生提取需要当前BRD")
    info=imported["data"]
    design,sources=brd_design_values(info)
    design.update(deepcopy(settings.get("design",{})))
    design.update(_input_brd=imported["source"],_brd_signature=info["_import_signature"],_brd_sha256=info["_import_sha256"],_sources=sources)
    design=prepare_deferred_geometry(imported["source"],design)
    progress("SMT原生对象提取；不导出完整PCB制造资料")
    native=prepare_brd_data(imported["source"],settings["output_dir"],settings.get("editor_path",""))
    if native.get("source_brd_sha256")!=info["_import_sha256"]:
        raise ValueError("SMT原生提取来源与当前BRD不一致")
    design=enrich_design(design,native)
    smt=compute_smt_snapshot(snapshot,design,None,progress=progress)
    verify_sources(imported["sources"])
    verify_sources(settings.get("stackup_sources",[]))
    verify_sources(settings.get("bom_sources",[]))
    return dict(result=None,smt=smt,model=None)
