"""Require source/full/frozen/runtime checks before declaring this fix delivered."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    args = parser.parse_args()
    out, exe = args.evidence.resolve(), args.exe.resolve()
    def load(name):
        return json.loads((out / name).read_text(encoding="utf-8"))
    regression = load("full_regression/regression.json")
    source_recheck = load("final_source_recheck/verification.json")
    frozen = load("frozen/verification.json")
    runtime = load("runtime/verification.json")
    hongban = load("hongban_frozen/verification.json")
    assert regression["complete"] and regression["valid"]
    assert source_recheck["valid"] and source_recheck["source_unchanged"]
    for name, expected in load("final_source_snapshot.json").items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
    assert regression["totals"]["failed"] == regression["totals"]["errors"] == 0
    assert frozen["valid"] and hongban["valid"]
    assert all(frozen["checks"].values())
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    assert digest == frozen["sha256"] == runtime["exe_sha256"] == hongban["sha256"]
    assert exe.name == "EQ_PCB_DFM_0.0.1.exe"
    assert [p.name for p in exe.parent.iterdir()] == [exe.name]
    qt = next(r for r in runtime["results"] if r.get("case") == "qt")
    assert qt["valid"] and all(qt["checks"].values())
    cases = {r["case"]: r for r in runtime["results"]}
    assert cases["valid"]["valid"] and cases["gui"]["business_ui"]
    assert all(not cases[k]["valid"] for k in ("expired", "not_active", "wrong_executable", "tampered", "missing"))
    originals = load("original_files.json")
    for name, info in originals.items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == info["sha256"], name
    actual = frozen["actual"]
    assert actual and not actual["package_name_findings"]
    assert abs(actual["caf"]["measured"] - .36353579904649735) < 1e-10
    assert actual["caf"]["coverage_state"] == "部分检查" and not actual["releasable"]
    result = dict(valid=True, executable=str(exe), sha256=digest, bytes=exe.stat().st_size,
        build_id=frozen["build_id"], full_regression=regression["totals"], regression_files=regression["files"],
        source_match=frozen["source_match"], bundled_yaml=frozen["bundled_yaml_exact_match"],
        original_report_and_old_executables_unchanged=True,
        task1=dict(completed=True, actual_multi_package_findings=0,
            reason="不需要IPN不是共享料号；封装名差异仅复核，逐位号明确矛盾仍保留"),
        task2=dict(completed=True, constraint_mm=actual["original_constraint_mm"],
            measured_mm=actual["caf"]["measured"], reference_mm=actual["caf"]["required"],
            coverage=actual["caf"]["coverage_state"], reliability_certified=False),
        task3_recheck_completed=True, task4_code_and_package_recheck_completed=True,
        qt_checks=len(qt["checks"]), hongban_branches=hongban["branch_checks"],
        expires=runtime["expires"], starts=cases["valid"]["starts"],
        recheck_report=frozen["recheck_report"],
        scope="实际客户资料为哈希绑定的已有CAD提取快照复算；非重新CAD提取，不代表其它BOM问题、整板制造或CAF可靠性放行")
    (out / "delivery.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
