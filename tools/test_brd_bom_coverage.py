"""BOM checks current BRD only; clean manufacturing scans publish real evidence."""
from unittest.mock import patch

import pytest
from shapely.geometry import box
from tools.brd_bom_fixtures import bound_design


@pytest.mark.parametrize("case", ["no_brd", "no_hash", "changed_brd", "other_brd", "partial", "legacy_components"])
def test_bom_rejects_unbound_stale_or_incomplete_inventory(tmp_path, case):
    from pathlib import Path
    from src.application.smt_bom import compare_bom
    from tools.test_audit_f01_f10 import bom_doc
    component = dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False)
    design = bound_design(tmp_path, [component])
    if case == "no_brd":
        design.pop("_input_brd")
    elif case == "no_hash":
        design["_native_payload"].pop("source_brd_sha256")
    elif case == "changed_brd":
        Path(design["_input_brd"]).write_bytes(b"DIFFERENT SYNTHETIC VERSION")
    elif case == "other_brd":
        design["_native_payload"]["source_brd"] = str(tmp_path / "other.brd")
    elif case == "partial":
        design["_native_payload"]["components_complete"] = False
    else:
        design.pop("_native_payload")
        design["_components"] = [component]
    r = compare_bom(bom_doc(), design, dict(components=[component]))
    assert r["matched"] == 0 and not r["inventory_complete"]
    assert r["inventory_reason"] and r["findings"]


@pytest.mark.parametrize("field,value", [("part_number", "B"), ("footprint", "0805"), ("side", "BOTTOM"), ("dnp", True)])
def test_conflicting_brd_properties_not_silently_selected(tmp_path, field, value):
    from src.application.smt_bom import compare_bom
    from tools.test_audit_f01_f10 import bom_doc
    obj = dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False)
    design = bound_design(tmp_path, [obj], objects=dict(properties=[dict(refdes="r1 ", **{field: value})]))
    r = compare_bom(bom_doc(), design)
    assert r["matched"] == 0 and r["duplicate_brd_refdes"] == ["R1"]
    assert r["rows"][0]["brd_property_records"][0][field] == value


def test_partial_extraction_of_unrelated_layers_does_not_hide_complete_brd_components(tmp_path):
    from src.application.smt_bom import compare_bom
    from tools.test_audit_f01_f10 import bom_doc
    design = bound_design(tmp_path, [dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False)], status="partial")
    assert compare_bom(bom_doc(), design)["matched"] == 1


def test_bom_cannot_use_odb_or_manual_json_as_brd_inventory(tmp_path):
    from src.application.source_bundle import attach_bom
    from src.application.smt_bom import compare_bom, inspect_bom
    from src.dfm_engine import analyze_design
    p = tmp_path / "bom.csv"
    p.write_text("refdes,part_number,footprint,side,dnp\nR1,PN,0402,TOP,false\n")
    other = dict(components=[dict(refdes="R1", part_number="PN", footprint="0402", side="TOP", dnp=False)])
    r = compare_bom(inspect_bom(p), {}, other)
    assert r["brd_total"] == 0 and r["matched"] == 0
    with patch("src.design_inputs.odb.parse_odb") as odb:
        result = attach_bom(analyze_design({}), str(p), {}, odb_path="not-an-authoritative-board.zip")
        odb.assert_not_called()
    assert result["bom_analysis"]["brd_total"] == 0 and not result["releasable"]


def test_bom_uses_brd_components_and_properties_not_nearby_objects(tmp_path):
    from src.application.smt_bom import inspect_bom, compare_bom
    p = tmp_path / "bom.csv"
    p.write_text("refdes,part_number,footprint,side,dnp\nR1,P1,0402,TOP,false\nR3,P3,QFN,TOP,false\n")
    design = bound_design(tmp_path,
        [dict(refdes="R1", footprint="0402", side="TOP", dnp=False), dict(refdes="R2", footprint="0603", side="BOTTOM")],
        objects=dict(properties=[dict(refdes="R1", part_number="P1")]))
    r = compare_bom(inspect_bom(p), design,
                    dict(components=[dict(refdes="R3", footprint="QFN", side="TOP", part_number="P3", dnp=False)]))
    assert r["matched"] == 1 and r["brd_total"] == 2
    assert r["input_brd"] == design["_input_brd"] and r["input_brd_sha256"] == design["_brd_sha256"]
    assert any(row["refdes"] == "R3" and row["status"] == "fail" for row in r["findings"])  # complete BRD inventory proves missing placement
    assert any(row["refdes"] == "R2" and row["status"] == "brd_only" for row in r["rows"])


def feature_fixture():
    films = {"mask_top": dict(role="mask_top", path="mask.gts", geometry=box(1, 1, 1.1, 1.2), brd_alignment=False),
        "silkscreen_top": dict(role="silkscreen_top", path="silk.gto", geometry=box(2, 2, 3, 3).union(box(3.02, 2, 4, 3)), brd_alignment=False)}
    drill = dict(role="drill", path="holes.drl", brd_alignment=False, geometry=box(0, 0, 0, 0))
    holes = [(drill, dict(process="mechanical", diameter_mm=.1, geometry=box(.1, 4, .2, 4.1), alignment_confirmed=True)),
             (drill, dict(process="laser", diameter_mm=.05, geometry=box(6, 4, 6.05, 4.05), alignment_confirmed=True))]
    return films, holes


def test_added_real_geometry_and_file_measurements_compare_without_fake_pass():
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    from src.dfm_engine import load_capability
    from src.domain.layout_geometry import ScanLimits
    films, holes = feature_fixture()
    options = dict(outline_role="single_board", manufacturing_measurements=[
        dict(capability_path="panel/max_set", value=[130, 190], unit="mm", confirmed=True, source="synthetic panel measurement", scope="SET-A"),
        dict(capability_path="plug_hole/resin_plug_depth", value=90, unit="percent", confirmed=True, source="synthetic microsection", scope="sample V1"),
        dict(capability_path="coverlay/squeeze_per_side", value=.12, unit="mm", confirmed=True, source="synthetic inspection", scope="CVL-A"),
    ])
    emitted = []
    r = scan_manufacturing_features(films, holes, box(0, 0, 3, 4), load_capability("flex", "standard"), [], options, ScanLimits(), lambda *a, **k: emitted.append((a,k)))
    states = {row["check_key"] for row in r["measurements"]}
    assert {"min_mech_drill", "max_mech_drill", "min_laser_via", "solder_mask_opening", "silkscreen_clearance", "min_board_size", "min_hole_to_edge", "max_set", "resin_plug_depth_percent", "squeeze_per_side"} <= states
    assert any(r["check_key"] == "resin_plug_depth_percent" and r["status"] == "fail" for r in r["measurements"])
    assert any(r["check_key"] == "max_set" and r["status"] == "fail" for r in r["measurements"])
    assert any(e["check_key"] == "layer_registration" and e["inspected"] is False for e in r["evidence"])
    assert emitted


@pytest.mark.parametrize("change", [dict(source=""), dict(confirmed=False), dict(unit="mil"), dict(value=float("nan")), dict(scope="")])
def test_physical_measurement_requires_unit_scope_source_and_confirmation(change):
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    from src.dfm_engine import load_capability
    from src.domain.layout_geometry import ScanLimits
    row = dict(capability_path="plug_hole/resin_plug_depth", value=96, unit="percent", confirmed=True, source="test sample", scope="V1")
    row.update(change)
    with pytest.raises(ValueError):
        scan_manufacturing_features({}, [], box(0,0,1,1), load_capability("flex"), [], dict(manufacturing_measurements=[row]), ScanLimits(), lambda *a,**kw:None)


def test_clean_nc_and_ring_scans_resolve_original_unavailable_rows(tmp_path):
    from tools.test_pcb_geometry_checks import setup_films
    from src.gerber_analysis import analyze_gerbers, attach_gerber_result
    from src.dfm_engine import analyze_design
    from src.application.reports import export_report
    setup_films(tmp_path)
    (tmp_path / "holes.drl").write_text("M48\nMETRIC\nT01C.3\n%\nT01\nX5.0Y5.0\nM30\n")
    options = dict(drills={"holes.drl": dict(plated=True, process="mechanical", start_layer=1, end_layer=2, alignment_confirmed=True)})
    bundle = analyze_gerbers(tmp_path, board_type="flex", layer_count=2, geometry_options=options)
    result = attach_gerber_result(analyze_design({}, board_type="flex"), bundle)
    states = {r["check_key"]:r for r in result["inspection_states"]}
    assert states["min_mech_drill"]["phase"] in ("checked", "partial")
    assert states["max_mech_drill"]["phase"] in ("checked", "partial")
    assert states["min_annular_ring"]["phase"] == "partial"
    assert states["layer_registration"]["phase"] == "unavailable"
    assert states["layer_registration"]["required_data"]
    assert not result["releasable"]
    export_report("pcb", tmp_path.parent / "inspection_report.xlsx", pcb=result)
    from openpyxl import load_workbook
    wb=load_workbook(tmp_path.parent / "inspection_report.xlsx", read_only=True)
    assert "制造检查实测" in wb.sheetnames
    wb.close()


def test_confirmed_file_process_evidence_updates_exact_capability_ledger_only(tmp_path):
    from tools.test_pcb_geometry_checks import setup_films
    from src.gerber_analysis import analyze_gerbers, attach_gerber_result
    from src.dfm_engine import analyze_design
    setup_films(tmp_path)
    options=dict(manufacturing_measurements=[dict(capability_path="plug_hole/resin_plug_depth", value=90, unit="percent", confirmed=True, scope="V1", source="synthetic microsection")])
    result=attach_gerber_result(analyze_design({}, board_type="flex"), analyze_gerbers(tmp_path, board_type="flex", layer_count=2, geometry_options=options))
    states={r["check_key"]:r for r in result["inspection_states"]}
    assert states["resin_plug_depth_percent"]["verdict"]=="fail" and states["resin_plug_depth_percent"]["phase"]=="checked"
    ledger={r["path"]:r for r in result["capability_coverage"]["ledger"]}
    assert ledger["plug_hole/resin_plug_depth"]["verdict"]=="fail"
    assert ledger["lamination/layer_registration"]["state"] not in ("已判定","已由检查判定")


def test_blind_tool_hole_spacing_and_explicit_test_pads_are_checked():
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    from src.domain.layout_geometry import ScanLimits
    from src.dfm_engine import load_capability
    from shapely.geometry import Point
    drill=dict(role="drill",path="test.drl",brd_alignment=False,geometry=Point(0,0))
    holes=[(drill,dict(process="mechanical",plated=True,net="A",start_layer=1,end_layer=4,diameter_mm=.3,geometry=Point(1,1).buffer(.15),alignment_confirmed=True)),
           (drill,dict(process="laser",plated=True,net="B",start_layer=1,end_layer=2,diameter_mm=.05,geometry=Point(1.2,1).buffer(.025),alignment_confirmed=True))]
    films={"copper_top":dict(role="copper_top",path="top",geometry=box(0,0,10,10),brd_alignment=False)}
    pads=dict(unit="mm",coordinate_system="gerber",alignment_confirmed=True,pads=[
        dict(id="TP1",side="TOP",method="2wire",outline=[[3,3],[3.1,3],[3.1,3.1],[3,3.1]])])
    r=scan_manufacturing_features(films,holes,box(0,0,10,10),load_capability("flex"),[dict(index=i) for i in range(1,5)],
        dict(test_pad_geometry=pads),ScanLimits(),lambda *a,**kw:None)
    assert any(row["check_key"]=="min_laser_blind" and row["status"]=="fail" for row in r["measurements"])
    assert any(row["check_key"]=="pth_to_blind_spacing" and row["status"]=="fail" for row in r["measurements"])
    assert any(row["check_key"]=="test_pad_2wire" and row["status"]=="fail" for row in r["measurements"])


def test_coverlay_real_geometry_and_object_clearance_without_mask_substitution():
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    from src.domain.layout_geometry import ScanLimits
    from src.dfm_engine import load_capability
    windows = box(1, 1, 1.4, 1.4).union(box(1.6, 1, 2, 1.4))
    films = {"coverlay_top": dict(role="coverlay_top", path="explicit_coverlay", geometry=windows, brd_alignment=False),
             "copper_top": dict(role="copper_top", path="copper", geometry=box(0,0,10,10), brd_alignment=False)}
    objects = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True, pads=[
        dict(id="P1", layer=1, outline=[[1.05,1.05],[1.3,1.05],[1.3,1.3],[1.05,1.3]], coverlay_open_required=True)])
    r = scan_manufacturing_features(films, [], box(0,0,10,10), load_capability("flex"), [dict(index=1),dict(index=2)],
                                   dict(pad_geometry=objects), ScanLimits(), lambda *a, **kw:None)
    for key in ("coverlay_window", "coverlay_spacing", "coverlay_to_pad"):
        assert any(row["check_key"] == key and row["status"] == "fail" for row in r["measurements"])
    assert not any(row["check_key"] == "solder_mask_bridge" for row in r["evidence"])


@pytest.mark.parametrize("x2", [True, False])
def test_coverlay_layer_role_requires_explicit_x2_or_mapping(tmp_path, x2):
    from src.gerber_analysis import analyze_gerbers
    role = "%TF.FileFunction,Coverlay,Top*%\n" if x2 else ""
    (tmp_path / "coverlay.gbr").write_text("%FSLAX46Y46*%\n%MOMM*%\n"+role+"%ADD10R,.4X.4*%\nD10*\nX5000000Y5000000D03*\nM02*\n")
    options = {} if x2 else dict(layer_roles={"coverlay.gbr":"coverlay_top"})
    r = analyze_gerbers(tmp_path, board_type="flex", geometry_options=options)
    assert any(row["check_key"] == "coverlay_window" for row in r["manufacturing_measurements"])
    assert any(row["role"] == "coverlay_top" for row in r["parsed_layers"])


def test_executable_diagnostic_contract(tmp_path):
    from src.application.brd_bom_diagnostic import check_brd_bom
    assert check_brd_bom(tmp_path / "diagnostic.json")["valid"]


def test_execution_summary_is_not_a_duplicate_unavailable_check():
    from src.domain.inspection_state import reconcile_inspections
    r = dict(items=[dict(field="gerber_copper_scan", item="copper_bottom 线宽/线距扫描", source="Gerber", status="info", design=None)],
        gerber_copper_layer_checks=[dict(layer="copper_bottom", checked=True, source="bottom.gbl")])
    reconcile_inspections(r)
    states = {row["check_key"]: row for row in r["inspection_states"]}
    assert "gerber_copper_scan" not in states
    assert states["line_width"]["phase"] == "partial"
    assert states["line_spacing"]["phase"] == "partial"


def test_ambiguous_aspect_ratio_is_measured_but_not_guessed_pass():
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    from src.domain.layout_geometry import ScanLimits
    from src.dfm_engine import load_capability
    options = dict(manufacturing_measurements=[dict(capability_path="plating/blind_via_fill_aspect", value=.1,
        unit="ratio", confirmed=True, source="synthetic measurement", scope="sample V1")])
    r = scan_manufacturing_features({}, [], box(0,0,10,10), load_capability("flex"), [], options, ScanLimits(), lambda *a, **kw:None)
    assert next(row for row in r["measurements"] if row["check_key"] == "blind_via_fill_aspect")["status"] == "review"


def test_profile_without_single_board_identity_cannot_measure_min_board_size():
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    from src.domain.layout_geometry import ScanLimits
    from src.dfm_engine import load_capability
    r = scan_manufacturing_features({}, [], box(0,0,10,10), load_capability("flex"), [], {}, ScanLimits(), lambda *a, **kw:None)
    assert not any(row["check_key"] == "min_board_size" for row in r["measurements"])
    assert any(row["check_key"] == "min_board_size" and "single_board" in row["required_data"] for row in r["evidence"])


def test_document_thickness_does_not_inherit_polygon_approximation_tolerance():
    from src.domain.manufacturing_inspections import scan_manufacturing_features
    from src.domain.layout_geometry import ScanLimits
    from src.dfm_engine import load_capability
    options = dict(manufacturing_measurements=[dict(capability_path="plug_hole/resin_plug_cap_copper", value=.009,
        unit="mm", confirmed=True, source="synthetic microsection", scope="sample V1")])
    r = scan_manufacturing_features({}, [], box(0,0,10,10), load_capability("flex"), [], options, ScanLimits(), lambda *a, **kw:None)
    sample = next(row for row in r["measurements"] if row["check_key"] == "resin_plug_cap_copper")
    assert sample["status"] == "fail" and sample["x_mm"] is None
