"""0.0.4: unit endpoints, legacy numeric contracts and bounded stackups."""
from copy import deepcopy
from decimal import Decimal
import json
import math

import pytest

from src.dfm_engine import load_capability,validate_constraints,analyze_design
from src.domain.capability_inspection import _compare,_value,_in_range,evaluate_capabilities,rules_for,LENGTH
from src.application.hongban_diagnostic import witness
from src.application.pcb_inputs import import_stackup
from src.domain.stackup import copper_layers,MAX_COPPER_LAYERS


@pytest.mark.parametrize('path,values',[
    ('lamination/board_thickness',dict(value=dict(value=3.5/.0254,unit='mil'))),
    ('trace/min_line_spacing_by_copper/2',dict(line=dict(value=.2,unit='mm'),space=dict(value=.115/.0254,unit='mil'))),
])
def test_equivalent_unit_closed_endpoints_pass(path,values):
    rule=load_capability()['inspection_rules'][path]
    row=dict(witness(rule),capability_path=path,values=values)
    assert evaluate_capabilities(dict(inspection_rules={path:rule}),inputs=[row])[0]['status']=='pass'


def test_strict_gt_equal_endpoint_never_passes_after_unit_conversion():
    path='routing/mouse_bites';rule=load_capability()['inspection_rules'][path]
    row=dict(witness(rule),capability_path=path)
    for unit,value in [('mm',.35),('um',350),('mil',.35/.0254)]:
        row['values']['diameter']=dict(value=value,unit=unit)
        assert evaluate_capabilities(dict(inspection_rules={path:rule}),inputs=[row])[0]['status']=='fail'
    row['values']['diameter']=dict(value=.350000001,unit='mm')
    assert evaluate_capabilities(dict(inspection_rules={path:rule}),inputs=[row])[0]['status']=='pass'


@pytest.mark.parametrize('op',['min','max','exact','gt','range','min_pair','max_pair'])
def test_only_ulp_roundoff_is_tolerated_not_physical_outside_values(op):
    target=.35
    spec=dict(op=op,limit=[target,target] if op.endswith('pair') else [0,target] if op=='range' else target,unit='mm')
    roundoff=math.nextafter(target,math.inf)
    actual=[roundoff,roundoff] if op.endswith('pair') else roundoff
    assert _compare(actual,spec)==(op!='gt')
    outside=target+1e-10
    if op in ('min','min_pair'):outside=target-1e-10
    actual=[outside,outside] if op.endswith('pair') else outside
    assert _compare(actual,spec)==(op=='gt')


def test_selectors_do_not_blur_adjacent_copper_bands():
    for edge in (25.,35.,52.,70.,87.,105.):
        assert _in_range(edge,[0,edge])
        assert not _in_range(math.nextafter(edge,math.inf),[0,edge])
        assert not _in_range(edge,[edge,None],lower_exclusive=True)
        assert _in_range(math.nextafter(edge,math.inf),[edge,None],lower_exclusive=True)


@pytest.mark.parametrize('factory,board',[('hongban','rigid'),('hongban','flex'),('sihui','rigid'),('sihui','flex')])
def test_all_supplier_length_endpoints_are_unit_invariant(factory,board):
    levels=('standard','automotive','extreme') if board=='rigid' else ('standard',)
    checked=0
    for level in levels:
        cap=load_capability(factory=factory,board_type=board,level=level)
        for path,rule in rules_for(cap).items():
            if rule.get('mode')!='numeric':continue
            for spec in rule['criteria']:
                if spec['unit'] not in LENGTH or spec['op'] not in ('min','max','exact','gt','range','min_pair','max_pair'):continue
                targets=spec['limit'] if spec['op']=='range' else [spec['limit']]
                for target in targets:
                    if target is None:continue
                    for unit,factor in LENGTH.items():
                        def convert(value):return float(Decimal(str(value))*Decimal(str(LENGTH[spec['unit']]))/Decimal(str(factor)))
                        value=[convert(v) for v in target] if isinstance(target,list) else convert(target)
                        actual=_value(dict(value=value,unit=unit),spec['unit'])
                        assert _compare(actual,spec)==(spec['op']!='gt'),(factory,board,level,path,spec,unit,actual)
                        checked+=1
    assert checked


def test_count_comparisons_remain_exact():
    assert _compare(math.nextafter(2.,-math.inf),dict(op='min',limit=2,unit=''))
    with pytest.raises(ValueError):_compare(1.9999999999999998,dict(op='min',limit=2,unit='count'))


@pytest.mark.parametrize('collection,field',[
    ('physical_constraints','width_min'),('physical_constraints','width_max'),
    ('spacing_constraints','line_to_line'),('spacing_constraints','line_to_pin'),
    ('via_constraints','drill'),('via_constraints','pad'),
    ('electrical_constraints','min_line_width'),('electrical_constraints','min_gap'),
])
@pytest.mark.parametrize('value',[True,False,float('nan'),float('inf'),-1,'NaN','Inf','bad'])
def test_legacy_rejects_invalid_fields_even_when_copper_is_unknown(collection,field,value):
    for copper in (None,35):
        with pytest.raises(ValueError):
            validate_constraints({collection:[dict(name='audit',**{field:value})]},copper_um=copper)


@pytest.mark.parametrize('path',[
    ('solder_mask','bridge'),('silkscreen','line_width'),('spacing','pth_to_pth'),('board_edge','inner')])
@pytest.mark.parametrize('value',[True,float('nan'),float('inf'),-.1])
def test_legacy_checklist_numeric_limits_are_strict(path,value):
    with pytest.raises(ValueError):validate_constraints(dict(checklist_rules={path[0]:{path[1]:dict(min=value)}}))


def test_legacy_preserves_symbolic_rules_zero_and_caller_data():
    source=dict(physical_constraints=[dict(name='audit',width_min=0)],
        spacing_constraints=[dict(name='symbolic',line_to_line='3W',line_to_pin=.2)],
        electrical_constraints=[dict(name='empty',is_diff_pair=True)],
        checklist_rules=dict(board_edge=dict(inner=dict(min=None))))
    before=deepcopy(source)
    result=validate_constraints(source,copper_um=35)
    assert result['error_count']>=1 and source==before


def stackfile(tmp_path,**updates):
    data=dict(layer_count=2,stackup=[dict(index=1,name='TOP',copper_um=35),dict(index=2,name='BOTTOM',copper_um=35)])
    data.update(updates);p=tmp_path/'stack.json';p.write_text(json.dumps(data),encoding='utf-8');return p


@pytest.mark.parametrize('index',[0,'0',False,True,-1,1.5,float('nan'),float('inf'),''])
def test_explicit_invalid_layer_index_never_falls_back_to_name(tmp_path,index):
    p=stackfile(tmp_path,stackup=[dict(index=index,name='TOP',copper_um=35),dict(index=2,name='BOTTOM',copper_um=35)])
    with pytest.raises(ValueError):import_stackup(p,2,'')


def test_missing_layer_index_can_still_be_inferred(tmp_path):
    p=stackfile(tmp_path,stackup=[dict(name='TOP',copper_um=35),dict(index=None,name='BOTTOM',copper_um=35)])
    assert [r['index'] for r in import_stackup(p,2,'')['rows']]==[1,2]


@pytest.mark.parametrize('copper',[0,False,True,'0','false',float('nan'),float('inf'),-1])
def test_explicit_invalid_copper_rejected_even_with_complete_stackup(tmp_path,copper):
    with pytest.raises(ValueError):import_stackup(stackfile(tmp_path),2,copper)


@pytest.mark.parametrize('copper',[None,'','   '])
def test_only_none_and_blank_strings_mean_unknown_copper(tmp_path,copper):
    assert import_stackup(stackfile(tmp_path),2,copper)['count']==2


@pytest.mark.parametrize('count',[257,10**100,'100000000000',-1,True,float('nan'),float('inf'),2.1])
def test_layer_count_rejected_before_expand(count):
    with pytest.raises(ValueError):copper_layers(dict(layer_count=count))


def test_layer_row_name_and_inferred_index_budgets():
    with pytest.raises(ValueError):copper_layers(dict(stackup=[dict(index=257,name='L257')]))
    with pytest.raises(ValueError):copper_layers(dict(stackup=[dict(index=1)]*257))
    with pytest.raises(ValueError):copper_layers(dict(layers=['TOP']*257))
    assert len(copper_layers(dict(layer_count=MAX_COPPER_LAYERS)))==256
    assert copper_layers({})==[]
    assert copper_layers(dict(layer_count=0))==[]
    with pytest.raises(ValueError):analyze_design(dict(layer_count=257))


def test_source_and_frozen_boundary5_diagnostic():
    from src.application.boundary5_diagnostic import check_boundary5
    result=check_boundary5()
    assert result['valid'] and all(result['checks'].values()) and result['endpoints']['probes']>2000


@pytest.mark.parametrize('count',[False,True,2.1,float('nan'),float('inf'),257])
def test_import_validates_current_source_count_without_truncation(tmp_path,count):
    with pytest.raises(ValueError):import_stackup(stackfile(tmp_path),count,'')


def test_stackup_normalization_leaves_original_records_unchanged():
    source=dict(layer_count=2,stackup=[dict(name='TOP',copper_um=35),dict(name='BOTTOM',copper_um=35)])
    before=deepcopy(source);rows=copper_layers(source)
    assert [r['index'] for r in rows]==[1,2] and source==before


def test_legacy_missing_values_are_not_fabricated_zeros():
    r=validate_constraints(dict(physical_constraints=[dict(name='missing',width_min=None)],
        electrical_constraints=[dict(name='missing',is_diff_pair=True,min_gap=None,min_line_width=None)]),copper_um=35)
    assert not r['errors']
