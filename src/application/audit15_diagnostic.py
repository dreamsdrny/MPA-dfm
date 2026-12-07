"""Source/frozen Audit15 integration acceptance (UI harness, synthetic only)."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory


def check_audit15(gui_check):
    from src.application.version import BUILD_ID
    from src.dfm_engine import analyze_design, load_capability
    from src.application.qt_deep_fixture import create_qt_fixture
    from src.application.deep_manufacturing import DeepRequest, import_deep_source, analyze_deep_source
    from src.application.pcb_multi_source import analyze_sources
    from src.application.pcb_inputs import import_stackup
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.application.native_board_view import native_board_model
    from src.domain.capability_inspection import attach_capability_inputs
    from src.adapters.bom_reader import read_bom
    from src.adapters.net_inventory import odb_inventory, gerber_inventory
    from src.adapters.normalized_manufacturing import scan_normalized_layout
    from src.adapters.ipc2581_reader import parse_ipc2581
    from src.domain.pcb_inputs import brd_design_values
    from src.domain.pcb_issues import _items_to_issues
    from src.domain.smt_gongjing import scan_gongjing_checks
    from src.infrastructure.isolated import isolated_call
    from src.infrastructure.cancellation import CancellationToken, task_scope
    from src.infrastructure.snapshots import capture_sources
    from src.application.reports import export_design_reports
    from shapely.geometry import box
    checks={};details={}
    def rejected(work,exception=ValueError):
        try:work()
        except exception:return True
        return False
    with TemporaryDirectory(prefix="eq-audit15-") as temp:
        root=Path(temp)
        r=analyze_design(dict(silkscreen_to_outline=.3,silkscreen_to_mask=.2))
        checks['01_mm_to_mil']=all(next(x for x in r['items'] if x.get('capability_path')==path)['status']=='pass'
            for path in ('silkscreen/min_to_outline','silkscreen/min_to_solder_mask'))

        board=root/'synthetic.brd';board.write_bytes(b'SYNTHETIC AUDIT15 ONLY')
        digest=capture_sources([board])[0]['sha256']
        native=dict(source_brd=str(board),source_brd_sha256=digest,updates=dict(layers=['TOP','BOTTOM']),
            components=[dict(refdes='R1',x_mm=0.,y_mm=0.)],objects=dict(complete=dict(pads=True),holes=[
                dict(id='a',x_mm=0.,y_mm=0.,drill_mm=.3,net='A',plated=True,start_layer='TOP',end_layer='BOTTOM'),
                dict(id='b',x_mm=.4,y_mm=0.,drill_mm=.3,net='B',plated=True,start_layer='TOP',end_layer='BOTTOM')]))
        r=analyze_design(dict(pth_to_pth_spacing=.4))
        r.update(input_brd=str(board),input_brd_sha256=digest,native_extraction=native)
        attach_native_hole_spacing(r,native,{})
        path='material/caf_spacing'
        attach_capability_inputs(r,load_capability(),[dict(capability_path=path,confirmed=True,source='SYNTHETIC report',
            scope='different sample',supplier_confirmed=True,approval_source='SYNTHETIC approval',values=dict(value=dict(value=.8,unit='mm')))])
        checks['02_caf_geometry_retained']=any(x.get('capability_path')==path and x.get('measurement_basis')=='round_hole_wall'
            and x['status']=='warn_limit' for x in r['items']) and any(x.get('capability_path')==path and x.get('member_ids') for x in r['issues'])

        thin=create_qt_fixture(root/'thin');thick=create_qt_fixture(root/'thick')
        thick.write_text(thick.read_text(encoding='utf-8').replace('thickness="0.035"','thickness="0.105"'),encoding='utf-8')
        imported=import_deep_source(thin,'ipc2581');other=import_deep_source(thick,'ipc2581')
        settings=dict(factory='hongban',board_type='rigid',level='standard',design=dict(copper_um=None),
            options=dict(silkscreen_method='inkjet',solder_mask_color='绿色',scan_limits=dict(max_candidates=10000,max_findings=2000)),
            supplements=[other])
        mixed=analyze_sources(imported,settings)['result']
        rows=[x for x in mixed['joint_capability_assessment']['rows'] if x.get('source')==str(thick) and x.get('rule')=='min_declared_width']
        checks['03_source_owned_copper']=bool(rows) and all(x['copper_um']==105 and x['required']==.17 and x['status']=='review' for x in rows)
        details['source_owned_copper']=rows

        bom=root/'bom.csv';bom.write_text('REFDES,IPN,Part Number\nR1,P1,P2\n',encoding='utf-8')
        checks['04_ambiguous_bom_rejected']=rejected(lambda:read_bom(bom,strict='audit'))

        rectangle='<Features><Polygon><PolyBegin x="1" y="1"/><PolyStepSegment x="3" y="1"/><PolyStepSegment x="3" y="3"/><PolyStepSegment x="1" y="3"/><PolyStepSegment x="1" y="1"/></Polygon></Features>'
        line='<Features><Line startX="1.2" startY="2" endX="2.8" endY="2"><LineDesc lineWidth="0.01"/></Line></Features>'
        text=thin.read_text(encoding='utf-8').replace('<Layer name="TOP"','<Layer name="SILK" layerFunction="SILKSCREEN" side="TOP"/><Layer name="TOP"')
        text=text.replace('</Step>','<LayerFeature layerRef="SILK"><Set>'+rectangle+'</Set><Set polarity="NEGATIVE">'+line+'</Set><Set>'+rectangle+'</Set></LayerFeature></Step>')
        silk=root/'silk.xml';silk.write_text(text,encoding='utf-8')
        scanned=scan_normalized_layout(parse_ipc2581(silk),dict(copper_um=None),load_capability())
        checks['05_negative_silk_ignored']=not any(x['field']=='gerber_silk_width' for x in scanned['checks'])
        raw=[dict(category='audit',field=s,item=s,status=s,message=s) for s in ('fail','warn_limit','info')]
        checks['06_issue_statuses']=[x['status'] for x in _items_to_issues(raw)]==['fail','warn_limit','info']

        model=native_board_model(r)
        point=next(x for x in r['problem_locations'] if x.get('measurement_basis')=='round_hole_wall')
        checks.update(gui_check(r,model,point))

        stack=root/'stack.json';stack.write_text(json.dumps(dict(layer_count=2,stackup=[dict(name='TOP',copper_um=35),dict(name='BOTTOM',copper_um=35)])),encoding='utf-8')
        normalized=import_stackup(stack,2,'')
        # Use the real GUI task token: all nested parsers are separate bounded
        # processes in source runs and in the final frozen executable.
        token=CancellationToken();token.isolate_parsers=True
        with task_scope(token):
            deep=analyze_deep_source(imported,DeepRequest(str(thin),'ipc2581',design=dict(copper_um=None,layer_count=2,stackup=normalized['rows'])))['result']
        checks['08_normalized_stackup']=all(x.get('index') in (1,2) for x in normalized['rows']) and all(
            x.get('capability') is not None for x in deep['items'] if x.get('field')=='layer_min_line_width')
        omitted=[x for x in mixed['release_blockers'] if '未套用' in x and any(k in x for k in ('silkscreen_method','solder_mask_color'))]
        checks['09_portable_process_options']=not omitted

        values,_=brd_design_values(dict(min_line_width_mm=0,min_spacing_mm=0,spacing_csets=dict(a=dict(THRUVIA_TO_THRUVIA_SPACING=0))))
        checks['10_numeric_zero_unknown']=values['min_spacing']==values['min_line_width']==values['pth_to_pth_spacing']==0 and all(
            rejected(lambda value=v:analyze_design(dict(min_mech_drill=value),factory='sihui')) for v in (True,float('nan'),float('inf'),-1)) and analyze_design({})['copper_um'] is None
        checks['11_nested_timeout']=rejected(lambda:isolated_call('src.infrastructure.isolated','isolated_call',
            ('time','sleep',(.4,)),dict(timeout=.05),timeout=30,force=True))

        design=root/'design.json';design.write_text('{"board_thickness":100}',encoding='utf-8')
        out=root/'reports';out.mkdir();old=out/'dfm_analysis.json';old.write_text('KEEP ORIGINAL',encoding='utf-8')
        checks['12_exclusive_cli_reports']=rejected(lambda:export_design_reports(design,analyze_design(dict(board_thickness=100)),out),FileExistsError) and old.read_text(encoding='utf-8')=='KEEP ORIGINAL' and len(list(out.iterdir()))==1

        shape=box(0,0,1,1)
        film=dict(name='TOP',role='copper',source='synthetic',geometry_wkb=shape.wkb_hex,records=[dict(geometry_wkb=shape.wkb_hex,polarity=p,net=n) for p,n in [('P','OLD'),('N',''),('P','NEW')]])
        inv=odb_inventory(dict(selected_step='PCB',films=[film]))
        gerber=dict(role='copper_top',path='synthetic',geometry=shape,objects=[dict(geometry=shape,dark=p=='P',net=n) for p,n in [('P','OLD'),('N',''),('P','NEW')]])
        checks['13_no_resurrected_net']=all([x['name'] for x in i['nets'] if x['items']]==['NEW'] for i in (inv,gerber_inventory([gerber])))
        checks['14_smt_finite_dimension']=all(rejected(lambda v=v,u=u:scan_gongjing_checks({
            ('design','board_thickness'):dict(value=1.6,unit='mm',source='audit'),
            ('design','board_warpage'):dict(value=v,unit=u,source='audit')})) for v,u in ((float('nan'),'percent'),(.5,'mm'),(True,'percent')))
    return dict(valid=len(checks)==15 and all(checks.values()),build_id=BUILD_ID,checks=checks,details=details,
        scope='Synthetic Audit15 regression, including actual IPC/mixed-source/Qt/spawn paths; not customer-board manufacturing approval')
