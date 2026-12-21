"""739 lessons with explicit synthetic board, objects and source evidence."""
from shapely.geometry import box
from src.application.assembly_reference_fixture import assembly_fixture,evaluate_fixture
from src.domain.pcba_reference import geometry_digest


def fixture739():
    films,options,holes,layers=assembly_fixture();raw=options['pcba_requirements']
    bottom=box(10,10,12,12).union(box(15,15,16,16))
    films['copper_bottom']=dict(role='copper_bottom',path='SYNTHETIC_BOTTOM',brd_alignment=False,geometry=bottom)
    films['mask_bottom']=dict(role='mask_bottom',path='SYNTHETIC_BOTTOM_MASK',brd_alignment=False,geometry=bottom.buffer(.1))
    films['paste_top']=dict(role='paste_top',path='SYNTHETIC_PASTE',brd_alignment=False,geometry=box(2.8,2.8,3.2,3.2))
    raw['test_pads'][0]['min_contact_mm']=.8
    raw['components'] += [dict(refdes='U6',side='BOTTOM',confirmed=True,source='SYNTHETIC_COMPONENT_LIST',
        outline=list(box(10.5,10.5,11.5,11.5).exterior.coords),silkscreen_required=True)]
    raw['silkscreen_inventory']=dict(confirmed=True,source='SYNTHETIC_TEXT_INVENTORY',complete=dict(TOP=True,BOTTOM=True),records=[])
    raw['white_oil_regions']=[dict(id='WHITE1',side='BOTTOM',process='white_oil',confirmed=True,source='SYNTHETIC_WHITE_PROCESS',
        outline=list(box(10,10,12,12).exterior.coords),min_clearance_mm=.2)]
    raw['bodies'].append(dict(refdes='U6',side='BOTTOM',confirmed=True,source='SYNTHETIC_DATASHEET_BODY',outline=list(box(10.5,10.5,11.5,11.5).exterior.coords)))
    raw['traces'].append(dict(id='BT1',side='BOTTOM',confirmed=True,source='SYNTHETIC_TRACE',outline=list(box(10.2,10.2,11.8,10.4).exterior.coords)))
    raw['paste_via_policy']=dict(forbidden=True,confirmed=True,source='SYNTHETIC_APPROVED_PASTE_POLICY')
    raw['pads'][0].update(width_direction=[1,0],width_min_mm=2.5)
    raw['pads'].append(dict(refdes='Q31',pin='EP',side='TOP',confirmed=True,source='SYNTHETIC_ORDINARY_PAD_POLICY',via_in_pad_policy='forbidden'))
    raw['geometry_sha256']=geometry_digest(films)
    return films,options,holes,layers


def evaluate739():return evaluate_fixture(fixture739())


def analyze739():
    from src.domain.layout_checks import scan_layout_checks
    from src.domain.layout_geometry import ScanLimits
    from src.adapters.object_configuration import object_rules
    from src.adapters.design_configuration import design_rules
    from src.adapters.pcb_configuration import load_capability
    from src.adapters.gerber_analysis import attach_gerber_result
    from src.dfm_engine import analyze_design
    from src.domain.stackup import copper_layers
    films,options,holes,_=fixture739();design=dict(layer_count=2,copper_um=35,board_name='SYNTHETIC_739')
    for _,hole in holes:hole.setdefault('process','mechanical')
    drills=[dict(role='drill',path='SYNTHETIC_DRILL',brd_alignment=False,holes=[h for _,h in holes],warnings=[])]
    scan=scan_layout_checks('SYNTHETIC_739',list(films.values()),set(),[],[],options['_pcba_board_outline'],
        load_capability('rigid','standard','hongban'),copper_layers(design,35),options,ScanLimits(),drills=drills,
        object_rule_bundle=object_rules(),design_rule_bundle=design_rules())
    result=attach_gerber_result(analyze_design(design),dict(scan,geometry_coverage=scan['coverage'],parsed_layers=[],folder='SYNTHETIC_739',
        copper_um=35,mask_bridge_checks=[],copper_layer_checks=[],geometry_complete=False),'mm')
    frame=next(iter(result['geometry_sources']))
    result['report_geometry_sources']={frame:dict(coordinate_frame_id=frame,layers=[dict(name=r['role'],role=r['role'],source=r['path'],geometry_wkb=r['geometry'].wkb_hex) for r in films.values()])}
    result['analyzed_design']=design
    return result
