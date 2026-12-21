"""Six 739 lessons, extra objects, enabled SMT and source-bound report links."""
import pytest

from src.application.reference739_fixture import fixture739,evaluate739,analyze739
from src.application.assembly_reference_fixture import evaluate_fixture
from src.domain.pcba_739 import CHECKS


def rows(result,field):return [r for r in result['checks'] if r['field']==field]


def test_six_requested_and_more_object_checks_are_real():
    result=evaluate739();fields={r['field'] for r in result['checks']}
    assert {'assembly_'+key for key in CHECKS} - {'assembly_test_access'} <= fields
    assert 'pcba_component_spacing' in fields and 'assembly_thermal_ground_pad' in fields
    assert not result['errors']


def test_all_test_pads_in_audit_not_only_failed_points():
    fixture=fixture739();raw=fixture[1]['pcba_requirements']
    raw['test_pads'].append(dict(raw['test_pads'][0],id='TP2',refdes='TP2',min_contact_mm=.1))
    result=evaluate_fixture(fixture)
    ledger=next(r for r in result['coverage'] if r['rule']=='assembly_test_pad_size')['measurements']
    assert len(ledger)==2 and {r['status'] for r in ledger}=={'fail','pass'}
    assert ledger[0]['measured']==pytest.approx(.2)


def test_testpad_no_mask_never_assumes_contactable_copper():
    fixture=fixture739();fixture[0].pop('mask_top')
    from src.domain.pcba_reference import geometry_digest
    fixture[1]['pcba_requirements']['geometry_sha256']=geometry_digest(fixture[0])
    result=evaluate_fixture(fixture)
    assert not rows(result,'assembly_test_pad_size')
    ledger=next(r for r in result['coverage'] if r['rule']=='assembly_test_pad_size')['measurements']
    assert ledger[0]['status']=='missing'


def test_missing_refdes_requires_complete_same_side_text_inventory():
    fixture=fixture739();raw=fixture[1]['pcba_requirements']
    assert any(r['refdes']=='U6' and r['status']=='fail' for r in rows(evaluate_fixture(fixture),'assembly_reference_designator'))
    raw['silkscreen_inventory']['complete']['BOTTOM']=False
    assert not any(r['refdes']=='U6' for r in rows(evaluate_fixture(fixture),'assembly_reference_designator'))
    raw['silkscreen_inventory']['complete']['BOTTOM']=True
    raw['silkscreen_inventory']['records']=[dict(text='U6',side='TOP',confirmed=True)]
    assert any(r['refdes']=='U6' for r in rows(evaluate_fixture(fixture),'assembly_reference_designator'))
    raw['silkscreen_inventory']['records'][0]['side']='BOTTOM'
    assert not any(r['refdes']=='U6' for r in rows(evaluate_fixture(fixture),'assembly_reference_designator'))


def test_dnp_not_reported_as_missing_silkscreen():
    fixture=fixture739();fixture[1]['pcba_requirements']['components'][-1]['dnp']=True
    assert not any(r['refdes']=='U6' for r in rows(evaluate_fixture(fixture),'assembly_reference_designator'))


def test_bottom_white_oil_checks_body_and_actual_trace_separately():
    result=evaluate739();findings=rows(result,'assembly_white_oil_clearance')
    assert len(findings)==2
    assert any(r.get('other_refdes')=='U6' for r in findings)
    assert any(r.get('other_object_id')=='BT1' for r in findings)
    assert all(r['layer']=='copper_bottom' and r['evidence_geometry'] for r in findings)


def test_white_oil_unknown_process_or_wrong_side_cannot_be_hard_fail():
    fixture=fixture739();raw=fixture[1]['pcba_requirements'];raw['white_oil_regions'][0]['process']='silkscreen'
    assert not rows(evaluate_fixture(fixture),'assembly_white_oil_clearance')
    raw['white_oil_regions'][0]['process']='white_oil';raw['white_oil_regions'][0]['side']='TOP'
    assert not any(r.get('other_refdes')=='U6' for r in rows(evaluate_fixture(fixture),'assembly_white_oil_clearance'))


def test_no_universal_thermal_policy_from_reference_picture():
    fixture=fixture739();target=fixture[1]['pcba_requirements']['thermal_pads'][0]
    target['via_policy']='required_filled_capped';fixture[2][0][1].update(capped=True,resin_filled=True)
    result=evaluate_fixture(fixture)
    assert not any('开孔/填孔盖铜' in r['note'] for r in rows(result,'assembly_thermal_ground_pad'))
    target['via_policy']='required_open'
    assert any('开孔/填孔盖铜' in r['note'] and r['status']=='fail' for r in rows(evaluate_fixture(fixture),'assembly_thermal_ground_pad'))


def test_extra_dimensions_and_paste_via_not_just_placeholders():
    result=evaluate739()
    assert rows(result,'assembly_pad_dimensions')[0]['status']=='fail'
    assert rows(result,'assembly_paste_on_via')[0]['status']=='fail'


def test_source_hash_mismatch_stops_new_739_rules():
    fixture=fixture739();fixture[1]['pcba_requirements']['geometry_sha256']='bad'
    assert not any(r['status']=='fail' for r in evaluate_fixture(fixture)['checks'] if r['field'] in {'assembly_'+key for key in CHECKS})


@pytest.mark.parametrize('bad',[True,-1,'bad',float('inf'),float('nan')])
def test_bad_test_point_dimensions_rejected(bad):
    fixture=fixture739();fixture[1]['pcba_requirements']['test_pads'][0]['min_contact_mm']=bad
    with pytest.raises(ValueError):evaluate_fixture(fixture)


def test_current_source_smt_preserves_owner_and_no_full_release(tmp_path):
    from src.application.smt_current_source import analyze_current_smt
    from src.application.qt_workbench import smt_profiles
    from src.infrastructure.snapshots import capture_sources
    pcb=analyze739();source=tmp_path/'synthetic.odb';source.write_bytes(b'SYNTHETIC SOURCE')
    imported=dict(kind='odb',source=str(source),sources=capture_sources([source]))
    doc,baseline=smt_profiles();key=next(iter(doc['profiles']))
    snapshot=dict(doc=doc,key=key,fields=tuple((r['scope'],r['field']) for r in doc['profiles'][key]['rules']),overrides={},baseline=baseline)
    payload=analyze_current_smt(dict(result=pcb),imported,dict(options={}),snapshot)
    smt=payload['smt']
    assert smt['input_brd']=='' and smt['input_brd_sha256'] is None
    assert smt['assembly_findings'] and smt['assembly_coverage'] and smt['assembly_errors']
    assert all(r['picture_owner']=='pcb_source' and r['source_id'] in pcb['geometry_sources'] for r in smt['assembly_findings'])
    assert pcb['overall_run_id']==smt['overall_run_id']


def test_report_links_real_problem_images_and_independent_solutions(tmp_path):
    from src.adapters.review_report import build_review_workbook
    from openpyxl import load_workbook
    result=analyze739()
    book=build_review_workbook('pcb',result,board_meta=dict(report_layout='pin',solution_guides=True))
    assert {'Pin问题清单','Pin待复核','问题证据','工艺解决方案','装配对象问题','测试点尺寸审核'} <= set(book.sheetnames)
    assert book['问题证据']._images
    assert book['测试点尺寸审核'].max_row>=2
    for sheet in book:
        for row in sheet:
            for cell in row:
                if cell.hyperlink:
                    target=cell.hyperlink.target.split("'!",1)[0][2:]
                    assert target in book
    assert not any(c.data_type=='f' for s in book for row in s for c in row)
    path=tmp_path/'linked.xlsx';book.save(path);book.close()
    loaded=load_workbook(path);assert loaded['问题证据']._images;loaded.close()


def test_smt_scope_ui_enabled_and_missing_profile_still_rejected():
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    app=QApplication.instance() or QApplication([]);window=QtWorkbench()
    try:
        assert all(window.scope.model().item(i).isEnabled() for i in (1,2))
        window.smt_doc=None
        with pytest.raises(ValueError,match='SMT能力未加载'):window._smt_snapshot()
    finally:window.close();app.processEvents()


def test_combined_report_does_not_double_count_pcb_consumed_smt_finding(tmp_path):
    from src.application.smt_current_source import analyze_current_smt
    from src.application.qt_workbench import smt_profiles
    from src.infrastructure.snapshots import capture_sources
    from src.adapters.review_report import review_entries
    pcb=analyze739();source=tmp_path/'s';source.write_bytes(b'synthetic')
    doc,_=smt_profiles();key=next(iter(doc['profiles']))
    smt=analyze_current_smt(dict(result=pcb),dict(kind='odb',source=str(source),sources=capture_sources([source])),dict(options={}),
        dict(doc=doc,key=key,fields=(),overrides={}))['smt']
    entries=review_entries(pcb,smt)
    original_ids={r['finding_id'] for r in pcb['problem_locations']}
    assert not any(r.get('finding_id') in original_ids for e in entries if e.get('scope')=='SMT' for r in e.get('members',[]))


def test_gui_dispatches_pcb_plus_smt_and_smt_only_not_just_enabled_menu():
    from unittest.mock import patch
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    app=QApplication.instance() or QApplication([]);window=QtWorkbench();window.tasks=FakeTasks()
    window.imported=dict(kind='odb',source='SYNTHETIC.odb',data={},sources=[])
    captured=[];window.accept_payload=captured.append
    try:
        window.scope.setCurrentIndex(1)
        with patch.object(window,'_smt_snapshot',return_value=dict(doc='snapshot')),patch('src.ui.qt_workbench.analyze_source',return_value=dict(result=dict(verdict='review'),smt=dict(items=[]))) as analyze:
            window.run_analysis()
        assert analyze.call_args.args[3]==dict(doc='snapshot') and captured
        window.scope.setCurrentIndex(2)
        with patch.object(window,'_smt_snapshot',return_value=dict(doc='snapshot')),patch('src.application.qt_settings.run_smt_only',return_value=dict(result=None,smt=dict(items=[]))) as only:
            window.run_analysis()
        only.assert_called_once()
    finally:window.close();app.processEvents()


def test_smt_only_runs_current_source_pipeline(tmp_path):
    from unittest.mock import patch
    from src.application.qt_settings import run_smt_only
    with patch('src.application.qt_workbench.analyze_source',return_value=dict(result={'kept':1},smt={'items':[1]})) as analyze:
        result=run_smt_only(dict(source='s'),{},dict(bom_path='bom'),lambda _:None)
    assert result['result'] is None and result['smt']['items']==[1] and analyze.call_args.args[2]=='bom'


def test_failed_smt_only_does_not_return_pcb_as_smt_success():
    from unittest.mock import patch
    from src.application.qt_settings import run_smt_only
    with patch('src.application.qt_workbench.analyze_source',return_value=dict(result={'kept':1},smt_error='missing objects')):
        with pytest.raises(ValueError,match='SMT分析未完成'):run_smt_only({}, {}, {},lambda _:None)


def test_brd_native_smt_route_uses_existing_hash_bound_workflow(tmp_path):
    from unittest.mock import patch
    from src.application.smt_current_source import analyze_current_smt
    from src.application.qt_workbench import smt_profiles
    from src.infrastructure.snapshots import capture_sources
    pcb=analyze739();source=tmp_path/'s.brd';source.write_bytes(b'synthetic')
    sources=capture_sources([source]);pcb.update(native_extraction={'objects':{},'source_brd_sha256':sources[0]['sha256']},input_brd_sha256=sources[0]['sha256'])
    doc,_=smt_profiles();key=next(iter(doc['profiles']))
    with patch('src.application.overall_analysis.compute_smt_snapshot',return_value=dict(items=[],assembly_findings=[],assembly_coverage=[],input_brd=str(source))) as compute:
        result=analyze_current_smt(dict(result=pcb),dict(kind='brd',source=str(source),sources=sources),dict(options={}),dict(doc=doc,key=key,fields=(),overrides={}))
    assert compute.call_args.args[1]['_input_brd']==str(source) and result['smt']['assembly_errors']


def test_brdbound_object_file_cannot_be_applied_to_independent_odb(tmp_path):
    from src.application.smt_current_source import analyze_current_smt
    from src.infrastructure.snapshots import capture_sources
    source=tmp_path/'odb';source.write_bytes(b'synthetic')
    with pytest.raises(ValueError,match='BRD绑定'):
        analyze_current_smt(dict(result=analyze739()),dict(kind='odb',source=str(source),sources=capture_sources([source])),dict(options={}),dict(evidence_path='brd-only.json'))


def test_deleted_root_resources_are_not_restored_by_notice_generation():
    from src.application.release_notices import notices_text
    text=notices_text()
    assert all(t in text for t in ('PySide6','OpenPyXL','cryptography','LGPL-3.0','Apache-2.0'))


def test_all_new_rules_have_explicit_missing_not_fake_pass():
    from src.application.assembly_reference_fixture import evaluate_fixture
    fixture=fixture739();fixture[1]['pcba_requirements']={}
    result=evaluate_fixture(fixture)
    missing={r['rule'] for r in result['coverage'] if r.get('status')=='missing'}
    assert {'assembly_'+key for key in CHECKS} <= missing


def test_native_test_identity_audited_even_without_user_threshold():
    fixture=fixture739();fixture[1]['pcba_requirements']['test_pads']=[]
    fixture[1]['pcba_actual']=dict(alignment_confirmed=True,test_pads=[dict(refdes='TP_NATIVE',pin='1',side='TOP',
        outline=fixture[1]['pad_geometry']['pads'][0]['outline'],source='SYNTHETIC_NATIVE_IDENTITY')])
    result=evaluate_fixture(fixture)
    ledger=next(r for r in result['coverage'] if r['rule']=='assembly_test_pad_size')['measurements']
    assert ledger[0]['refdes']=='TP_NATIVE' and ledger[0]['status']=='missing'


def test_native_complete_text_inventory_can_review_missing_designator():
    fixture=fixture739();raw=fixture[1]['pcba_requirements'];raw['components']=[];raw['silkscreen_inventory']={}
    fixture[1]['pcba_actual']=dict(alignment_confirmed=True,source='SYNTHETIC_EXTRACTA',silkscreen_complete=True,silkscreen_records=[],
        components=[dict(refdes='U_NO_TEXT',side='TOP',x_mm=3,y_mm=3)])
    result=evaluate_fixture(fixture)
    assert any(r['refdes']=='U_NO_TEXT' and r['status']=='warn_limit' for r in rows(result,'assembly_reference_designator'))


def test_incomplete_silkscreen_record_never_proves_absent_text():
    fixture=fixture739();raw=fixture[1]['pcba_requirements']
    raw['silkscreen_inventory']['records']=[dict(side='BOTTOM',text='U6',confirmed=False)]
    assert not any(r['refdes']=='U6' for r in rows(evaluate_fixture(fixture),'assembly_reference_designator'))


def test_explicit_pin_via_policy_not_generic_thermal_ban():
    fixture=fixture739();raw=fixture[1]['pcba_requirements']
    result=evaluate_fixture(fixture)
    assert rows(result,'assembly_via_in_pad')[0]['pin']=='EP'
    assert rows(result,'assembly_via_in_pad')[0]['status']=='fail'
    raw['pads'][-1]['via_in_pad_policy']='filled_capped_only';fixture[2][0][1].update(capped=True,resin_filled=True)
    assert not rows(evaluate_fixture(fixture),'assembly_via_in_pad')


def test_gui_combined_smt_error_preserves_pcb_result():
    from unittest.mock import patch
    from src.application.qt_workbench import analyze_source
    imported=dict(kind='odb',source='synthetic',sources=[]);settings=dict(multi_source=False)
    with patch('src.application.qt_workbench._analyze_source',return_value=dict(result=dict(items=[]))),patch('src.application.pcb_joint_analysis.attach_joint_analysis',side_effect=lambda payload,*a,**kw:payload),patch('src.application.smt_current_source.analyze_current_smt',side_effect=ValueError('object mismatch')):
        result=analyze_source(imported,settings,smt_snapshot={'doc':'synthetic'})
    assert result['result']==dict(items=[]) and result['smt_error']=='object mismatch'


def test_private_native_flag_in_user_requirement_cannot_bypass_hash():
    fixture=fixture739();fixture[1]['pcba_requirements']['test_pads'][0]['_native_identity']=True
    fixture[1]['pcba_requirements']['geometry_sha256']='wrong'
    with pytest.raises(ValueError,match='原生身份'):evaluate_fixture(fixture)


def test_test_access_uses_same_side_real_body_overlap():
    from shapely.geometry import box
    fixture=fixture739()
    fixture[1]['pcba_requirements']['bodies'].append(dict(refdes='COVER',side='TOP',confirmed=True,source='SYNTHETIC_BODY',outline=list(box(4.5,1.9,4.9,2.3).exterior.coords)))
    result=evaluate_fixture(fixture)
    assert any(r.get('other_refdes')=='COVER' for r in rows(result,'assembly_test_access'))
