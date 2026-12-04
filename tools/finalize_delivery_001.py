"""Collect independent 0.0.1 acceptance records; no fabricated PASS fields."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","zip","evidence"):p.add_argument("--"+name,type=Path,required=name!="zip")
    args=p.parse_args();root=args.evidence
    def load(name):return json.loads((root/name).read_text(encoding="utf-8"))
    packaged=load("packaged_final3/verification.json");frozen=load("frozen_final3.json")
    zip_check=load("zip_final2/verification.json") if args.zip and (root/"zip_final2/verification.json").is_file() else None
    regression=load("regression_final/regression.json")
    counts=dict(passed=0,skipped=0,failed=0)
    for group in regression["groups"]:
        for case in ET.parse(group["junit"]).getroot().findall(".//testcase"):
            key="skipped" if case.find("skipped") is not None else "failed" if case.find("failure") is not None or case.find("error") is not None else "passed"
            counts[key]+=1
    digest=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest(args.exe)==packaged["exe_sha256"]==frozen["executable_sha256"]
    if args.zip:assert digest(args.zip)==zip_check["zip_sha256"]
    assert not frozen["frozen_source_mismatched"] and not frozen["customer_data_markers_found"]
    result=dict(exe=str(args.exe.resolve()),exe_sha256=digest(args.exe),
        packaged=packaged,packaged_scale_2=load("packaged_final3_scale2/verification.json"),frozen=frozen,regression=regression,regression_counts=counts,
        real_rar_and_report=load("acceptance_final/acceptance.json"),resources=load("resources_final3.json"),
        current_report=str((root/"report_final2/S-860-000905_FAB_Rev_A-DFM.xlsx").resolve()),
        excel_hyperlinks=load("excel_hyperlink_navigation.json"),
        grouping_audit=load("grouping_audit.json"),
        source_hash_recheck=load("source_hash_recheck.json"),
        pe_icon_check=load("pe_icon_check_final3.json"),
        packaged_customer_rar=load("packaged_real_rar_final3/packaged_rar.json"),
        report_artifact=load("report_artifact.json"),
        final_excel_print=load("excel_final2/validation.json"),
        additional_regression_attempt=load("regression_isolated/regression.json"),
        supplemental_tests=load("targeted_runs.json"),
        regression_note="Full run: one legacy Tcl/Tk initialization failure, independently rerun passed; do not label full run clean. Final severity regression covered by additional targeted run.",
        smt_execution_enabled=False,scope="Real RAR Qt import; read-only re-export of verified prior BRD analysis; standalone EXE only, no ZIP archive; packaged synthetic checks, not full customer CAM PASS")
    if args.zip:result.update(zip=str(args.zip.resolve()),zip_sha256=digest(args.zip),zip_acceptance=zip_check)
    (root/"delivery.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    keys=("exe","exe_sha256","regression_counts")+(("zip","zip_sha256") if args.zip else ())
    print(json.dumps({k:result[k] for k in keys},ensure_ascii=False,indent=2))


if __name__=="__main__":main()
