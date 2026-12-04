"""Final frozen BOM acceptance, exact code/source check and optional single-EXE ZIP."""
import argparse
import hashlib
import json
import marshal
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def normalized_code(code):
    return code.replace(co_filename="<verified-source>",co_consts=tuple(
        normalized_code(v) if isinstance(v,types.CodeType) else v for v in code.co_consts))


def source_match(exe):
    from PyInstaller.archive.readers import CArchiveReader
    archive=CArchiveReader(str(exe))
    pyz=archive.open_embedded_archive(next(n for n,v in archive.toc.items() if v[-1]=="z"))
    matched=[];mismatched=[];missing=[]
    for name in sorted(n for n in pyz.toc if n.startswith("src.")):
        path=ROOT.joinpath(*name.split("."))
        path=path/"__init__.py" if path.is_dir() else path.with_suffix(".py")
        if not path.is_file():missing.append(name);continue
        actual=normalized_code(pyz.extract(name))
        expected=normalized_code(compile(path.read_bytes(),str(path),"exec",dont_inherit=True,optimize=0))
        (matched if actual==expected else mismatched).append(name)
    actual=normalized_code(marshal.loads(archive.extract("mpa_dfm_qt")))
    expected=normalized_code(compile((ROOT/"mpa_dfm_qt.py").read_bytes(),"mpa_dfm_qt.py","exec",dont_inherit=True,optimize=0))
    assert actual==expected,"Frozen entry differs from current source"
    assert not mismatched and not missing,(mismatched,missing)
    return dict(matched=len(matched),mismatched=mismatched,missing=missing,entry_matches=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--bom",default="")
    parser.add_argument("--native-snapshot",default="")
    parser.add_argument("--odb-inventory",default="")
    parser.add_argument("--zip",type=Path)
    args=parser.parse_args();exe=args.exe.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    code_check=source_match(exe)
    env=dict(os.environ,QT_QPA_PLATFORM="offscreen",APPDATA=str(out/"profile"))
    report=out/"frozen_bom.json"
    command=[str(exe),"--check-bom",str(report)]
    for flag,value in (("--bom",args.bom),("--native-snapshot",args.native_snapshot),("--odb-inventory",args.odb_inventory)):
        if value:command.extend([flag,value])
    process=subprocess.run(command,cwd=exe.parent,env=env,timeout=180)
    bom=json.loads(report.read_text(encoding="utf-8"))
    assert process.returncode==0 and bom["valid"],bom
    result=dict(valid=True,exe=str(exe),exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),size=exe.stat().st_size,
                build_id=bom["build_id"],source_match=code_check,frozen_bom_checks=bom["checks"])
    if args.zip:
        args.zip.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(args.zip,"x",zipfile.ZIP_DEFLATED) as z:z.write(exe,exe.name)
        with tempfile.TemporaryDirectory(prefix="eq-bom-zip-",dir=Path(os.environ["LOCALAPPDATA"])/"Temp/opencode") as temp:
            folder=Path(temp)
            with zipfile.ZipFile(args.zip) as z:
                assert z.namelist()==[exe.name]
                target=folder/exe.name;target.write_bytes(z.read(exe.name))
            assert hashlib.sha256(target.read_bytes()).hexdigest()==result["exe_sha256"]
            check=out/"zip_bom.json"
            process=subprocess.run([str(target),"--check-bom",str(check)],cwd=folder,env=env,timeout=180)
            assert process.returncode==0 and json.loads(check.read_text(encoding="utf-8"))["valid"]
            assert list(folder.iterdir())==[target]
        result.update(zip=str(args.zip.resolve()),zip_sha256=hashlib.sha256(args.zip.read_bytes()).hexdigest(),single_exe_zip=True)
    (out/"verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":main()
