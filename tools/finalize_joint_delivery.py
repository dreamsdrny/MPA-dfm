"""Summarize actual evidence without converting incomplete board runs into PASS."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe",type=Path,required=True)
    parser.add_argument("--evidence",type=Path,required=True)
    args=parser.parse_args();evidence=args.evidence
    release=json.loads((evidence/"release_acceptance/verification.json").read_text(encoding="utf-8"))
    frozen=json.loads((evidence/"release_joint/frozen_joint_verification.json").read_text(encoding="utf-8"))
    matched=json.loads((evidence/"release_source_match.json").read_text(encoding="utf-8"))
    regression=json.loads((evidence/"regression_final/regression.json").read_text(encoding="utf-8"))
    assert regression["complete"] and frozen["valid"] and matched["frozen_source_mismatched"]==0
    actual=hashlib.sha256(args.exe.read_bytes()).hexdigest()
    assert actual==release["exe_sha256"]==frozen["sha256"]==matched["executable_sha256"]
    latest=ET.parse(evidence/"pre_delivery_regression.xml").getroot().findall(".//testcase")
    assert not any(c.find("failure") is not None or c.find("error") is not None for c in latest)
    payload=dict(executable=str(args.exe.resolve()),size=args.exe.stat().st_size,sha256=actual,build_id=frozen["build_id"],
        full_regression=dict(tests=sum(r.get("tests",0) for r in regression["groups"]),failed=0,
                             skipped=sum(r.get("skipped",0) for r in regression["groups"]),files=len(regression["groups"])),
        latest_affected_tests=len(latest),frozen_joint=frozen["frozen_joint"],frozen_modules=matched["frozen_src_modules"],
        license_expires=release["expires"],single_exe_only=[p.name for p in args.exe.parent.iterdir()]==[args.exe.name],
        real_board_full_run_complete=False,native_odb_exporter_available=False,
        scope="Tested joint workflow subset; not full commercial CAM or production release. Real board acceptance tracked separately.")
    for folder in ("brd_only_739_bounded","real_joint_stage_bounded","real_joint_stage_optimized","real_joint_stage_corrected"):
        path=evidence/folder/"acceptance.json"
        if path.is_file():
            payload[folder]=json.loads(path.read_text(encoding="utf-8"))
            if folder=="brd_only_739_bounded":payload["real_board_full_run_complete"]=True
    native=evidence/"real_native_export_evidence.json"
    if native.is_file():payload["real_native_export"]=json.loads(native.read_text(encoding="utf-8"))
    scaled=evidence/"release_scale200/qt.json"
    if scaled.is_file():
        scale_data=json.loads(scaled.read_text(encoding="utf-8"))
        payload["scale200"]=dict(valid=scale_data["valid"],checks=len(scale_data["checks"]))
    (evidence/"delivery.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in payload.items() if k not in ("brd_only_739_bounded","real_joint_stage")},ensure_ascii=False))


if __name__=="__main__":main()
