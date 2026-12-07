"""Verify frozen Hongban branches, source bytecode, and embedded YAML bytes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    from PyInstaller.archive.readers import CArchiveReader
    from tools.verify_bom_link_release import source_match
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    args=parser.parse_args();exe=args.exe.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    source=source_match(exe)
    archive=CArchiveReader(str(exe))
    member=next(n for n in archive.toc if n.replace("\\","/")=="config/suppliers/pcb/pcb_capability_hongban.yaml")
    yaml=archive.extract(member)
    expected=(ROOT/"config/suppliers/pcb/pcb_capability_hongban.yaml").read_bytes()
    assert yaml==expected,"Frozen supplier YAML differs from workspace"
    report=out/"hongban_frozen.json"
    if report.exists():raise FileExistsError("Use fresh evidence directory; do not reuse old frozen report")
    env=dict(os.environ,QT_QPA_PLATFORM="offscreen",APPDATA=str(out/"profile"))
    process=subprocess.run([str(exe),"--check-hongban",str(report)],cwd=exe.parent,env=env,timeout=300)
    data=json.loads(report.read_text(encoding="utf-8"))
    assert process.returncode==0 and data["valid"] and len(data["checks"])==843
    assert data["rule_sha256"]==hashlib.sha256(expected).hexdigest()
    result=dict(valid=True,exe=str(exe),sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),size=exe.stat().st_size,
        build_id=data["build_id"],source_match=source,bundled_yaml_exact_match=True,rule_sha256=data["rule_sha256"],
        branch_checks=len(data["checks"]),counts=data["counts"],pipeline_and_report=data["pipeline_and_report"])
    (out/"verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
