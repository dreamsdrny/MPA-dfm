"""Read-only real RAR Qt import and new report/Excel acceptance."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rar",type=Path,required=True)
    parser.add_argument("--snapshot",type=Path,required=True)
    parser.add_argument("--reference",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--excel",action="store_true")
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    from src.infrastructure.snapshots import capture_sources,verify_sources
    sources=capture_sources([args.rar,args.reference])
    from src.adapters.dfm_reference import read_dfm_reference
    reference=read_dfm_reference(args.reference)
    (args.out/"reference.json").write_text(json.dumps(reference,ensure_ascii=False,indent=2),encoding="utf-8")
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    app=QApplication.instance() or QApplication([]);w=QtWorkbench();errors=[];w._error=errors.append
    try:
        w.show();w.load_source(str(args.rar),"gerber")
        deadline=time.monotonic()+300
        while w.tasks.pending and time.monotonic()<deadline:app.processEvents();time.sleep(.02)
        app.processEvents()
        assert not w.tasks.pending and not errors and w.imported,(errors,w.source_label.text())
        assert Path(w.output.text())==args.rar.resolve().parent
        w.grab().save(str(args.out/"rar_import_ui.png"))
        imported=dict(layers=len(w.imported["data"]["layers"]),output=w.output.text(),errors=errors)
    finally:w.close();app.processEvents()
    from src.application.reports import export_report,delivery_report_name
    result=json.loads(args.snapshot.read_text(encoding="utf-8"))
    report=args.out/delivery_report_name(result["input_brd"])
    export_report("pcb",report,pcb=result,board_meta=dict(report_layout="concise",report_style="delivery_v2",
        board_name=Path(result["input_brd"]).stem,report_content=dict(manufacturing_bom=True)))
    from openpyxl import load_workbook
    book=load_workbook(report);sheetnames=book.sheetnames
    links=[]
    for ws in book:
        for cells in ws:
            for c in cells:
                if c.hyperlink and c.hyperlink.target.startswith("#"):
                    name=c.hyperlink.target.split("'")[1];assert name in book.sheetnames
                    links.append(dict(sheet=ws.title,cell=c.coordinate,target=c.hyperlink.target))
    issue_images={ws.title:len(ws._images) for ws in book if ws._images}
    for ws in book:
        if ws.title=="Issue1":
            for i,image in enumerate(ws._images,1):(args.out/f"hole_layout_{i}.png").write_bytes(image._data())
    book.close();excel_result=None
    if args.excel:
        import win32com.client
        excel=win32com.client.DispatchEx("Excel.Application");excel.Visible=False;excel.DisplayAlerts=False;b=None
        try:
            b=excel.Workbooks.Open(str(report.resolve()),ReadOnly=True,UpdateLinks=0)
            for name in ("Main","Issue summary","Issue1"):
                b.Worksheets(name).ExportAsFixedFormat(0,str((args.out/(name.replace(" ","_")+".pdf")).resolve()))
        finally:
            if b:b.Close(False)
            excel.Quit()
        import pymupdf
        excel_result=[]
        for p in args.out.glob("*.pdf"):
            doc=pymupdf.open(p);doc[0].get_pixmap(matrix=pymupdf.Matrix(1.2,1.2)).save(args.out/(p.stem+".png"))
            excel_result.append(dict(file=p.name,pages=len(doc),readable_text=bool(doc[0].get_text().strip())));doc.close()
    verify_sources(sources)
    data=dict(rar_import=imported,report=str(report.resolve()),sheetnames=sheetnames,internal_links=len(links),all_links_valid=True,
        images=issue_images,excel=excel_result,inputs_unchanged=True,analysis_snapshot=str(args.snapshot),
        scope="Real RAR imported in Qt; existing verified BRD analysis re-exported with current renderer, not a new full CAM run")
    (args.out/"acceptance.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(data,ensure_ascii=False,indent=2))


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support();main()
