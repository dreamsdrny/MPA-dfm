"""PCB-only route acceptance: ODB alone/BOM, explicit text files and .art sets."""
from pathlib import Path
from unittest.mock import patch

import pytest
from openpyxl import load_workbook

from src.application.qt_workbench import import_source,analyze_source
from src.application.pcb_materials import import_supplement,import_gerber_set
from tools.test_pcb_object_checks import odb_job


def settings(tmp_path):
    return dict(factory="hongban",board_type="rigid",level="standard",design={"copper_um":None},options={},output_dir=str(tmp_path/"out"))


def test_only_odb_runs_without_brd_cad_or_smt(tmp_path):
    p=tmp_path/"job.zip";odb_job(p);imported=import_source(p,"odb")
    with patch("src.application.brd_pipeline.run_brd_pipeline") as brd:
        payload=analyze_source(imported,settings(tmp_path))
    brd.assert_not_called()
    assert payload["model"]["layers"] and payload["result"]["layer_measurements"]
    assert not payload["result"].get("input_brd") and not payload["result"]["releasable"]
    assert Path(payload["result"]["pcb_run_snapshot"]).is_file()
    assert payload["result"]["parameter_snapshot"]["fields"]["comp_count"]["value"]==2


def test_odb_plus_bom_compares_manufacturing_refs_without_claiming_brd_identity(tmp_path):
    from src.application.reports import export_report
    p=tmp_path/"job.zip";odb_job(p)
    bom=tmp_path/"bom.csv";bom.write_text("refdes,footprint,part_number,side\nR1,CHIP,P1,TOP\nR2,OTHER,P2,TOP\nR9,CHIP,P3,TOP\n")
    result=analyze_source(import_source(p,"odb"),settings(tmp_path),str(bom))["result"]
    report=result["manufacturing_bom_analysis"]
    assert report["inventory_kind"]=="odb_components" and report["manufacturing_total"]==2
    assert report["brd_identity_verified"] is False and "bom_analysis" not in result
    assert {r["refdes"] for r in report["rows"]}=={"R1","R2","R9"}
    assert next(r for r in report["rows"] if r["refdes"]=="R2")["status"]=="conflict"
    target=tmp_path/"review.xlsx";export_report("pcb",target,pcb=result,board_meta={"report_layout":"concise","report_content":{"manufacturing_bom":True}})
    book=load_workbook(target);assert "制造BOM核对" in book.sheetnames;book.close()


def test_coordinate_txt_supports_explicit_mm_and_comp_xy_mils(tmp_path):
    p=tmp_path/"coords.txt";p.write_text("REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\nR1,0,-2.54,0,BOTTOM,CHIP\n")
    record=import_supplement(p,"coordinates");assert record["data"]["rows"][0]["x_mm"]==0
    p2=tmp_path/"COMP_XY.txt";p2.write_text("UUNITS = MILS\nR1 ! 100 ! 0 ! 90 ! m ! CHIP !\n")
    r=import_supplement(p2,"coordinates")["data"]["rows"][0]
    assert r["x_mm"]==2.54 and r["side"]=="BOTTOM"


@pytest.mark.parametrize("text",["REFDES,X,Y\nR1,1,2\n","REFDES,X_mm,Y_mm\nR1,NaN,2\n","UUNITS = UNKNOWN\nR1 ! 1 ! 2 ! 0 ! ! CHIP !\n"])
def test_coordinates_never_guess_units_or_nonfinite_values(tmp_path,text):
    p=tmp_path/"coordinates.txt";p.write_text(text)
    with pytest.raises(ValueError):import_supplement(p,"coordinates")


def test_odb_coordinate_check_does_not_overlay_unverified_origins(tmp_path):
    p=tmp_path/"job.zip";odb_job(p)
    coords=tmp_path/"coords.txt";coords.write_text("REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\nR1,100,200,0,TOP,CHIP\n")
    s=settings(tmp_path);s["supplements"]=[import_supplement(coords,"coordinates")]
    payload=analyze_source(import_source(p,"odb"),s)
    rows=payload["result"]["placement_comparison"]
    assert next(r for r in rows if r["refdes"]=="R1")["status"]=="review"
    assert "未平移" in " ".join(rows[0]["issues"])
    assert len(payload["models"])==1  # no coordinate inferred body/point overlay
    assert payload["result"]["component_coordinates"][0]["x_mm"]==0  # authoritative ODB origin remains unchanged
    assert payload["result"]["placement_inventories"][0]["rows"][0]["x_mm"]==100


def test_selected_art_set_keeps_all_selected_layers_and_source_hashes(tmp_path):
    from tools.test_pcb_geometry_checks import region,rectangle
    from src.infrastructure.snapshots import verify_sources
    paths=[]
    for name,function in [("TOP.art","Copper,L1,Top"),("BOTTOM.art","Copper,L2,Bot")]:
        p=tmp_path/name;p.write_text(region(rectangle(0,0,3,3),function));paths.append(p)
    imported=import_gerber_set(paths)
    assert len(imported["selected_paths"])==2
    assert len(imported["data"]["layers"])==2
    verify_sources(imported["sources"])
    paths[0].write_text("changed")
    with pytest.raises(ValueError,match="变化"):verify_sources(imported["sources"])


def test_two_manufacturing_sources_keep_models_and_frames_separate(tmp_path):
    from tools.test_pcb_geometry_checks import region,rectangle
    p=tmp_path/"job.zip";odb_job(p)
    films=tmp_path/"films";films.mkdir()
    (films/"TOP.art").write_text(region(rectangle(0,0,3,3),"Copper,L1,Top"))
    s=settings(tmp_path);s["supplements"]=[import_supplement(films,"gerber")]
    payload=analyze_source(import_source(p,"odb"),s)
    assert len(payload["models"])==2
    ids=[row["model"]["coordinate_frame_id"] for row in payload["models"]]
    assert len(set(ids))==2 and payload["result"]["analysis_mode"]=="pcb_materials"
    assert payload["result"]["pcb_material_ledger"][0]["kind"]=="gerber"


def test_stale_supplement_is_rejected(tmp_path):
    p=tmp_path/"job.zip";odb_job(p)
    coord=tmp_path/"coords.txt";coord.write_text("REFDES,X_mm,Y_mm\nR1,0,0\n")
    s=settings(tmp_path);s["supplements"]=[import_supplement(coord,"coordinates")];coord.write_text("changed")
    with pytest.raises(ValueError,match="变化"):analyze_source(import_source(p,"odb"),s)


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_gui_loads_supplement_without_auto_analysis_and_clears_on_new_primary(app,tmp_path):
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_deep_manufacturing_qt import wait,ipc_fixture
    w=QtWorkbench();errors=[];w._error=errors.append
    p=ipc_fixture(tmp_path/"board.xml");coord=tmp_path/"coordinates.txt";coord.write_text("REFDES,X_mm,Y_mm\nR1,0,0\n")
    try:
        w.load_source(str(p),"ipc2581");wait(app,lambda:not w.tasks.pending)
        w.load_supplement(str(coord),"coordinates");wait(app,lambda:not w.tasks.pending)
        assert not errors and len(w.supplements)==1 and w.result is None
        w.load_source(str(p),"ipc2581");wait(app,lambda:not w.tasks.pending)
        assert w.supplements==[] and w.result is None
    finally:w.close();app.processEvents()


def test_bounded_lzw_enforces_limit_and_malformed_data():
    from src.infrastructure.bounded_lzw import decompress
    text=b"test-safe"
    packed=sum(value<<(9*i) for i,value in enumerate(text))
    compressed=b"\x1f\x9d\x09"+packed.to_bytes((len(text)*9+7)//8,"little")
    assert decompress(compressed,100)==text
    with pytest.raises(ValueError,match="安全限量"):decompress(compressed,3)
    with pytest.raises(ValueError):decompress(b"bad",100)


def test_gui_smt_execution_is_enabled_with_explicit_scope(app):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench()
    try:
        assert w.scope.model().item(1).isEnabled() and w.scope.model().item(2).isEnabled()
        assert w.scope.currentText()=="仅 PCB"
    finally:w.close();app.processEvents()


def test_ipc356_and_odb_compare_exact_terminal_identity(tmp_path):
    from gerbonara.ipc356 import Netlist,TestRecord,PadType
    from gerbonara.utils import MM
    from gerbonara.cam import FileSettings
    p=tmp_path/"job.zip";odb_job(p)
    ipc=tmp_path/"netlist.ipc"
    data=Netlist(test_records=[TestRecord(pad_type=PadType.SMD_PAD,net_name="OTHER",ref_des="R1",pin_num="1",x=0,y=0,unit=MM)])
    data.test_records[0].leftover=""  # upstream dataclass typo in fixture writer
    data.save(ipc,settings=FileSettings(unit=MM))
    # gerbonara writer omits termination; supplied manufacturing file must have it.
    with ipc.open("a") as f:f.write("\n999\n")
    s=settings(tmp_path);s["supplements"]=[import_supplement(ipc,"ipc356")]
    result=analyze_source(import_source(p,"odb"),s)["result"]
    row=next(r for r in result["ipc_terminal_comparison"] if r["refdes"]=="R1" and r["pin"]=="1")
    assert row["status"]=="conflict" and row["manufacturing_net"]=="VCC"
    assert len(result["net_inventory"]["alternatives"])>=2


def test_duplicate_bom_is_explicit_quality_failure_even_without_brd(tmp_path):
    p=tmp_path/"job.zip";odb_job(p)
    bom=tmp_path/"bom.csv";bom.write_text("refdes,footprint\nR1,CHIP\nR1,CHIP\n")
    result=analyze_source(import_source(p,"odb"),settings(tmp_path),str(bom))["result"]
    assert any(row.get("field")=="bom_duplicate_refdes" and row["status"]=="fail" for row in result["items"])


def test_primary_detection_distinguishes_ipc356_from_xml_and_odb_archive(tmp_path):
    from src.application.pcb_materials import detect_primary_kind
    p=tmp_path/"job.odb++";odb_job(p)
    assert detect_primary_kind(p)=="odb"
    ipc=tmp_path/"netlist.ipc";ipc.write_text("P  UNITS CUST 0\n999\n")
    with pytest.raises(ValueError,match="补充"):detect_primary_kind(ipc)


def test_gerber_primary_with_odb_bom_coordinates_has_independent_reports(tmp_path):
    from tools.test_pcb_geometry_checks import region,rectangle
    from src.application.reports import export_report
    odb=tmp_path/"job.zip";odb_job(odb)
    art=tmp_path/"TOP.art";art.write_text(region(rectangle(0,0,3,3),"Copper,L1,Top"))
    coord=tmp_path/"coordinates.txt";coord.write_text("REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\nR1,0,0,0,TOP,CHIP\n")
    bom=tmp_path/"bom.csv";bom.write_text("refdes,footprint,side\nR1,CHIP,TOP\nR2,CHIP,TOP\n")
    s=settings(tmp_path);s["supplements"]=[import_supplement(odb,"odb"),import_supplement(coord,"coordinates")]
    payload=analyze_source(import_source(art,"gerber"),s,str(bom))
    r=payload["result"]
    assert r["manufacturing_bom_analysis"]["manufacturing_total"]==2
    assert len(payload["models"])==2 and len(r["placement_comparison"])==2
    report=tmp_path/"engineering.xlsx";export_report("pcb",report,pcb=r,board_meta={"report_layout":"engineering","report_content":{"manufacturing_bom":True,"placement":True,"material_ledger":True,"ipc_terminal":True}})
    book=load_workbook(report)
    assert {"制造BOM核对","器件坐标核对","PCB资料清单"}<=set(book.sheetnames);book.close()


def test_selected_art_set_rejects_duplicate_basenames(tmp_path):
    p=tmp_path/"a";p.mkdir();q=tmp_path/"b";q.mkdir()
    (p/"TOP.art").write_text("unused");(q/"top.art").write_text("unused")
    with pytest.raises(ValueError,match="同名"):import_gerber_set([p/"TOP.art",q/"top.art"])


def test_review_source_snapshot_rejects_modified_coordinate_after_analysis(tmp_path):
    from src.application.reports import export_report
    odb=tmp_path/"job.zip";odb_job(odb)
    coord=tmp_path/"coordinates.txt";coord.write_text("REFDES,X_mm,Y_mm\nR1,0,0\n")
    s=settings(tmp_path);s["supplements"]=[import_supplement(coord,"coordinates")]
    result=analyze_source(import_source(odb,"odb"),s)["result"]
    coord.write_text("changed")
    with pytest.raises(ValueError,match="变化"):export_report("pcb",tmp_path/"stale.xlsx",pcb=result,board_meta={"report_layout":"concise"})


def test_view_switch_blocks_locating_primary_width_in_other_frame(app):
    from src.ui.qt_workbench import QtWorkbench
    window=QtWorkbench()
    try:
        window.model={"coordinate_frame_id":"other"}
        window.width_model.replace([dict(layer="TOP",coordinate_frame_id="primary",x_mm=1,y_mm=2)])
        with patch.object(window,"_verified_focus") as focus:window._locate_width(window.width_table.model().index(0,0))
        focus.assert_not_called()
    finally:window.close();app.processEvents()


def test_long_lzw_stream_matches_upstream_with_code_width_growth():
    from src.infrastructure.bounded_lzw import decompress
    from unlzw3 import unlzw
    # Literal-only codes, padded to ncompress's 8-code groups at width change.
    literals=bytes(i%251 for i in range(1600));body=bytearray();chunk=[];bits=9;end=255;mask=511
    def flush(width):
        if chunk:
            packed=sum(code<<(width*i) for i,code in enumerate(chunk));body.extend(packed.to_bytes(width,"little"));chunk.clear()
    for index,value in enumerate(literals):
        if index>0 and end>=mask and bits<12:flush(bits);bits+=1;mask=(mask<<1)+1
        chunk.append(value)
        if len(chunk)==8:flush(bits)
        if index>0 and end<mask:end+=1
    if chunk:
        packed=sum(code<<(bits*i) for i,code in enumerate(chunk));body.extend(packed.to_bytes((len(chunk)*bits+7)//8,"little"))
    compressed=b"\x1f\x9d\x0c"+bytes(body)
    assert decompress(compressed,10000)==unlzw(compressed)==literals


def test_native_route_reads_back_txt_and_ipc_with_exact_identities(tmp_path):
    from src.application.pcb_materials import attach_materials
    from src.application.deep_manufacturing import DeepRequest,import_deep_source,analyze_deep_source
    from tools.test_deep_manufacturing_qt import ipc_fixture
    from src.infrastructure.snapshots import capture_sources
    p=ipc_fixture(tmp_path/"geometry.xml")
    payload=analyze_deep_source(import_deep_source(p,"ipc2581"),DeepRequest(str(p),"ipc2581"))
    board=tmp_path/"source.brd";board.write_bytes(b"fixture")
    txt=tmp_path/"coordinates.txt";txt.write_text("REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\nR1,0,0,0,TOP,CHIP\n")
    native=dict(components=[dict(refdes="R1",x_mm=0,y_mm=0,side="TOP",footprint="CHIP")],components_complete=True,objects={})
    payload["result"]["native_extraction"]=native
    payload["result"]["brd_auxiliary_export"]=dict(source_brd_sha256=capture_sources([board])[0]["sha256"],artifacts=capture_sources([txt]),
        stages={"component_coordinates":{"status":"exported","path":str(txt)}})
    imported=dict(kind="brd",source=str(board),sources=capture_sources([board]),data={})
    result=attach_materials(payload,imported,settings(tmp_path))["result"]
    assert len(result["placement_comparison"])==1 and result["pcb_material_ledger"][0]["kind"]=="coordinates"


def test_bounded_lzw_clear_block_alignment_matches_upstream():
    from src.infrastructure.bounded_lzw import decompress
    from unlzw3 import unlzw
    # First literal and clear code, pad to a complete 8-code group, then restart.
    first=(65|(256<<9)).to_bytes(9,"little")
    second=(66|(67<<9)).to_bytes(3,"little")
    compressed=b"\x1f\x9d\x8c"+first+second
    assert decompress(compressed,100)==unlzw(compressed)==b"ABC"


def test_qt_supplement_controls_do_not_overflow_small_window(app):
    from src.ui.qt_workbench import QtWorkbench
    w=QtWorkbench();w.resize(960,640);w.show();app.processEvents()
    try:
        for control in (w.supplement_button,w.clear_supplement_button,w.brd_settings_button):
            assert control.mapTo(w,control.rect().bottomRight()).x()<=w.width()
        assert w.parameter_table.viewport().height()>140
    finally:w.close();app.processEvents()


def test_coordinate_normalized_duplicate_headers_and_invalid_mirror_are_rejected(tmp_path):
    for index,text in enumerate(["REFDES,X_mm,Y_mm,x_MM\nR1,0,0,1\n","UUNITS = MM\nR1 ! 0 ! 0 ! 0 ! bad-mirror ! CHIP !\n"]):
        p=tmp_path/(str(index)+".txt");p.write_text(text)
        with pytest.raises(ValueError):import_supplement(p,"coordinates")


def test_gerber_txt_bom_without_odb_uses_explicit_placement_inventory(tmp_path):
    from tools.test_pcb_geometry_checks import region,rectangle
    art=tmp_path/"TOP.art";art.write_text(region(rectangle(0,0,3,3),"Copper,L1,Top"))
    coord=tmp_path/"placement.txt";coord.write_text("REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\nR1,0,0,0,TOP,CHIP\n")
    bom=tmp_path/"bom.csv";bom.write_text("refdes,footprint,side\nR1,CHIP,TOP\n")
    s=settings(tmp_path);s["supplements"]=[import_supplement(coord,"coordinates")]
    r=analyze_source(import_source(art,"gerber"),s,str(bom))["result"]
    assert r["manufacturing_bom_analysis"]["inventory_kind"]=="coordinates_components"
    assert r["manufacturing_bom_analysis"]["manufacturing_total"]==1
    assert r["manufacturing_bom_analysis"]["inventory_complete"] is False
    assert not r.get("input_brd") and "bom_analysis" not in r


def test_multiple_bom_attribute_matches_do_not_become_brd_identity(tmp_path):
    p=tmp_path/"job.zip";odb_job(p)
    bom=tmp_path/"bom.csv";bom.write_text("refdes,footprint,side\nR1,CHIP,TOP\nR2,CHIP,TOP\n")
    r=analyze_source(import_source(p,"odb"),settings(tmp_path),str(bom))["result"]
    assert all(row["status"]=="matched" for row in r["manufacturing_bom_analysis"]["rows"])
    assert all(row["verification"]["physical_model"]=="unverified" for row in r["manufacturing_bom_analysis"]["rows"])
    assert not r["manufacturing_bom_analysis"]["brd_identity_verified"]
    assert not r["releasable"]


def test_component_duplicates_are_preserved_not_selected():
    from src.domain.pcb_materials import compare_components
    supplied=[dict(refdes="R1",side="TOP"),dict(refdes="r1",side="BOTTOM")]
    actual=[dict(refdes="R1",x_mm=0,y_mm=0,side="TOP")]
    rows=compare_components(supplied,actual,label="test")
    assert rows[0]["status"]=="review" and len(rows[0]["supplied_records"])==2
    assert "位号重复" in rows[0]["issues"][0]
