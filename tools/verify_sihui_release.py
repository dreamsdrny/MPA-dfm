"""Verify frozen Sihui supplier YAML bytes, source bytecode, and build identity."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from PyInstaller.archive.readers import CArchiveReader
    from src.application.version import BUILD_ID
    from src.infrastructure.embedded_release import read_embedded_release
    from tools.verify_bom_link_release import source_match

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    exe, out = args.exe.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    source = source_match(exe)
    archive = CArchiveReader(str(exe))
    member = next(n for n in archive.toc
                  if n.replace("\\", "/") == "config/suppliers/pcb/pcb_capability_sihui.yaml")
    yaml_bytes = archive.extract(member)
    expected = (ROOT / "config/suppliers/pcb/pcb_capability_sihui.yaml").read_bytes()
    assert yaml_bytes == expected, "Frozen Sihui YAML differs from workspace"

    document, digest, size = read_embedded_release(exe)
    assert document["payload"]["release"]["build_id"] == BUILD_ID
    result = dict(
        valid=True,
        exe=str(exe),
        sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
        size=exe.stat().st_size,
        build_id=BUILD_ID,
        source_match=source,
        bundled_yaml_exact_match=True,
        yaml_sha256=hashlib.sha256(expected).hexdigest(),
        license_digest=digest,
        embedded_prefix_size=size,
        starts=document["payload"]["license"]["payload"]["starts"],
        expires=document["payload"]["license"]["payload"]["expires"],
    )
    (out / "sihui_frozen.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
