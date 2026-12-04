"""Verify actual frozen joint engine, publication identity and current code hashes."""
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
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    exe=args.exe.resolve()
    from src.infrastructure.embedded_release import read_embedded_release
    from src.application.version import BUILD_ID
    document,_,_=read_embedded_release(exe)
    assert document["payload"]["release"]["build_id"]==BUILD_ID
    report=args.out.resolve()/"frozen_joint.json"
    process=subprocess.run([str(exe),"--check-joint",str(report)],cwd=exe.parent,env=dict(os.environ,QT_QPA_PLATFORM="offscreen"),timeout=300)
    joint=json.loads(report.read_text(encoding="utf-8"))
    assert process.returncode==0 and joint["valid"] and joint["build_id"]==BUILD_ID,joint
    # Code hashes are an audit inventory, not a claim that ordinary file hashes
    # equal marshalled PyInstaller code bytes. Frozen execution above is actual.
    sources=[dict(path=p.relative_to(ROOT).as_posix(),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted((ROOT/"src").rglob("*.py"))]
    payload=dict(executable=str(exe),sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),size=exe.stat().st_size,
                 build_id=BUILD_ID,valid=True,frozen_joint=joint,sources=sources,
                 scope="frozen four-format joint analysis/report plus open/short acceptance; not real-board manufacturing certification")
    (args.out/"frozen_joint_verification.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in payload.items() if k!="sources"},ensure_ascii=False))


if __name__=="__main__":main()
