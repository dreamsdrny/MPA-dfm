"""Synthetic measurement-to-workbook contract for frozen application acceptance."""
def check_hole_report(output):
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.adapters.review_report import build_review_workbook
    from src.excel_layout import format_workbook
    native=dict(source_brd="synthetic.brd",source_brd_sha256="synthetic",
        updates=dict(layers=["TOP","BOTTOM"]),objects=dict(complete=dict(pads=True),holes=[
            dict(id="a",x_mm=0.,y_mm=0.,drill_mm=.3,net="A",plated=True,start_layer="TOP",end_layer="BOTTOM"),
            dict(id="b",x_mm=.5,y_mm=0.,drill_mm=.3,net="B",plated=True,start_layer="TOP",end_layer="BOTTOM")]))
    probe=dict(items=[dict(field="pth_to_pth_spacing",capability=.3)],issues=[],native_extraction=native)
    attach_native_hole_spacing(probe,native,{}, {})
    book=format_workbook(build_review_workbook("pcb",probe))
    try:
        valid=(abs(probe["problem_locations"][0]["measured"]-.2)<1e-9
            and len(book["Issue1"]._images)==2 and len(book["Issue summary"]._images)==1)
        book.save(output)
        return valid
    finally:book.close()


def check_delivery_features(folder):
    """Small real RAR byte fixture for the frozen Windows decoding path."""
    import binascii
    import struct
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from src.infrastructure.archives import InputContainer
    from src.adapters.review_report import build_review_workbook
    from src.domain.finding_identity import tag_finding
    from src.excel_layout import format_workbook
    def header(kind,flags,data):
        raw=struct.pack("<BHH",kind,flags,len(data)+7)+data
        return struct.pack("<H",binascii.crc32(raw)&65535)+raw
    data=b"%FSLAX24Y24*%\n%MOMM*%\nM02*";name=b"TOP.art"
    fields=struct.pack("<IIBIIBBHI",len(data),len(data),2,binascii.crc32(data)&0xffffffff,0,20,0x30,len(name),0x20)
    blob=b"Rar!\x1a\x07\x00"+header(0x73,0,b"\0"*6)+header(0x74,0x8000,fields+name)+data+header(0x7b,0,b"")
    with TemporaryDirectory(prefix="eq-rar-check-") as temp:
        rar=Path(temp)/"test.rar";rar.write_bytes(blob)
        with InputContainer(rar) as container:rar_ok=container.read("TOP.art")==data
    rows=[tag_finding(dict(item="BOM/BRD 一致性",field="bom",refdes="R1",reason=reason,rule_id=str(i),unit="",required=None,status="review")) for i,reason in enumerate(("封装缺失","DNP未明确"))]
    pcb=dict(verdict="需复核",items=[],problem_locations=rows,issues=[dict(rule="BOM/BRD 一致性",description=r["reason"],status="review",severity="中",code=str(i),member_ids=[r["finding_id"]],rule_id=r["rule_id"],picture=False) for i,r in enumerate(rows)])
    wb=format_workbook(build_review_workbook("pcb",pcb,board_meta=dict(report_style="delivery_v2")))
    try:
        valid="Issue1" in wb and "Issue2" not in wb and wb["Issue1"].cell(2,1).hyperlink.target=="#'Issue summary'!B2"
        wb.save(Path(folder)/"qt_delivery_001.xlsx")
    finally:wb.close()
    from src.adapters.delivery_review import MAIN_FIELDS,SUMMARY_HEADERS
    revised=format_workbook(build_review_workbook("pcb",pcb,board_meta=dict(report_style="delivery_v3")))
    try:
        main=revised["Main"];summary=revised["Issue summary"];detail=revised["Issue1"]
        text="\n".join(str(c.value or "") for row in detail for c in row)
        checks=dict(delivery_002_compact_main=main.max_row==15 and main.max_column==2
            and tuple(main.cell(r,1).value for r in range(2,16))==MAIN_FIELDS and not main._images,
            delivery_002_nine_column_summary=tuple(c.value for c in summary[1])==SUMMARY_HEADERS
                and summary.cell(2,6).value==2 and summary.cell(2,7).fill.fgColor.rgb.endswith("FFC391"),
            delivery_002_actionable_issue="改进方向与复核" in text and "具体内容" in text
                and all(r["finding_id"] in "\n".join(c.comment.text for row in detail for c in row if c.comment) for r in rows),
            delivery_002_roundtrip_links=summary.cell(2,2).hyperlink.target=="#'Issue1'!A1"
                and detail.cell(2,1).hyperlink.target=="#'Issue summary'!B2")
        revised.save(Path(folder)/"qt_delivery_002.xlsx")
    finally:revised.close()
    return dict(rar_archive_reader=rar_ok,delivery_bom_consolidated_links=valid,**checks)
