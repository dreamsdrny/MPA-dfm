"""Assemble delivery evidence without claiming unavailable acceptance results."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--exe",type=Path,required=True)
    parser.add_argument("--zip",type=Path,required=True)
    args=parser.parse_args()
    def load(name):
        path=args.root/name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    regression=load("regression_final/regression.json")
    assert regression and regression["complete"],"缺最终全量回归汇总"
    packaged=load("packaged_final2/verification.json")
    isolated=load("zip_final2/verification.json")
    frozen=load("frozen_final2.json")
    assert packaged and isolated and frozen
    assert not frozen["frozen_source_mismatched"] and not frozen["frozen_source_missing"]
    assert not frozen["customer_data_markers_found"]
    counts=dict(passed=0,skipped=0,failed=0)
    skips=[]
    for group in regression["groups"]:
        tree=ET.parse(group["junit"]).getroot()
        for case in tree.findall(".//testcase"):
            if case.find("skipped") is not None:
                counts["skipped"]+=1;skips.append(dict(test=case.get("classname","")+"::"+case.get("name",""),reason=case.find("skipped").get("message","")))
            elif case.find("failure") is not None or case.find("error") is not None:counts["failed"]+=1
            else:counts["passed"]+=1
        # pytest subtests are reported as nested nodes/properties depending on
        # plugin version; the textual logs remain the authoritative breakdown.
    qt=next(r for r in packaged["results"] if r.get("case")=="qt")
    def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    result=dict(executable=str(args.exe.resolve()),exe_bytes=args.exe.stat().st_size,exe_sha256=digest(args.exe),
        zip=str(args.zip.resolve()),zip_sha256=digest(args.zip),single_exe_only=isolated["single_exe_only"],
        frozen_source=frozen,packaged=packaged,zip_and_scaling=isolated,
        full_regression=regression,junit_counts=counts,skips=skips,
        targeted=load("targeted_summary.json"),fresh_native_acceptance=load("native_evidence/acceptance.json"),
        independent_hole_crosscheck=load("native_evidence/bruteforce_crosscheck.json"),
        customer_inputs=load("customer_input_hashes.json"),
        workbook_excel=load("excel_real/workbook_validation.json"),
        final_report=load("final_report/report_manifest.json"),
        final_report_excel=load("excel_final/workbook_validation.json"),
        bundled_resources=load("resources_final2.json"),
        workbook_visual_checks=load("excel_real/visual_checks.json"),
        full_native_pipeline=load("real_board/acceptance.json"),
        packaged_qt_checks=len(qt["checks"]),smt_execution_enabled=False,
        skipped_rerun_junit=str((args.root/"skipped_rerun.xml").resolve()),
        important_scope="Fresh native customer data check is source-only evidence; packaged acceptance uses synthetic data. No full-board manufacturing PASS claim.")
    assert result["exe_sha256"]==packaged["exe_sha256"]==frozen["executable_sha256"]
    assert result["zip_sha256"]==isolated["zip_sha256"]
    (args.root/"delivery.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:result[k] for k in ("executable","zip","exe_sha256","zip_sha256","junit_counts","packaged_qt_checks")},ensure_ascii=False,indent=2))


if __name__=="__main__":main()
