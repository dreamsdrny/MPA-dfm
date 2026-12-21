"""Synthetic-only 0.0.2 compact cover, Valor-like queue and review integrity."""
from copy import deepcopy
import re
from unittest.mock import patch

import pytest
from openpyxl import load_workbook

from src.adapters.delivery_review import MAIN_FIELDS, SUMMARY_HEADERS, advice
from src.adapters.review_report import build_review_workbook
from src.excel_layout import format_workbook
from tools.test_delivery_001 import sample


def build(pcb=None, **meta):
    return format_workbook(build_review_workbook("pcb", pcb or sample(), board_meta=dict(report_style="delivery_v3", **meta)))


def assert_links(book):
    for ws in book:
        for row in ws:
            for cell in row:
                if not cell.hyperlink:
                    continue
                match = re.fullmatch(r"#'([^']+)'!([A-Z]+)(\d+)", cell.hyperlink.target)
                assert match, cell.hyperlink.target
                assert match[1] in book
                assert book[match[1]].cell(int(match[3]), __import__('openpyxl').utils.column_index_from_string(match[2])).value is not None


def test_main_only_requested_rows_no_navigation_gallery(tmp_path):
    pcb = sample();pcb['report_filter_note'] = '合成筛选说明'
    book = build(pcb, board_name='Synthetic')
    main = book['Main']
    assert main.max_column == 2 and main.max_row == 15
    assert [main.cell(r, 1).value for r in range(1, 16)] == ['项目', *MAIN_FIELDS]
    assert main['B15'].value == '合成筛选说明'
    assert not main._images and not main.merged_cells.ranges
    assert main.page_setup.fitToHeight == 1
    assert all(main.cell(r,2).alignment.horizontal=='left' for r in (8,9,10,11))
    assert_links(book)
    path = tmp_path/'compact.xlsx';book.save(path);book.close()
    saved = load_workbook(path)
    assert saved['Main'].max_row == 15
    assert_links(saved);saved.close()


def test_nine_column_summary_matches_reference_without_combined_columns():
    book = build()
    ws = book['Issue summary']
    assert tuple(c.value for c in ws[1]) == SUMMARY_HEADERS
    assert ws.max_column == 9 and ws['F2'].value == 3
    assert ws['G2'].value == '中'
    assert ws['H2'].value == '打开 / 需复核'
    assert ws['I2'].value == '' and ws['I2'].comment
    assert ws['G2'].fill.fgColor.rgb.endswith('FFC391')
    assert ws['B2'].font.underline == 'single'
    assert ws['B2'].hyperlink.target == "#'Issue1'!A1"
    assert ws['B2'].alignment.vertical == 'center'
    assert ws['F2'].comment and '3条' in ws['F2'].comment.text
    assert str(ws.page_setup.paperSize) == ws.PAPERSIZE_A3
    assert_links(book);book.close()


@pytest.mark.parametrize('layout', ['concise', 'detailed'])
def test_issue_contains_specific_details_improvements_and_all_member_ids(layout, tmp_path):
    pcb = sample();before = deepcopy(pcb)
    book = build(pcb, report_layout=layout)
    page = book['Issue1']
    text = '\n'.join(str(c.value or '') for row in page for c in row)
    assert all(s in text for s in ('具体内容', '工程建议', '改进方向与复核', '建议尚未执行', '封装缺失', 'DNP未明确', '面别缺失'))
    for member in pcb['problem_locations']:
        assert member['finding_id'] in '\n'.join(c.comment.text for row in page for c in row if c.comment)
    assert page['A2'].hyperlink.target == "#'Issue summary'!B2"
    assert pcb == before
    assert_links(book)
    path = tmp_path/f'{layout}.xlsx';book.save(path);book.close()


@pytest.mark.parametrize('summary,details', [(False,False),(False,True),(True,False),(True,True)])
def test_all_content_options_have_no_dangling_hyperlinks(summary, details):
    book = build(report_content=dict(issue_summary=summary, issue_details=details))
    assert ('Issue summary' in book) == summary
    assert ('Issue1' in book) == details
    assert book['Main'].max_row == 15
    assert_links(book);book.close()


def test_summary_picture_works_without_detail_sheet(tmp_path):
    from tools.test_review_report import fixture
    from PIL import Image
    for details in (False, True):
        book = format_workbook(build_review_workbook('smt', smt=fixture(), board_meta=dict(report_style='delivery_v3', report_content=dict(issue_details=details))))
        ws = book['Issue summary']
        assert len(ws._images) == 1
        assert Image.open(ws._images[0].ref).size == (1200, 720)
        assert ws._images[0].width == 200 and ws.row_dimensions[2].height >= 132
        assert ws['C2'].value == ''
        assert_links(book);book.save(tmp_path/f'picture-{details}.xlsx');book.close()


def test_image_budget_never_removes_records():
    with patch('src.adapters.delivery_report.MAX_REVIEW_IMAGES', 0):
        book = build()
    assert '预算' in book['Issue summary']['C2'].value
    text = '\n'.join(c.comment.text for row in book['Issue1'] for c in row if c.comment)
    assert all(m['finding_id'] in text for m in sample()['problem_locations'])
    book.close()


def test_summary_no_geometry_explicit_not_fake_picture():
    book = build()
    assert not book['Issue summary']._images
    assert '未获取' in book['Issue summary']['C2'].value
    assert not book['Issue1']._images
    book.close()


@pytest.mark.parametrize('field,word', [('gerber_copper_spacing','连通性'),('gerber_silk_width','笔画'),('gerber_silk_mask','开窗'),('native_pth_wall_spacing','不要求移动')])
def test_family_advice_is_specific_and_does_not_copy_reference_limits(field, word):
    result, close = advice(dict(label='Synthetic', members=[dict(field=field)]))
    assert word in result and close
    assert '0.508' not in result and '0.8' not in result


def test_no_issues_has_clear_scope_notice():
    book = build(dict(verdict='未完成', items=[], issues=[], problem_locations=[]))
    assert 'Issue1' not in book
    assert book['Main']['B8'].value == 0
    assert '不代表' in book['Issue summary']['D2'].value
    assert_links(book);book.close()


def test_gaps_blockers_and_fingerprints_not_lost_or_crowd_main():
    pcb = sample()
    pcb.update(release_blockers=['NOT_FULL_PASS'], linked_source_fingerprints=[dict(path='synthetic.csv',sha256='synthetic-hash')])
    pcb['issues'].append(dict(rule='资料缺口',status='missing',severity='中',code='GAP',description='缺少合成资料'))
    book = build(pcb,report_content=dict(low_priority=True,scope_gaps=True))
    assert book['Main'].max_row == 15 and book['Main']['B11'].value == 1
    audit = '\n'.join(str(c.value or '') for row in book['分析依据'] for c in row)
    assert all(s in audit for s in ('NOT_FULL_PASS','synthetic-hash','缺少合成资料'))
    book.close()


def test_untrusted_strings_never_formulas_after_save(tmp_path):
    pcb = dict(verdict='review',items=[],issues=[dict(code='X',rule='=NOW()',status='review',severity='中',description='=HYPERLINK("file:///bad")',picture=False)])
    book = build(pcb,board_name='=1+1')
    assert not any(c.data_type=='f' for s in book for row in s for c in row)
    path=tmp_path/'literal.xlsx';book.save(path);book.close();saved=load_workbook(path)
    assert not any(c.data_type=='f' for s in saved for row in s for c in row)
    assert saved['Main']['B4'].value=='=1+1';saved.close()


def test_member_pass_and_category_open_are_not_conflated():
    from src.adapters.delivery_review import representative_text
    text=representative_text(dict(status='打开'),dict(status='pass',measured=.4,required=.3,unit='mm'),1)
    assert 'pass' in text and '类别状态：打开' in text and '满足当前范围' in text


def test_readable_detail_labels_and_long_newline_text_not_lost():
    from openpyxl import Workbook
    from src.adapters.delivery_review import detail_text
    from src.adapters.review_report import _sheet
    book=Workbook();book.remove(book.active)
    ws=_sheet(book,'Synthetic',['']*12,[8,18,12,18,12,20,13,13,16,16,12,65])
    text='\n'.join('完整长行'+str(i) for i in range(40))
    detail_text(ws,'改进方向与复核',text)
    assert ''.join(str(ws.cell(r,3).value or '') for r in range(2,ws.max_row+1))==text
    assert all(any(m.min_col==1 and m.max_col==2 and m.min_row==r for m in ws.merged_cells.ranges) for r in range(2,ws.max_row+1))
    book.close()


def test_summary_comments_retain_full_description_when_details_disabled(tmp_path):
    text='完整原始依据'*150
    pcb=dict(verdict='需复核',items=[],issues=[dict(rule='Synthetic',code='S',severity='中',status='review',description=text,picture=False)])
    book=build(pcb,report_content=dict(issue_details=False))
    assert book['Issue summary']['D2'].comment.text==text
    assert len(book['Issue summary']['D2'].value)<len(text)
    path=tmp_path/'comments.xlsx';book.save(path);book.close();saved=load_workbook(path)
    assert saved['Issue summary']['D2'].comment.text==text
    saved.close()


def test_low_priority_filter_count_is_still_visible():
    pcb=sample();pcb['issues'].append(dict(code='LOW',rule='低优先级合成',status='review',severity='低',description='low',picture=False))
    book=build(pcb)
    assert book['Main']['B10'].value==1
    assert 'Issue2' not in book
    book.close()


def test_gui_export_flags_do_not_double_filter_main_counters(tmp_path):
    from src.application.reports import export_report
    pcb=sample();pcb['issues'].append(dict(code='LOW',rule='低优先级合成',status='review',severity='低',description='low',picture=False))
    path=tmp_path/'gui.xlsx'
    export_report('pcb',path,pcb=pcb,board_meta=dict(report_style='delivery_v3',report_layout='concise',hide_low_priority=True))
    book=load_workbook(path)
    assert book['Main']['B10'].value==1
    assert 'Issue2' not in book
    book.close()


@pytest.mark.parametrize('report_layout',['pin','concise'])
def test_qt_export_selects_new_style_end_to_end(tmp_path,report_layout):
    from PySide6.QtWidgets import QApplication
    from src.ui import qt_workbench as mod
    from tools.test_qt_workbench_units import FakeTasks
    app=QApplication.instance() or QApplication([])
    w=mod.QtWorkbench();w.tasks=FakeTasks();w.result=sample()
    w.result['issues'].append(dict(code='LOW',rule='合成低优先级',severity='低',status='review',description='low',picture=False))
    opts=w._report_options(w.result,None)
    assert opts['layout'].currentData()=='pin'
    opts['layout'].setCurrentIndex(opts['layout'].findData(report_layout))
    path=tmp_path/'qt.xlsx'
    try:
        with patch.object(w,'_report_options',return_value=opts),patch.object(opts['dialog'],'exec',return_value=1),patch.object(mod.QFileDialog,'getSaveFileName',return_value=(str(path),'')):
            w.export_report()
        assert path.is_file(),w.report_state.toPlainText()
        book=load_workbook(path)
        if report_layout=='concise':
            assert tuple(c.value for c in book['Issue summary'][1])==SUMMARY_HEADERS
            assert book['Main'].max_row==15 and book['Main']['B10'].value==1
        else:
            from src.adapters.pin_report import HEADERS
            assert tuple(c.value for c in book['Pin问题清单'][1])==HEADERS
            assert {'Pin待复核','分析依据'} <= set(book.sheetnames)
            assert 'Issue summary' not in book and 'Issue1' not in book
            assert book['Main']['B4'].value==w.result['verdict']
        book.close()
    finally:
        opts['dialog'].close();w.close();app.processEvents()
