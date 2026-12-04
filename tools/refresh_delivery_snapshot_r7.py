"""Recheck an existing real extraction snapshot; NOT a new complete CAD run.

Source hashes must still match. Recomputes BOM and hole evidence with current
code while retaining all other original findings and their original gaps.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    result=json.loads(args.snapshot.read_text(encoding="utf-8"))
    from src.application.pcb_workflow import verify_analysis_sources
    verify_analysis_sources(result)
    from src.adapters.extracta import reconcile_component_inventory
    native=deepcopy(result["native_extraction"]);reconcile_component_inventory(native)
    result["native_extraction"]=native
    # Explicitly replace only the old BOM module results, not unrelated design
    # failures or geometry gaps. The original snapshot stays untouched.
    result["items"]=[r for r in result.get("items",[]) if r.get("field")!="bom_consistency"]
    result["issues"]=[r for r in result.get("issues",[]) if r.get("category")!="BOM资料核对"]
    result["geometry_coverage"]=[r for r in result.get("geometry_coverage",[]) if r.get("rule")!="bom_brd_identity"]
    from src.application.source_bundle import attach_bom,finalize_bundle
    bom_path=result["bom_analysis"]["path"]
    design=deepcopy(result.get("analyzed_design",{}))
    design.update(_native_payload=native,_input_brd=result["input_brd"],_brd_sha256=result["input_brd_sha256"])
    attach_bom(result,bom_path,design)
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    attach_native_hole_spacing(result,native,design,dict(scan_limits=dict(max_candidates=10000,max_findings=2000)))
    result.setdefault("release_blockers",[]).append("当前报告复核既有原生提取快照；未重新执行CAD导出/全部几何扫描")
    finalize_bundle(result)
    from src.application.reports import export_report,delivery_report_name
    target=args.out/delivery_report_name(result["input_brd"])
    export_report("pcb",target,pcb=result,board_meta=dict(report_layout="concise",board_name=Path(result["input_brd"]).stem))
    verify_analysis_sources(result)
    summary=dict(report=str(target.resolve()),snapshot_recheck_only=True,full_native_pipeline_rerun=False,
        hole_scan=result["native_hole_wall_scan"]["coverage"],
        measurements=[{k:r.get(k) for k in ("measured","required","layer","net","other_net","status")} for r in result["native_hole_wall_scan"]["measurements"]],
        inventory=native["component_inventory_audit"],
        nonplacement=[r["refdes"] for r in result["bom_analysis"]["rows"] if r.get("placement_applicable") is False],
        bom_missing_conflicts=[r["refdes"] for r in result["bom_analysis"]["rows"] if r["status"]=="conflict"],
        verdict=result["verdict"],source_unchanged=True)
    (args.out/"acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
