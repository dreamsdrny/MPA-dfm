"""Serial process-isolated full regression; retain JUnit, UTF-8 logs and exit codes.

Legacy Qt/Tk tests share process-global native resources. File groups avoid the
known all-in-one Windows access violation without deleting or excluding tests.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--groups",type=int,default=3)
    parser.add_argument("--isolate",action="append",default=[],help="Test filename to run in a fresh interpreter, still included in full totals")
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    files=sorted((ROOT/"tools").glob("test_*.py"))
    isolated=[p for p in files if p.name in args.isolate]
    unknown=set(args.isolate)-{p.name for p in isolated}
    if unknown:raise ValueError("Unknown isolated test files: "+str(sorted(unknown)))
    files=[p for p in files if p not in isolated]
    size=max(1,(len(files)+args.groups-1)//args.groups)
    groups=[files[start:start+size] for start in range(0,len(files),size)]+[[p] for p in isolated]
    results=[]
    env=dict(os.environ,QT_QPA_PLATFORM="offscreen",PYTHONUTF8="1")
    for index,group in enumerate(groups,1):
        junit=(args.out/f"regression_{index}.xml").resolve()
        command=[sys.executable,"-X","utf8","-m","pytest","-q","-p","no:cacheprovider",*map(str,group),"--tb=short","--junitxml",str(junit)]
        print(f"GROUP {index}: {len(group)} files",flush=True)
        process=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True,encoding="utf-8",errors="replace")
        (args.out/f"regression_{index}.log").write_text(process.stdout+process.stderr,encoding="utf-8")
        row=dict(group=index,returncode=process.returncode,files=[p.name for p in group],junit=str(junit))
        if junit.is_file():
            root=ET.parse(junit).getroot();cases=root.findall(".//testcase")
            row.update(tests=len(cases),failed=sum(c.find("failure") is not None or c.find("error") is not None for c in cases),
                skipped=sum(c.find("skipped") is not None for c in cases))
        results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    payload=dict(groups=results,complete=all(r["returncode"]==0 for r in results))
    (args.out/"regression.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    raise SystemExit(0 if payload["complete"] else 1)


if __name__=="__main__":main()
