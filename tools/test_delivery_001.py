"""0.0.1 archive safety, source output defaults and consolidated report contracts."""
import binascii
from copy import deepcopy
from pathlib import Path
import struct
from unittest.mock import patch

import pytest


def rar4(path,entries):
    """Small valid stored RAR4 fixture; no external encoder needed."""
    def header(kind,flags,data):
        raw=struct.pack("<BHH",kind,flags,len(data)+7)+data
        return struct.pack("<H",binascii.crc32(raw)&65535)+raw
    blob=b"Rar!\x1a\x07\x00"+header(0x73,0,b"\0"*6)
    for name,data in entries:
        encoded=name.encode("ascii")
        fields=struct.pack("<IIBIIBBHI",len(data),len(data),2,binascii.crc32(data)&0xffffffff,0,20,0x30,len(encoded),0x20)
        blob+=header(0x74,0x8000,fields+encoded)+data
    blob+=header(0x7b,0,b"");path.write_bytes(blob);return path


@pytest.mark.skipif(__import__("os").name!="nt",reason="Windows system RAR decoder")
def test_real_rar_fixture_staging_and_cleanup(tmp_path):
    from src.infrastructure.archives import InputContainer
    archive=rar4(tmp_path/"board.rar",[("nested/TOP.art",b"%FSLAX24Y24*%\n%MOMM*%\nM02*")])
    with InputContainer(archive) as c:
        assert c.names==["nested/TOP.art"]
        assert c.read(c.names[0]).startswith(b"%FS")
        target=c.entries[c.names[0]]
    assert not target.exists()


@pytest.mark.skipif(__import__("os").name!="nt",reason="Windows system RAR decoder")
@pytest.mark.parametrize("name",["../escape.art","C:/escape.art","a:stream","CON.art","a./b.art"])
def test_rar_paths_are_rejected(tmp_path,name):
    from src.infrastructure.archives import InputContainer
    with pytest.raises(ValueError):
        with InputContainer(rar4(tmp_path/"bad.rar",[(name,b"x")])):pass


@pytest.mark.skipif(__import__("os").name!="nt",reason="Windows system RAR decoder")
def test_rar_budgets_and_duplicates(tmp_path,monkeypatch):
    from src.infrastructure import archives
    path=rar4(tmp_path/"big.rar",[("top.art",b"12345")])
    monkeypatch.setattr(archives,"MAX_FILE_BYTES",4)
    with pytest.raises(ValueError,match="预算"):
        with archives.InputContainer(path):pass
    monkeypatch.setattr(archives,"MAX_FILE_BYTES",100)
    path=rar4(tmp_path/"dup.rar",[("TOP.art",b"a"),("top.art",b"b")])
    with pytest.raises(ValueError,match="冲突|重复"):
        with archives.InputContainer(path):pass


def test_rar_signature_and_fast_detection(tmp_path):
    from src.application.pcb_materials import detect_primary_kind
    from src.domain.report_naming import delivery_report_name
    path=rar4(tmp_path/"product.rar",[("top.art",b"a")])
    assert detect_primary_kind(path)=="gerber"
    assert delivery_report_name(path)=="product-DFM.xlsx"
    path.write_bytes(b"not rar")
    with pytest.raises(ValueError,match="文件头"):detect_primary_kind(path)


def test_output_follows_primary_file_and_multiselect(tmp_path):
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    app=QApplication.instance() or QApplication([]);w=QtWorkbench();w.tasks=FakeTasks()
    try:
        source=tmp_path/"product.brd"
        with patch("src.ui.qt_workbench.import_source",return_value=dict(kind="brd",source=str(source))):
            w.load_source(str(source),"brd")
        assert Path(w.output.text())==tmp_path
        w.output.setText("C:/manual")
        w.tasks.pending["x"]=True;w.load_source("blocked.brd","brd")
        assert w.output.text()=="C:/manual"
        w.tasks.pending.clear()
        with patch("src.application.pcb_materials.import_gerber_set",return_value=dict(kind="gerber",source="staged")):
            w.load_gerber_set([str(tmp_path/"TOP.art"),str(tmp_path/"BOTTOM.art")])
        assert Path(w.output.text())==tmp_path
    finally:w.close();app.processEvents()


def sample():
    from src.domain.finding_identity import tag_finding
    rows=[];issues=[]
    for i,reason in enumerate(("封装缺失","面别缺失","DNP未明确")):
        r=tag_finding(dict(item="BOM/BRD 一致性",field="bom_consistency",refdes="R1",reason=reason,status="review",unit="",required=None,source="bom.csv",rule_id="rule"+str(i)))
        rows.append(r);issues.append(dict(code=str(i),rule="BOM/BRD 一致性",rule_id=r["rule_id"],description=reason,
            member_ids=[r["finding_id"]],status="review",severity="中",picture=False,source_detail="bom.csv"))
    return dict(verdict="需复核",issues=issues,problem_locations=rows,items=[],analyzed_design=dict(board_name="Product"))


def test_delivery_groups_bom_reasons_without_mutating_snapshot(tmp_path):
    from src.adapters.review_report import build_review_workbook
    from src.excel_layout import format_workbook
    from openpyxl import load_workbook
    pcb=sample();before=deepcopy(pcb)
    wb=format_workbook(build_review_workbook("pcb",pcb,board_meta=dict(report_style="delivery_v2")))
    assert "Issue1" in wb and "Issue2" not in wb
    text="\n".join(str(c.value) for row in wb["Issue1"] for c in row)
    assert all(reason in text for reason in ("封装缺失","面别缺失","DNP未明确"))
    assert wb["Issue summary"].cell(2,5).value=="1 / 3"
    assert wb["Issue1"].cell(2,1).hyperlink.target=="#'Issue summary'!B2"
    assert wb["Issue summary"].cell(2,2).hyperlink.target=="#'Issue1'!A1"
    assert "Info" not in wb and "分析依据" in wb
    path=tmp_path/"delivery.xlsx";wb.save(path);wb.close();loaded=load_workbook(path)
    assert loaded["Issue1"].cell(2,1).hyperlink.target=="#'Issue summary'!B2"
    assert pcb==before


def test_delivery_images_high_resolution_and_before_records(tmp_path):
    from tools.test_review_report import fixture
    from src.adapters.review_report import build_review_workbook
    from PIL import Image
    wb=build_review_workbook("smt",smt=fixture(),board_meta=dict(report_style="delivery_v2"))
    page=wb["Issue1"]
    assert len(page._images)==2
    assert Image.open(page._images[1].ref).size==(1200,720)
    header=next(c.row for row in page for c in row if c.value=="依据 / 原因 / 原状态")
    assert header>=10
    for image,row,col in page._issue_picture_rows:assert row<header
    wb.save(tmp_path/"images.xlsx");wb.close()


def test_delivery_options_no_dangling_issue_links():
    from src.adapters.review_report import build_review_workbook
    wb=build_review_workbook("pcb",sample(),board_meta=dict(report_style="delivery_v2",report_content=dict(issue_summary=False,issue_details=False)))
    assert "Issue summary" not in wb and "Issue1" not in wb
    assert not any(c.hyperlink and "Issue" in c.hyperlink.target for ws in wb for row in ws for c in row)


def test_consolidation_keeps_source_and_limit_boundaries():
    from src.adapters.delivery_report import consolidate_entries
    entries=[dict(scope="PCB",label="BOM/BRD 一致性",source_id=source,required=limit,unit="mm",status="review",
        members=[dict(refdes="R1",reason="missing",required=limit,source_id=source)]) for source,limit in (("A",.1),("B",.1),("A",.2))]
    assert len(consolidate_entries(entries))==3


def test_full_description_retained_after_first_screen_shortening():
    from src.adapters.review_report import build_review_workbook
    text="完整设计约束说明"*500
    pcb=dict(verdict="review",items=[],issues=[dict(rule="单项检查",status="review",severity="中",code="A",description=text,picture=False)])
    wb=build_review_workbook("pcb",pcb,board_meta=dict(report_style="delivery_v2"))
    page=wb["Issue1"]
    table=next(c.row for row in page for c in row if c.value=="依据 / 原因 / 原状态")
    evidence="".join(str(page.cell(r,12).value or "") for r in range(table+1,page.max_row+1))
    assert text in evidence


def test_consolidation_cannot_downgrade_worst_severity():
    from src.adapters.delivery_report import consolidate_entries
    entries=[dict(scope="PCB",label="BOM/BRD 一致性",status="fail",severity=severity,
        members=[dict(refdes=ref,reason="差异",status="fail")]) for severity,ref in (("危险","R1"),("高","R2"))]
    merged=consolidate_entries(entries)
    assert len(merged)==1 and merged[0]["severity"]=="危险" and merged[0]["status"]=="fail"


@pytest.mark.skipif(__import__("os").name!="nt",reason="Windows system RAR decoder")
def test_corrupt_rar_and_cancel_are_not_success(tmp_path):
    from src.infrastructure.archives import InputContainer
    from src.infrastructure.cancellation import CancellationToken,TaskCancelled,task_scope
    path=rar4(tmp_path/"c.rar",[("TOP.art",b"test")])
    content=path.read_bytes();path.write_bytes(content[:-13])
    with pytest.raises(ValueError):
        with InputContainer(path):pass
    path=rar4(tmp_path/"v.rar",[("TOP.art",b"test")])
    token=CancellationToken()
    with pytest.raises(TaskCancelled):
        with task_scope(token):
            token.cancel()
            with InputContainer(path):pass
