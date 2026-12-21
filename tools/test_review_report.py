"""Reviewer report completeness, real source pictures and safe layout checks."""
from copy import deepcopy
from unittest.mock import patch

from openpyxl import load_workbook
from PIL import Image

from src.adapters.review_report import build_review_workbook
from src.adapters.issue_pictures import IssuePictureContext
from src.excel_layout import format_workbook


def fixture():
    return dict(items=[],verdict="需复核",object_findings=[dict(field="spacing",label="器件间距",status="fail",side="TOP",
        refdes="R1",other_refdes="R2",x_mm=x,y_mm=1,actual=0,requirement=.2,unit="mm",source="verified test objects",
        reason="间距不足",severity="high") for x in (1,40)],picture_geometry=dict(unit="mm",alignment_confirmed=True,
        source="verified test objects",board_outline=[[-10,-10],[70,-10],[70,10],[-10,10]],components=[
            dict(refdes="R1",side="TOP",boundary="body",outline=[[-5,0],[20,0],[20,2],[-5,2]]),
            dict(refdes="R2",side="TOP",boundary="body",outline=[[21,0],[60,0],[60,2],[21,2]])]))


def test_concise_vs_detailed_keep_all_refs_and_zero_measurements(tmp_path):
    smt=fixture();before=deepcopy(smt)
    for mode,count in (("concise",2),("detailed",4)):
        book=build_review_workbook("smt",smt=smt,board_meta={"report_layout":mode})
        assert book.sheetnames==["Main","Issue summary","Issue1"]
        detail=book["Issue1"]
        assert detail.cell(2,2).value=="R1" and detail.cell(3,4).value=="R2"
        assert detail.cell(2,9).value==0 and detail.cell(3,7).value==40
        assert len(detail._images)==count and len(book["Issue summary"]._images)==1
        path=tmp_path/(mode+".xlsx");format_workbook(book).save(path);book.close()
        loaded=load_workbook(path)
        assert len(loaded["Issue1"]._images)==count
        assert loaded["Issue summary"].cell(2,9).hyperlink.target=="#'Issue1'!A1"
        assert loaded["Issue1"].page_setup.fitToHeight==0
        loaded.close()
    assert smt==before


def test_large_offcenter_objects_fit_without_old_radius_cap():
    smt=fixture();entry=dict(scope="SMT",layer="TOP",side="TOP",refdes="R1",other_refdes="R2",x_mm=1,y_mm=1)
    stream,note=IssuePictureContext(smt=smt).render(entry,mode="detail",size=(600,360))
    image=Image.open(stream).convert("RGB")
    pixels=[(x,y) for y in range(330) for x in range(600) if image.getpixel((x,y))==(255,91,88)]
    assert pixels
    assert min(x for x,y in pixels)>5 and max(x for x,y in pixels)<595
    assert max(x for x,y in pixels)-min(x for x,y in pixels)>350


def test_budget_keeps_all_members_and_marks_unpictured_locations():
    smt=fixture()
    with patch("src.adapters.review_report.MAX_REVIEW_IMAGES",2):
        book=build_review_workbook("smt",smt=smt,board_meta={"report_layout":"detailed"})
    assert book["Issue1"].cell(3,7).value==40
    assert any("图片预算不足" in str(c.value) for row in book["Issue1"] for c in row)
    book.close()


def test_missing_geometry_does_not_make_fake_picture_and_formula_is_literal():
    smt=fixture();smt["picture_geometry"]={};smt["object_findings"][0]["refdes"]="=HYPERLINK(1)"
    book=build_review_workbook("smt",smt=smt,board_meta={"report_layout":"detailed"})
    assert not book["Issue1"]._images
    assert book["Issue1"].cell(2,2).data_type=="s"
    assert any("没有可验证位置图片" in str(c.value) for row in book["Issue1"] for c in row)
    book.close()


def test_html_images_stay_in_their_location_cells(tmp_path):
    from src.adapters.workbench_report import _write_document_from_workbook
    book=build_review_workbook("smt",smt=fixture(),board_meta={"report_layout":"detailed"})
    path=tmp_path/"review.xlsx";format_workbook(book).save(path);book.close()
    html=tmp_path/"review.html";_write_document_from_workbook(path,html,".html")
    text=html.read_text(encoding="utf-8")
    assert text.count("data:image/png;base64,")==5
    assert "class='picture'><img" in text and "href='#sheet-2'" in text
    assert "colspan='6'" in text and "td.picture{min-width:540px}" in text


def test_ipc_pictures_use_own_source_frame_and_exact_layer(tmp_path):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    from tools.test_deep_manufacturing_qt import ipc_fixture
    p=ipc_fixture(tmp_path/"board.xml")
    result=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))["result"]
    loc=next(row for row in result["problem_locations"] if row["field"]=="net_open")
    entry=dict(loc,scope="PCB",coordinate_system="gerber")
    context=IssuePictureContext(pcb=result)
    assert context.render(entry,size=(600,360))[0] is not None
    assert context.render(dict(entry,coordinate_frame_id="another-frame"))[0] is None


def test_concise_export_does_not_need_engineering_sheet_noise(tmp_path):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    from src.application.reports import export_report
    from tools.test_deep_manufacturing_qt import ipc_fixture
    p=ipc_fixture(tmp_path/"board.xml")
    result=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))["result"]
    path=tmp_path/"review.xlsx"
    export_report("pcb",path,pcb=result,board_meta={"report_layout":"concise"})
    book=load_workbook(path)
    assert "逐项能力" not in book.sheetnames and "检查范围与缺口" not in book.sheetnames
    assert "Info" not in book.sheetnames
    assert "Main" in book.sheetnames and "Issue summary" in book.sheetnames
    book.close()


def test_parameter_failure_without_coordinate_stays_in_issue_queue():
    pcb=dict(verdict="不符合",items=[],issues=[dict(code="X",rule="板厚",status="fail",severity="高",description="明确不符合",picture=False)])
    book=build_review_workbook("pcb",pcb=pcb,board_meta={"report_layout":"concise"})
    assert book["Issue summary"].max_row==2 and "Issue1" in book.sheetnames
    assert not book["Issue1"]._images
    book.close()


def test_pcb_members_without_xy_and_long_text_are_not_dropped():
    from src.domain.finding_identity import tag_finding
    rows=[tag_finding(dict(item="spacing",refdes=ref,x_mm=x,y_mm=0 if x is not None else None,measured=0,required=.1,unit="mm"))
          for ref,x in (("R1",1),("R2",None))]
    pcb=dict(verdict="不符合",items=[],problem_locations=rows,issues=[dict(code="T",rule="spacing",status="fail",severity="高",
        description="完整描述"*400,member_ids=[row["finding_id"] for row in rows])])
    book=build_review_workbook("pcb",pcb=pcb,board_meta={"report_layout":"detailed"})
    detail=book["Issue1"]
    assert detail.cell(2,2).value=="R1" and detail.cell(3,2).value=="R2"
    assert detail.cell(3,7).value=="未获取" and detail.cell(3,9).value==0
    assert book["Issue summary"].cell(2,5).value==2
    text="".join(str(c.value or "") for row in detail for c in row)
    assert text.count("完整描述")==800  # complete text retained for both member blocks
    book.close()


def test_review_row_height_fits_wrapped_summary_not_only_image_height():
    smt=fixture();smt["object_findings"][0]["reason"]="说明"*100
    book=build_review_workbook("smt",smt=smt,board_meta={"report_layout":"concise"})
    format_workbook(book)
    assert book["Issue summary"].row_dimensions[2].height>100
    assert all(book["Issue1"].row_dimensions[row].height>=282 for _,row,_ in book["Issue1"]._issue_picture_rows)
    book.close()


def test_review_report_cancellation_does_not_suppress_task_cancelled():
    from src.infrastructure.cancellation import CancellationToken,TaskCancelled,task_scope
    import pytest
    token=CancellationToken()
    with pytest.raises(TaskCancelled):
        with task_scope(token):
            token.cancel();build_review_workbook("smt",smt=fixture(),board_meta={"report_layout":"detailed"})


def test_combined_review_has_one_shared_summary_with_both_scopes(tmp_path):
    from tools.test_issue_pictures import pcb_fixture
    book=build_review_workbook("dfm",pcb=pcb_fixture(tmp_path),smt=fixture(),board_meta={"report_layout":"concise"})
    assert book.sheetnames.count("Issue summary")==1
    labels=[book["Issue summary"].cell(r,2).value for r in range(2,book["Issue summary"].max_row+1)]
    assert any(value.startswith("PCB") for value in labels) and any(value.startswith("SMT") for value in labels)
    assert "Issue1" in book.sheetnames and "Issue2" in book.sheetnames
    book.close()


def test_reference_snapshot_unknown_frame_never_falls_back_to_other_copper():
    from shapely.geometry import box
    pcb=dict(geometry_sources={"A":dict(kind="ipc2581",path="missing.xml",coordinate_frame_id="A")},
        report_geometry_sources={"A":dict(coordinate_frame_id="A",layers=[dict(name="TOP",role="copper",geometry_wkb=box(0,0,2,2).wkb_hex,source="A")])})
    context=IssuePictureContext(pcb=pcb)
    assert context.render(dict(scope="PCB",layer="TOP",x_mm=1,y_mm=1,source_id="A",coordinate_frame_id="B"))[0] is None


def test_review_export_rejects_changed_source_before_writing(tmp_path):
    from src.application.reports import export_report
    from src.infrastructure.snapshots import capture_sources
    import pytest
    source=tmp_path/"source.txt";source.write_text("old")
    pcb=dict(verdict="test",items=[],issues=[],input_fingerprints=capture_sources([source]))
    source.write_text("new");target=tmp_path/"report.xlsx"
    with pytest.raises(ValueError,match="变化"):
        export_report("pcb",target,pcb=pcb,board_meta={"report_layout":"concise"})
    assert not target.exists()


def test_qt_export_defaults_to_pin_and_keeps_existing_layout_choices(tmp_path):
    from PySide6.QtWidgets import QApplication,QComboBox,QDialog
    from src.ui.qt_workbench import QtWorkbench,CheckListWidget
    from tools.test_deep_manufacturing_qt import wait
    app=QApplication.instance() or QApplication([]);window=QtWorkbench()
    window.result=dict(verdict="test",items=[],analyzed_design={"board_name":"fixture"})
    errors=[];window._error=errors.append;captured=[]
    def choose(dialog):
        layouts=next(combo for combo in dialog.findChildren(QComboBox) if combo.findData("concise")>=0)
        assert layouts.currentData()=="pin"
        assert [layouts.itemData(i) for i in range(layouts.count())]==["concise","detailed","engineering","pin"]
        assert all(layouts.findData(name)>=0 for name in ("concise","detailed","engineering"))
        lists=dialog.findChildren(CheckListWidget)
        content=next(view for view in lists if view.count()==9)
        labels=[content.item(i).text() for i in range(content.count())]
        assert content.is_checked(labels.index("Issue summary 汇总"))
        assert content.is_checked(labels.index("对应问题明细（Issue 页 / 定位图）"))
        assert content.is_checked(labels.index("IPC 端子核对"))
        assert not content.is_checked(labels.index("低优先级问题点（低 / Info）"))
        assert not content.is_checked(labels.index("检查范围与缺口"))
        return QDialog.DialogCode.Accepted
    def export(kind,path,pcb,smt,meta):captured.append(meta);return [path]
    try:
        with patch("src.ui.qt_workbench.QDialog.exec",choose),\
             patch("src.ui.qt_workbench.QFileDialog.getSaveFileName",return_value=(str(tmp_path/"review.xlsx"),"")),\
             patch("src.application.reports.export_report",side_effect=export):
            window.export_report();wait(app,lambda:not window.tasks.pending)
        assert not errors and captured[0]["report_layout"]=="pin"
    finally:window.close();app.processEvents()

def content_fixture():
    return dict(verdict="需复核",items=[],issues=[
        dict(code="H",rule="高优先级问题",status="fail",severity="高",description="必须修复",suggestion="修改",picture=False),
        dict(code="L",rule="低优先级提示",status="info",severity="低",description="资料提示",suggestion="",picture=False)],
        ipc_terminal_comparison=[dict(refdes="R1",pin="1",supplied_net="A",manufacturing_net="B",status="review",note="网络不一致")],
        manufacturing_bom_analysis=dict(rows=[dict(refdes="R1",status="review",side="TOP",footprint="0603",part_number="P",issues=["差异"])]),
        placement_comparison=[dict(refdes="R1",status="review",supplied_x_mm=0,supplied_y_mm=0,x_mm=1,y_mm=1,issues=["偏移"])],
        pcb_material_ledger=[dict(kind="odb",path="job.tgz",status="ok",note="")])


def test_default_content_keeps_only_summary_details_and_no_info():
    # A review layout stays slim even when no content map is passed.
    book=build_review_workbook("pcb",pcb=content_fixture(),board_meta={"report_layout":"concise"})
    assert book.sheetnames==["Main","Issue summary","IPC端子核对","Issue1"]
    assert "Info" not in book.sheetnames
    labels=[book["Issue summary"].cell(row,2).value for row in range(2,book["Issue summary"].max_row+1)]
    assert len(labels)==1 and "高优先级问题" in labels[0]
    assert any("不输出低优先级问题" in str(cell.value) for row in book["Main"] for cell in row)
    book.close()


def test_engineering_default_keeps_legacy_full_audit_sheets():
    # Engineering API callers that pass no content keep every audit section.
    from src.adapters.pcb_report import build_dfm_workbook
    book=build_dfm_workbook(content_fixture())
    assert {"Issue summary","IPC端子核对","制造BOM核对","器件坐标核对","PCB资料清单"} <= set(book.sheetnames)
    assert "Info" not in book.sheetnames
    book.close()


def test_content_options_add_ipc_and_low_priority_without_changing_verdict():
    content=dict(ipc_terminal=True,manufacturing_bom=True,placement=True,material_ledger=True,
                 scope_gaps=True,low_priority=True)
    book=build_review_workbook("pcb",pcb=content_fixture(),board_meta={"report_layout":"concise","report_content":content})
    for name in ("IPC端子核对","制造BOM核对","器件坐标核对","PCB资料清单","检查范围与缺口"):
        assert name in book.sheetnames
    assert book["Issue summary"].max_row==2
    gap_text="".join(str(cell.value or "") for row in book["检查范围与缺口"] for cell in row)
    assert "低优先级提示" in gap_text
    assert book["Main"].cell(2,1).value=="报告"
    book.close()


def test_disabling_issue_summary_and_details_removes_hyperlinks():
    content=dict(issue_summary=False,issue_details=False)
    book=build_review_workbook("pcb",pcb=content_fixture(),board_meta={"report_layout":"concise","report_content":content})
    assert book.sheetnames==["Main","IPC端子核对"]
    assert "Info" not in book.sheetnames
    book.close()


def test_engineering_workbook_never_writes_info_and_respects_ipc_toggle():
    from src.adapters.pcb_report import build_dfm_workbook
    book=build_dfm_workbook(content_fixture(),board_meta={"report_content":{"ipc_terminal":False}})
    assert "Info" not in book.sheetnames
    assert "IPC端子核对" not in book.sheetnames
    book.close()
    book=build_dfm_workbook(content_fixture(),board_meta={"report_content":{"ipc_terminal":True}})
    assert "IPC端子核对" in book.sheetnames and "Info" not in book.sheetnames
    book.close()


def priority_fixture():
    return dict(verdict="需复核", items=[], analyzed_design={"board_name":"PRIORITY"},
        issues=[
            dict(code="L1", rule="L1 最小线宽", status="review", severity="低", unit="mm",
                 capability=0.12, design=0.10, count=2, description="低线宽", suggestion="调整"),
            dict(code="L2", rule="L2 独立铜间距", status="review", severity="低", unit="mm",
                 capability=0.10, design=0.09, count=1, description="低间距", suggestion="调整"),
            dict(code="H1", rule="孔径", status="fail", severity="高", unit="mm",
                 capability=0.80, design=0.60, count=1, description="孔径不足", suggestion="加大")],
        problem_locations=[
            dict(item="L1 最小线宽", severity="低", unit="mm", capability=0.12, layer="L1", x_mm=1, y_mm=2, refdes="R1"),
            dict(item="L1 最小线宽", severity="低", unit="mm", capability=0.12, layer="L1", x_mm=3, y_mm=4, refdes="R2"),
            dict(item="L2 独立铜间距", severity="低", unit="mm", capability=0.10, layer="L2", x_mm=5, y_mm=6, refdes="R3"),
            dict(item="孔径", severity="高", unit="mm", capability=0.80, layer="L1", x_mm=7, y_mm=8, refdes="R4")],
        issue_summary={"高":1,"低":2,"总计":3})


def test_low_priority_filter_keeps_only_explicitly_selected_finding():
    from src.adapters.workbench_report import filter_report_priority
    from src.domain.report_priority import report_keep_key
    pcb=priority_fixture()
    keep=[report_keep_key(pcb["issues"][0])]
    filtered,_=filter_report_priority(pcb,None,keep)
    assert [row["rule"] for row in filtered["issues"]]==["L1 最小线宽","孔径"]
    assert [(row["item"],row["refdes"]) for row in filtered["problem_locations"]]==[
        ("L1 最小线宽","R1"),("L1 最小线宽","R2"),("孔径","R4")]
    assert filtered["issue_summary"]["低"]==1
    assert "单独保留 1 条" in filtered["report_filter_note"]
    hidden,_=filter_report_priority(pcb,None,[])
    assert hidden["issue_summary"]["低"]==0 and len(hidden["issues"])==1


def test_concise_review_outputs_only_selected_low_priority_finding():
    from src.domain.report_priority import report_keep_key
    pcb=priority_fixture()
    content=dict(issue_summary=True,issue_details=True,low_priority=False)
    book=build_review_workbook("pcb",pcb=pcb,board_meta={"report_layout":"concise","report_content":content,
        "report_keep_low_priority":[report_keep_key(pcb["issues"][0])]})
    labels=[book["Issue summary"].cell(row,2).value for row in range(2,book["Issue summary"].max_row+1)]
    assert any("L1 最小线宽" in str(value) for value in labels)
    assert not any("L2 独立铜间距" in str(value) for value in labels)
    cover=[book["Main"].cell(row,1).value for row in range(1,book["Main"].max_row+1)]
    assert "低优先级单独输出类别" in cover
    book.close()


def test_csv_and_json_stay_complete_when_low_priority_is_hidden_in_excel(tmp_path):
    from src.adapters.workbench_report import export_report
    import json
    pcb=priority_fixture()
    meta=dict(report_layout="concise",report_content={"issue_summary":True,"issue_details":True,
        "low_priority":False},hide_low_priority=True)
    export_report("pcb",tmp_path/"complete.csv",pcb=pcb,board_meta=meta)
    csv_text=(tmp_path/"complete.csv").read_text(encoding="utf-8-sig")
    assert "L1 最小线宽" in csv_text and "L2 独立铜间距" in csv_text
    export_report("pcb",tmp_path/"complete.json",pcb=pcb,board_meta=meta)
    payload=json.loads((tmp_path/"complete.json").read_text(encoding="utf-8"))
    assert [row["rule"] for row in payload["pcb"]["issues"]]==["L1 最小线宽","L2 独立铜间距","孔径"]
    export_report("pcb",tmp_path/"hidden.xlsx",pcb=pcb,board_meta=meta)
    workbook=load_workbook(tmp_path/"hidden.xlsx")
    labels=[workbook["Issue summary"].cell(row,2).value
            for row in range(2,workbook["Issue summary"].max_row+1)]
    assert any("孔径" in str(value) for value in labels)
    assert not any("L1 最小线宽" in str(value) for value in labels)
    workbook.close()
