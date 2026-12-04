"""Re-run complete affected groups against stable sources; keep original logs."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def source_hashes():
    return {str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest()
            for folder in ('src','tools') for p in (ROOT/folder).rglob('*.py')}


def main():
    out=ROOT/'output/delivery_002_20261203';target=out/'regression_recheck';target.mkdir(exist_ok=True)
    previous=json.loads((out/'regression/regression.json').read_text(encoding='utf-8'))
    before=source_hashes();results=[]
    jobs=[('group2',previous['groups'][1]['files']),
          ('group3',[f for f in previous['groups'][2]['files'] if f!='test_gerber_standalone.py']),
          ('gerber_standalone',['test_gerber_standalone.py'])]
    for name,files in jobs:
        junit=target/(name+'.xml')
        cmd=[sys.executable,'-X','utf8','-m','pytest','-q','-p','no:cacheprovider',
             *[str(ROOT/'tools'/f) for f in files],'--tb=short','--junitxml',str(junit)]
        print(name, len(files), 'files',flush=True)
        p=subprocess.run(cmd,cwd=ROOT,env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONUTF8='1'),capture_output=True,text=True,encoding='utf-8',errors='replace')
        (target/(name+'.log')).write_text(p.stdout+p.stderr,encoding='utf-8')
        cases=ET.parse(junit).getroot().findall('.//testcase')
        row=dict(group=name,files=files,junit=str(junit),returncode=p.returncode,tests=len(cases),
                 failed=sum(c.find('failure') is not None or c.find('error') is not None for c in cases),
                 skipped=sum(c.find('skipped') is not None for c in cases))
        results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    assert before==source_hashes(),'Sources changed during verification'
    combined=[previous['groups'][i] for i in (0,3,4,5)]+results
    data=dict(groups=combined,complete=all(r['returncode']==0 for r in combined),sources_stable_during_recheck=True,
              source_hashes=before,earlier_attempt=str(out/'regression/regression.json'),
              note='Whole groups 2/3 rerun without source edits, Gerber Tk file in its own interpreter; original failures preserved. Groups 1/4/5/6 from first run; final changed code also covered by targeted tests and frozen-module comparison.')
    (target/'regression.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    raise SystemExit(0 if data['complete'] else 1)


if __name__=='__main__':main()
