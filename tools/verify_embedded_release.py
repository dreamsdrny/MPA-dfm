"""Validate a single-file delivery using isolated, signed synthetic license cases."""
import argparse
from copy import deepcopy
from datetime import date, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from src.infrastructure.embedded_release import append_embedded_release, read_embedded_release
from src.infrastructure.integrity import checksums
from src.infrastructure.licensing import APP_ID, issue_license, sign_payload
from tools.release_support import protect_key
from tools.verify_release import gui_check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--admin", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--flex-vias", action="store_true", help="Run 0.0.2 Flex/NC fallback regression")
    parser.add_argument("--brd-auto", action="store_true", help="Run automatic BRD export/compare regression")
    parser.add_argument("--audit-fixes", action="store_true", help="Run F01-F10 synthetic acceptance")
    parser.add_argument("--brd-bom", action="store_true", help="Run BRD-only BOM and manufacturing checks acceptance")
    parser.add_argument("--brd-pipeline", action="store_true", help="Run seven-stage Rigid/Flex optional BOM workflow")
    parser.add_argument("--report-sheets", action="store_true", help="Run report sheet selection and Rigid CX stackup check")
    parser.add_argument("--auto-parameters", action="store_true", help="Run automatic parameter backfill and network GUI acceptance")
    parser.add_argument("--import-first-network", action="store_true", help="Run 0.0.3s manual execution and network zoom/fullscreen acceptance")
    args = parser.parse_args()
    exe, out = args.exe.resolve(), args.evidence.resolve()
    out.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.from_private_bytes(protect_key((args.admin / "issuer.dpapi").read_bytes(), decrypt=True))
    document, digest, size = read_embedded_release(exe)
    prefix = exe.read_bytes()[:size]
    payload = document["payload"]
    first = date.today()
    cases = {"valid": document}
    for name, changes in (
        ("expired", dict(license=issue_license(key, APP_ID, first-timedelta(days=3), first-timedelta(days=1), target_sha256=digest))),
        ("not_active", dict(license=issue_license(key, APP_ID, first+timedelta(days=1), first+timedelta(days=2), target_sha256=digest))),
        ("wrong_executable", dict(executable_sha256="0" * 64)),
    ):
        changed = deepcopy(payload)
        changed.update(changes)
        cases[name] = sign_payload(changed, key)
    tampered = deepcopy(document)
    tampered["payload"]["license"]["payload"]["expires"] = "2099-12-31"
    cases["tampered"] = tampered
    cases["missing"] = None
    results = []
    with tempfile.TemporaryDirectory(prefix="mpa-embedded-", dir=Path(os.environ["LOCALAPPDATA"]) / "Temp/opencode") as folder:
        folder = Path(folder)
        env = dict(os.environ, APPDATA=str(out / "isolated-profile"))
        for name, doc in cases.items():
            case_dir = folder / name
            case_dir.mkdir()
            test_exe = case_dir / exe.name
            test_exe.write_bytes(prefix)
            if doc is not None:
                append_embedded_release(test_exe, doc)
            target = out / (name + ".json")
            process = subprocess.run([str(test_exe), "--check-deployment", str(target)], env=env, cwd=case_dir, timeout=90)
            data = json.loads(target.read_text(encoding="utf-8"))
            assert data["valid"] == (name == "valid") and process.returncode == (0 if name == "valid" else 1), (name, data)
            results.append(dict(case=name, returncode=process.returncode, **data))
        runtime = folder / "runtime"
        runtime.mkdir()
        test_exe = runtime / exe.name
        test_exe.write_bytes(exe.read_bytes())
        results.append(gui_check(test_exe, out))
        flags = ["top-ui", "templates", "hole-process", "source-bundle", "trace-ui", "smt-ui", "viewer-ui", "gerber-ui"]
        if args.flex_vias:
            flags.append("flex-vias")
        if args.brd_auto:
            flags.append("brd-auto")
        if args.audit_fixes:
            flags.append("audit-fixes")
        if args.brd_bom:
            flags.append("brd-bom")
        if args.brd_pipeline:
            flags.append("brd-pipeline")
        if args.report_sheets:
            flags.append("report-sheets")
        if args.auto_parameters:
            flags.append("auto-parameters")
        if args.import_first_network:
            flags.append("import-first-network")
        for flag in flags:
            target = out / (flag + ".json")
            process = subprocess.run([str(test_exe), "--check-" + flag, str(target)], env=env, cwd=runtime, timeout=180)
            data = json.loads(target.read_text(encoding="utf-8"))
            assert process.returncode == 0 and data.get("valid"), (flag, data)
            results.append(dict(case=flag, valid=True, returncode=process.returncode))
        assert sorted(p.name for p in runtime.iterdir()) == [exe.name]
    (out / "verification.json").write_text(json.dumps(dict(results=results, exe_sha256=checksums(exe)["sha256"],
        sidecar_files=0, expires=payload["license"]["payload"]["expires"]), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
