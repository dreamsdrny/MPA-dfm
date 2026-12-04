"""Collect actual design-rules release evidence; synthetic acceptance is not CAM PASS."""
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
    runtime=load("runtime_final/verification.json")
    exe=Path(frozen["exe"])
    digest=hashlib.sha256(exe.read_bytes()).hexdigest()
    assert digest==frozen["exe_sha256"]==runtime["exe_sha256"]
    assert regression['complete'] and not counts['failed']
    runtime_valid=next(r for r in runtime["results"] if r["case"]=="qt")["valid"] and \
        next(r for r in runtime["results"] if r["case"]=="valid")["returncode"]==0
    assert frozen["valid"] and runtime_valid
    assert all(frozen["frozen_design_rule_checks"].values())
    result=dict(exe=str(exe),sha256=digest,build_id=frozen["build_id"],expires=runtime["expires"],
                final_full_regression=counts,regression_files=len(regression["groups"]),
                initial_full_run_clean=initial['complete'],initial_failed=sum(g.get('failed',0) for g in initial['groups']),
                note="首轮回归后补充ODB截断标记/构建身份/验收诊断，最终回归在冻结源码上重跑；UI跳过数为环境相关，全部执行用例通过",
                runtime_evidence=str(root/'runtime_final/verification.json'),
                source_match=frozen["source_match"],
                design_rules=dict(rule_sha256=frozen["rule_sha256"],
                                  checks=frozen["frozen_design_rule_checks"],
                                  pipeline_fields=frozen["pipeline_fields"]),
                zip=frozen.get("zip"),zip_sha256=frozen.get("zip_sha256"),
                library_connected=False,physical_compatibility_verified=False,full_customer_cam_rerun=False,
                scope="内部设计规则9类问题的合成资料冻结验收；缺数据记覆盖缺口，不证明真实板卡制造放行")
    (root/"delivery.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":main()