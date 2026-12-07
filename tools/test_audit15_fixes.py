"""Audit15 regressions: actual parsers plus focused source/GUI contracts."""
import json
import os
import sys
from copy import deepcopy
from unittest.mock import patch

import pytest
from shapely.geometry import box


def test_01_mm_design_units_match_explicit_mil_inputs():
    from src.dfm_engine import analyze_design
    r=analyze_design(dict(silkscreen_to_outline=.3,silkscreen_to_mask=.2))
    rows={x['capability_path']:x for x in r['items'] if x.get('capability_path')}
    assert rows['silkscreen/min_to_outline']['status']=='pass'
    assert rows['silkscreen/min_to_outline']['measurements']['value']==pytest.approx(.3/.0254)
    assert rows['silkscreen/min_to_solder_mask']['status']=='pass'
    bad=analyze_design(dict(silkscreen_to_outline=.1))
    assert any(x.get('capability_path')=='silkscreen/min_to_outline' and x['status']=='fail' for x in bad['items'])


def test_01_all_supplier_design_length_mappings_have_source_units():
    from src.domain.design_numbers import design_unit
    from src.dfm_engine import load_capability
    for factory in ('hongban','sihui'):
        for board_type in ('rigid','flex'):
            for rule in load_capability(factory=factory,board_type=board_type).get('inspection_rules',{}).values():
                for key,field in rule.get('design_fields',{}).items():
                    spec=next(s for s in rule['criteria'] if s['field']==key)
                    if spec['unit'] in ('mil','mm','um'):
                        assert design_unit(field,spec['unit']) in ('mil','mm','um')


def test_02_manual_sample_cannot_remove_caf_geometry_risk():
    from src.dfm_engine import analyze_design,load_capability
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.domain.capability_inspection import attach_capability_inputs
    from src.domain.inspection_state import reconcile_inspections
    from tools.test_bom_caf_fixes import native_pair
    r=analyze_design(dict(pth_to_pth_spacing=.4))
    r.update(input_brd='synthetic.brd',input_brd_sha256='hash')
    attach_native_hole_spacing(r,native_pair(.1),{})
    path='material/caf_spacing'
    ids=[x['member_ids'] for x in r['issues'] if x.get('capability_path')==path]
    evidence=[dict(capability_path=path,values=dict(value=dict(value=.8,unit='mm')),source='sample report',
        scope='another sample',confirmed=True,supplier_confirmed=True,approval_source='supplier confirmation')]
    attach_capability_inputs(r,load_capability(),evidence)
    reconcile_inspections(r)
    rows=[x for x in r['items'] if x.get('capability_path')==path]
    assert len(rows)==2 and {x['status'] for x in rows}=={'pass','warn_limit'}
    assert any(x.get('measurement_basis')=='round_hole_wall' and x['measured']==pytest.approx(.1) for x in rows)
    assert [x['member_ids'] for x in r['issues'] if x.get('capability_path')==path and x.get('member_ids')]==ids
    entry=next(x for x in r['capability_coverage']['ledger'] if x['path']==path)
    assert entry['state']=='部分检查' and entry['verdict']=='warn_limit'
    before=len(r['items']);attach_capability_inputs(r,load_capability(),evidence)
    assert len(r['items'])==before


def test_03_real_multi_source_stackup_stays_owned(tmp_path):
    from tools.test_deep_manufacturing_qt import ipc_fixture
    from tools.test_pcb_two_routes import settings
    from src.application.pcb_import_plan import plan_inputs,import_plan
    from src.application.qt_workbench import analyze_source
    a=ipc_fixture(tmp_path/'thin.xml');b=ipc_fixture(tmp_path/'thick.xml')
    b.write_text(b.read_text(encoding='utf-8').replace('thickness="0.035"','thickness="0.105"'),encoding='utf-8')
    batch=import_plan(plan_inputs([a,b]));s=settings(tmp_path)
    s.update(multi_source=True,supplements=batch['supplements'])
    r=analyze_source(batch['primary'],s)['result']
    rows=[x for x in r['joint_capability_assessment']['rows'] if x.get('rule')=='min_declared_width' and x.get('source')==str(b)]
    assert len(rows)==2 and all(x['copper_um']==105 and x['required']==.17 and x['status']=='review' for x in rows)


@pytest.mark.parametrize('extension',['csv','xlsx'])
def test_04_bom_alias_columns_cannot_silently_discard_conflicts(tmp_path,extension):
    from src.adapters.bom_reader import read_bom
    p=tmp_path/('bom.'+extension)
    if extension=='csv':p.write_text('REFDES,IPN,Part Number,Footprint\nR1,P1,P2,0402\n',encoding='utf-8')
    else:
        from openpyxl import Workbook
        book=Workbook();book.active.append(['REFDES','IPN','Part Number','Footprint'])
        book.active.append(['R1','P1','P2','0402']);book.save(p);book.close()
    with pytest.raises(ValueError,match='同义表头'):read_bom(p,strict='audit')


def test_04_data_alias_words_are_not_reinterpreted_as_a_header(tmp_path):
    from src.adapters.bom_reader import read_bom
    p=tmp_path/'bom.csv';p.write_text('REFDES,Description,IPN\nR1,MPN,MPN\n',encoding='utf-8')
    r=read_bom(p,strict='audit')
    assert r['rows'][0]['part_number']=='MPN'


def test_05_real_ipc_negative_repaint_is_not_thin_silk(tmp_path):
    from tools.test_deep_manufacturing_qt import ipc_fixture
    from src.adapters.ipc2581_reader import parse_ipc2581
    from src.adapters.normalized_manufacturing import scan_normalized_layout
    from src.dfm_engine import load_capability
    rectangle='<Features><Polygon><PolyBegin x="1" y="1"/><PolyStepSegment x="3" y="1"/><PolyStepSegment x="3" y="3"/><PolyStepSegment x="1" y="3"/><PolyStepSegment x="1" y="1"/></Polygon></Features>'
    line='<Features><Line startX="1.2" startY="2" endX="2.8" endY="2"><LineDesc lineWidth="0.01"/></Line></Features>'
    p=ipc_fixture(tmp_path/'polarity.xml',extra='<LayerFeature layerRef="SILK"><Set>'+rectangle+'</Set><Set polarity="NEGATIVE">'+line+'</Set><Set>'+rectangle+'</Set></LayerFeature>')
    text=p.read_text(encoding='utf-8').replace('<Layer name="TOP"','<Layer name="SILK" layerFunction="SILKSCREEN" side="TOP"/><Layer name="TOP"')
    p.write_text(text,encoding='utf-8')
    r=scan_normalized_layout(parse_ipc2581(p),dict(copper_um=None),load_capability())
    assert not any(x['field']=='gerber_silk_width' for x in r['checks'])
    p.write_text(text.replace('<Set polarity="NEGATIVE">'+line+'</Set><Set>'+rectangle+'</Set>','<Set>'+line+'</Set>'),encoding='utf-8')
    r=scan_normalized_layout(parse_ipc2581(p),dict(copper_um=None),load_capability())
    assert any(x['field']=='gerber_silk_width' for x in r['checks'])


def test_06_issue_and_delivery_keep_original_statuses():
    from src.domain.pcb_issues import _items_to_issues
    from src.adapters.delivery_report import build_delivery_workbook
    raw=[dict(category='audit',item=s,field=s,status=s,message=s) for s in ('fail','warn_limit','info')]
    issues=_items_to_issues(raw)
    assert [x['status'] for x in issues]==['fail','warn_limit','info']
    wb=build_delivery_workbook('pcb',dict(items=raw,issues=issues),board_meta=dict(report_style='delivery_v3',report_content=dict(low_priority=True)))
    try:
        values=list(wb['Issue summary'].values)
        assert len(values)==3
        assert any('不符合' in str(row[7]) for row in values[1:])
        assert any('候选需复核' in str(row[7]) for row in values[1:])
    finally:wb.close()


def test_06_grouped_issue_retains_worst_original_verdict():
    from src.domain.pcb_issues import group_issues
    issues=[dict(rule='same',severity='中' if s=='warn_limit' else '高',status=s,code=s,required=.1,unit='mm')
        for s in ('warn_limit','fail')]
    assert group_issues(issues)[0]['status']=='fail'


@pytest.fixture(scope='module')
def app():
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_07_native_frame_can_focus_on_same_brd(app,tmp_path):
    from src.dfm_engine import analyze_design
    from src.application.native_board_view import native_board_model
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from tools.test_bom_caf_fixes import native_pair
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    native=native_pair(.1);native['components']=[dict(refdes='R1',x_mm=0.,y_mm=0.)]
    r=analyze_design(dict(pth_to_pth_spacing=.4));r.update(input_brd=str(tmp_path/'board.brd'),input_brd_sha256='hash',native_extraction=native)
    native['source_brd']=r['input_brd'];attach_native_hole_spacing(r,native,{})
    model=native_board_model(r)
    point=next(x for x in r['problem_locations'] if x.get('measurement_basis')=='round_hole_wall')
    assert model['coordinate_frame_id']==point['coordinate_frame_id']
    w=QtWorkbench();w.tasks=FakeTasks();w.result=r;w.model=model;w.issue_model.replace([point]);focused=[]
    w._verified_focus=lambda *args:focused.append(args)
    try:
        w._locate_issue(w.issue_proxy.mapFromSource(w.issue_model.index(0,0)))
        assert focused
        w.model=dict(model,coordinate_frame_id='unrelated');w._locate_issue(w.issue_proxy.index(0,0))
        assert len(focused)==1
    finally:w.close();app.processEvents()


def test_08_stackup_import_returns_normalized_layers(tmp_path):
    from src.application.pcb_inputs import import_stackup
    from src.application.deep_manufacturing import DeepRequest,import_deep_source,analyze_deep_source
    from tools.test_deep_manufacturing_qt import ipc_fixture
    p=tmp_path/'stack.json';p.write_text(json.dumps(dict(layer_count=2,stackup=[dict(name='TOP',copper_um=35),dict(name='BOTTOM',copper_um=35)])))
    stack=import_stackup(p,2,'')
    assert [x['index'] for x in stack['rows']]==[1,2]
    board=ipc_fixture(tmp_path/'board.xml');r=analyze_deep_source(import_deep_source(board,'ipc2581'),
        DeepRequest(str(board),'ipc2581',design=dict(copper_um=None,layer_count=2,stackup=stack['rows'])))['result']
    assert all(x.get('capability') is not None for x in r['items'] if x.get('field')=='layer_min_line_width')


def test_09_portable_process_settings_reach_all_sources(tmp_path):
    from src.application.pcb_multi_source import analyze_sources
    from src.infrastructure.snapshots import capture_sources
    from src.dfm_engine import capability_fingerprint
    records=[];seen=[]
    for name in ('a.xml','b.xml'):
        p=tmp_path/name;p.write_bytes(b'synthetic');records.append(dict(kind='ipc2581',source=str(p),data={},sources=capture_sources([p])))
    def analyze(record,current,*a,**k):
        seen.append(deepcopy(current['options']))
        return dict(result=dict(factory='hongban',rule_sha256=capability_fingerprint(),items=[],release_blockers=[],input_fingerprints=record['sources']))
    options=dict(silkscreen_method='inkjet',solder_mask_color='绿色',design_rules={'enabled':False},pad_geometry={'source':'primary'})
    with patch('src.application.qt_workbench.analyze_source',side_effect=analyze),patch('src.application.pcb_joint_analysis.attach_joint_analysis',side_effect=lambda p,*a,**k:p):
        analyze_sources(records[0],dict(factory='hongban',board_type='rigid',level='standard',supplements=[records[1]],design={},options=options))
    assert seen[0]['silkscreen_method']==seen[1]['silkscreen_method']=='inkjet'
    assert seen[1]['solder_mask_color']=='绿色' and seen[1]['design_rules']==options['design_rules']
    assert 'pad_geometry' not in seen[1]


@pytest.mark.parametrize('factory',['hongban','sihui'])
@pytest.mark.parametrize('value',[True,float('nan'),float('inf'),-1])
def test_10_invalid_numeric_inputs_rejected(factory,value):
    from src.dfm_engine import analyze_design
    with pytest.raises(ValueError):analyze_design(dict(min_mech_drill=value),factory=factory)


def test_10_zero_constraints_and_unknown_copper_are_preserved():
    from src.domain.pcb_inputs import brd_design_values
    from src.dfm_engine import analyze_design
    values,_=brd_design_values(dict(min_line_width_mm=0,min_spacing_mm=0,spacing_csets=dict(a=dict(THRUVIA_TO_THRUVIA_SPACING=0))))
    assert values['min_line_width']==values['min_spacing']==values['pth_to_pth_spacing']==0
    assert analyze_design(dict(min_line_width=.1))['copper_um'] is None
    r=analyze_design(dict(board_thickness=0),factory='sihui')
    assert any(x.get('field')=='board_thickness' and x['status']=='fail' for x in r['items'])


def test_10_all_geometry_entrypoints_keep_unknown_copper(tmp_path):
    from src.domain.stackup import copper_layers
    from src.adapters.brd_reader import to_design_params
    from src.application.gerber_analysis import import_gerber,GerberAnalysisRequest,run_gerber_analysis
    from src.adapters.gerber_analysis import analyze_gerbers
    from tools.test_layout_geometry import region
    assert all(x['copper_um'] is None for x in copper_layers(dict(layer_count=2)))
    assert to_design_params({})['copper_um'] is None
    p=tmp_path/'top.gtl';p.write_text(region([(0,0),(2,0),(2,2),(0,2)],'Copper,L1,Top'))
    assert analyze_gerbers(tmp_path)['copper_um'] is None
    info=import_gerber(tmp_path)
    assert run_gerber_analysis(GerberAnalysisRequest(str(tmp_path),tuple(info['input_fingerprints'])))['copper_um'] is None


def test_10_unknown_copper_helpers_do_not_invent_thin_band():
    from src.dfm_engine import load_capability,get_line_spacing_capability,get_sm_bridge_capability
    assert get_line_spacing_capability(load_capability())==(None,None)
    assert get_sm_bridge_capability(load_capability()) is None
    from src.dfm_engine import validate_constraints
    assert validate_constraints({})['capability_summary']['copper_um'] is None
    from src.application.checklist import ChecklistRequest
    assert ChecklistRequest().copper_um is None


def test_11_nested_process_timeout_is_enforced():
    from src.infrastructure.isolated import isolated_call
    with pytest.raises(ValueError,match='预算'):
        isolated_call('src.infrastructure.isolated','isolated_call',('time','sleep',(.4,)),dict(timeout=.05),timeout=15,force=True)
    assert isolated_call('src.infrastructure.isolated','isolated_call',('builtins','sum',([1,2],)),dict(timeout=5),timeout=15,force=True)==3


def test_12_cli_publishes_exclusively_and_reports_failure(tmp_path,monkeypatch,capsys):
    from src.application.legacy_cli import main
    monkeypatch.setattr('src.bootstrap.prepare_startup',lambda **k:None)
    p=tmp_path/'design.json';p.write_text('{"board_thickness":100}')
    out=tmp_path/'out';monkeypatch.setattr(sys,'argv',['main.py','--dfm',str(p),'--output',str(out)])
    assert main()==1
    before={x.name:x.read_bytes() for x in out.iterdir()}
    with pytest.raises(FileExistsError):main()
    assert {x.name:x.read_bytes() for x in out.iterdir()}==before


def test_12_cli_output_set_conflict_leaves_no_partial_new_files(tmp_path):
    from src.application.reports import export_design_reports
    from src.dfm_engine import analyze_design
    p=tmp_path/'design.json';p.write_text('{}')
    out=tmp_path/'out';out.mkdir();old=out/'dfm_report.txt';old.write_text('original')
    with pytest.raises(FileExistsError):export_design_reports(p,analyze_design({}),out)
    assert list(out.iterdir())==[old] and old.read_text()=='original'


def test_12_report_set_rejects_source_change_before_publication(tmp_path,monkeypatch):
    from src.application.reports import export_design_reports
    from src.dfm_engine import analyze_design
    from src.infrastructure.snapshots import capture_sources
    p=tmp_path/'design.json';p.write_text('{}');sources=capture_sources([p]);p.write_text('{"board_thickness":100}')
    with pytest.raises(ValueError,match='变化'):export_design_reports(p,analyze_design({}),tmp_path/'out',sources=sources)
    assert not (tmp_path/'out').exists()


def test_13_cleared_net_is_not_resurrected_in_legacy_inventories():
    from src.adapters.net_inventory import odb_inventory,gerber_inventory
    s=box(0,0,1,1)
    records=[dict(geometry_wkb=s.wkb_hex,polarity=p,net=n) for p,n in [('P','OLD'),('N',''),('P','NEW')]]
    film=dict(role='copper',name='TOP',source='synthetic',geometry_wkb=s.wkb_hex,records=records)
    i=odb_inventory(dict(selected_step='PCB',films=[film]))
    assert [r['name'] for r in i['nets'] if r['items']]==['NEW']
    f=dict(role='copper_top',path='synthetic',geometry=s,objects=[dict(geometry=s,dark=p=='P',net=n) for p,n in [('P','OLD'),('N',''),('P','NEW')]])
    i=gerber_inventory([f]);assert [r['name'] for r in i['nets'] if r['items']]==['NEW']


def test_13_hole_copper_policy_uses_surviving_network_ownership(tmp_path):
    from src.adapters.hole_process_inputs import odb_process_inputs
    s=box(0,0,1,1)
    records=[dict(geometry_wkb=s.wkb_hex,polarity=p,net=n) for p,n in [('P','OLD'),('N',''),('P','NEW')]]
    film=dict(role='copper',copper_index=2,status='parsed',name='INNER',source='synthetic',geometry_wkb=s.wkb_hex,records=records)
    _,films,_,_=odb_process_inputs(tmp_path,dict(films=[film]))
    assert [r['net'] for r in films[0]['net_regions']]==['NEW']


def test_14_gongjing_workflow_rejects_nan_even_when_generic_rule_unconfigured():
    from src.application.qt_workbench import smt_profiles
    from src.application.smt_workflow import analyze_smt_workflow
    profile,_=smt_profiles('gongjing')
    with pytest.raises(ValueError,match='NaN|有限'):
        analyze_smt_workflow(profile,'smt',{('design','board_thickness'):dict(value=1.6,unit='mm',source='audit'),
            ('design','board_warpage'):dict(value=float('nan'),unit='percent',source='audit')})


@pytest.mark.parametrize('value,unit',[(float('nan'),'percent'),(float('inf'),'percent'),(True,'percent'),(.5,'mm'),(-.1,'percent')])
def test_14_gongjing_rejects_invalid_warpage(value,unit):
    from src.domain.smt_gongjing import scan_gongjing_checks
    with pytest.raises(ValueError):scan_gongjing_checks({('design','board_thickness'):dict(value=1.6,unit='mm',source='audit'),
        ('design','board_warpage'):dict(value=value,unit=unit,source='audit')})


def test_15_invalidation_clears_projection_but_preserves_confirmed_stackup(app):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench()
    try:
        w.stack_model.replace([dict(index=1,name='OLD')]);w.material_model.replace([dict(kind='dielectric')]);w.invalidate()
        assert w.stack_model.rowCount()==w.material_model.rowCount()==0
        w.stackup=dict(rows=[dict(index=1,name='TOP',copper_um=35)],material_stackup=[])
        w.invalidate();assert w.stack_model.rows==w.stackup['rows'] and w.result is None
    finally:w.close();app.processEvents()


def test_all_15_source_and_frozen_compatible_diagnostics(app):
    from src.ui.qt_audit15_diagnostic import check_audit15
    result=check_audit15()
    assert result['valid'] and len(result['checks'])==15 and all(result['checks'].values())
