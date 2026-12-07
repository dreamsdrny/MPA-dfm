"""Verify frozen code/config and attachment-specific stackup/summary replay."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from PyInstaller.archive.readers import CArchiveReader
    from src.application.version import BUILD_ID
    from tools.verify_bom_link_release import source_match
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--analysis-snapshot", required=True, type=Path)
    parser.add_argument("--gerber", required=True, type=Path)
    args = parser.parse_args()
    exe, out = args.exe.resolve(), args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError("Use a fresh evidence directory")
    out.mkdir(parents=True, exist_ok=True)
    code = source_match(exe)
    archive = CArchiveReader(str(exe))
    configs = {}
    for factory in ("hongban", "sihui"):
        name = f"config/suppliers/pcb/pcb_capability_{factory}.yaml"
        entry = next(n for n in archive.toc if n.replace("\\", "/") == name)
        expected = (ROOT / name).read_bytes()
        assert archive.extract(entry) == expected
        configs[factory] = hashlib.sha256(expected).hexdigest()
    report = out / "stackup_summary.json"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", APPDATA=str(out / "profile"))
    proc = subprocess.run([str(exe), "--check-stackup-summary", str(report),
        "--analysis-snapshot", str(args.analysis_snapshot.resolve()), "--reference-gerber", str(args.gerber.resolve())],
        cwd=exe.parent, env=env, timeout=300, check=False)
    data = json.loads(report.read_text(encoding="utf-8"))
    assert proc.returncode == 0 and data["valid"] and data["build_id"] == BUILD_ID, data
    result = dict(valid=True, exe=str(exe), sha256=hashlib.sha256(exe.read_bytes()).hexdigest(), build_id=BUILD_ID,
        source_match=code, bundled_yaml=configs, checks=data["checks"], actual=data["actual"],
        source_unchanged=data["source_unchanged"], recheck_report=data["recheck_report"])
    (out / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "actual"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
