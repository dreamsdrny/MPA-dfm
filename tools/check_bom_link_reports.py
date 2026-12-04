"""Export/read back all report layouts from real, hash-bound BOM inventories."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    document=json.loads(args.evidence.read_text(encoding="utf-8"))
    from src.infrastructure.snapshots import verify_sources
    from src.application.reports import export_report
    from src.dfm_engine import analyze_design
    from openpyxl import load_workbook
    verify_sources(document["input_fingerprints"])
    # Geometry is deliberately absent: these reports validate inventory links,
    # not a rerun of manufacturing or a source of physical compatibility passes.
    result=analyze_design({})
    result.update(bom_analysis=document["brd"],manufacturing_bom_analysis=document["odb"],
                  input_fingerprints=document["input_fingerprints"],bom_findings=[])
    reports=[]
    for layout,style in (("engineering",""),("concise",""),("detailed",""),("concise","delivery_v3")):
        path=args.out/("BOM_"+layout+("_"+style if style else "")+".xlsx")
        export_report("pcb",path,pcb=result,board_meta=dict(report_layout=layout,report_style=style,
                                                           report_content=dict(manufacturing_bom=True)))
        wb=load_workbook(path,read_only=True)
        ws=wb["BOM分层关联"]
        rows=list(ws.iter_rows(values_only=True))[1:]
        assert len(rows)==14 and sum(r[7]=="not_applicable" for r in rows)==10
        assert sum(r[7]=="matched" for r in rows)==4
        assert all(r[8] is None and r[9] is None and r[10]=="无板上位置，不适用" for r in rows if r[7]=="not_applicable")
        reports.append(dict(path=str(path.resolve()),rows=len(rows),sheets=wb.sheetnames))
        wb.close()
    verify_sources(document["input_fingerprints"])
    summary=dict(valid=True,reports=reports,source_unchanged=True,scope="真实BOM清单分层报告读回；未重新执行CAM或物理兼容性检查")
    (args.out/"report_acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False))


if __name__=="__main__":main()
