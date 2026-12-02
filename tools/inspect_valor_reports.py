"""Read-only XLSM structure inventory; never loads or executes VBA/macros."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from openpyxl import load_workbook


def inspect(path):
    path=Path(path)
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    result=dict(file=path.name,sha256=before,bytes=path.stat().st_size,sheets=[])
    with ZipFile(path) as archive:
        result["media"]=[dict(name=i.filename,bytes=i.file_size) for i in archive.infolist() if i.filename.startswith("xl/media/")]
        result["vba_present"]="xl/vbaProject.bin" in archive.namelist()
        result["drawings"]={}
        for name in archive.namelist():
            if name.startswith("xl/drawings/drawing") and name.endswith(".xml"):
                root=ET.fromstring(archive.read(name))
                result["drawings"][name]=[ET.tostring(n,encoding="unicode")[:2200] for n in list(root)[:3]]
    book=load_workbook(path,read_only=True,data_only=True,keep_links=False)
    try:
        for sheet in book:
            samples=[]
            for number,row in enumerate(sheet.iter_rows(min_row=1,max_row=min(sheet.max_row or 0,90),max_col=min(sheet.max_column or 0,20)),1):
                values={c.column_letter:str(c.value)[:600] for c in row if c.value is not None}
                if values:samples.append(dict(row=number,values=values))
            result["sheets"].append(dict(name=sheet.title,rows=sheet.max_row,columns=sheet.max_column,samples=samples))
    finally:book.close()
    assert hashlib.sha256(path.read_bytes()).hexdigest()==before
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("files",nargs="+",type=Path)
    args=parser.parse_args()
    results=[inspect(p) for p in args.files]
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps([dict(file=r["file"],sheets=[s["name"] for s in r["sheets"]],images=len(r["media"])) for r in results],ensure_ascii=False,indent=2))


if __name__=="__main__":main()
