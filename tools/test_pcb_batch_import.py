"""Synthetic mixed sources: classification, transactional GUI and supplier checks."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from src.application.pcb_import_plan import plan_inputs, import_plan
from src.application.qt_workbench import analyze_source
from src.infrastructure.snapshots import capture_sources
from tools.test_pcb_object_checks import odb_job
from tools.test_pcb_geometry_checks import region, rectangle
from tools.test_pcb_two_routes import settings


def files(tmp_path):
    odb=tmp_path/'job.zip';odb_job(odb)
    art=tmp_path/'TOP.art';art.write_text(region(rectangle(0,0,3,3),'Copper,L1,Top'),encoding='utf-8')
    bom=tmp_path/'bom.csv';bom.write_text('refdes,footprint,part_number,side\nR1,CHIP,P1,TOP\nR2,CHIP,P2,TOP\n',encoding='utf-8')
    coords=tmp_path/'coordinates.txt';coords.write_text('REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\nR1,0,0,0,TOP,CHIP\n',encoding='utf-8')
    return odb,art,bom,coords


def test_mixed_files_classify_content_not_archive_name(tmp_path):
    from src.adapters.pcb_input_detection import detect_input
    odb,art,bom,coords=files(tmp_path)
    assert [detect_input(p) for p in (odb,art,bom,coords)]==['odb','gerber_file','bom','coordinates']
    renamed=tmp_path/'looks-like-gerber.tgz';renamed.write_bytes(odb.read_bytes())
    assert detect_input(renamed)=='odb'
    plan=plan_inputs([odb,art,bom,coords]);batch=import_plan(plan)
    assert batch['primary']['kind']=='odb'
    assert {r['kind'] for r in batch['supplements']}=={'gerber','coordinates'}
    assert len(batch['bom']['rows'])==2


def test_batch_all_real_manufacturing_engines_execute_and_supplier_is_preserved(tmp_path):
    odb,art,bom,coords=files(tmp_path);batch=import_plan(plan_inputs([art,bom,coords,odb]))
    s=settings(tmp_path);s.update(multi_source=True,supplements=batch['supplements'],bom_sources=batch['bom']['input_fingerprints'])
    result=analyze_source(batch['primary'],s,batch['bom']['path'])
    r=result['result'];ledger=r['source_analyses']
    assert {x['kind'] for x in ledger}=={'odb','gerber'} and all(x['status']=='checked' for x in ledger)
    assert r['supplier_assessment']['factory']=='hongban'
    assert r['supplier_assessment']['sources_checked']==2 and not r['releasable']
    assert len(result['models'])==2
    assert len({m['model']['coordinate_frame_id'] for m in result['models']})==2
    assert {x['path'] for x in ledger}=={batch['primary']['source'],next(r['source'] for r in batch['supplements'] if r['kind']=='gerber')}
    assert all(x.get('input_source_id') for x in r['source_inspection_states'])
    assert Path(r['pcb_run_snapshot']).is_file()
    from src.application.reports import export_report
    from openpyxl import load_workbook
    path=tmp_path/'mixed.xlsx'
    export_report('pcb',path,pcb=r,board_meta=dict(report_layout='concise',report_style='delivery_v3'))
    book=load_workbook(path);audit='\n'.join(str(c.value or '') for row in book['分析依据'] for c in row)
    assert 'PCB厂商综合评估' in audit and 'ODB独立来源' in audit and 'GERBER独立来源' in audit
    assert book['Main'].max_row==15
    book.close()


def test_brd_plus_odb_and_gerber_all_schedule_even_if_native_tools_fail(tmp_path):
    from src.application.pcb_multi_source import analyze_sources
    odb,art,_,_=files(tmp_path)
    batch=import_plan(plan_inputs([odb,art]))
    board=tmp_path/'board.brd';board.write_bytes(b'synthetic')
    brd=dict(kind='brd',source=str(board.resolve()),sources=capture_sources([board]),data={})
    s=settings(tmp_path);s['supplements']=[batch['primary'],*batch['supplements']]
    from src.application.qt_workbench import analyze_source as real_analyze
    calls=[]
    def call(record,*args,**kwargs):
        calls.append(record['kind'])
        if record['kind']=='brd':raise ValueError('native export unavailable')
        return real_analyze(record,*args,**kwargs)
    with patch('src.application.qt_workbench.analyze_source',side_effect=call):
        r=analyze_sources(brd,s)['result']
    assert calls==['brd','odb','gerber']
    assert r['source_analyses'][0]['status']=='incomplete'
    assert r['supplier_assessment']['sources_total']==3 and not r['releasable']
    assert any('native export unavailable' in n for n in r['release_blockers'])


def test_two_brd_and_multiple_bom_rejected_no_silent_overwrite(tmp_path):
    odb,_,bom,_=files(tmp_path)
    one=tmp_path/'one.brd';one.write_bytes(b'a');two=tmp_path/'two.brd';two.write_bytes(b'b')
    with pytest.raises(ValueError,match='多个BRD'):plan_inputs([one,two])
    other=tmp_path/'bom2.csv';other.write_bytes(bom.read_bytes())
    with pytest.raises(ValueError,match='多个BOM'):plan_inputs([odb,bom,other])


def test_incremental_dedup_preserves_odb_bom_and_existing_films(tmp_path):
    odb,art,bom,_=files(tmp_path)
    batch=import_plan(plan_inputs([odb,art,bom]))
    existing=[batch['primary'],*batch['supplements']]
    repeat=plan_inputs([odb,bom],existing,batch['bom'])
    assert not repeat['entries'] and len(repeat['duplicates'])==2
    bottom=tmp_path/'BOTTOM.art';bottom.write_text(region(rectangle(0,0,3,3),'Copper,L2,Bot'),encoding='utf-8')
    plan=plan_inputs([bottom],existing,batch['bom']);next_batch=import_plan(plan)
    assert next_batch['primary']['source']==batch['primary']['source']
    assert next_batch['bom']['path']==str(bom)
    gerber=next(r for r in next_batch['supplements'] if r['kind']=='gerber')
    assert set(gerber['selected_paths'])=={str(art),str(bottom)}
    assert len(gerber['data']['layers'])==2


def test_steps_are_explicit_and_prepared_sources_not_reparsed(tmp_path):
    from tools.test_deep_manufacturing_qt import ipc_fixture
    p=ipc_fixture(tmp_path/'multi.xml')
    p.write_text(p.read_text(encoding='utf-8').replace('</CadData>','<Step name="OTHER"/></CadData>'),encoding='utf-8')
    plan=plan_inputs([p]);pending=import_plan(plan)
    assert pending['status']=='needs_step'
    key=pending['pending'][0]['key']
    batch=import_plan(plan,{key:'PCB'},pending['prepared'])
    assert batch['primary']['data']['selected_step']=='PCB'


def test_wrong_units_bad_archives_unknown_excel_fail_before_commit(tmp_path):
    from src.adapters.pcb_input_detection import detect_input
    odb,_,_,_=files(tmp_path)
    bad=tmp_path/'placement.csv';bad.write_text('REFDES,X,Y\nR1,1,2\n',encoding='utf-8')
    assert detect_input(bad)=='coordinates'
    with pytest.raises(ValueError,match='单位'):import_plan(plan_inputs([odb,bad]))
    archive=tmp_path/'bad.zip'
    with ZipFile(archive,'w') as z:z.writestr('../TOP.art','%FSLAX24Y24*%')
    with pytest.raises(ValueError,match='路径'):plan_inputs([archive])
    from openpyxl import Workbook
    x=tmp_path/'reference.xlsm';w=Workbook();w.active.append(['报告','结论']);w.save(x);w.close()
    with pytest.raises(ValueError,match='BOM'):plan_inputs([odb,x])


def test_no_native_or_manufacturing_source_and_orphan_drill_rejected(tmp_path):
    p=tmp_path/'bom.csv';p.write_text('refdes,quantity\nR1,1\n',encoding='utf-8')
    with pytest.raises(ValueError,match='主来源'):plan_inputs([p])
    drill=tmp_path/'holes.drl';drill.write_text('M48\nMETRIC,TZ\nT01C0.3\n%\nT01\nX0Y0\nM30\n',encoding='utf-8')
    with pytest.raises(ValueError,match='NC文件'):plan_inputs([drill])


def test_selected_nc_is_staged_with_films_no_adjacent_files_added(tmp_path):
    _,art,_,_=files(tmp_path)
    drill=tmp_path/'holes.drl';drill.write_text('M48\nMETRIC,TZ\nT01C0.3\n%\nT01\nX0Y0\nM30\n',encoding='utf-8')
    batch=import_plan(plan_inputs([art,drill]))
    record=batch['primary']
    assert set(record['selected_paths'])=={str(art),str(drill)}
    assert {p.name for p in Path(record['source']).iterdir()}=={art.name,drill.name}


def test_changed_prepared_and_retained_sources_rejected(tmp_path):
    odb,_,_,_=files(tmp_path);plan=plan_inputs([odb]);odb.write_bytes(b'changed')
    with pytest.raises(ValueError,match='变化'):import_plan(plan)


def test_multiple_odb_steps_keep_separate_models_and_bom_ids(tmp_path):
    from src.adapters.review_report import review_entries
    from src.adapters.delivery_report import consolidate_entries
    odb,_,bom,_=files(tmp_path)
    # Real explicit differences, not absent optional columns, produce Issues.
    # Keep this test's original multi-source grouping/isolation guarantee.
    bom.write_text('refdes,footprint,part_number,side\nR1,WRONG,P1,TOP\nR2,WRONG,P2,TOP\n',encoding='utf-8')
    second=tmp_path/'other-job.zip';odb_job(second)
    batch=import_plan(plan_inputs([odb,second,bom]))
    s=settings(tmp_path);s.update(multi_source=True,supplements=batch['supplements'],bom_sources=batch['bom']['input_fingerprints'])
    payload=analyze_source(batch['primary'],s,batch['bom']['path']);r=payload['result']
    assert len(payload['models'])==2 and len(r['source_analyses'])==2
    assert len(r['source_bom_analyses'])==2
    assert {row['comparison_source'] for row in r['manufacturing_bom_analysis']['rows']}=={str(odb),str(second)}
    assert len(r['layer_measurements'])==sum(len(m['model']['layers'])>0 for m in payload['models'])*2
    groups=[e for e in consolidate_entries(review_entries(r)) if 'BOM' in e['label']]
    assert len({e['source_id'] for e in groups})==2
    assert len({m['finding_id'] for e in groups for m in e.get('members',[])})==sum(len(e.get('members',[])) for e in groups)


def test_multiple_odb_sparse_bom_associations_do_not_create_fake_issues(tmp_path):
    odb,_,bom,_=files(tmp_path)
    second=tmp_path/'other-job.zip';odb_job(second)
    batch=import_plan(plan_inputs([odb,second,bom]))
    s=settings(tmp_path);s.update(multi_source=True,supplements=batch['supplements'],bom_sources=batch['bom']['input_fingerprints'])
    r=analyze_source(batch['primary'],s,batch['bom']['path'])['result']
    assert len(r['source_bom_analyses'])==2
    assert all(not a['findings'] and a['refdes_matched']==2 for a in r['source_bom_analyses'])
    rows=r['manufacturing_bom_analysis']['rows']
    assert len(rows)==4 and {row['comparison_source'] for row in rows}=={str(odb),str(second)}
    assert all(row['verification']['material']=='unverified' and row['physical_model']['compatibility']=='unverified' for row in rows)
    assert not any(i.get('rule','').startswith('BOM/') for i in r['issues'])


def test_fail_from_one_source_cannot_be_cancelled_by_pass_other_source(tmp_path):
    from src.application.pcb_multi_source import analyze_sources
    from src.adapters.pcb_configuration import capability_fingerprint
    paths=[tmp_path/'a.zip',tmp_path/'b.zip']
    for p in paths:p.write_bytes(b'synthetic')
    records=[dict(kind='odb',source=str(p),data={},sources=capture_sources([p])) for p in paths]
    def run(record,*args,**kwargs):
        fail=record['source']==str(paths[1])
        return dict(result=dict(factory='hongban',rule_sha256=capability_fingerprint('hongban'),items=[dict(status='fail' if fail else 'pass')],
             release_blockers=[],coverage=dict(total=1,checked=1,ratio=1),inspection_states=[],input_fingerprints=record['sources'],verdict='fail' if fail else 'pass'))
    s=settings(tmp_path);s['supplements']=[records[1]]
    with patch('src.application.qt_workbench.analyze_source',side_effect=run):payload=analyze_sources(records[0],s)
    assert payload['result']['verdict_code']=='fail' and not payload['result']['supplier_assessment']['releasable']


def test_cancellation_and_input_mutation_escape_per_source_recovery(tmp_path):
    from src.application.pcb_multi_source import analyze_sources
    from src.infrastructure.cancellation import TaskCancelled
    p=tmp_path/'a.zip';p.write_bytes(b'old');record=dict(kind='odb',source=str(p),data={},sources=capture_sources([p]))
    with patch('src.application.qt_workbench.analyze_source',side_effect=TaskCancelled('cancel')):
        with pytest.raises(TaskCancelled):analyze_sources(record,settings(tmp_path))
    def mutate(*args,**kwargs):p.write_bytes(b'new');raise ValueError('parser failed')
    with patch('src.application.qt_workbench.analyze_source',side_effect=mutate):
        with pytest.raises(ValueError,match='变化'):analyze_sources(record,settings(tmp_path))


def test_duplicate_layer_roles_fail_instead_of_merging_versions(tmp_path):
    _,art,_,_=files(tmp_path);other=tmp_path/'other.art';other.write_bytes(art.read_bytes())
    with pytest.raises(ValueError,match='重复图层'):import_plan(plan_inputs([art,other]))


def test_rar_odb_detected_by_structure(tmp_path):
    from tools.test_delivery_001 import rar4
    from src.adapters.pcb_input_detection import detect_input
    p=rar4(tmp_path/'gerber-name.rar',[('job/matrix/matrix',b'UNITS=MM\n')])
    assert detect_input(p)=='odb'


def test_content_identification_does_not_match_payload_inside_zip(tmp_path):
    from src.adapters.pcb_input_detection import detect_input
    p=tmp_path/'payload.bin'
    with ZipFile(p,'w') as z:z.writestr('TOP.art',region(rectangle(0,0,3,3),'Copper,L1,Top'))
    assert detect_input(p)=='gerber'
    assert import_plan(plan_inputs([p]))['primary']['data']['layers']


def test_brd_success_and_manufacturing_checks_both_preserved(tmp_path):
    from src.application.pcb_multi_source import analyze_sources
    from src.adapters.pcb_configuration import capability_fingerprint
    odb,_,_,_=files(tmp_path);batch=import_plan(plan_inputs([odb]))
    board=tmp_path/'board.brd';board.write_bytes(b'synthetic')
    record=dict(kind='brd',source=str(board),sources=capture_sources([board]),data={})
    real=analyze_source
    def run(source,*args,**kwargs):
        if source['kind']!='brd':return real(source,*args,**kwargs)
        return dict(result=dict(factory='hongban',rule_sha256=capability_fingerprint('hongban'),items=[dict(status='fail',field='synthetic_brd')],
                    release_blockers=['BRD原生范围'],input_fingerprints=source['sources'],input_brd=str(board),verdict='不通过'))
    s=settings(tmp_path);s['supplements']=[batch['primary']]
    with patch('src.application.qt_workbench.analyze_source',side_effect=run):payload=analyze_sources(record,s)
    assert {x['kind'] for x in payload['result']['source_analyses']}=={'brd','odb'}
    assert any(x.get('field')=='synthetic_brd' for x in payload['result']['items'])
    assert payload['result']['verdict_code']=='fail'


def test_nonprimary_source_never_inherits_primary_xy_policies(tmp_path):
    from src.application.pcb_multi_source import analyze_sources
    from src.adapters.pcb_configuration import capability_fingerprint
    paths=[tmp_path/'a.zip',tmp_path/'b.zip']
    for p in paths:p.write_bytes(b'synthetic')
    records=[dict(kind='odb',source=str(p),sources=capture_sources([p]),data={}) for p in paths]
    options=[]
    def run(record,current,*args,**kwargs):
        options.append(current['options'])
        return dict(result=dict(factory='hongban',rule_sha256=capability_fingerprint('hongban'),items=[],release_blockers=[],input_fingerprints=record['sources'],verdict='需复核'))
    s=settings(tmp_path);s.update(supplements=[records[1]],options=dict(pad_geometry={'fake':'primary-only'},scan_limits=dict(max_candidates=100,max_findings=100)))
    with patch('src.application.qt_workbench.analyze_source',side_effect=run):r=analyze_sources(records[0],s)['result']
    assert 'pad_geometry' in options[0] and 'pad_geometry' not in options[1]
    assert any('未套用' in n for n in r['release_blockers'])


def test_availability_refreshes_stale_percent_without_erasing_fail_or_partial():
    from src.domain.inspection_state import reconcile_inspections
    from src.domain.verdict import finalize_verdict
    r=dict(items=[dict(field='min_spacing',status='fail',design=.01,item='gap')],coverage=dict(total=18,checked_items=list('ABCD'),missing_items=[],ratio=.22),
           release_blockers=['数据可用率 22% 低于 60%，仍需补充；不代表算法覆盖率','不可全板放行'])
    reconcile_inspections(r);assert any('4/18' in t for t in r['release_blockers'])
    r['coverage']['checked_items']=list('ABCDEFGHIJKLMNOPQR');reconcile_inspections(r);finalize_verdict(r)
    assert not any('22%' in t for t in r['release_blockers'])
    assert r['verdict_code']=='fail' and '不可全板放行' in r['release_blockers']
    r['coverage']['checked_items']=list('ABCD');reconcile_inspections(r)
    assert sum('4/18' in t for t in r['release_blockers'])==1
    before=deepcopy(r['release_blockers']);reconcile_inspections(r);assert before==r['release_blockers']


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_qt_mixed_selection_commits_once_without_auto_analysis(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    odb,art,bom,coords=files(tmp_path)
    w=QtWorkbench();w.tasks=FakeTasks();errors=[];w._error=errors.append
    try:
        with patch('src.ui.qt_workbench.QDialog.exec',return_value=1),patch('src.ui.qt_workbench.QFileDialog.getOpenFileNames',return_value=([str(p) for p in (art,odb,bom,coords)],'')):
            w.browse_source()
        assert not errors and w.batch_mode and w.imported['kind']=='odb'
        assert len(w.supplements)==2 and w.bom['path']==str(bom)
        assert w.result is None and w.input_model.rowCount()==4
        before=deepcopy(w.imported)
        bad=tmp_path/'bad.xml';bad.write_text('bad',encoding='utf-8')
        w.load_source_set([str(bad)])
        assert w.imported==before and errors and w.bom['path']==str(bom)
        with patch('src.ui.qt_workbench.analyze_source',return_value={'result':{'verdict':'需复核'}}) as analyze,patch.object(w,'accept_payload'):
            w.run_analysis()
            assert analyze.call_args.args[1]['multi_source'] is True
    finally:w.close();app.processEvents()


def test_qt_cancel_batch_preserves_existing_sources(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    odb,art,_,_=files(tmp_path);batch=import_plan(plan_inputs([odb]))
    w=QtWorkbench();w.tasks=FakeTasks();w.imported=batch['primary']
    try:
        with patch('src.ui.qt_workbench.QDialog.exec',return_value=0):w.load_source_set([str(art)])
        assert w.imported==batch['primary'] and not w.supplements
    finally:w.close();app.processEvents()


def test_real_qt_background_import_and_all_source_analysis(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_deep_manufacturing_qt import wait
    odb,art,bom,coords=files(tmp_path)
    w=QtWorkbench();errors=[];w._error=errors.append
    try:
        with patch('src.ui.qt_workbench.QDialog.exec',return_value=1):
            w.load_source_set([str(p) for p in (odb,art,bom,coords)])
            wait(app,lambda:not w.tasks.pending,timeout=120)
        assert not errors and w.batch_mode
        w.output.setText(str(tmp_path/'analysis'))
        w.run_analysis();wait(app,lambda:not w.tasks.pending,timeout=180)
        assert not errors and w.result is not None
        assert w.source_check_model.rowCount()==2 and w.view_source.count()==2
        assert {r['kind'] for r in w.result['source_analyses']}=={'gerber','odb'}
        assert len({r['coordinate_frame_id'] for r in w.width_model.rows})==2
        assert '资料集执行结束' in w.source_label.text()
        w.invalidate();assert w.source_check_model.rowCount()==0
    finally:w.close();app.processEvents()


def test_existing_same_path_changed_is_not_reused_as_duplicate(tmp_path):
    odb,art,_,_=files(tmp_path);batch=import_plan(plan_inputs([odb]))
    odb.write_bytes(b'changed')
    with pytest.raises(ValueError,match='变化'):plan_inputs([art],[batch['primary']])
    with pytest.raises(ValueError,match='变化'):plan_inputs([odb],[batch['primary']])


def test_primary_brd_added_later_keeps_other_board_sources(tmp_path):
    odb,art,_,_=files(tmp_path);batch=import_plan(plan_inputs([odb,art]))
    board=tmp_path/'board.brd';board.write_bytes(b'synthetic')
    from src.application.qt_workbench import import_source as real_import
    def run(path,kind,step=None):
        if kind=='brd':return dict(kind='brd',source=str(board),data={},sources=capture_sources([board]))
        return real_import(path,kind,step)
    with patch('src.application.qt_workbench.import_source',side_effect=run):
        new=import_plan(plan_inputs([board],[batch['primary'],*batch['supplements']]))
    assert new['primary']['kind']=='brd' and {r['kind'] for r in new['supplements']}=={'odb','gerber'}


def test_inspection_coverage_never_resolves_another_source_gap(tmp_path):
    from src.application.pcb_multi_source import analyze_sources
    from src.adapters.pcb_configuration import capability_fingerprint
    records=[]
    for name in ('a.zip','b.zip'):
        p=tmp_path/name;p.write_bytes(b'synthetic');records.append(dict(kind='odb',source=str(p),data={},sources=capture_sources([p])))
    def run(record,current,*args,**kwargs):
        available=record['source']==records[1]['source']
        return dict(result=dict(factory='hongban',rule_sha256=capability_fingerprint('hongban'),items=[],input_fingerprints=record['sources'],
            release_blockers=[] if available else ['A缺阻焊桥'],inspection_states=[dict(check_key='solder_mask_bridge',phase='checked' if available else 'unavailable')],
            coverage=dict(total=1,checked=int(available),ratio=float(available)),verdict='需复核'))
    s=settings(tmp_path);s['supplements']=[records[1]]
    with patch('src.application.qt_workbench.analyze_source',side_effect=run):r=analyze_sources(records[0],s)['result']
    assert 'A缺阻焊桥' in r['release_blockers']
    assert {s['phase'] for s in r['source_inspection_states']}=={'checked','unavailable'}
    assert [s['coverage']['checked'] for s in r['source_analyses']]==[0,1]


def test_batch_uses_selected_supplier_for_every_source(tmp_path):
    odb,art,_,_=files(tmp_path);batch=import_plan(plan_inputs([odb,art]))
    s=settings(tmp_path);s.update(factory='sihui',multi_source=True,supplements=batch['supplements'])
    r=analyze_source(batch['primary'],s)['result']
    from src.adapters.pcb_configuration import capability_fingerprint
    assert r['factory']=='sihui' and r['supplier_assessment']['rule_sha256']==capability_fingerprint('sihui')
    assert all(row['status']=='checked' for row in r['source_analyses'])


def test_brd_native_pipeline_is_not_bypassed_in_three_source_run(tmp_path):
    from src.brd_input import brd_signature,content_sha256
    odb,art,_,_=files(tmp_path)
    board=tmp_path/'board.brd';board.write_bytes(b'synthetic-bound-board')
    info=dict(ok=True,board_name='synthetic',layer_count=2,_import_signature=brd_signature(board),_import_sha256=content_sha256(board))
    with patch('src.application.board_inputs.import_brd',return_value=info):
        batch=import_plan(plan_inputs([board,odb,art]))
    s=settings(tmp_path);s.update(multi_source=True,supplements=batch['supplements'])
    def native(request,**kwargs):
        from src.dfm_engine import analyze_design
        r=analyze_design(dict(layer_count=2,copper_um=35,board_thickness=100))
        r.update(input_brd=str(board),input_brd_sha256=content_sha256(board),input_fingerprints=capture_sources([board]),analyzed_design=request.design)
        return r
    with patch('src.application.board_inputs.prepare_deferred_geometry',side_effect=lambda _,design:design),patch('src.application.brd_pipeline.run_brd_pipeline',side_effect=native) as pipeline:
        r=analyze_source(batch['primary'],s)['result']
    pipeline.assert_called_once()
    assert {row['kind'] for row in r['source_analyses']}=={'brd','odb','gerber'}
    assert all(row['status']=='checked' for row in r['source_analyses'])
    # 08-31 now supplies the rigid 0.3–3.5mm thickness range. The native
    # sentinel 100mm must remain FAIL after merging three sources (not review).
    assert r['verdict_code']=='fail' and not r['releasable']


def test_qt_stale_batch_callback_cannot_commit(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    odb,_,_,_=files(tmp_path);w=QtWorkbench();w.tasks=FakeTasks()
    def stale(key,work,done,failed):
        result=work(None);w.source_generation+=1;done(result)
    w.tasks.submit=stale
    try:
        with patch('src.ui.qt_workbench.QDialog.exec',return_value=1):w.load_source_set([str(odb)])
        assert w.imported is None
    finally:w.close();app.processEvents()


def test_incremental_loose_films_preserve_confirmed_stackup_and_options(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    _,art,_,_=files(tmp_path);batch=import_plan(plan_inputs([art]))
    bottom=tmp_path/'BOTTOM.art';bottom.write_text(region(rectangle(0,0,3,3),'Copper,L2,Bot'),encoding='utf-8')
    w=QtWorkbench();w.tasks=FakeTasks();w.imported=batch['primary'];w.batch_mode=True
    w.stackup=dict(synthetic=True);w.options=dict(scan_limits=dict(max_candidates=100,max_findings=100))
    try:
        with patch('src.ui.qt_workbench.QDialog.exec',return_value=1):w.load_source_set([str(bottom)])
        assert w.stackup==dict(synthetic=True) and 'scan_limits' in w.options
        assert len(w.imported['selected_paths'])==2
    finally:w.close();app.processEvents()


def _brd_record(path):
    return dict(kind='brd',source=str(path),data={},sources=capture_sources([path]))


def test_qt_second_brd_confirmed_replacement_swaps_board_and_clears_state(app,tmp_path):
    from PySide6.QtWidgets import QMessageBox
    from src.ui.qt_workbench import QtWorkbench
    from src.application.qt_workbench import import_source as real_import
    from tools.test_qt_workbench_units import FakeTasks
    first=tmp_path/'first.brd';first.write_bytes(b'synthetic-first')
    second=tmp_path/'second.brd';second.write_bytes(b'synthetic-second')
    w=QtWorkbench();w.tasks=FakeTasks();w.imported=_brd_record(first);w.batch_mode=True
    w.bom=dict(path=str(tmp_path/'bom.csv'),rows=[])
    w.supplements=[dict(kind='coordinates',source='x',data={},sources=[])]
    w.result=dict(stale=True)
    def run(path,kind,step=None):
        if kind=='brd':return _brd_record(second)
        return real_import(path,kind,step)
    try:
        with patch('src.ui.qt_workbench.QDialog.exec',return_value=1),\
             patch('src.ui.qt_workbench.QMessageBox.question',return_value=QMessageBox.StandardButton.Yes) as asked,\
             patch('src.application.qt_workbench.import_source',side_effect=run):
            w.load_source_set([str(second)])
        assert asked.call_count==1 and 'BRD' in asked.call_args[0][1]
        assert w.imported['source']==str(second)
        assert w.supplements==[] and w.bom is None and w.result is None
    finally:w.close();app.processEvents()


def test_qt_second_brd_declined_keeps_current_board_without_tasks(app,tmp_path):
    from PySide6.QtWidgets import QMessageBox
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    first=tmp_path/'first.brd';first.write_bytes(b'synthetic-first')
    second=tmp_path/'second.brd';second.write_bytes(b'synthetic-second')
    w=QtWorkbench();w.tasks=FakeTasks();w.imported=_brd_record(first)
    try:
        with patch('src.ui.qt_workbench.QMessageBox.question',return_value=QMessageBox.StandardButton.No):
            w.load_source_set([str(second)])
        assert w.imported['source']==str(first)
        assert w.tasks.calls==[]
    finally:w.close();app.processEvents()
