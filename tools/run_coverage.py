"""Run the test suite under coverage and print the weakest modules.

Usage:
    python tools/run_coverage.py                     # full suite, 80% advisory gate
    python tools/run_coverage.py --threshold 85
    python tools/run_coverage.py tools/test_domain_units_extended.py
    python tools/run_coverage.py --html

Coverage data is written to ``output/.coverage_qa*`` so it never collides with
other measurement runs.  The script returns the pytest exit status; a coverage
shortfall only fails the run when ``--fail-under`` is given explicitly.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "output" / ".coverage_qa"


def _run(command, env, **kwargs):
    return subprocess.run(command, cwd=ROOT, env=env, **kwargs)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tests", nargs="*", default=["tools"],
                        help="pytest targets (default: tools)")
    parser.add_argument("--threshold", type=float, default=80.0,
                        help="report modules below this percent (default 80)")
    parser.add_argument("--fail-under", type=float, default=None,
                        help="exit non-zero when total coverage is below this percent")
    parser.add_argument("--json", default="output/coverage.json")
    parser.add_argument("--junit", default="output/coverage-junit.xml")
    parser.add_argument("--html", action="store_true", help="also write output/htmlcov")
    parser.add_argument("--no-run", action="store_true",
                        help="reuse existing coverage data instead of running pytest")
    args = parser.parse_args(argv)

    env = dict(os.environ, COVERAGE_FILE=str(DATA_FILE),
               QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    pytest_status = 0
    if not args.no_run:
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        for stale in DATA_FILE.parent.glob(DATA_FILE.name + ".*"):
            stale.unlink()
        command = [sys.executable, "-m", "coverage", "run", "--source=src",
                   "--parallel-mode", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                   f"--junitxml={args.junit}", *args.tests]
        pytest_status = _run(command, env).returncode

    combine = _run([sys.executable, "-m", "coverage", "combine"], env,
                   capture_output=True, text=True)
    if combine.returncode != 0:
        print(combine.stdout, combine.stderr, file=sys.stderr)
        return combine.returncode

    json_path = ROOT / args.json
    json_path.parent.mkdir(parents=True, exist_ok=True)
    report = _run([sys.executable, "-m", "coverage", "json", "-o", str(json_path)],
                  env, capture_output=True, text=True)
    if report.returncode != 0:
        print(report.stdout, report.stderr, file=sys.stderr)
        return report.returncode
    _run([sys.executable, "-m", "coverage", "report", "-m"], env)
    if args.html:
        _run([sys.executable, "-m", "coverage", "html", "-d", "output/htmlcov"], env)

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    total = payload["totals"]["percent_covered"]
    weakest = sorted(
        ((row["summary"]["percent_covered"], name)
         for name, row in payload["files"].items()
         if row["summary"]["num_statements"]),
        key=lambda item: (item[0], item[1]))
    below = [item for item in weakest if item[0] < args.threshold]
    print(f"\nTOTAL {total:.1f}%  statements={payload['totals']['num_statements']}  "
          f"missing={payload['totals']['missing_lines']}")
    print(f"modules below {args.threshold:.0f}%: {len(below)}")
    for percent, name in below[:40]:
        print(f"  {percent:6.1f}%  {name}")

    if args.fail_under is not None and total < args.fail_under:
        print(f"coverage {total:.1f}% is below --fail-under {args.fail_under:.1f}%",
              file=sys.stderr)
        return 2
    return pytest_status


if __name__ == "__main__":
    raise SystemExit(main())
