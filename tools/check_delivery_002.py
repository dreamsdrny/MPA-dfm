"""Read-only reference inspection, same-snapshot 905 re-export and Excel checks.

Excel automation disables macros before opening workbooks. Never opens the
reference through Excel and never saves a customer input workbook.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--excel', action='store_true')
    args = parser.parse_args();args.out.mkdir(parents=True, exist_ok=True)
    before = {str(p.resolve()): digest(p) for p in (args.reference, args.snapshot)}
    from openpyxl import load_workbook
    reference = load_workbook(args.reference, data_only=True, keep_links=False)
    queue = reference['Issue summary']
    reference_headers = [queue.cell(13, col).value for col in range(3, 12)]
    reference_data = dict(file=str(args.reference), sha256=digest(args.reference), sheets=reference.sheetnames,
                          headers=reference_headers, macro_executed=False, reference_geometry_copied=False)
    reference.close()
    (args.out/'reference.json').write_text(json.dumps(reference_data, ensure_ascii=False, indent=2), encoding='utf-8')

    from src.adapters.delivery_report import consolidate_entries
    from src.adapters.delivery_review import MAIN_FIELDS, SUMMARY_HEADERS
    from src.adapters.review_report import _members, review_entries
    from src.domain.report_priority import is_low_priority
    from src.application.reports import export_report
    result = json.loads(args.snapshot.read_text(encoding='utf-8'))
    entries = [e for e in review_entries(result) if not is_low_priority(e) and e.get('status') not in ('info','missing','unconfigured')]
    groups = consolidate_entries(entries)
    keys = ('finding_id','refdes','reason','measured','status','source_id','coordinate_frame_id')
    # consolidate_entries adds a reason fallback; compare each pre-existing
    # source member's identity and original evidence, not a mutated snapshot.
    def original_signatures(items):
        return Counter(json.dumps({k:m.get(k) for k in keys if k!='reason'},ensure_ascii=False,sort_keys=True) for e in items for m in _members(e))
    assert original_signatures(entries)==original_signatures(groups)
    path=args.out/'S-860-000905_FAB_Rev_A-DFM.xlsx'
    export_report('pcb',path,pcb=result,board_meta=dict(report_style='delivery_v3',report_layout='concise',
                  board_name=Path(result['input_brd']).stem,report_content=dict(manufacturing_bom=True),hide_low_priority=True))
    book=load_workbook(path)
    assert [book['Main'].cell(r,1).value for r in range(1,16)]==['项目',*MAIN_FIELDS]
    assert book['Main'].max_row==15 and book['Main'].max_column==2 and not book['Main']._images
    assert tuple(c.value for c in book['Issue summary'][1])==SUMMARY_HEADERS==tuple(reference_headers)
    assert [book['Issue summary'].cell(i+2,6).value for i in range(len(groups))]==[len(_members(e)) for e in groups]
    links=[];image_sizes=[]
    from PIL import Image
    for ws in book:
        for picture in ws._images:
            image_sizes.append(dict(sheet=ws.title,size=Image.open(picture.ref).size))
        for row in ws:
            for c in row:
                assert c.data_type!='f'
                if c.hyperlink:
                    match=re.fullmatch(r"#'([^']+)'!([A-Z]+)(\d+)",c.hyperlink.target)
                    assert match and match[1] in book
                    assert book[match[1]][match[2]+match[3]].value is not None
                    links.append(dict(sheet=ws.title,cell=c.coordinate,target=c.hyperlink.target))
    # Check every source ID/status/value was retained in per-issue evidence.
    for i,e in enumerate(groups,1):
        ws=book[f'Issue{i}']
        header=next(c.row for row in ws for c in row if c.value=='依据 / 原因 / 原状态')
        texts='\n'.join(str(ws.cell(r,12).value or '') + '\n' + (ws.cell(r,12).comment.text if ws.cell(r,12).comment else '') for r in range(header+1,ws.max_row+1))
        for m in _members(e):
            if m.get('finding_id'):assert m['finding_id'] in texts
            if m.get('reason'):assert str(m['reason']) in texts
    sheets=book.sheetnames;book.close()
    assert all(tuple(i['size'])==(1200,720) for i in image_sizes)
    excel_checks=None
    if args.excel:
        import win32com.client
        import pymupdf
        excel=win32com.client.DispatchEx('Excel.Application');excel.Visible=False;excel.DisplayAlerts=False
        excel.AutomationSecurity=3
        b=None;navigation=[];pages=[]
        try:
            b=excel.Workbooks.Open(str(path.resolve()),UpdateLinks=0,ReadOnly=True)
            for sheet,cell,dest in [('Main','B8','Issue summary'),('Issue summary','B2','Issue1'),('Issue1','A2','Issue summary')]:
                b.Worksheets(sheet).Activate();b.Worksheets(sheet).Range(cell).Hyperlinks(1).Follow(NewWindow=False,AddHistory=False)
                assert b.ActiveSheet.Name==dest
                navigation.append(dict(sheet=sheet,cell=cell,destination=dest,valid=True))
            for index in range(1,len(groups)+1):
                b.Worksheets('Issue summary').Activate()
                b.Worksheets('Issue summary').Cells(index+1,2).Hyperlinks(1).Follow(NewWindow=False,AddHistory=False)
                assert b.ActiveSheet.Name==f'Issue{index}'
                b.ActiveSheet.Range('A2').Hyperlinks(1).Follow(NewWindow=False,AddHistory=False)
                assert b.ActiveSheet.Name=='Issue summary'
                navigation.append(dict(sheet='Issue summary',cell=f'B{index+1}',destination=f'Issue{index}',roundtrip_valid=True))
            # Only preview the first two Issue6 pages, not hundreds of evidence
            # pages. The XLSX itself still contains all unabridged records.
            for sheet in ('Main','Issue summary','Issue1','Issue6'):
                pdf=args.out/(sheet.replace(' ','_')+'.pdf')
                if sheet=='Issue6':b.Worksheets(sheet).ExportAsFixedFormat(0,str(pdf.resolve()),0,True,False,1,2)
                else:b.Worksheets(sheet).ExportAsFixedFormat(0,str(pdf.resolve()))
                d=pymupdf.open(pdf);texts='\n'.join(p.get_text() for p in d)
                pages.append(dict(sheet=sheet,pages=len(d),text_chars=len(texts),preview_only=sheet=='Issue6'))
                if sheet=='Main':assert all(value in texts.split() for value in ('8','3404'))
                for page_index in range(min(2,len(d))):
                    d[page_index].get_pixmap(matrix=pymupdf.Matrix(1.3,1.3)).save(args.out/f'{sheet.replace(" ","_")}_{page_index+1}.png')
                assert texts.strip();d.close()
        finally:
            if b:b.Close(False)
            excel.Quit()
        excel_checks=dict(navigation=navigation,pages=pages,macro_security=3,scope='XLSX navigation and development-only PDF print preview; no PDF feature added')
    for p,hash_value in before.items():assert digest(p)==hash_value
    audit=dict(original_categories=len(entries),issue_pages=len(groups),original_records=sum(len(_members(e)) for e in entries),
               output_records=sum(len(_members(e)) for e in groups),member_identity_status_values_retained=True,
               verdict=result['verdict'],releasable=result.get('releasable'),input_sha256=before)
    data=dict(report=str(path.resolve()),sha256=digest(path),sheets=sheets,main_rows=15,summary_columns=list(SUMMARY_HEADERS),
              links=links,image_sizes=image_sizes,audit=audit,excel=excel_checks,inputs_unchanged=True,
              scope='Same verified 905 analysis snapshot re-export, not a new full customer CAM analysis')
    (args.out/'acceptance.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:data[k] for k in ('report','sha256','main_rows','summary_columns','audit','excel')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
