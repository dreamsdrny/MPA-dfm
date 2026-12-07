"""Frozen code/YAML checks and real BOM/CAF replay without editing customer files."""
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
    parser.add_argument("--bom", default="")
    parser.add_argument("--native-snapshot", default="")
    args = parser.parse_args()
    exe, out = args.exe.resolve(), args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError("Use a new evidence directory")
    out.mkdir(parents=True, exist_ok=True)
    source = source_match(exe)
    archive = CArchiveReader(str(exe))
    configs = {}
    for factory in ("hongban", "sihui"):
        name = f"config/suppliers/pcb/pcb_capability_{factory}.yaml"
        member = next(n for n in archive.toc if n.replace("\\", "/") == name)
        expected = (ROOT / name).read_bytes()
        assert archive.extract(member) == expected, name
        configs[factory] = hashlib.sha256(expected).hexdigest()
    report = out / "frozen_bom_caf.json"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", APPDATA=str(out / "profile"))
    command = [str(exe), "--check-bom-caf", str(report)]
    for key, value in (("--bom", args.bom), ("--native-snapshot", args.native_snapshot)):
        if value:
            command += [key, str(Path(value).resolve())]
    proc = subprocess.run(command, cwd=exe.parent, env=env, timeout=300)
    data = json.loads(report.read_text(encoding="utf-8"))
    assert proc.returncode == 0 and data["valid"] and data["build_id"] == BUILD_ID, data
    assert data["rule_sha256"] == configs["hongban"]
    result = dict(valid=True, exe=str(exe), build_id=BUILD_ID, sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
        source_match=source, bundled_yaml_exact_match=configs, checks=data["checks"], actual=data.get("actual"),
        source_unchanged=data.get("source_unchanged"), recheck_report=data.get("recheck_report"))
    (out / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "actual"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
