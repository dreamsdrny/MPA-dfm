
"""Frozen design-rules acceptance and exact code/source check (EXE-only, no ZIP)."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _setup_root() -> Path:
    """兼容源码运行和 PyInstaller 冻结运行。"""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parents[1]


def _sha256_file(path: Path, chunk_size: int = 65536) -> str:
    """分块计算 EXE SHA256，避免一次性读取大型文件。"""
    digest = hashlib.sha256()

    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            digest.update(chunk)

    return digest.hexdigest()


def main() -> int:
    root = _setup_root()

    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    from tools.verify_bom_link_release import source_match

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)

    args = parser.parse_args()

    exe = args.exe.resolve()
    out = args.out.resolve()

    if not exe.is_file():
        raise FileNotFoundError(f"Target EXE not found: {exe}")

    out.mkdir(parents=True, exist_ok=True)

    # 仅保留独立文件，不生成 ZIP
    profile_dir = out / "profile"
    profile_dir.mkdir(parents=True, exist_ok=True)

    # 检查 EXE 与源代码一致性
    code_check = source_match(exe)

    env = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        APPDATA=str(profile_dir),
    )

    report = out / "frozen_design_rules.json"

    # 防止读取旧验收报告
    if report.exists():
        report.unlink()

    try:
        process = subprocess.run(
            [
                str(exe),
                "--check-design-rules",
                str(report),
            ],
            cwd=str(exe.parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )

    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Design rules check timed out: {exe}"
        ) from exc

    if process.returncode != 0:
        raise RuntimeError(
            f"Design rules check failed.\n"
            f"Exit code: {process.returncode}\n"
            f"stdout: {process.stdout}\n"
            f"stderr: {process.stderr}"
        )

    if not report.is_file():
        raise FileNotFoundError(
            f"Expected report not generated: {report}"
        )

    document = json.loads(
        report.read_text(encoding="utf-8")
    )

    if not document.get("valid"):
        raise ValueError(
            f"Design rules validation failed: {document}"
        )

    # 生成独立 JSON 验收结果
    result = {
        "valid": True,
        "exe": str(exe),
        "exe_sha256": _sha256_file(exe),
        "size": exe.stat().st_size,
        "build_id": document["build_id"],
        "source_match": code_check,
        "frozen_design_rule_checks": document["checks"],
        "rule_sha256": document["rule_sha256"],
        "pipeline_fields": document["pipeline_fields"],
    }

    verification = out / "verification.json"

    verification.write_text(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 只输出 JSON 结果，不生成 ZIP
    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        )
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
