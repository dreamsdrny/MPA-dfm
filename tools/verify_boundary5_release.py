"""0.0.4 authorized frozen boundary checks and exact current-code/config match."""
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
    from tools.verify_bom_link_release import source_match
    from src.application.version import BUILD_ID
    from PyInstaller.archive.readers import CArchiveReader
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe',required=True,type=Path);parser.add_argument('--out',required=True,type=Path)
    args=parser.parse_args();exe=args.exe.resolve();out=args.out.resolve()
    if out.exists() and any(out.iterdir()):raise FileExistsError('Use a fresh evidence directory')
    out.mkdir(parents=True,exist_ok=True)
    source=source_match(exe);archive=CArchiveReader(str(exe));configurations={}
    for member in archive.toc:
        name=member.replace('\\','/');original=ROOT/name
        if name.startswith(('config/','templates/')) and original.is_file() and original.suffix in ('.json','.yaml','.yml','.csv'):
            if original.name in ('license_policy.json','integrity_manifest.json'):continue
            expected=original.read_bytes();assert archive.extract(member)==expected,name
            configurations[name]=hashlib.sha256(expected).hexdigest()
    report=out/'boundary5.json'
    proc=subprocess.run([str(exe),'--check-boundary5',str(report)],cwd=exe.parent,
        env=dict(os.environ,QT_QPA_PLATFORM='offscreen',APPDATA=str(out/'profile')),timeout=300,check=False)
    data=json.loads(report.read_text(encoding='utf-8'))
    assert proc.returncode==0 and data['valid'] and data['build_id']==BUILD_ID,data
    assert len(data['checks'])==14 and all(data['checks'].values()) and data['endpoints']['probes']>2000,data
    result=dict(valid=True,executable=str(exe),sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),bytes=exe.stat().st_size,
        build_id=BUILD_ID,source_match=source,bundled_configuration=configurations,checks=data['checks'],endpoints=data['endpoints'])
    (out/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':sys.exit(main())
