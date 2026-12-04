"""Fresh real native extraction/BOM/hole report, explicitly not full CAM rerun."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("board","bom","odb","out"):parser.add_argument("--"+key,type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    from src.application.qt_workbench import import_source
    from src.application.pcb_inputs import brd_design_values
    from src.application.brd_extraction import prepare_brd_data,enrich_design
    from src.application.source_bundle import attach_bom,finalize_bundle
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.application.pcb_materials import attach_materials
    from src.adapters.odb_reader import parse_odb
    from src.dfm_engine import analyze_design
    from src.infrastructure.snapshots import capture_sources,verify_sources
    sources=capture_sources([args.board,args.bom,args.odb]);imported=import_source(str(args.board),"brd")
    native=prepare_brd_data(str(args.board),str(args.out))
    design,_=brd_design_values(imported["data"])
    design=enrich_design(design,native)
    design.update(_input_brd=str(args.board),_brd_sha256=sources[0]["sha256"],board_name=args.board.stem)
    result=analyze_design(design)
    result.update(native_extraction=native,input_brd=str(args.board),input_brd_sha256=sources[0]["sha256"],
        analyzed_design=design,input_fingerprints=sources,analysis_mode="native")
    attach_bom(result,str(args.bom),design)
    attach_native_hole_spacing(result,native,design,dict(scan_limits=dict(max_candidates=10000,max_findings=2000)))
    data=parse_odb(str(args.odb),object_checks_only=True)
    if data.get("status")=="needs_step":raise ValueError("ODB需明确选择Step")
    supplement=dict(kind="odb",source=str(args.odb),data=data,sources=capture_sources([args.odb]))
    attach_materials(dict(result=result),imported,dict(supplements=[supplement],options={}),str(args.bom),analyze_geometry=False)
    result.setdefault("release_blockers",[]).append("本次仅重新执行原生数据提取、约束/BOM与通孔壁测量；未重新执行CAM导出/全板几何检查")
    finalize_bundle(result)
    from src.application.reports import export_report,delivery_report_name
    target=args.out/delivery_report_name(args.board)
    export_report("pcb",target,pcb=result,board_meta=dict(report_layout="concise",board_name=args.board.stem,
        report_content=dict(manufacturing_bom=True)))
    verify_sources(sources)
    (args.out/"analysis.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    summary=dict(report=str(target.resolve()),fresh_native_extraction=True,full_cam_rerun=False,sources_unchanged=True,
        hole_scan=result["native_hole_wall_scan"]["coverage"],measurements=[{k:r.get(k) for k in ("measured","required","layer","net","other_net","status")} for r in result["native_hole_wall_scan"]["measurements"]],
        brd_inventory=native["component_inventory_audit"],brd_components_complete=native["components_complete"],
        nonplacement=[r["refdes"] for r in result["bom_analysis"]["rows"] if r.get("placement_applicable") is False],
        missing_component_conflicts=[r["refdes"] for r in result["bom_analysis"]["rows"] if r["status"]=="conflict"],
        odb=dict(step=data.get("selected_step"),components=len(data.get("component_records",[])),complete=data.get("component_complete"),warnings=data.get("warnings",[])),
        verdict=result["verdict"],releasable=result["releasable"])
    (args.out/"acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support();main()
