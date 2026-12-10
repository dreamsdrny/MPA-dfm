"""Synthetic 000482 lessons fixture, shared by source and frozen acceptance."""
from shapely.geometry import box, Point
from src.domain.pcba_reference import geometry_digest


def assembly_fixture():
    board=box(0,0,40,30)
    shapes=[box(2,2,4,4),box(5,2,7,4),box(15,10,17,11),box(2.5,2.5,3,3)]
    copper=shapes[0]
    for shape in shapes[1:]:copper=copper.union(shape)
    films={"copper_top":dict(role="copper_top",path="SYNTHETIC_TOP",brd_alignment=False,geometry=copper),
        "silkscreen_top":dict(role="silkscreen_top",path="SYNTHETIC_SILK",brd_alignment=False,geometry=box(2.1,2.1,2.3,2.3)),
        "mask_top":dict(role="mask_top",path="SYNTHETIC_MASK",brd_alignment=False,geometry=copper.buffer(.1)),
        "outline":dict(role="outline",path="SYNTHETIC_BOARD",brd_alignment=False,geometry=board)}
    def obj(**kw):return dict(side="TOP",confirmed=True,source="SYNTHETIC_APPROVED_RULE",**kw)
    raw=dict(unit="mm",coordinate_system="gerber",alignment_confirmed=True,geometry_sha256=geometry_digest(films),
        source="SYNTHETIC_APPROVED_RULE",components=[obj(refdes="R2",height_mm=2,height_source="SYNTHETIC_DATASHEET")],
        pads=[obj(refdes="L92",pin="1",heel_max_mm=.5,lead_outline=list(box(15.75,10,16.75,11).exterior.coords),toe_direction=[1,0])],
        bodies=[obj(refdes="C1",outline=list(box(.1,5,1.1,6).exterior.coords),spacing_mm=.254,edge_min_mm=1.27),
                obj(refdes="C2",outline=list(box(1.2,5,2.2,6).exterior.coords),spacing_mm=.254)],
        laser_regions=[obj(id="QR1",outline=list(box(2,2,8,8).exterior.coords),min_size_mm=8,no_via=True,no_trace=True,test_clearance_mm=6)],
        thermal_pads=[obj(refdes="Q31",pin="EP",ground_net="GND",via_policy="required_open",min_via_diameter_mm=.35,void_ratio_max=.40)],
        test_pads=[obj(id="TP1",refdes="TP1",pin="1",outline=list(box(4.6,2,4.8,2.2).exterior.coords),
            net="N1",measurement_basis="copper_edge",same_net_min_mm=.2032,different_net_min_mm=.4064,component_height_max_mm=5)],
        traces=[obj(id="T1",outline=list(box(2.5,2.5,3,3).exterior.coords))],
        panel=dict(is_panel=True,outline=list(board.exterior.coords),assembly_sides=["TOP"],marks_complete=True,
            min_count=3,center_to_edge_mm=4,asymmetric_required=True,marks=[],confirmed=True,source="SYNTHETIC_PANEL"),
        silk_smd=dict(min_clearance_mm=.01,confirmed=True,source="SYNTHETIC_SILK_RULE"),
        complete=dict(holes=True,traces=True,test_pads=True))
    # Test pad actual copper is explicitly present, not a free-floating rectangle.
    films["copper_top"]["geometry"]=copper.union(box(4.6,2,4.8,2.2))
    films["mask_top"]["geometry"]=films["copper_top"]["geometry"].buffer(.1)
    raw["geometry_sha256"]=geometry_digest(films)
    pads=[dict(refdes="Q31",pin="EP",id="Q31.EP",net="GND",smd=True,layer=1,outline=list(shapes[0].exterior.coords)),
        dict(refdes="R2",pin="1",id="R2.1",net="N2",smd=True,layer=1,outline=list(shapes[1].exterior.coords)),
        dict(refdes="L92",pin="1",id="L92.1",net="N3",smd=True,layer=1,outline=list(shapes[2].exterior.coords))]
    hole=dict(id="V1",index=0,kind="via",plated=True,alignment_confirmed=True,start_layer=1,end_layer=2,
        geometry=Point(3,3).buffer(.1),diameter_mm=.2,resin_filled=True,capped=False,process_source="SYNTHETIC_PLUG_PLAN")
    options=dict(pcba_requirements=raw,pad_geometry=dict(unit="mm",coordinate_system="gerber",alignment_confirmed=True,pads=pads),
        _pcba_board_outline=board)
    return films,options,[(dict(path="SYNTHETIC_DRILL"),hole)],[dict(index=1),dict(index=2)]


def evaluate_fixture(fixture=None):
    from src.domain.pcba_reference import scan_pcba_reference
    from src.domain.layout_geometry import nearby_pairs,ScanLimits
    films,options,holes,layers=fixture or assembly_fixture()
    checks=[];coverage=[];errors=[]
    def emit(film,point,item,field,actual,required,status,note,**attrs):
        checks.append(dict(item=item,field=field,measured=actual,capability=required,status=status,note=note,
            source=film["path"],layer=film["role"],x_mm=point.x,y_mm=point.y,**attrs))
    def pairs(shapes,distance,rule):yield from nearby_pairs(shapes,distance,ScanLimits())
    scan_pcba_reference(films,holes,options,layers,emit,pairs,coverage,errors)
    return dict(checks=checks,coverage=coverage,errors=errors)


def analyze_fixture():
    """Actual PCB scan/attach path, not a stubbed rule function."""
    from src.domain.layout_checks import scan_layout_checks
    from src.domain.layout_geometry import ScanLimits
    from src.adapters.object_configuration import object_rules
    from src.adapters.design_configuration import design_rules
    from src.adapters.pcb_configuration import load_capability
    from src.adapters.gerber_analysis import attach_gerber_result
    from src.dfm_engine import analyze_design
    from src.domain.stackup import copper_layers
    films,options,hole_records,_=assembly_fixture()
    design=dict(layer_count=2,copper_um=35,board_name="SYNTHETIC_ASSEMBLY8")
    layers=copper_layers(design,35)
    for _,hole in hole_records:hole.setdefault("process","mechanical")
    drills=[dict(path="SYNTHETIC_DRILL",role="drill",brd_alignment=False,holes=[h for _,h in hole_records],warnings=[])]
    scan=scan_layout_checks("SYNTHETIC_ASSEMBLY8",list(films.values()),set(),[],[],options["_pcba_board_outline"],
        load_capability("rigid","standard","hongban"),layers,options,ScanLimits(),drills=drills,
        object_rule_bundle=object_rules(),design_rule_bundle=design_rules())
    bundle=dict(scan,geometry_coverage=scan["coverage"],parsed_layers=[],folder="SYNTHETIC_ASSEMBLY8",copper_um=35,
        mask_bridge_checks=[],copper_layer_checks=[],geometry_complete=False)
    result=attach_gerber_result(analyze_design(design),bundle,"mm")
    frame=next(iter(result["geometry_sources"]))
    result["report_geometry_sources"]={frame:dict(coordinate_frame_id=frame,layers=[
        dict(name=r["role"],role=r["role"],source=r["path"],geometry_wkb=r["geometry"].wkb_hex) for r in films.values()])}
    result["analyzed_design"]=design
    return result
