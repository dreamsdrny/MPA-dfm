"""Run every test module in a fresh process (isolates native Qt/Tk runtimes)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]


def source_snapshot():
    files=list((ROOT/'src').rglob('*.py'))+list((ROOT/'tools').glob('*.py'))+list(ROOT.glob('*.py'))
    files+=list((ROOT/'config').rglob('*.yaml'))+list((ROOT/'config').rglob('*.json'))+list((ROOT/'templates').glob('*'))
    return {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError("Use a new evidence directory")
    out.mkdir(parents=True, exist_ok=True)
    before=source_snapshot()
    (out/'source_snapshot.json').write_text(json.dumps(before,indent=2),encoding='utf-8')
    files = sorted((ROOT / "tools").glob("test_*.py"))
    env = dict(os.environ, PYTHONIOENCODING="utf-8", QT_QPA_PLATFORM="offscreen")
    groups = []
    for index, path in enumerate(files, 1):
        junit = out / (path.stem + ".xml")
        try:
            proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", str(path), "-q", "--tb=short", "-p", "no:cacheprovider",
                "--junitxml="+str(junit)], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=600)
            code, output = proc.returncode, proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            code = "timeout"
            output = "\n".join(v.decode("utf-8", "replace") if isinstance(v, bytes) else v or "" for v in (exc.stdout, exc.stderr))
        (out / (path.stem + ".log")).write_text(output, encoding="utf-8")
        counts = dict(tests=0, failed=0, errors=0, skipped=0)
        if junit.exists():
            suites = ElementTree.parse(junit).getroot().iter("testsuite")
            for suite in suites:
                for key, attr in (("tests", "tests"), ("failed", "failures"), ("errors", "errors"), ("skipped", "skipped")):
                    counts[key] += int(suite.get(attr, 0))
        counts["passed"] = counts["tests"] - counts["failed"] - counts["errors"] - counts["skipped"]
        groups.append(dict(file=path.name, returncode=code, counts=counts))
        (out / "regression.json").write_text(json.dumps(dict(complete=False, groups=groups), indent=2), encoding="utf-8")
        if code != 0:
            print(f"FAIL {path.name} rc={code}", flush=True)
    totals = {k: sum(g["counts"][k] for g in groups) for k in ("tests", "passed", "failed", "errors", "skipped")}
    unchanged=before==source_snapshot()
    result = dict(complete=True, valid=unchanged and all(g["returncode"] == 0 for g in groups),
        source_unchanged=unchanged,files=len(files), totals=totals, groups=groups)
    (out / "regression.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "groups"}, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
