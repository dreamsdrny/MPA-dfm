"""Publish actual regression/frozen/runtime evidence without claiming CAM release."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=ROOT/"output/hongban")
    args=parser.parse_args();out=args.out.resolve()
    def load(p):return json.loads((out/p).read_text(encoding="utf-8"))
    regression=load("final_full_regression/regression.json")
    assert regression["complete"] and all(g["returncode"]==0 for g in regression["groups"])
    counts=dict(passed=0,failed=0,skipped=0)
    skips=[]
    for group in regression["groups"]:
        for case in ET.parse(group["junit"]).getroot().findall(".//testcase"):
            key="failed" if case.find("failure") is not None or case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
            counts[key]+=1
            if key=="skipped":skips.append(dict(file=group["files"],case=case.get("name"),reason=case.find("skipped").get("message")))
    assert not counts["failed"]
    frozen=load("frozen/verification.json");runtime=load("runtime/verification.json");audit=load("audit/audit.json")
    internal=load("internal_rules_frozen/verification.json");config=load("bundled_config_check.json")
    assert frozen["valid"] and audit["valid"]
    assert internal["valid"] and all(internal["frozen_design_rule_checks"].values())
    assert not config["differences"] and len(config["exact_config_matches"])==10
    runtime_cases={r.get("case"):r for r in runtime["results"]}
    assert {"valid","expired","not_active","wrong_executable","tampered","missing","gui","qt"}<=set(runtime_cases)
    assert all(r["valid"]==(r["case"] in ("valid","qt")) for r in runtime["results"] if r.get("case") in ("valid","expired","not_active","wrong_executable","tampered","missing","qt"))
    assert runtime_cases["gui"]["business_ui"] and runtime_cases["gui"]["returncode"]==0
    assert frozen["rule_sha256"]==audit["rule_sha256"]
    exe=Path(frozen["exe"])
    digest=hashlib.sha256(exe.read_bytes()).hexdigest()
    assert digest==frozen["sha256"]==runtime["exe_sha256"]==internal["exe_sha256"]
    snapshot=load("final_source_snapshot.json")
    changed=[p for p,sha in snapshot.items() if not (ROOT/p).is_file() or hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=sha]
    assert not changed,("Source changed after final regression snapshot",changed)
    result=dict(valid=True,exe=str(exe),sha256=digest,size=exe.stat().st_size,build_id=frozen["build_id"],
        starts=runtime_cases["valid"]["starts"],expires=runtime["expires"],
        full_regression=counts,regression_files=len(regression["groups"]),skipped_cases=skips,
        source_match=frozen["source_match"],source_snapshot_unchanged=True,bundled_yaml_exact_match=frozen["bundled_yaml_exact_match"],
        business_config_exact_matches=len(config["exact_config_matches"]),internal_design_rules_verified=True,
        supplier_rule_sha256=frozen["rule_sha256"],branch_checks=frozen["branch_checks"],counts=frozen["counts"],
        audit=str(out/"audit/红板Excel_YAML_软件覆盖核查.xlsx"),
        frozen_evidence=str(out/"frozen/verification.json"),runtime_evidence=str(out/"runtime/verification.json"),
        source_workbook_unchanged=audit["exact_workbook_transcription"],
        scope="全部能力/建议有数值或证据核查入口；不是BRD自动测量全部工艺参数。证书真伪、SI/PI与可靠性需真实报告/人工复核；未验证具体客户板卡制造放行。")
    (out/"delivery.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
