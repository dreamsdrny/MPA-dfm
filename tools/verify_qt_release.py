"""Independent signed license cases + Qt-only application/format acceptance."""
import argparse
from copy import deepcopy
from datetime import date,timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from src.infrastructure.embedded_release import append_embedded_release,read_embedded_release
from src.infrastructure.integrity import checksums
from src.infrastructure.licensing import APP_ID,issue_license,sign_payload
from tools.release_support import protect_key
from tools.verify_release import gui_check


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe",type=Path,required=True)
    parser.add_argument("--admin",type=Path,required=True)
    parser.add_argument("--evidence",type=Path,required=True)
    args=parser.parse_args()
    exe,out=args.exe.resolve(),args.evidence.resolve()
    out.mkdir(parents=True,exist_ok=True)
    key=Ed25519PrivateKey.from_private_bytes(protect_key((args.admin/"issuer.dpapi").read_bytes(),decrypt=True))
    doc,digest,size=read_embedded_release(exe)
    prefix=exe.read_bytes()[:size]
    payload=doc["payload"]
    from src.application.version import BUILD_ID
    assert payload["release"]["build_id"]==BUILD_ID,"EXE与当前源码BUILD_ID不一致"
    today=date.today()
    cases={"valid":doc}
    for name,changes in (
        ("expired",dict(license=issue_license(key,APP_ID,today-timedelta(days=2),today-timedelta(days=1),target_sha256=digest))),
        ("not_active",dict(license=issue_license(key,APP_ID,today+timedelta(days=1),today+timedelta(days=2),target_sha256=digest))),
        ("wrong_executable",dict(executable_sha256="0"*64))):
        modified=deepcopy(payload);modified.update(changes)
        cases[name]=sign_payload(modified,key)
    tampered=deepcopy(doc);tampered["payload"]["license"]["payload"]["expires"]="2099-12-31"
    cases.update(tampered=tampered,missing=None)
    results=[]
    with tempfile.TemporaryDirectory(prefix="mpa-qt-release-",dir=Path(os.environ["LOCALAPPDATA"])/"Temp/opencode") as temp:
        root=Path(temp)
        env=dict(os.environ,APPDATA=str(out/"isolated-profile"))
        for name,case in cases.items():
            folder=root/name;folder.mkdir()
            target=folder/exe.name;target.write_bytes(prefix)
            if case is not None:append_embedded_release(target,case)
            report=out/(name+".json")
            process=subprocess.run([str(target),"--check-deployment",str(report)],cwd=folder,env=env,timeout=120)
            data=json.loads(report.read_text(encoding="utf-8"))
            assert process.returncode==(0 if name=="valid" else 1) and data["valid"]==(name=="valid"),(name,data)
            results.append(dict(case=name,returncode=process.returncode,**data))
        folder=root/"runtime";folder.mkdir()
        target=folder/exe.name;target.write_bytes(exe.read_bytes())
        results.append(gui_check(target,out))
        report=out/"qt.json"
        process=subprocess.run([str(target),"--check-qt",str(report)],cwd=folder,env=env,timeout=240)
        data=json.loads(report.read_text(encoding="utf-8"))
        assert process.returncode==0 and data["valid"],data
        assert data["checks"]["no_tk_loaded"]
        assert [p.name for p in folder.iterdir()]==[exe.name]
        results.append(dict(case="qt",returncode=process.returncode,**data))
    result=dict(results=results,exe_sha256=checksums(exe)["sha256"],sidecar_files=0,
        build_id=BUILD_ID,starts=payload["license"]["payload"]["starts"],expires=payload["license"]["payload"]["expires"])
    (out/"verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
