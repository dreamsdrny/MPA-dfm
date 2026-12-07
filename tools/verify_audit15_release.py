"""Verify exact frozen source/config plus authorized Audit15 runtime checks."""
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
    from src.application.version import BUILD_ID
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    args=parser.parse_args();exe=args.exe.resolve();out=args.out.resolve()
    if out.exists() and any(out.iterdir()):raise FileExistsError('Use a fresh evidence directory')
    out.mkdir(parents=True,exist_ok=True)
    source=source_match(exe)
    archive=CArchiveReader(str(exe))
    configurations={}
    # Compare all bundled runtime rules/templates, not just the primary supplier.
    for member in archive.toc:
        name=member.replace('\\','/')
        original=ROOT/name
        if name.startswith(('config/','templates/')) and original.is_file() and Path(name).suffix in ('.json','.yaml','.yml','.csv'):
            if Path(name).name in ('license_policy.json','integrity_manifest.json'):continue
            expected=original.read_bytes()
            assert archive.extract(member)==expected,('Bundled configuration differs',name)
            configurations[name]=hashlib.sha256(expected).hexdigest()
    report=out/'audit15.json'
    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',APPDATA=str(out/'profile'))
    proc=subprocess.run([str(exe),'--check-audit15',str(report)],cwd=exe.parent,env=env,timeout=420,check=False)
    data=json.loads(report.read_text(encoding='utf-8'))
    assert proc.returncode==0 and data['valid'] and data['build_id']==BUILD_ID,data
    assert len(data['checks'])==15 and all(data['checks'].values()),data
    result=dict(valid=True,exe=str(exe),sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),bytes=exe.stat().st_size,
        build_id=BUILD_ID,source_match=source,bundled_configuration=configurations,checks=data['checks'],scope=data['scope'])
    (out/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':sys.exit(main())
