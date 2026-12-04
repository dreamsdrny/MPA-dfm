"""Sequential isolated ZIP and scaling acceptance for one final executable."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    results=[]
    temp_root=Path(os.environ["LOCALAPPDATA"])/"Temp/opencode"
    with tempfile.TemporaryDirectory(prefix="eq-r7-zip-",dir=temp_root) as temp:
        root=Path(temp)
        with zipfile.ZipFile(args.zip) as archive:
            names=archive.namelist()
            assert len(names)==1 and Path(names[0]).name==names[0] and names[0].endswith(".exe")
            archive.extractall(root)
        for factor in ("1","2"):
            run=root/f"scale-{factor}";run.mkdir()
            exe=run/names[0];shutil.copy2(root/names[0],exe)
            evidence=(args.out/f"scale-{factor}").resolve();evidence.mkdir(exist_ok=True)
            env=dict(os.environ,QT_SCALE_FACTOR=factor,QT_AUTO_SCREEN_SCALE_FACTOR="0",APPDATA=str(evidence/"profile"))
            env.pop("QT_QPA_PLATFORM",None)
            for label,flag in (("deployment","--check-deployment"),("qt","--check-qt")):
                target=evidence/(label+".json")
                process=subprocess.run([str(exe),flag,str(target)],cwd=run,env=env,capture_output=True,text=True,timeout=600)
                data=json.loads(target.read_text(encoding="utf-8"))
                assert process.returncode==0 and data["valid"],(factor,label,data,process.stderr)
                results.append(dict(scale=factor,case=label,valid=True,checks=data.get("checks",{})))
            assert [p.name for p in run.iterdir()]==[exe.name]
    data=dict(single_exe_only=True,zip=str(args.zip.resolve()),zip_members=names,
        zip_sha256=hashlib.sha256(args.zip.read_bytes()).hexdigest(),results=results,
        scope="isolated ZIP extraction; simulated 100%/200% scaling, not physical mixed-DPI monitors")
    (args.out/"verification.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(data,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
