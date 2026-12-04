"""Transactional mixed PCB imports. Selection means one product, not one file.

Each manufacturing source retains its own step, hashes and coordinate owner.
No parsing result mutates the active project until the UI commits the batch.
"""
from copy import deepcopy
from pathlib import Path

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.snapshots import capture_sources, verify_sources

BOARD_KINDS = ("brd", "odb", "ipc2581", "gerber")


def record_paths(record):
    return record.get("selected_paths") or [record["source"]]


def plan_inputs(paths, existing=(), bom=None):
    from src.adapters.pcb_input_detection import detect_input
    if not paths or len(paths) > 2000:
        raise ValueError("请选择1至2000个资料文件")
    existing = deepcopy(list(existing))
    for record in existing:verify_sources(record["sources"])
    if bom:verify_sources(bom.get("input_fingerprints",[]))
    known = {str(Path(p).resolve()).casefold() for r in existing for p in record_paths(r)}
    if bom:
        known.add(str(Path(bom["path"]).resolve()).casefold())
    duplicates=[];groups={};entries=[];sources=[]
    for value in paths:
        checkpoint();p=Path(value).resolve();key=str(p).casefold()
        if key in known:
            duplicates.append(str(p));continue
        known.add(key)
        sources.extend(capture_sources([p]))
        kind=detect_input(p)
        if kind in ("gerber_file", "nc_file"):
            groups.setdefault(str(p.parent), []).append((str(p),kind))
        else:
            entries.append(dict(kind=kind,source=str(p),paths=[str(p)]))
    # Loose films and NC files in each explicitly selected directory form one
    # set. Incremental additions reuse only previously selected files, never
    # discover adjacent directory content.
    replace_sources=[]
    for parent,values in groups.items():
        previous=[r for r in existing if r["kind"]=="gerber" and r.get("selected_paths")
                  and {str(Path(p).parent) for p in r["selected_paths"]}=={parent}]
        files=[p for r in previous for p in r["selected_paths"]]+[p for p,_ in values]
        has_films=bool(previous) or any(k=="gerber_file" for _,k in values)
        if not has_films:
            raise ValueError("散装NC文件需与同目录明确选择的Gerber图层一起导入；不自动配准到其他归档："+parent)
        entries.append(dict(kind="gerber",source=parent,paths=files,selected_set=True))
        replace_sources.extend(r["source"] for r in previous)
    retained=[r for r in existing if r["source"] not in replace_sources]
    if sum(r["kind"]=="brd" for r in retained)+sum(e["kind"]=="brd" for e in entries)>1:
        raise ValueError("同一工程不能自动合并多个BRD/版本；请新建一套资料再导入")
    if int(bool(bom))+sum(e["kind"]=="bom" for e in entries)>1:
        raise ValueError("已存在BOM或一次选择多个BOM；请明确使用专用BOM入口替换，不能静默覆盖")
    if len(retained)+sum(e["kind"]!="bom" for e in entries)>9:
        raise ValueError("制造/补充来源最多9个（主来源＋8个补充）；散装图层按集合计数")
    if not any(r["kind"] in BOARD_KINDS for r in retained+entries):
        raise ValueError("资料中缺少BRD、ODB++、IPC-2581或Gerber主来源")
    verify_sources(sources)
    return dict(entries=entries,retained=retained,existing_bom=deepcopy(bom),duplicates=duplicates,
                sources=sources,replace_sources=replace_sources)


def import_plan(plan, steps=None, prepared=None):
    from src.application.qt_workbench import import_source
    from src.application.pcb_materials import import_supplement, import_gerber_set
    from src.application.smt_bom import inspect_bom
    plan=deepcopy(plan);steps=steps or {};prepared=deepcopy(prepared or {})
    verify_sources(plan["sources"])
    records=deepcopy(plan["retained"]);bom=deepcopy(plan["existing_bom"])
    pending=[]
    for index,entry in enumerate(plan["entries"]):
        checkpoint();key=str(index);kind=entry["kind"];path=entry["source"]
        record=prepared.get(key)
        if record is None:
            if entry.get("selected_set"):
                record=import_gerber_set(entry["paths"],include_nc=True)
            elif kind=="bom":
                record=dict(inspect_bom(path),path=path,kind="bom")
            elif kind in BOARD_KINDS:
                record=import_source(path,kind,steps.get(key))
            else:
                record=import_supplement(path,kind)
        if record.get("status")=="needs_step":
            pending.append(dict(key=key,source=path,steps=record["steps"]))
        else:
            if entry.get("selected_set"):
                roles=[r["role"] for r in record["data"].get("layers",[]) if r.get("role") and r["role"]!="unknown"]
                if len(roles)!=len(set(roles)):
                    raise ValueError("所选Gerber含同角色重复图层；可能混入多个版本，请拆分资料集")
            prepared[key]=record
            if kind=="bom":bom=record
            else:records.append(record)
    if pending:
        return dict(status="needs_step",pending=pending,prepared=prepared)
    for record in records:verify_sources(record["sources"])
    if bom:verify_sources(bom.get("input_fingerprints",[]))
    verify_sources(plan["sources"])
    # Retain the existing primary unless an explicit BRD is added; a BRD cannot
    # become an ignored supplement. Other sources all remain scheduled checks.
    priority={"brd":0,"odb":1,"ipc2581":2,"gerber":3}
    primary=next((r for r in records if r["kind"]=="brd"),None)
    if primary is None:
        primary=next((r for r in records if r["kind"] in BOARD_KINDS),None)
    if primary is None:raise ValueError("未取得可分析主来源")
    if not plan["retained"]:
        primary=min((r for r in records if r["kind"] in BOARD_KINDS),key=lambda r:priority[r["kind"]])
    supplements=[r for r in records if r is not primary]
    return dict(status="ready",primary=primary,supplements=supplements,bom=bom,
                duplicates=plan["duplicates"],source_count=len(records),
                note="全部来源独立检查后按所选板厂能力汇总；未自动证明同版/坐标对齐")
