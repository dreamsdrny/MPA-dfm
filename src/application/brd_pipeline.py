"""BRD-led run coordinator. UI supplies values/callbacks, never business steps."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4

from src.application.pcb_analysis import run_pcb_analysis
from src.brd_input import content_sha256, require_brd_signature
from src.infrastructure.cancellation import checkpoint, TaskCancelled
from src.infrastructure.snapshots import capture_sources, verify_sources

STAGES = (("import", "导入BRD / 可选BOM"), ("snapshot", "验证BRD与设计快照"),
          ("extract", "提取原生设计数据"), ("design", "BRD设计检查 / BOM核对"),
          ("export", "同源Gerber / NC / ODB++导出"), ("manufacturing", "制造几何 / 导出一致性"),
          ("summary", "统一问题、范围与报告快照"))


def run_brd_pipeline(request, *, smt_snapshot=None, progress=None, on_extracted=None):
    request = deepcopy(request)
    smt_snapshot = deepcopy(smt_snapshot)
    progress = progress or (lambda _stage: None)
    checkpoint()
    progress("snapshot")
    require_brd_signature(request.brd_path, request.design.get("_brd_signature"))
    sources = capture_sources([request.brd_path, request.bom_path])
    captured_at = datetime.now().isoformat(timespec="seconds")
    digest = sources[0]["sha256"]
    if request.design.get("_brd_sha256") not in (None, "", digest):
        raise ValueError("当前BRD已变化，请重新导入")
    run_id = str(uuid4())
    output = Path(request.output_dir) if request.output_dir else Path(mkdtemp(prefix="mpa-brd-run-"))
    output.mkdir(parents=True, exist_ok=True)
    native = request.native_data
    progress("extracta")
    if native is None:
        # Resolve at run time so application-level test adapters remain valid.
        from src.application.brd_extraction import prepare_brd_data
        native = prepare_brd_data(request.brd_path, str(output), request.editor_path, min(request.timeout, 90))
    if native.get("source_brd_sha256") != digest:
        raise ValueError("原生提取来源与本轮BRD快照不一致")
    verify_sources(sources)
    if on_extracted:
        on_extracted(deepcopy(native))
    auxiliary=None
    if request.export_auxiliary:
        from src.application.brd_auxiliary import export_brd_auxiliary
        auxiliary=export_brd_auxiliary(request.brd_path,str(output),native,request.editor_path,request.timeout,progress)
    checkpoint()
    # pcb_workflow runs design/BOM BEFORE native export, then geometry and
    # consistency. Failure of optional exporters preserves explicit coverage.
    pcb = run_pcb_analysis(replace(request, native_data=native), progress=progress)
    if auxiliary:
        pcb["brd_auxiliary_export"]=auxiliary
        pcb.setdefault("input_fingerprints",[]).extend(auxiliary["artifacts"])
        for kind,entry in auxiliary["stages"].items():
            pcb.setdefault("geometry_coverage",[]).append(dict(rule="native_export_"+kind,status="measured" if entry["status"]=="exported" else "partial",
                note=entry.get("error") or entry.get("note",""),required_data="" if entry["status"]=="exported" else "核实原生导出工具与许可"))
            if entry["status"]!="exported":pcb.setdefault("release_blockers",[]).append(kind+"："+(entry.get("error") or entry.get("note","资料未完整取得")))
    verify_sources(sources)
    if content_sha256(request.brd_path) != digest:
        raise ValueError("BRD在本轮分析期间变化")
    pcb["sources_used"] = dict(brd=request.brd_path, gerber=request.gerber_dir, odb=request.odb_path, bom=request.bom_path)
    pcb["design_snapshot"] = dict(run_id=run_id, brd=str(Path(request.brd_path).resolve()), brd_sha256=digest,
        board_type=request.board_type, bom=request.bom_path, captured_at=captured_at, sources=sources)
    pcb["workflow_stages"] = [dict(key=k, label=label, status="completed", note="") for k, label in STAGES]
    pcb["workflow_stages"][0]["note"] = "未导入BOM：按用户选择跳过器件用料核对" if not request.bom_path else "BOM参与当前BRD核对"
    pcb["workflow_stages"][2]["status"] = "completed" if native.get("components_complete") else "partial"
    if request.bom_path and (not (pcb.get("bom_analysis") or {}).get("inventory_complete") or pcb.get("bom_findings")):
        pcb["workflow_stages"][3].update(status="partial", note="BRD器件或属性证据不足；见BOM逐项核对")
    if any(row.get("status") == "fail" for row in pcb.get("bom_findings", [])):
        pcb["workflow_stages"][3].update(status="failed_checks", note="检查已执行，发现明确BOM/BRD或数量问题")
    if request.auto_manufacturing:
        stages = pcb.get("manufacturing_export", {}).get("stages", {})
        pcb["workflow_stages"][4]["status"] = "completed" if stages and all(s["status"] == "exported" for s in stages.values()) else "partial"
    else:
        pcb["workflow_stages"][4].update(status="skipped", note="显式外部制造资料模式，未宣称执行原生导出")
    pcb["workflow_stages"][5]["status"] = "partial" if not pcb.get("geometry_complete") else "completed"
    pcb["bom_optional"] = not bool(request.bom_path)
    from src.application.common import attach_summary
    attach_summary("pcb", pcb, pcb.get("input_fingerprints", []))
    progress("verdict")
    verify_sources(sources)
    checkpoint()
    if pcb.get("manufacturing_export", {}).get("directory"):
        import json
        (Path(pcb["manufacturing_export"]["directory"])/"analysis.json").write_text(
            json.dumps(pcb, ensure_ascii=False, indent=2, allow_nan=False, default=str), encoding="utf-8")
    if smt_snapshot is None:
        return pcb
    from src.application.overall_analysis import compute_smt_snapshot
    actual = deepcopy(pcb.get("analyzed_design", request.design))
    actual.update(_input_brd=request.brd_path, _brd_sha256=digest, _native_payload=native)
    try:
        smt = compute_smt_snapshot(smt_snapshot, actual, pcb, progress=lambda stage: progress("smt_"+stage))
    except TaskCancelled:
        raise
    except Exception as exc:
        verify_sources(sources)
        return dict(pcb=pcb, smt=None, smt_error=str(exc))
    verify_sources(sources)
    pcb["overall_run_id"] = smt["overall_run_id"] = run_id
    return dict(pcb=pcb, smt=smt, smt_error="")
