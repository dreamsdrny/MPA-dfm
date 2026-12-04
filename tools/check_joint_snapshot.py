"""Read-only joint stage acceptance using already hash-bound native run artifacts."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    from src.infrastructure.snapshots import capture_sources,verify_sources
    from src.infrastructure.cancellation import CancellationToken,task_scope
    from src.application.pcb_joint_analysis import attach_joint_analysis
    from src.application.reports import export_report
    result=json.loads(args.snapshot.read_text(encoding="utf-8"))
    source=capture_sources([result["input_brd"]])
    record=dict(kind="brd",source=source[0]["path"],sources=source,data={})
    token=CancellationToken();token.isolate_parsers=True
    settings=dict(factory=result["factory"],board_type=result["board_type"],level=result["capability_level"],options={})
    with task_scope(token):
        payload=attach_joint_analysis(dict(result=result),[record],settings,progress=lambda text:print(text,flush=True))
    verify_sources(source)
    joint=payload["result"]["joint_analysis"]
    (args.out/"joint.json").write_text(json.dumps(joint,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    export_report("pcb",args.out/"joint_snapshot.xlsx",pcb=result,board_meta=dict(report_layout="concise",report_style="delivery_v3"))
    summary=dict(valid=bool(joint["checks"]),source_unchanged=True,readback_errors=joint["readback_errors"],
                 registrations=joint["registrations"],checks=len(joint["checks"]),mappings=len(joint["object_mappings"]),
                 electrical_runs=len(joint["electrical"]),joint_status=joint["status"],verdict=result["verdict"],
                 scope="joint stage on existing verified native outputs; not a new CAD export or manufacturing release")
    (args.out/"acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support();main()
