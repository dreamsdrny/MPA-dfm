"""Frozen design-rules acceptance, exact code/source check and optional single-EXE ZIP."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    from tools.verify_bom_link_release import source_match
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--zip",type=Path)
    args=parser.parse_args();exe=args.exe.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    code_check=source_match(exe)
    env=dict(os.environ,QT_QPA_PLATFORM="offscreen",APPDATA=str(out/"profile"))
    report=out/"frozen_design_rules.json"
    process=subprocess.run([str(exe),"--check-design-rules",str(report)],cwd=exe.parent,env=env,timeout=300)
    document=json.loads(report.read_text(encoding="utf-8"))
    assert process.returncode==0 and document["valid"],document
    result=dict(valid=True,exe=str(exe),exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),size=exe.stat().st_size,
                build_id=document["build_id"],source_match=code_check,frozen_design_rule_checks=document["checks"],
                rule_sha256=document["rule_sha256"],pipeline_fields=document["pipeline_fields"])
    if args.zip:
        args.zip.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(args.zip,"x",zipfile.ZIP_DEFLATED) as z:z.write(exe,exe.name)
        with tempfile.TemporaryDirectory(prefix="eq-design-zip-",dir=Path(os.environ["LOCALAPPDATA"])/"Temp/opencode") as temp:
            folder=Path(temp)
            with zipfile.ZipFile(args.zip) as z:
                assert z.namelist()==[exe.name]
                target=folder/exe.name;target.write_bytes(z.read(exe.name))
            assert hashlib.sha256(target.read_bytes()).hexdigest()==result["exe_sha256"]
            check=out/"zip_design_rules.json"
            process=subprocess.run([str(target),"--check-design-rules",str(check)],cwd=folder,env=env,timeout=300)
            assert process.returncode==0 and json.loads(check.read_text(encoding="utf-8"))["valid"]
            assert list(folder.iterdir())==[target]
        result.update(zip=str(args.zip.resolve()),zip_sha256=hashlib.sha256(args.zip.read_bytes()).hexdigest(),single_exe_zip=True)
    (out/"verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    main()