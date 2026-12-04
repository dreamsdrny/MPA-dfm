"""Read-only real BRD route acceptance with explicit output and source hashes."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    from src.infrastructure.snapshots import capture_sources, verify_sources
    from src.infrastructure.cancellation import CancellationToken, task_scope
    from src.application.qt_workbench import import_source, analyze_source
    from src.application.reports import export_report
    snapshots = capture_sources([args.board])
    token = CancellationToken()
    token.isolate_parsers = True
    with task_scope(token):
        imported = import_source(str(args.board), "brd")
        settings = dict(factory="hongban", board_type="rigid", level="standard", output_dir=str(args.out.resolve()),
                        design=dict(copper_um=None), options={}, supplements=[], multi_source=True)
        payload = analyze_source(imported, settings, progress=lambda text: print(text, flush=True))
    result = payload["result"]
    joint = result.get("joint_analysis", {})
    verify_sources(snapshots)
    report = args.out/"BRD_only_joint.xlsx"
    export_report("pcb", report, pcb=result, board_meta=dict(report_layout="concise", report_style="delivery_v3"))
    summary = dict(source_hashes_unchanged=True, brd=snapshots[0], verdict=result.get("verdict"), releasable=result.get("releasable"),
                   joint_status=joint.get("status"), joint_checks=len(joint.get("checks", [])), mappings=len(joint.get("object_mappings", [])),
                   registrations=joint.get("registrations", []), readback_errors=joint.get("readback_errors", []),
                   electrical_runs=len(joint.get("electrical", [])), native_stages=result.get("manufacturing_export", {}).get("stages", {}),
                   ipc_stages=result.get("brd_auxiliary_export", {}).get("stages", {}), report=str(report.resolve()),
                   run_snapshot=result.get("pcb_run_snapshot"), scope="real BRD-only workflow acceptance; not manufacturing release")
    (args.out/"acceptance.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k not in ("native_stages", "ipc_stages")}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
