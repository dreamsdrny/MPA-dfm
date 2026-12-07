"""Publish validation evidence only after both tasks and package checks pass."""
import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out, exe = args.evidence.resolve(), args.exe.resolve()
    def load(name): return json.loads((out / name).read_text(encoding="utf-8"))
    regression = load("full_regression/regression.json")
    source = load("final_source_recheck/verification.json")
    frozen = load("frozen/verification.json")
    runtime = load("runtime/verification.json")
    branches = load("hongban_frozen/verification.json")
    assert regression["valid"] and regression["complete"] and regression["totals"]["failed"] == regression["totals"]["errors"] == 0
    assert source["valid"] and frozen["valid"] and branches["valid"] and all(frozen["checks"].values())
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    assert digest == frozen["sha256"] == runtime["exe_sha256"] == branches["sha256"]
    cases = {r["case"]: r for r in runtime["results"]}
    assert cases["gui"]["business_ui"] and cases["qt"]["valid"] and all(cases["qt"]["checks"].values())
    assert cases["valid"]["valid"] and all(not cases[k]["valid"] for k in ("expired", "not_active", "wrong_executable", "tampered", "missing"))
    for name, value in load("original_files.json").items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == value["sha256"], name
    for name, digest_source in load("final_source_snapshot.json").items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest_source, name
    actual = frozen["actual"]
    assert actual["layer_count"] == 6 and actual["mapping"]["status"] == "reference"
    assert actual["summary_groups"] == 1 and actual["original_positions"] == actual["detail_positions"] == 321
    assert exe.name == "EQ_PCB_DFM_0.0.2.exe" and [p.name for p in exe.parent.iterdir()] == [exe.name]
    result = dict(valid=True, executable=str(exe), sha256=digest, bytes=exe.stat().st_size, build_id=frozen["build_id"],
        regression=regression["totals"], regression_files=regression["files"], source_match=frozen["source_match"],
        tasks=dict(task1_brd_stackup=True, task2_summary_single_family=True, task3_recheck=True, task4_package_recheck=True),
        actual=dict(layer_count=actual["layer_count"], original_summary_rows=actual["original_issue_groups"],
            new_summary_rows=actual["summary_groups"], detail_positions=actual["detail_positions"], layers=actual["layers"]),
        original_inputs_and_old_executables_unchanged=True, qt_checks=len(cases["qt"]["checks"]),
        hongban_branch_checks=branches["branch_checks"], starts=cases["valid"]["starts"], expires=runtime["expires"],
        recheck_report=frozen["recheck_report"], scope="客户问题位置为哈希绑定快照回放；BRD层数/stack-up基础核对，非重新CAD提取或整板制造认证")
    (out / "delivery.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
