"""0.0.4 synthetic boundary/numeric/stackup acceptance for source and frozen EXE."""
from copy import deepcopy
from decimal import Decimal
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import json


def supplier_endpoint_checks():
    """Check all supplied length limits in equivalent units and band ownership."""
    from src.adapters.pcb_configuration import load_capability
    from src.domain.capability_inspection import rules_for,_compare,_value,evaluate_capabilities,LENGTH
    from src.domain.pcb_rules import get_line_spacing_capability
    probes=0;conversion_errors=[];band_errors=[]
    for factory in ('hongban','sihui'):
        for board in ('rigid','flex'):
            for level in ('standard','automotive','extreme') if board=='rigid' else ('standard',):
                cap=load_capability(factory=factory,board_type=board,level=level);rules=rules_for(cap)
                for path,rule in rules.items():
                    if rule.get('mode')!='numeric':continue
                    for spec in rule['criteria']:
                        if spec['unit'] not in LENGTH or spec['op'] not in ('min','max','gt','exact','range','min_pair','max_pair'):continue
                        for target in spec['limit'] if spec['op']=='range' else [spec['limit']]:
                            if target is None:continue
                            for unit,factor in LENGTH.items():
                                def convert(v):return float(Decimal(str(v))*Decimal(str(LENGTH[spec['unit']]))/Decimal(str(factor)))
                                raw=[convert(v) for v in target] if isinstance(target,list) else convert(target)
                                actual=_value(dict(value=raw,unit=unit),spec['unit'])
                                probes+=1
                                if _compare(actual,spec)!=(spec['op']!='gt'):
                                    conversion_errors.append(dict(factory=factory,board=board,level=level,path=path,unit=unit,actual=actual))
                paths=[p for p in rules if p.startswith('trace/min_line_spacing_by_copper')]
                edges={r.get(key,0) for r in cap.get('trace',{}).get('min_line_spacing_by_copper',[]) for key in ('copper_min_um','copper_max_um')}
                for edge in sorted(edges):
                    for value in (math.nextafter(float(edge),-math.inf),float(edge),math.nextafter(float(edge),math.inf)):
                        if value<=0:continue
                        rows=evaluate_capabilities(dict(inspection_rules={p:rules[p] for p in paths}),inputs=[dict(
                            capability_path=p,confirmed=True,source='SYNTHETIC boundary probe',scope='point',supplier_confirmed=True,
                            approval_source='SYNTHETIC ONLY',context=dict(copper_um=value),
                            values=dict(line=dict(value=1000,unit='um'),space=dict(value=1000,unit='um'))) for p in paths])
                        active=[r for r in rows if r['measurements']];probes+=1
                        if (get_line_spacing_capability(cap,value)==(None,None))!=(not active) or len(active)>1:
                            band_errors.append(dict(factory=factory,board=board,level=level,copper_um=value,active=len(active)))
    return dict(valid=not conversion_errors and not band_errors,probes=probes,
        conversion_errors=conversion_errors,band_errors=band_errors)


def check_boundary5():
    from src.application.version import BUILD_ID
    from src.dfm_engine import load_capability,validate_constraints,analyze_design
    from src.domain.capability_inspection import evaluate_capabilities,_compare
    from src.application.hongban_diagnostic import witness
    from src.application.pcb_inputs import import_stackup
    from src.domain.stackup import copper_layers,MAX_COPPER_LAYERS
    checks={}
    def rejected(work):
        try:work()
        except ValueError:return True
        return False
    def typed(path,values):
        rule=load_capability()['inspection_rules'][path]
        row=dict(witness(rule),capability_path=path,values=values)
        return evaluate_capabilities(dict(inspection_rules={path:rule}),inputs=[row])[0]
    checks['01_closed_endpoints']=typed('lamination/board_thickness',dict(value=dict(value=3.5/.0254,unit='mil')))['status']=='pass' and typed(
        'trace/min_line_spacing_by_copper/2',dict(line=dict(value=.2,unit='mm'),space=dict(value=.115/.0254,unit='mil')))['status']=='pass'
    rule=load_capability()['inspection_rules']['routing/mouse_bites'];row=dict(witness(rule),capability_path='routing/mouse_bites')
    row['values']['diameter']=dict(value=350,unit='um')
    checks['01_strict_gt_equal_rejected']=evaluate_capabilities(dict(inspection_rules={'routing/mouse_bites':rule}),inputs=[row])[0]['status']=='fail'
    checks['01_real_outside_not_relaxed']=not _compare(.350000001,dict(op='max',limit=.35,unit='mm')) and _compare(.350000001,dict(op='gt',limit=.35,unit='mm'))
    checks['02_invalid_legacy_fields_rejected']=all(rejected(lambda collection=c,field=f,value=v:
        validate_constraints({collection:[dict(name='SYNTHETIC',**{field:value})]})) for c,f in (
        ('physical_constraints','width_min'),('spacing_constraints','line_to_line'),('via_constraints','pad'),
        ('electrical_constraints','min_gap')) for v in (True,float('nan'),float('inf'),-1))
    source=dict(physical_constraints=[dict(name='SYNTHETIC',width_min=0)],spacing_constraints=[dict(name='SYNTHETIC',line_to_line='3W')])
    before=deepcopy(source)
    checks['02_zero_symbolic_and_immutability']=validate_constraints(source,copper_um=35)['error_count']>0 and source==before
    checks['02_checklist_limits_rejected']=all(rejected(lambda value=v:validate_constraints(dict(checklist_rules=dict(
        solder_mask=dict(bridge=dict(min=value)))))) for v in (True,float('nan'),float('inf')))
    with TemporaryDirectory(prefix='eq-boundary5-') as temp:
        path=Path(temp)/'stack.json'
        document=dict(layer_count=2,stackup=[dict(index=0,name='TOP',copper_um=35),dict(index=2,name='BOTTOM',copper_um=35)])
        path.write_text(json.dumps(document),encoding='utf-8')
        checks['03_explicit_index_zero_rejected']=rejected(lambda:import_stackup(path,2,''))
        document['stackup'][0].pop('index');document['stackup'][1]['index']=None
        path.write_text(json.dumps(document),encoding='utf-8')
        checks['03_missing_index_still_inferred']=[r['index'] for r in import_stackup(path,2,'')['rows']]==[1,2]
        checks['04_invalid_copper_rejected']=all(rejected(lambda value=v:import_stackup(path,2,value)) for v in (0,False,True,'0',float('nan'),float('inf')))
        checks['04_blank_copper_remains_unknown']=all(import_stackup(path,2,v)['count']==2 for v in (None,'',' '))
    checks['05_count_row_index_budgets']=all(rejected(lambda design=d:copper_layers(design)) for d in (
        dict(layer_count=257),dict(layer_count=10**100),dict(stackup=[dict(index=257)]),
        dict(stackup=[dict(index=1)]*257),dict(layers=['TOP']*257)))
    checks['05_maximum_and_unknown_supported']=len(copper_layers(dict(layer_count=MAX_COPPER_LAYERS)))==256 and copper_layers({})==[]
    checks['05_full_analysis_refuses_over_budget']=rejected(lambda:analyze_design(dict(layer_count=257)))
    endpoints=supplier_endpoint_checks();checks['01_all_supplier_endpoint_and_band_probes']=endpoints['valid']
    return dict(valid=all(checks.values()),build_id=BUILD_ID,checks=checks,endpoints=endpoints,
        scope='Synthetic boundary/input integrity checks, not fresh customer CAD or whole-board manufacturing approval')
