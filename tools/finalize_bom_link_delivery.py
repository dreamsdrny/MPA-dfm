"""Collect actual BOM release evidence; do not turn inventory matches into CAM PASS."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence",type=Path,required=True)
    args=parser.parse_args();root=args.evidence.resolve()
    def load(name):return json.loads((root/name).read_text(encoding="utf-8"))
    initial=load("full_regression/regression.json")
    regression=load("final_full_regression/regression.json")
    counts=dict(passed=0,failed=0,skipped=0)
    for group in regression["groups"]:
        for case in ET.parse(group["junit"]).getroot().findall(".//testcase"):
            key="skipped" if case.find("skipped") is not None else "failed" if case.find("failure") is not None or case.find("error") is not None else "passed"
            counts[key]+=1
    frozen=load("frozen_final/verification.json")
    runtime=load("runtime_final_retry/verification.json")
    actual=load("real_bom_final.json")
    frozen_actual=load("frozen_final/frozen_bom.json")
    reports=load("verified_reports/report_acceptance.json")
    exe=Path(frozen["exe"])
    digest=hashlib.sha256(exe.read_bytes()).hexdigest()
    assert digest==frozen["exe_sha256"]==runtime["exe_sha256"]
    assert regression['complete'] and not counts['failed']
    assert frozen["valid"] and reports["valid"]
    for case in (actual,frozen_actual):
        assert case["valid"] and case["source_unchanged"]
        for kind in ("brd","odb"):
            assert case[kind]["placement_total"]==case[kind]["refdes_matched"]==2
            assert case[kind]["nonplacement_total"]==5 and not case[kind]["findings"]
    result=dict(exe=str(exe),sha256=digest,build_id=frozen["build_id"],expires=runtime["expires"],
                final_full_regression=counts,regression_files=len(regression["groups"]),
                initial_full_run_clean=initial['complete'],initial_failed=sum(g.get('failed',0) for g in initial['groups']),
                 correction_note='保留首轮失败；以明确封装冲突验证来源隔离，修复来源归属/发现ID重叠后重新完整回归',
                 runtime_note='首次最终Qt验收未写出qt.json；相同EXE独立完整重试通过，保留runtime_final原始目录，不声称首次运行无异常',
                 runtime_evidence=str(root/'runtime_final_retry/verification.json'),
                source_match=frozen["source_match"],
                real_bom=dict(layout_components=2,associated=2,nonplacement=5,spurious_findings=0,source_unchanged=True),
                reports=reports["reports"],zip=frozen.get("zip"),zip_sha256=frozen.get("zip_sha256"),
                library_connected=False,physical_compatibility_verified=False,full_customer_cam_rerun=False,
                scope="BOM分层关联修复与只读附件核对验收；未知物料身份/装配/物理兼容仍未验证，不证明制造放行")
    (root/"delivery.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":main()
