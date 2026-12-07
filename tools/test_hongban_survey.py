"""08-31 workbook, typed comparisons, evidence gaps and report regressions."""
from copy import deepcopy
import hashlib
from pathlib import Path

import pytest

from src.dfm_engine import analyze_design, load_capability, load_capability_db
from src.domain.capability_inspection import evaluate_capabilities, rules_for
from src.domain.pcb_rules import get_annular_ring_capability, get_sm_bridge_capability

ROOT=Path(__file__).resolve().parents[1]
WORKBOOK=Path(r"D:\Evan\总结知识\制程能力\邮件问红版\26年八月-计划重新问\硬板-红板制程能力评估-08-31.xlsx")


def input_row(path, values, **extra):
    return dict(capability_path=path,values=values,confirmed=True,source="synthetic report",scope="sample A",**extra)


def one(path,values,level="standard",**extra):
    cap=load_capability(level=level)
    return evaluate_capabilities(cap,inputs=[input_row(path,values,**extra)])[
        list(cap["inspection_rules"]).index(path)]


def test_all_843_rule_branches_and_frozen_compatible_acceptance():
    from src.application.hongban_diagnostic import check_hongban
    result=check_hongban()
    assert result["valid"] and len(result["checks"])==843


@pytest.mark.skipif(not WORKBOOK.is_file(),reason="external original workbook unavailable")
def test_original_workbook_cells_and_every_source_row_unchanged():
    import openpyxl
    from tools.convert_hongban_survey import serial, convert
    db=load_capability_db()
    before=WORKBOOK.read_bytes()
    assert db["meta"]["rigid_source_sha256"]==hashlib.sha256(before).hexdigest()
    wb=openpyxl.load_workbook(WORKBOOK,data_only=True,read_only=True)
    for sheet,stored in zip(wb,db["meta"]["rigid_source_sheets"]):
        rows=[dict(row=i,cells=[serial(v) for v in row]) for i,row in enumerate(sheet.iter_rows(values_only=True),1) if any(v is not None for v in row)]
        assert sheet.title==stored["title"] and rows==stored["rows"]
    wb.close()
    converted=convert(WORKBOOK,db)
    assert converted==db
    assert WORKBOOK.read_bytes()==before
    backup=ROOT/"output/hongban/audit/pcb_capability_hongban.before.yaml"
    if backup.is_file():
        import yaml
        assert yaml.safe_load(backup.read_text(encoding="utf-8"))["board_types"]["flex"]==db["board_types"]["flex"]


@pytest.mark.parametrize("level",["standard","automotive","extreme"])
def test_no_survey_rows_missing_no_empty_heading_as_capability(level):
    cap=load_capability(level=level)
    rows=[r["source_row"] for r in cap["inspection_rules"].values() if r["source_sheet"].startswith("硬板")]
    assert sorted(rows)==[r for r in range(3,213) if r!=18]
    assert len(cap["inspection_rules"])==230
    result=analyze_design({},capability_level=level)
    cov=result["capability_coverage"]
    assert cov["total"]==len(cov["ledger"])==230
    assert cov["missing"]==230 and cov["unmapped"]==cov["judged_total"]==0
    assert not result["releasable"]


@pytest.mark.parametrize("level",["standard","automotive","extreme"])
def test_copper_dependent_ring_never_uses_stale_six_mil_or_extrapolates(level):
    cap=load_capability(level=level)
    delta=.01 if level=="extreme" else 0
    assert get_annular_ring_capability(cap,"mechanical",35)==pytest.approx(.075-delta)
    assert get_annular_ring_capability(cap,"mechanical",35.00001)==pytest.approx(.125-delta)
    assert get_annular_ring_capability(cap,"laser",45)==pytest.approx(.115-delta)
    assert get_annular_ring_capability(cap,"mechanical",55)==pytest.approx(.14-delta)
    assert get_annular_ring_capability(cap,"laser",55.001) is None
    assert get_annular_ring_capability(cap,"mechanical",None) is None


def test_color_table_and_units_are_not_misread_as_mil():
    cap=load_capability()
    assert get_sm_bridge_capability(cap,35,"绿色")==pytest.approx(.064)
    assert get_sm_bridge_capability(cap,35,"黑色")==pytest.approx(.09)
    assert get_sm_bridge_capability(cap,35,"蓝色") is None
    assert get_sm_bridge_capability(cap,71,"绿色") is None
    path="solder_mask/min_bridge_by_copper"
    good=one(path,{"value":dict(value=.064,unit="mm")},context=dict(copper_oz=1,color="绿色"))
    bad=one(path,{"value":dict(value=.064,unit="mm")},context=dict(copper_oz=1,color="黑色"))
    assert good["status"]=="pass" and bad["status"]=="fail"


def test_compound_sizes_require_both_axes_not_pcs_count():
    path="panel/min_pcs"
    assert one(path,{"size":dict(value=[3,3],unit="mm")})["status"]=="pass"
    assert one(path,{"size":dict(value=[100,2.99],unit="mm")})["status"]=="fail"
    with pytest.raises(ValueError,match="单位"):
        one(path,{"size":dict(value=3,unit="count")})
    with pytest.raises(ValueError,match="两个"):
        one(path,{"size":dict(value=3,unit="mm")})
    result=analyze_design(dict(board_size=[2.99,10]))
    row=next(r for r in result["items"] if r.get("check_key")=="capability:"+path)
    assert row["status"]=="fail"


def test_reference_limits_without_factory_confirmation_never_hard_pass_or_fail():
    path="material/tg_td"
    values=dict(tg=dict(value=120,unit="C"),td=dict(value=360,unit="C"))
    row=one(path,values)
    assert row["status"]=="warn_limit" and row["coverage_state"]=="参考值待确认"
    row=one(path,values,supplier_confirmed=True,approval_source="synthetic factory approval")
    assert row["status"]=="fail"
    values["tg"]["value"]=160
    assert one(path,values)["status"]=="warn_limit"
    partial=one(path,{"tg":values["tg"]})
    assert partial["coverage_state"]=="部分检查"


def test_certificates_cannot_be_proved_by_copper_geometry_or_satisfies_string():
    path="certification/iatf16949"
    assert one(path,{"value":dict(value="满足",unit="")})["status"]=="info"
    with pytest.raises(ValueError,match="证据复核"):
        one(path,{},assessment=dict(conforms=True))
    row=one(path,{},assessment=dict(conforms=True,acceptance_criteria="IATF16949 validity",report_id="SYNTHETIC-cert"))
    assert row["status"]=="warn_limit" and not row["full_board_complete"]
    assert one(path,{},applicable=False,reason="non automotive board")["coverage_state"]=="不适用待复核"
    with pytest.raises(ValueError,match="reason"):
        one(path,{},applicable=False)


def test_excel_time_and_double_percent_anomalies_remain_review():
    db=load_capability_db()
    for level in ("standard","automotive","extreme"):
        rules=db["board_types"]["rigid"][level]["inspection_rules"]
        assert rules["plug_hole/plug_aspect_ratio"]["mode"]=="evidence"
        assert rules["plug_hole/plug_aspect_ratio"]["source_value"]["excel_type"]=="time"
        assert rules["panel/scale_compensation"]["mode"]=="evidence"
    assert db["board_types"]["rigid"]["extreme"]["inspection_rules"]["plating/blind_via_fill_aspect"]["mode"]=="evidence"


@pytest.mark.parametrize("bad",[True,float("nan"),float("inf"),"0.1",-.1])
def test_invalid_measurements_cannot_pass(bad):
    with pytest.raises(ValueError):
        one("drill/min_mech_drill",dict(value=dict(value=bad,unit="mm")))


def test_duplicate_unknown_unconfirmed_paths_rejected():
    cap=load_capability();row=input_row("drill/min_mech_drill",dict(value=dict(value=.2,unit="mm")))
    with pytest.raises(ValueError,match="重复"):
        evaluate_capabilities(cap,inputs=[row,row])
    with pytest.raises(ValueError,match="有效"):
        evaluate_capabilities(cap,inputs=[dict(row,capability_path="invented/rule")])
    with pytest.raises(ValueError,match="confirmed"):
        evaluate_capabilities(cap,inputs=[dict(row,confirmed=False)])
    with pytest.raises(ValueError,match="数组"):
        evaluate_capabilities(cap,inputs={})


def test_pad_size_200_boundary_and_copper_44_55_boundaries():
    cap=load_capability()
    rule=cap["inspection_rules"]["trace/smt_pad_position_tol/6"]
    assert rule["source_value"]=="±25um"
    subset=dict(inspection_rules={"pad":rule})
    row=input_row("pad",dict(value=dict(value=26,unit="um")),context=dict(pad_um=200,pad_shape="round",copper_um=44))
    assert evaluate_capabilities(subset,inputs=[row])[0]["status"]=="fail"
    row["context"]["copper_um"]=44.001
    assert evaluate_capabilities(subset,inputs=[row])[0]["status"]=="info"


def test_signed_temperature_supported_and_scope_never_becomes_board_release():
    row=one("reliability/thermal_shock",dict(high=dict(value=100,unit="C"),low=dict(value=-40,unit="C")),
        supplier_confirmed=True,approval_source="synthetic confirmation")
    assert row["status"]=="pass" and row["full_board_complete"] is False


def test_legacy_flex_compound_and_list_capabilities_not_dropped():
    cap=load_capability(board_type="flex")
    rules=rules_for(cap)
    assert {"surface_finish/ENIG","trace/min_line_spacing_by_copper","trace/line_width_tolerance",
        "plug_hole/resin_plug_min","plug_hole/ink_types","stiffener/fr4_alignment_tol"} <= set(rules)
    result=analyze_design({},board_type="flex")
    paths={r["path"] for r in result["capability_coverage"]["ledger"]}
    assert set(rules)<=paths


def test_reconciliation_retains_reference_and_evidence_pending_idempotently():
    from src.domain.capability_inspection import attach_capability_inputs
    from src.domain.inspection_state import reconcile_inspections
    from src.domain.verdict import finalize_verdict
    result=analyze_design({});cap=load_capability()
    row=input_row("material/tg_td",dict(tg=dict(value=160,unit="C"),td=dict(value=360,unit="C")))
    attach_capability_inputs(result,cap,[row]);reconcile_inspections(result);finalize_verdict(result)
    before=deepcopy(result["capability_coverage"])
    reconcile_inspections(result)
    assert result["capability_coverage"]==before and not result["releasable"]
    assert next(e for e in before["ledger"] if e["path"]=="material/tg_td")["state"]=="参考值待确认"


def test_legacy_flex_numeric_tables_and_metal_ranges_are_executable():
    cap=load_capability(board_type="flex")
    rules=rules_for(cap)
    path="surface_finish/ENIG"
    row=input_row(path,dict(gold_um=dict(value=.04,unit="um"),nickel_um=dict(value=3,unit="um")))
    actual=evaluate_capabilities(dict(inspection_rules={path:rules[path]}),inputs=[row])[0]
    assert actual["status"]=="pass"
    for path in ("trace/min_line_spacing_by_copper","trace/line_width_tolerance","trace/smt_pad_position_tol",
        "drill/laser_dielectric_limit","drill/pth_drill_tol","plug_hole/resin_plug_min","stiffener/fr4_alignment_tol"):
        assert rules[path]["mode"]=="numeric" and rules[path]["criteria"]


def test_geometric_evidence_is_visible_but_does_not_complete_compound_survey_rule():
    from src.domain.inspection_state import reconcile_inspections
    result=analyze_design({})
    result["inspection_evidence"]=[dict(check_key="min_mech_drill",inspected=True,complete=False,scope="L1-L2",source="synthetic NC")]
    reconcile_inspections(result)
    entry=next(r for r in result["capability_coverage"]["ledger"] if r["path"]=="drill/min_mech_drill")
    assert entry["state"]=="部分检查" and not result["releasable"]
    assert next(r for r in result["capability_coverage"]["ledger"] if r["path"]=="certification/iatf16949")["state"]=="缺数据"


def test_array_measurements_are_two_axes_in_existing_manufacturing_contract():
    from src.domain.manufacturing_inspections import _scan_document_measurements
    from src.domain.manufacturing_evidence import ManufacturingEvidence
    from src.domain.layout_geometry import ScanLimits
    collector=ManufacturingEvidence(ScanLimits(),lambda *a,**k:None)
    _scan_document_measurements(load_capability(),dict(manufacturing_measurements=[dict(capability_path="panel/max_array",
        value=[320,511],unit="mm",confirmed=True,source="synthetic panel drawing",scope="panel",allow_rotation=True)]),collector)
    assert any(r["status"]=="fail" for r in collector.measurements)


def test_unknown_color_does_not_fail_green_compliant_board_but_black_does():
    for color,status in ((None,"warn_limit"),("绿色","warn_limit"),("黑色","fail"),("蓝色","info")):
        design=dict(solder_mask_bridge=.064,copper_um=35)
        if color:design["solder_mask_color"]=color
        row=next(r for r in analyze_design(design)["items"] if r.get("field")=="solder_mask_bridge")
        assert row["status"]==status


def test_added_routing_limit_does_not_become_hard_failure_in_old_measurement_route():
    from src.domain.layout_checks import scan_layout_checks
    from src.domain.layout_geometry import ScanLimits
    from src.adapters.design_configuration import design_rules
    from src.adapters.object_configuration import object_rules
    from shapely.geometry import GeometryCollection
    cap=load_capability()
    options=dict(manufacturing_measurements=[dict(capability_path="routing/min_routing_width",value=.8,unit="mm",
        confirmed=True,source="synthetic route drawing",scope="sample")])
    result=scan_layout_checks(".",[],set(),[],[],GeometryCollection(),cap,[],options,ScanLimits(),
        object_rule_bundle=object_rules(),design_rule_bundle=design_rules())
    assert result["manufacturing_measurements"][0]["status"]=="warn_limit"


def test_real_gerber_entry_accepts_hashed_options_and_exports_supplier_findings(tmp_path):
    from src.application.gerber_analysis import GerberAnalysisRequest,import_gerber,run_gerber_analysis
    from src.application.qt_settings import read_options
    from src.application.reports import export_report
    from tools.test_gerber_standalone import films
    import json
    folder=tmp_path/"films";films(folder)
    config=tmp_path/"capability.json"
    config.write_text(json.dumps(dict(capability_inputs=[input_row("surface_finish/ENIG",dict(
        gold=dict(value=.07,unit="um"),nickel=dict(value=4,unit="um")))])),encoding="utf-8")
    options=read_options(config)
    imported=import_gerber(str(folder))
    result=run_gerber_analysis(GerberAnalysisRequest(str(folder),tuple(imported["input_fingerprints"]),
        design=dict(copper_um=35,layer_count=2),geometry_options=options))
    row=next(r for r in result["items"] if r.get("check_key")=="capability:surface_finish/ENIG")
    assert row["status"]=="fail" and result["verdict_code"]=="fail"
    assert any(s["path"]==str(config.resolve()) for s in result["input_fingerprints"])
    assert any(r.get("capability_path")=="surface_finish/ENIG" for r in result["issues"])
    report=tmp_path/"report.xlsx";export_report("pcb",str(report),pcb=result)
    assert report.is_file()
    config.write_text("{}",encoding="utf-8")
    from src.application.pcb_workflow import verify_analysis_sources
    with pytest.raises(ValueError,match="变化"):
        verify_analysis_sources(result)


def test_real_odb_and_ipc_normalized_pipeline_emits_same_typed_result(tmp_path):
    from src.adapters.normalized_manufacturing import scan_normalized_layout
    from shapely.geometry import box
    options=dict(capability_inputs=[input_row("surface_finish/ENIG",dict(gold=dict(value=.07,unit="um"),nickel=dict(value=4,unit="um")))])
    # No false component identities are needed for independent process evidence.
    for format_name in ("odb","ipc2581"):
        layout=dict(format=format_name,source_path=str(tmp_path),films=[dict(name="TOP",role="copper",copper_index=1,
            source="synthetic TOP",geometry_wkb=box(0,0,10,10).wkb_hex,records=[],status="parsed")],
            holes=[],parse_warnings=[],copper_layer_count=2)
        design=dict(copper_um=35,stackup=[dict(index=1,copper_um=35),dict(index=2,copper_um=35)],layer_count=2)
        result=scan_normalized_layout(layout,design,load_capability(),options)
        assert result["capability_input_rows"][0]["status"]=="fail"


def test_inkjet_screen_and_unknown_printing_method_are_not_confused():
    for method,status in ((None,"warn_limit"),("screen","fail"),("inkjet","warn_limit")):
        design=dict(silkscreen_width=.1,copper_um=35)
        if method:design["silkscreen_method"]=method
        row=next(r for r in analyze_design(design)["items"] if r.get("field")=="silkscreen_width")
        assert row["status"]==status


def test_independent_spot_checks_of_original_0831_numeric_transcription():
    # Independent expected values taken from the original cells, not derived
    # from the converter. Protect high-impact manufacturing limits and units.
    for level in ("standard","automotive","extreme"):
        cap=load_capability(level=level);rules=cap["inspection_rules"]
        extreme=level=="extreme";auto=level=="automotive"
        assert cap["panel"]["max_working_panel"]["value"]==[725,619]
        assert cap["panel"]["max_array"]["value"]==([650,500] if extreme else [510,320])
        assert cap["panel"]["min_pcs"]["value"]==([2,2] if extreme else [3,3])
        assert [(r["line_um"],r["space_um"]) for r in cap["trace"]["min_line_spacing_by_copper"]]==(
            [(40,40),(65,65),(100,100),(125,125),(140,140),(150,150)] if extreme else
            [(50,50),(65,75),(100,115),(125,140),(140,150),(170,170)])
        assert cap["drill"]["min_laser_blind"]["value"]==(.075 if extreme else .1 if auto else .09)
        assert cap["plating"]["pth_aspect_ratio"]["value"]==(8 if extreme else 6)
        assert cap["plug_hole"]["resin_plug_cap_copper"]["value"]==(12 if extreme else 5)
        assert cap["solder_mask"]["opening_tolerance"]["unit"]=="um"
        assert cap["solder_mask"]["opening_tolerance"]["value"]==(20 if extreme else 30)
        assert cap["surface_finish"]["ENIG"]["gold_um"]==([.05,.08] if auto or extreme else [.03,.06])
        assert cap["surface_finish"]["ENIG"]["nickel_um"]==([6,8] if extreme else [3,6])
        assert cap["surface_finish"]["hard_gold"]["gold_um"]==([.8,2] if extreme else [.1,1])
        assert cap["surface_finish"]["OSP"]["film_um"]==[.15,.6]
        assert rules["impedance/below_50"]["criteria"][0]["unit"]=="ohm"
        assert rules["impedance/high_speed"]["criteria"][0]["limit"]==(5 if extreme else 7)
        assert rules["routing/mouse_bites"]["criteria"][1]["op"]==("max" if extreme else "gt")
        assert cap["silkscreen"]["min_char_size"].get("width_mil") is None
        assert cap["test"]["min_pad_2wire"]["value"]==(.1 if extreme else .12)
