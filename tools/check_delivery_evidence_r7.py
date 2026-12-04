"""Explicit read-only BRD/BOM/ODB acceptance. No customer data in the executable."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board",type=Path,required=True)
    parser.add_argument("--bom",type=Path,required=True)
    parser.add_argument("--odb",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    from src.infrastructure.snapshots import capture_sources,verify_sources
    from src.application.qt_workbench import import_source,analyze_source
    from src.application.smt_bom import inspect_bom
    from src.application.reports import export_report,delivery_report_name
    from src.adapters.odb_reader import parse_odb
    sources=capture_sources([args.board,args.bom,args.odb])
    imported=import_source(str(args.board),"brd")
    # Inventory-only parse avoids paying for a second whole-board topology scan.
    # The primary BRD pipeline still runs the actual native exporters/scanners.
    odb_data=parse_odb(str(args.odb),object_checks_only=True)
    if odb_data.get("status")=="needs_step":raise ValueError("请明确选择ODB step，不能混合")
    odb=dict(kind="odb",source=str(args.odb.resolve()),data=odb_data,sources=capture_sources([args.odb]))
    bom=inspect_bom(args.bom)
    settings=dict(factory="hongban",board_type="rigid",level="standard",design={},
        output_dir=str(args.out.resolve()),options=dict(scan_limits=dict(max_candidates=10000,max_findings=2000)),
        bom_sources=bom["input_fingerprints"],supplements=[])
    payload=analyze_source(imported,settings,str(args.bom),progress=lambda text:print(text,flush=True))
    # Exercise BRD + explicit independent ODB inventory comparison without
    # pretending that the two sources' coordinate systems are registered.
    from src.application.pcb_materials import _bom_manufacturing
    _bom_manufacturing(payload["result"],bom,odb)
    payload["result"].setdefault("input_fingerprints",[]).extend(odb["sources"])
    from src.application.source_bundle import finalize_bundle
    result=finalize_bundle(payload["result"])
    report=args.out/delivery_report_name(args.board)
    export_report("pcb",report,pcb=result,board_meta=dict(report_layout="concise",report_content=dict(manufacturing_bom=True)))
    verify_sources(sources)
    (args.out/"analysis_r7.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    scan=result.get("native_hole_wall_scan",{})
    summary=dict(report=str(report),sources_unchanged=True,smt_executed=False,
        hole_scan=scan.get("coverage"),hole_measurements=[{k:r.get(k) for k in ("measured","required","status","layer","net","other_net","object_id","other_object_id")} for r in scan.get("measurements",[])],
        brd_inventory=result.get("native_extraction",{}).get("component_inventory_audit"),
        bom_brd_missing=[r["refdes"] for r in result.get("bom_analysis",{}).get("rows",[]) if r.get("status")=="conflict"],
        bom_nonplacement=[r["refdes"] for r in result.get("bom_analysis",{}).get("rows",[]) if r.get("placement_applicable") is False],
        odb_inventory=dict(step=odb_data.get("selected_step"),count=len(odb_data.get("component_records",[])),complete=odb_data.get("component_complete"),warnings=odb_data.get("warnings",[])),
        verdict=result.get("verdict"),releasable=result.get("releasable"),release_blockers=result.get("release_blockers",[]))
    (args.out/"acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support();main()
