"""Read back report evidence and use Excel's print engine to check key sheets."""
import argparse
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--excel",action="store_true")
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    from openpyxl import load_workbook
    wb=load_workbook(args.report)
    summary=wb["Issue summary"]
    row=next(r for r in summary.iter_rows() if any("不同网络孔壁" in str(c.value) for c in r))
    target=row[-1].hyperlink.target.split("'")[1]
    issue=wb[target]
    images=issue._images
    for i,image in enumerate(images):
        (args.out/f"hole_wall_{i+1}.png").write_bytes(image._data())
    data=dict(report=str(args.report.resolve()),sheet_count=len(wb.sheetnames),info_sheet_absent="Info" not in wb.sheetnames,
        summary_height=summary.row_dimensions[row[0].row].height,summary_text=row[3].value,
        hole_sheet=target,hole_images=len(images),layer=issue.cell(2,6).value,
        measured_mm=issue.cell(2,9).value,required_mm=issue.cell(2,10).value,
        evidence=issue.cell(2,12).value,nonempty_details=issue.max_row,excel_print_verified=False)
    assert data["hole_images"]==2 and data["measured_mm"] is not None
    assert data["summary_height"]>=110
    wb.close()
    if args.excel:
        import win32com.client
        excel=win32com.client.DispatchEx("Excel.Application")
        excel.Visible=False;excel.DisplayAlerts=False
        book=None
        try:
            book=excel.Workbooks.Open(str(args.report.resolve()),UpdateLinks=0,ReadOnly=True)
            for sheet in ("Issue summary",target):
                book.Worksheets(sheet).ExportAsFixedFormat(0,str((args.out/(sheet.replace(" ","_")+".pdf")).resolve()))
            data["excel_print_verified"]=True
        finally:
            if book:book.Close(False)
            excel.Quit()
        import pymupdf
        pdfs=[]
        for path in args.out.glob("*.pdf"):
            doc=pymupdf.open(path)
            page=doc[0];page.get_pixmap(matrix=pymupdf.Matrix(1.3,1.3)).save(args.out/(path.stem+".png"))
            text="\n".join(p.get_text() for p in doc)
            assert text.strip(),"Excel打印未获得可读文字"
            pdfs.append(dict(file=path.name,pages=len(doc),first_page_text=page.get_text()[:300],
                has_evidence_header="依据" in text or path.stem=="Issue_summary"))
            doc.close()
        data["printed_pdfs"]=pdfs
    (args.out/"workbook_validation.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(data,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
