"""构建中性产品名称的限期授权包，私钥仅保存在独立管理员目录。"""
import argparse
import base64
import hashlib
import importlib.metadata
from datetime import date, datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from src.integrity import checksums, create_manifest
from src.licensing import APP_ID, issue_license, public_bytes, sign_payload, write_document
from tools.release_support import license_dates, protect_key


def prepare_config(output, key, embedded=False):
    config = output / "config"
    config.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / "config").rglob("*"):
        if source.is_file() and source.suffix.lower() in (".json", ".yaml", ".yml"):
            if source.name in ("license_policy.json", "integrity_manifest.json"):
                continue
            target = config / source.relative_to(ROOT / "config")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    write_document(config / "license_policy.json", {
        "version": 1, "app_id": APP_ID, "public_key": base64.b64encode(public_bytes(key)).decode(),
        "initialization_required": False, "embedded_release_required": embedded})
    files = [p for p in config.rglob("*") if p.is_file() and p.name != "integrity_manifest.json"]
    write_document(config / "integrity_manifest.json", sign_payload(create_manifest(output, files), key))
    return config


def unique_output(path):
    """返回一个未占用的交付目录；已有目录原样保留，绝不覆盖历史构建。"""
    if not path.exists() or not any(path.iterdir()):
        return path
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = path.with_name(f"{path.name}_{stamp}")
    counter = 2
    while candidate.exists() and any(candidate.iterdir()):
        candidate = path.with_name(f"{path.name}_{stamp}_{counter}")
        counter += 1
    return candidate


def strip_delivery_docs(output):
    """交付包不携带 Markdown 文档；只删已知输出目录内的文档，不碰历史交付。"""
    removed = []
    for stale in Path(output).rglob("*"):
        if stale.is_file() and stale.suffix.lower() == ".md":
            removed.append(stale.relative_to(output).as_posix())
            stale.unlink()
    return removed


def build_name(value):
    """A filename stem only; never permit output paths via the product name."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value) or value.lower().endswith(".exe"):
        raise argparse.ArgumentTypeError("名称须为不带路径和.exe后缀的字母/数字/点/横线")
    return value


def build_environment(config, name, qt_only, environ=None):
    """Explicit options win over inherited build switches from other sessions."""
    env = dict(os.environ if environ is None else environ)
    for key in ("EVAN_BUILD_STAMP", "EVAN_QT_ONLY", "EVAN_CONFIG_DIR", "EVAN_BUILD_NAME"):
        env.pop(key, None)
    env.update(EVAN_CONFIG_DIR=str(config), EVAN_BUILD_NAME=name)
    if qt_only:
        env["EVAN_QT_ONLY"] = "1"
    return env


def validate_directories(output, admin):
    """Disjoint trees prevent both delivery of keys and recursive staging copy."""
    output, admin = Path(output).resolve(), Path(admin).resolve()
    if output == admin or admin.is_relative_to(output) or output.is_relative_to(admin):
        raise ValueError("管理员私钥目录与交付目录必须相互独立，不能互相包含")
    config = (ROOT / "config").resolve()
    if admin == config or admin.is_relative_to(config) or config.is_relative_to(admin):
        raise ValueError("管理员私钥目录不能与源码配置目录互相包含")


def build_inputs():
    """Audit hashes of actual source/resources, never private keys or customer boards."""
    paths = list((ROOT / "src").rglob("*.py")) + list((ROOT / "tools").glob("*.py"))
    paths += list(ROOT.glob("*.py"))
    paths += [ROOT / name for name in (
        "MPA_DFM.spec", "requirements.txt", "requirements-dev.txt", "eq.ico", "eq.png",
        "evan.ico", "evan.png", "evan_taskbar.png", "THIRD_PARTY_NOTICES.txt", "LICENSE")]
    for folder in ("config", "templates", "skill"):
        paths.extend(p for p in (ROOT / folder).rglob("*")
                     if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(set(paths)) if p.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--admin", required=True, help="不得位于交付包内；保存DPAPI保护的发行私钥")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--name", type=build_name, default="Evan_MPA_DFM", help="EXE文件名（不含.exe）")
    parser.add_argument("--embedded", action="store_true", help="内置签名授权/发行信息，交付仅EXE")
    parser.add_argument("--qt-only", action="store_true", help="Qt独立入口，不打包Tk或WebEngine")
    args = parser.parse_args()
    requested = Path(args.out).resolve()
    output, admin = unique_output(requested), Path(args.admin).resolve()
    validate_directories(output, admin)
    first, last = license_dates(days=args.days)  # fail before build/key side effects
    # 每次构建落到新的交付目录：已有内容一律保留，不覆盖、不删除历史 EXE。
    if output != requested:
        print(f"交付目录已存在，本次使用新目录：{output}")
    admin.mkdir(parents=True, exist_ok=True)
    key_file = admin / "issuer.dpapi"
    if key_file.exists():
        key = Ed25519PrivateKey.from_private_bytes(protect_key(key_file.read_bytes(), decrypt=True))
    else:
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                serialization.NoEncryption())
        key_file.write_bytes(protect_key(raw))
    staging = admin / ("config-build-" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    config = prepare_config(staging, key, args.embedded)
    notices=ROOT/'THIRD_PARTY_NOTICES.txt'
    if not notices.is_file():
        from src.application.release_notices import notices_text
        notices=staging/'THIRD_PARTY_NOTICES.txt';notices.write_text(notices_text(),encoding='utf-8')
    env = build_environment(config, args.name, args.qt_only)
    env['EVAN_NOTICES_FILE']=str(notices)
    # Custom display names still get a freshly hash-bound license, never a
    # renamed old EXE paired with an unrelated authorization.
    inputs = build_inputs()
    audit = dict(python=sys.version, executable=sys.executable, inputs=inputs,
                 dependencies={d.metadata["Name"]: d.version for d in importlib.metadata.distributions()
                               if d.metadata.get("Name")}, qt_only=args.qt_only, embedded=args.embedded)
    write_document(admin / "build-inputs.json", audit)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
                    "--distpath", str(output), "--workpath", str(admin / "pyinstaller"),
                    str(ROOT / "MPA_DFM.spec")], cwd=ROOT, env=env, check=True)
    exe = output / (args.name + ".exe")
    if inputs != build_inputs():
        raise ValueError("构建期间源码或资源发生变化；拒绝签发，请使用稳定快照重新构建")
    if args.embedded:
        from src.application.version import BUILD_ID
        from src.infrastructure.embedded_release import append_embedded_release
        prefix_digest = checksums(exe)["sha256"]
        license_doc = issue_license(key, APP_ID, first, last, target_sha256=prefix_digest)
        release_doc = dict(product="Evan MPA-DFM", build_id=BUILD_ID, executable=exe.name,
                           starts=first.isoformat(), expires=last.isoformat(), built_at=date.today().isoformat(),
                           hash_basis="all executable bytes before signed release trailer")
        append_embedded_release(exe, sign_payload(dict(kind="embedded_release", app_id=APP_ID,
            executable_sha256=prefix_digest, executable_bytes=exe.stat().st_size,
            license=license_doc, release=release_doc), key))
        # Audit metadata belongs in the administrator directory, not beside EXE.
        write_document(admin / "release-audit.json", dict(release_doc, final_sha256=checksums(exe)["sha256"],
            source_unchanged=True, build_inputs="build-inputs.json"))
        print(json.dumps(dict(directory=str(output), executable=exe.name, starts=str(first),
                              expires=str(last), embedded=True, sha256=checksums(exe)["sha256"]), ensure_ascii=False))
        return
    write_document(output / "license.json", issue_license(
        key, APP_ID, first, last, target_sha256=checksums(exe)["sha256"]))
    # 交付目录只放可执行程序和运行所需资料。说明书不随包分发：此前每版
    # 都带十几份 .md，既重复又容易让测试者误把历史版说明当本版依据。
    removed = strip_delivery_docs(output)
    if removed:
        print("已移除交付包内文档：" + ", ".join(removed))
    # 规则/BOM 模板随 EXE 内置，由「模板…」按钮显式另存；交付目录不再放散文件。
    from src.application.version import BUILD_ID
    write_document(output / "release.json", {
        "product": "Evan MPA-DFM", "app_id": APP_ID, "license_days": args.days,
        "build_id": BUILD_ID,
        "executable": exe.name,
        "starts": first.isoformat(), "expires": last.isoformat(),
        "built_at": date.today().isoformat(), "files": {
            p.relative_to(output).as_posix(): checksums(p) for p in output.rglob("*") if p.is_file()}})
    print(json.dumps({"directory": str(output), "starts": str(first),
                      "expires": str(last), "days": args.days}, ensure_ascii=False))


if __name__ == "__main__":
    main()
