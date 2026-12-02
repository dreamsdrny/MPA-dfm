"""Actual parser, graph and Qt checks; fixtures are not customer-board approval."""
from copy import deepcopy
import time

import pytest
from shapely.geometry import box,Point
from shapely.ops import unary_union

from src.adapters.ipc2581_reader import parse_ipc2581
from src.domain.layer_measurements import measure_layer_width
from src.domain.net_connectivity import check_connectivity


def ipc_fixture(path,extra="",units="MM"):
    path.write_text(f'''<?xml version="1.0"?>
<IPC-2581 xmlns="http://webstds.ipc.org/2581" revision="C">
 <Content><DictionaryStandard units="{units}"><EntryStandard id="pad"><Circle diameter="0.6"/></EntryStandard></DictionaryStandard>
 <DictionaryLineDesc units="{units}"><EntryLineDesc id="trace"><LineDesc lineWidth="0.12"/></EntryLineDesc></DictionaryLineDesc></Content>
 <Ecad><CadData units="{units}">
 <Layer name="TOP" layerFunction="CONDUCTOR" side="TOP"/>
 <Layer name="BOTTOM" layerFunction="CONDUCTOR" side="BOTTOM"/>
 <Layer name="DRILL" layerFunction="DRILL"><Span fromLayer="TOP" toLayer="BOTTOM"/></Layer>
 <Stackup><StackupGroup><StackupLayer layerOrGroupRef="TOP" thickness="0.035"/><StackupLayer layerOrGroupRef="BOTTOM" thickness="0.035"/></StackupGroup></Stackup>
 <Step name="PCB">
 <LogicalNet name="GND"><PinRef componentRef="R1" pin="1"/><PinRef componentRef="R2" pin="1"/></LogicalNet>
 <PadStackDef name="PTH"><PadstackHoleDef diameter="0.2" platingStatus="PLATED"/><PadstackPadDef layerRef="TOP"/><PadstackPadDef layerRef="BOTTOM"/></PadStackDef>
 <Profile><Polygon><PolyBegin x="-1" y="-1"/><PolyStepSegment x="12" y="-1"/><PolyStepSegment x="12" y="4"/><PolyStepSegment x="-1" y="4"/><PolyStepSegment x="-1" y="-1"/></Polygon></Profile>
 <LayerFeature layerRef="TOP"><Set net="GND">
 <Pad padstackDefRef="PTH"><Location x="0" y="0"/><StandardPrimitiveRef id="pad"/><PinRef componentRef="R1" pin="1"/></Pad>
 <Features><Line startX="0" startY="0" endX="5" endY="0"><LineDescRef id="trace"/></Line></Features>
 <Pad><Location x="10" y="0"/><StandardPrimitiveRef id="pad"/><PinRef componentRef="R2" pin="1"/></Pad>
 </Set></LayerFeature>
 <LayerFeature layerRef="BOTTOM"><Set net="GND"><Features><Line startX="0" startY="0" endX="5" endY="0"><LineDescRef id="trace"/></Line></Features></Set></LayerFeature>
 <LayerFeature layerRef="DRILL"><Set net="GND"><Hole name="H1" diameter="0.2" platingStatus="VIA" x="0" y="0"/></Set></LayerFeature>
 {extra}</Step></CadData></Ecad></IPC-2581>''',encoding="utf-8")
    return path


def test_ipc_reads_namespaced_nets_dictionary_stackup_and_spans(tmp_path):
    data=parse_ipc2581(ipc_fixture(tmp_path/"board.xml"))
    assert data["status"]=="parsed",data["warnings"]
    assert data["logical_nets"]["GND"][1]==dict(refdes="R2",pin="1")
    assert data["stackup"][0]["copper_um"]==pytest.approx(35)
    assert len(data["terminals"])==2
    assert data["holes"][0]["start_layer"]==1 and data["holes"][0]["end_layer"]==2
    assert data["holes"][0]["process"] is None  # VIA != laser process
    trace=data["films"][0]["records"][1]
    assert trace["width_mm"]==pytest.approx(.12)
    assert data["geometry_complete"] is False


def test_ipc_rejects_entities_unknown_units_and_reports_unsupported(tmp_path):
    p=tmp_path/"bad.xml"
    p.write_text('<!DOCTYPE foo [<!ENTITY x SYSTEM "file:///secret">]><IPC-2581 revision="C">&x;</IPC-2581>')
    with pytest.raises(Exception):parse_ipc2581(p)
    ipc_fixture(p,units="UNKNOWN")
    with pytest.raises(ValueError,match="单位"):parse_ipc2581(p)
    ipc_fixture(p,extra='<LayerFeature layerRef="TOP"><Set net="GND"><Features><Unsupported/></Features></Set></LayerFeature>')
    r=parse_ipc2581(p)
    assert r["status"]=="partial" and any("Unsupported" in w for w in r["warnings"])


def test_ipc_real_cadheader_units_and_dictionary_transform(tmp_path):
    from shapely import from_wkb
    p=ipc_fixture(tmp_path/"header.xml")
    text=p.read_text().replace('<CadData units="MM">','<CadHeader units="MM"/><CadData>')
    text=text.replace('<Location x="0" y="0"/><StandardPrimitiveRef id="pad"/>',
                      '<Location x="2" y="3"/><StandardPrimitiveRef id="pad"/>',1)
    p.write_text(text,encoding="utf-8")
    r=parse_ipc2581(p)
    shape=from_wkb(r["terminals"][0]["geometry_wkb"])
    assert [shape.centroid.x,shape.centroid.y]==pytest.approx([2,3])
    p.write_text(text.replace('<CadHeader units="MM"/>','<CadHeader units="INCH"/>').replace('<CadData>','<CadData units="MM">'))
    with pytest.raises(ValueError,match="单位冲突"):parse_ipc2581(p)


def test_ipc_cycle_cutout_multistep_and_negative_polarity(tmp_path):
    p=ipc_fixture(tmp_path/"cycle.xml")
    text=p.read_text()
    p.write_text(text.replace('<Circle diameter="0.6"/>','<StandardPrimitiveRef id="pad"/>'))
    r=parse_ipc2581(p)
    assert any("循环" in w for w in r["warnings"])
    p.write_text(text.replace('</CadData>','<Step name="OTHER"/></CadData>'))
    assert parse_ipc2581(p)["status"]=="needs_step"
    assert parse_ipc2581(p,"PCB")["selected_step"]=="PCB"
    from defusedxml.ElementTree import fromstring
    from src.adapters.ipc2581_geometry import GeometryDecoder
    poly='<Polygon><PolyBegin x="0" y="0"/><PolyStepSegment x="4" y="0"/><PolyStepSegment x="4" y="4"/><PolyStepSegment x="0" y="4"/><PolyStepSegment x="0" y="0"/></Polygon>'
    cut=poly.replace('x="0"','x="1"').replace('y="0"','y="1"').replace('x="4"','x="3"').replace('y="4"','y="3"')
    shape,_=GeometryDecoder(1).decode(fromstring('<Contour>'+poly+'<Cutout>'+cut+'</Cutout></Contour>'))
    assert shape.area==pytest.approx(12)


def test_cleared_and_repainted_copper_does_not_resurrect_old_net():
    shape=box(0,0,2,1)
    f=film("TOP",shape,"OLD")
    f["records"].extend([dict(geometry_wkb=shape.wkb_hex,polarity="N",net=""),
                          dict(geometry_wkb=shape.wkb_hex,polarity="P",net="NEW")])
    r=check_connectivity([f],declarations=dict(net_ties_complete=True))
    assert not any(v["check_key"]=="net_short" for v in r["findings"])


def test_domain_cancel_and_graph_budget_preserve_incomplete():
    from src.domain.layout_geometry import ScanLimits
    from src.infrastructure.cancellation import TaskCancelled
    def cancel():raise TaskCancelled("cancelled")
    with pytest.raises(TaskCancelled):
        check_connectivity([film("TOP",box(0,0,1,1))],checkpoint=cancel)
    r=check_connectivity([film("TOP",unary_union([box(i*2,0,i*2+1,1) for i in range(5)]))],limits=ScanLimits(max_candidates=1))
    assert not r["complete"] and any("预算" in g for g in r["gaps"])


def test_ipc_oval_and_maximum_corner_radius_do_not_become_rectangle():
    from math import pi
    from defusedxml.ElementTree import fromstring
    from src.adapters.ipc2581_geometry import GeometryDecoder
    for xml,expected in (('<Oval width="1" height="1"/>',pi/4),
                         ('<RectRound width="2" height="1" radius="0.5"/>',1+pi/4)):
        shape,_=GeometryDecoder(1).decode(fromstring(xml))
        assert shape.area==pytest.approx(expected,abs=.0002)


def test_minimum_neck_is_found_when_a_narrower_dead_end_exists():
    shape=unary_union([box(0,0,2,2),box(2,.9,4,1.1),box(4,0,6,2),box(6,.975,7,1.025)])
    r=measure_layer_width(shape)
    assert r["min_boundary_width"]["measured"]==pytest.approx(.05)
    assert r["min_neck_width"]["measured"]==pytest.approx(.2)


def test_barrel_does_not_connect_copper_island_inside_the_drill():
    # A copper island wholly inside a drill is removed by manufacturing, not a
    # contact to the plated barrel. It must not bridge these two layer graphs.
    f=[film("TOP",box(-1,-1,1,1)),film("BOTTOM",box(-.03,-.03,.03,.03))]
    terminals=[dict(id=ref,refdes=ref,pin="1",net="GND",layer=layer,geometry_wkb=Point(0,0).buffer(.01).wkb_hex)
               for ref,layer in (("R1","TOP"),("R2","BOTTOM"))]
    barrel=dict(id="V1",layers=["TOP","BOTTOM"],plated=True,net="GND",geometry_wkb=Point(0,0).buffer(.2).wkb_hex)
    r=check_connectivity(f,terminals,[barrel],dict(GND=[dict(refdes="R1",pin="1"),dict(refdes="R2",pin="1")]))
    assert not r["complete"] and any(v["check_key"]=="net_open" for v in r["findings"])
    assert any("孔壁" in g for g in r["gaps"])


def test_layer_width_and_located_neck_and_budget():
    shape=unary_union([box(0,0,2,2),box(2,.9,4,1.1),box(4,0,6,2)])
    r=measure_layer_width(shape)
    assert r["min_boundary_width"]["measured"]==pytest.approx(.2)
    assert r["min_neck_width"]["x_mm"]==pytest.approx(3)
    assert not r["full_board_complete"]
    from src.domain.layout_geometry import ScanLimits
    r=measure_layer_width(shape,limits=ScanLimits(max_candidates=1))
    assert not r["stats"]["complete"] and r["warnings"]


def film(name,shape,net="GND"):
    return dict(name=name,role="copper",status="parsed",geometry_wkb=shape.wkb_hex,
        records=[dict(geometry_wkb=shape.wkb_hex,net=net,polarity="P")])


def test_connectivity_does_not_join_layers_without_explicit_plated_span():
    films=[film("TOP",box(-1,-1,1,1)),film("BOTTOM",box(-1,-1,1,1))]
    terminals=[dict(id=ref,refdes=ref,pin="1",net="GND",layer=layer,geometry_wkb=Point(0,0).buffer(.1).wkb_hex)
               for ref,layer in (("R1","TOP"),("R2","BOTTOM"))]
    logical=dict(GND=[dict(refdes="R1",pin="1"),dict(refdes="R2",pin="1")])
    declarations=dict(logical_complete=True,geometry_complete=True,barrels_complete=True,net_ties_complete=True)
    a=check_connectivity(films,terminals,[],logical,declarations=declarations)
    assert a["findings"][0]["check_key"]=="net_open"
    barrel=dict(id="V1",layers=["TOP","BOTTOM"],plated=True,net="GND",geometry_wkb=Point(0,0).buffer(.2).wkb_hex)
    b=check_connectivity(films,terminals,[barrel],logical,declarations=declarations)
    assert b["complete"] and not b["findings"]
    barrel["plated"]=None
    c=check_connectivity(films,terminals,[barrel],logical,declarations=declarations)
    assert not c["complete"] and c["findings"][0]["status"]=="warn_limit"


def test_short_requires_known_net_tie_policy_and_does_not_guess_nearby_contacts():
    shape=box(0,0,10,1)
    f=film("TOP",shape,"A")
    f["records"].append(dict(net="B",polarity="P",geometry_wkb=box(9,0,10,1).wkb_hex))
    r=check_connectivity([f])
    assert any(v["check_key"]=="net_short" and v["status"]=="warn_limit" for v in r["findings"])
    r=check_connectivity([f],declarations=dict(net_ties_complete=True))
    assert any(v["status"]=="fail" for v in r["findings"])
    second=film("TOP",unary_union([box(0,0,1,1),box(1.0001,0,2,1)]),"")
    r=check_connectivity([second])
    assert r["nodes"]==2


def test_deep_ipc_application_reuses_checks_and_preserves_sources(tmp_path):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    path=ipc_fixture(tmp_path/"pcb.xml")
    before=path.read_bytes()
    imported=import_deep_source(path,"ipc2581")
    output=analyze_deep_source(imported,DeepRequest(str(path),"ipc2581"))
    r=output["result"]
    assert len(r["layer_measurements"])==2
    assert r["net_inventory"]["nets"][0]["name"]=="GND"
    assert any(v["check_key"]=="net_open" for v in r["connectivity"]["findings"])
    assert output["model"]["layers"]
    assert not r["releasable"]
    from src.application.qt_workbench import network_view_model
    model=network_view_model(r["net_inventory"],"GND")
    # A true 0.6mm circular land is retained, not a giant bounding-box fill.
    assert sum(len(poly[0]) for l in model["layers"] for poly in l["polygons"])>20
    assert path.read_bytes()==before
    path.write_bytes(before+b" ")
    with pytest.raises(ValueError,match="变化"):
        analyze_deep_source(imported,DeepRequest(str(path),"ipc2581"))


@pytest.mark.parametrize("kind",["gerber","odb"])
def test_deep_other_formats_real_readers(tmp_path,kind):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    if kind=="gerber":
        from tools.test_auto_parameters_network import x2_films
        path=tmp_path/"films";x2_films(path)
    else:
        from tools.test_pcb_object_checks import odb_job
        path=tmp_path/"job.zip";odb_job(path)
    imported=import_deep_source(path,kind)
    r=analyze_deep_source(imported,DeepRequest(str(path),kind))["result"]
    assert r["layer_measurements"] and r["net_inventory"]["nets"]
    assert r["releasable"] is False


def test_explicit_hole_process_runs_diameter_and_ring_without_guess(tmp_path):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    path=ipc_fixture(tmp_path/"hole.xml")
    imported=import_deep_source(path,"ipc2581")
    r=analyze_deep_source(imported,DeepRequest(str(path),"ipc2581",options=dict(hole_attributes={"H1":dict(process="laser")})))["result"]
    evidence=r["inspection_evidence"]
    assert any(e["check_key"]=="min_laser_via" and e.get("inspected") for e in evidence)
    assert not any(e["check_key"]=="min_mech_drill" and e.get("inspected") for e in evidence)
    with pytest.raises(ValueError,match="未命中"):
        analyze_deep_source(imported,DeepRequest(str(path),"ipc2581",options=dict(hole_attributes={"not-a-hole":dict(process="laser")})))
    with pytest.raises(ValueError,match="布尔"):
        analyze_deep_source(imported,DeepRequest(str(path),"ipc2581",options=dict(connectivity=dict(geometry_complete="true"))))


def test_ipc_mask_test_pads_coverlay_share_manufacturing_scanner(tmp_path):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    p=ipc_fixture(tmp_path/"manufacturing.xml")
    text=p.read_text().replace('<Layer name="DRILL"',
        '<Layer name="MASK_TOP" layerFunction="SOLDERMASK" side="TOP"/>'
        '<Layer name="CVL_TOP" layerFunction="COVERLAY" side="TOP"/>'
        '<Layer name="DRILL"')
    extra='''<LayerFeature layerRef="MASK_TOP"><Set><Features><Location x="0" y="0"/><Circle diameter="0.8"/></Features></Set></LayerFeature>
    <LayerFeature layerRef="CVL_TOP"><Set><Features><Location x="0" y="0"/><Circle diameter="0.9"/></Features></Set></LayerFeature>'''
    p.write_text(text.replace('</Step>',extra+'</Step>'))
    # Actual circle land is retained and the test method is explicitly supplied.
    coords=list(Point(0,0).buffer(.2,quad_segs=64).exterior.coords)
    options=dict(pad_policies={"R1.1":dict(mask_required=True,mask_policy="open",coverlay_open_required=True)},
        test_pad_geometry=dict(unit="mm",coordinate_system="gerber",alignment_confirmed=True,
            pads=[dict(id="R1.1",method="2wire",side="TOP",outline=coords)]))
    r=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581",board_type="flex",options=options))["result"]
    assert any(e["check_key"]=="test_pad_2wire" and e.get("inspected") for e in r["inspection_evidence"])
    assert any(e["check_key"]=="solder_mask_opening" and e.get("inspected") for e in r["inspection_evidence"])
    assert any(e["check_key"]=="coverlay_window" and e.get("inspected") for e in r["inspection_evidence"])
    assert any(c["rule"]=="pad_to_mask_clearance" for c in r["geometry_coverage"])
    assert not r["releasable"]


def test_deep_report_preserves_measurements_and_sheet_selection(tmp_path):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    from src.application.reports import export_report
    from openpyxl import load_workbook
    path=ipc_fixture(tmp_path/"report_source.xml")
    result=analyze_deep_source(import_deep_source(path,"ipc2581"),DeepRequest(str(path),"ipc2581"))["result"]
    report=tmp_path/"deep.xlsx"
    export_report("pcb",report,pcb=result)
    book=load_workbook(report,read_only=True)
    assert {"逐层线宽与颈宽","网络连通检查"}<=set(book.sheetnames)
    assert book["逐层线宽与颈宽"].cell(2,3).value==pytest.approx(.12)
    book.close()
    selected=tmp_path/"selected.xlsx"
    export_report("pcb",selected,pcb=result,board_meta=dict(report_sheets=["Main"]))
    book=load_workbook(selected,read_only=True)
    assert "逐层线宽与颈宽" not in book.sheetnames and "网络连通检查" not in book.sheetnames
    book.close()


def test_cleared_terminal_is_not_resurrected_by_application_graph(tmp_path):
    from src.application.deep_manufacturing import _connectivity_inputs
    shape=box(0,0,1,1)
    f=film("TOP",shape,"OLD")
    f["records"][0].update(refdes="R1",pin="1")
    f["records"].extend([dict(geometry_wkb=shape.wkb_hex,polarity="N"),dict(geometry_wkb=shape.wkb_hex,polarity="P",net="NEW")])
    copper,terminals,barrels,logical=_connectivity_inputs(dict(films=[f],terminals=[dict(refdes="R1",pin="1",net="OLD")]))
    assert not terminals


def test_qt_entry_license_failure_never_creates_business_window(app,tmp_path):
    from unittest.mock import patch
    import mpa_dfm_qt
    from src.infrastructure.integrity import IntegrityError
    with patch("src.bootstrap.prepare_startup",side_effect=IntegrityError("expired")),patch("src.ui.qt_workbench.QtWorkbench") as gui:
        assert mpa_dfm_qt.main(["--check-qt",str(tmp_path/"denied.json")])==1
    gui.assert_not_called()


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def wait(app,predicate,timeout=30):
    end=time.monotonic()+timeout
    while not predicate() and time.monotonic()<end:
        app.processEvents();time.sleep(.005)
    app.processEvents()
    assert predicate(),"Qt task timed out"


def test_qt_five_sections_virtual_tables_persistent_scene_and_real_import(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from PySide6.QtWidgets import QTableView,QGraphicsView
    window=QtWorkbench()
    errors=[]
    window._error=errors.append
    window.show();app.processEvents()
    try:
        assert window.pages.count()==5 and isinstance(window.parameter_table,QTableView)
        assert isinstance(window.board.view,QGraphicsView)
        assert window.parameter_model.rowCount()==48
        p=ipc_fixture(tmp_path/"board.xml")
        window.load_source(str(p),"ipc2581")
        wait(app,lambda:not window.tasks.pending)
        assert window.imported and not window.result
        window.run_analysis()
        wait(app,lambda:not window.tasks.pending)
        assert not errors,errors
        assert window.result and window.width_model.rowCount()==2
        window.pages.setCurrentIndex(3);app.processEvents()
        scene=window.board.view.scene()
        count=len(scene.items())
        for _ in range(10):
            window.board.view.zoom(1.25);window.board.view.zoom(.8)
            window.board.toggle_fullscreen();app.processEvents();window.board.exit_fullscreen();app.processEvents()
        assert window.board.view.scene() is scene and len(scene.items())==count
        profile=window.board.view.layer_items["Profile"]
        from PySide6.QtCore import Qt
        assert profile.brush().style()==Qt.BrushStyle.NoBrush
        assert window.summary.maximumHeight()<=150
        window.open_network();app.processEvents()
        wait(app,lambda:not window.tasks.pending)
        assert window.network_windows
        snap=deepcopy(window.result)
        window.network_windows[0].board.view.zoom(1.5)
        assert window.result==snap
    finally:
        for child in list(window.network_windows):child.close()
        window.close();app.processEvents()


def test_qt_cancel_prevents_late_success_callback(app):
    import threading
    from src.ui.qt_tasks import QtTasks
    started=threading.Event();release=threading.Event()
    tasks=QtTasks()
    success=[];errors=[]
    def work(progress):
        started.set()
        assert release.wait(5)
        return "stale-success"
    try:
        tasks.submit("test",work,success.append,errors.append)
        assert started.wait(2)
        tasks.cancel();release.set()
        wait(app,lambda:not tasks.pending)
        assert not success and errors
    finally:
        release.set();tasks.pool.waitForDone(5000)


def test_qt_model_handles_large_table_without_cell_widgets(app):
    from src.ui.qt_models import RecordModel
    from PySide6.QtCore import Qt
    rows=[dict(value=i) for i in range(100000)]
    model=RecordModel([("value","数值")],rows)
    assert model.rowCount()==100000
    assert model.data(model.index(0,0),Qt.ItemDataRole.DisplayRole)=="0"
    assert model.data(model.index(99999,0),Qt.ItemDataRole.DisplayRole)=="99999"


def test_qt_brd_path_preserves_bom_and_adds_deep_measurements(tmp_path):
    from unittest.mock import patch
    from pathlib import Path
    from src.application.qt_workbench import import_source,analyze_source
    from tools.test_manufacturing_pipeline import fake_gerber,fake_run
    from src.brd_input import content_sha256
    board=tmp_path/"board.brd"
    # The import is real and format-valid. Native producers are intentionally
    # simulated; this does not assert licensed Cadence compatibility.
    board.write_bytes((Path(__file__).resolve().parents[1]/"demo/DEMO_BOARD.brd").read_bytes())
    editor=tmp_path/"allegro.exe";editor.write_bytes(b"synthetic")
    for name in ("nctape.exe","ncroute.exe","brd2odb.exe"):(tmp_path/name).write_bytes(b"synthetic")
    extract=tmp_path/"extract";extract.mkdir()
    native=dict(status="extracted",directory=str(extract),source_brd_sha256=content_sha256(board),source_brd=str(board),
        unit="mm",components_complete=True,components=[dict(refdes="R1",part_number="A",footprint="CHIP",side="TOP",x_mm=1,y_mm=2,rotation=0)],
        updates=dict(layer_count=2,layers=["TOP","BOTTOM"],comp_count=1,stackup=[dict(index=1,name="TOP",copper_um=35),dict(index=2,name="BOTTOM",copper_um=35)]),warnings=[],objects={})
    bom=tmp_path/"bom.csv";bom.write_text("refdes,part_number,footprint,side\nR1,A,CHIP,TOP\n")
    def simulated(command,work,timeout,environment=None):
        copy=work/"board.brd"
        original=copy.read_bytes()
        try:
            copy.write_bytes(b"source-board")
            return fake_run(command,work,timeout,environment)
        finally:
            copy.write_bytes(original)
    imported=import_source(str(board),"brd")
    with patch("src.application.brd_extraction.prepare_brd_data",return_value=native),\
         patch("src.gerber_export.export_brd_gerbers",side_effect=fake_gerber),\
         patch("src.manufacturing_export._run",side_effect=simulated):
        payload=analyze_source(imported,dict(factory="hongban",board_type="rigid",level="standard",design=dict(copper_um=None),
            output_dir=str(tmp_path/"out"),editor_path=str(editor),odb_exporter=str(tmp_path/"brd2odb.exe")),str(bom))
    assert payload["result"]["bom_analysis"]["total"]==1
    assert payload["result"]["layer_measurements"]
    assert payload["result"]["input_brd_sha256"]==content_sha256(board)
    assert payload["model"] and not payload["result"]["releasable"]
