"""Joint registration, real copper/IPCs, conflicts and provenance acceptance."""
from copy import deepcopy
from math import hypot
from pathlib import Path
from unittest.mock import patch

import pytest
from shapely.geometry import Point, box
from shapely.ops import unary_union

from src.domain.pcb_registration import register_points, point_xy, product_identity, validate_contract
from src.domain.pcb_joint import analyze_joint
from src.domain.layout_geometry import ScanLimits
from src.application.pcb_joint_inputs import bind_declarations
from src.infrastructure.snapshots import capture_sources


def terminals():
    return [dict(refdes="U1", pin=str(i+1), x_mm=x, y_mm=y, net=net, kind="PIN", access_layer=1)
            for i, (x, y, net) in enumerate(((0, 0, "A"), (4, 0, "B"), (0, 4, "A")))]


def fixture_sources(short=False, declarations=True):
    rows = terminals()
    shape = box(-.5, -.5, 4.5, 4.5) if short else unary_union([Point(r["x_mm"], r["y_mm"]).buffer(.5) for r in rows])
    film = dict(name="top", role="copper", copper_index=1, status="parsed", records=[], geometry_wkb=shape.wkb_hex)
    components = [dict(refdes="U1", footprint="QFN", part_number="PN", side="TOP", pins=rows)]
    sources = [dict(id="odb", kind="odb", path="board.zip", fingerprints=[], data=dict(component_records=components, films=[film], copper_layer_count=1)),
               dict(id="ipc", kind="ipc356", path="board.ipc", fingerprints=[], data=dict(rows=rows, warnings=[])),
               dict(id="gerber", kind="gerber", path="films.zip", fingerprints=[], data=dict(films=[deepcopy(film)], holes=[])),
               dict(id="bom", kind="bom", path="bom.csv", fingerprints=[], data=dict(rows=[dict(refdes="U1", footprint="QFN", part_number="PN", side="TOP")]))]
    if declarations:
        for source in sources:
            source["declaration"] = dict(board_id="PCB001", revision="A", source="工程签核", logical_complete=True)
        sources[2]["declaration"]["control_points"] = [dict(id=str(i), x_mm=r["x_mm"], y_mm=r["y_mm"], target_x_mm=r["x_mm"], target_y_mm=r["y_mm"]) for i, r in enumerate(rows)]
    return sources


def full_contract():
    return dict(connectivity=dict(source="明确铜/孔/网表清单及net-tie工程确认", geometry_complete=True, barrels_complete=True, net_ties_complete=True))


@pytest.mark.parametrize("angle,mirror,dx,dy", [(0, False, 0, 0), (90, False, 7, -3), (137, True, -2, 11), (-90, True, 10, 10)])
def test_unique_rigid_registration_uses_all_named_pins(angle, mirror, dx, dy):
    original = terminals()
    transform = dict(rotation_deg=angle, mirror_x=mirror, dx_mm=dx, dy_mm=dy)
    target = [dict(r, x_mm=point_xy(r, transform)[0], y_mm=point_xy(r, transform)[1]) for r in original]
    result = register_points(original, target)
    assert result["status"] == "verified" and result["transform"]["mirror_x"] is mirror
    assert all(hypot(point_xy(a, result["transform"])[0]-b["x_mm"], point_xy(a, result["transform"])[1]-b["y_mm"]) < 1e-8 for a, b in zip(original, target))


def test_no_scale_fitting_or_ignoring_outlier():
    original = terminals()
    scale = [dict(r, x_mm=r["x_mm"]*25.4, y_mm=r["y_mm"]*25.4) for r in original]
    assert register_points(original, scale)["status"] == "conflict"
    original.append(dict(refdes="U1", pin="4", x_mm=5, y_mm=5))
    target = deepcopy(original)
    target[-1]["x_mm"] += .1
    assert register_points(original, target)["status"] == "conflict"


def test_collinear_duplicate_and_missing_xy_cannot_verify():
    original = terminals()
    original[2]["y_mm"] = 0
    original[2]["x_mm"] = 8
    assert register_points(original, original)["status"] == "review"
    original = terminals()
    assert register_points(original+[deepcopy(original[0])], original)["status"] == "review"
    original[2]["x_mm"] = float("nan")
    assert register_points(original, original)["status"] == "review"


def test_same_filename_does_not_verify_revision_and_conflict_is_retained():
    sources = fixture_sources(declarations=False)
    assert product_identity(sources[1], sources[0])["status"] == "review"
    result = analyze_joint(sources)
    assert not result["electrical"] and not result["complete"]
    sources = fixture_sources()
    sources[1]["declaration"]["revision"] = "B"
    result = analyze_joint(sources)
    assert any(c["rule"] == "product_identity" and c["status"] == "fail" for c in result["checks"])
    assert all(r["source_id"] != "ipc" or r["product_status"] == "conflict" for r in result["registrations"])
    assert not result["electrical"]


def test_bom_pin_graph_preserves_all_conflicting_values_and_unmapped_identity():
    sources = fixture_sources()
    sources[-1]["data"]["rows"][0]["part_number"] = "WRONG"
    sources[1]["data"]["rows"][0]["net"] = "WRONG_NET"
    # Fixture objects deliberately share rows: isolate source records first.
    sources[0]["data"]["component_records"][0]["pins"] = terminals()
    result = analyze_joint(sources)
    component = next(r for r in result["object_mappings"] if r["kind"] == "component" and r["key"] == "U1")
    assert component["status"] == "conflict"
    assert {"PN", "WRONG"} == set(next(c for c in component["conflicts"] if c["field"] == "part_number")["values"])
    terminal = next(r for r in result["object_mappings"] if r["kind"] == "terminal" and r["key"] == "U1.1")
    assert terminal["conflicts"] and len(terminal["observations"]) == 2
    assert result["status"] == "fail"


def test_registered_ipc_runs_real_copper_open_short_not_just_names():
    sources = fixture_sources(short=True)
    result = analyze_joint(sources, full_contract())
    assert len(result["electrical"]) == 2
    assert any(c["rule"] == "joint_net_short" and c["status"] == "fail" for c in result["checks"])
    assert result["copper_comparisons"][0]["status"] == "pass"
    open_result = analyze_joint(fixture_sources(short=False), full_contract())
    assert any(c["rule"] == "joint_net_open" and c["status"] == "fail" for c in open_result["checks"])
    assert any(r["kind"] == "terminal_copper" for r in result["object_mappings"])


def test_ipc_nearby_point_not_snapped_to_pad_and_unknown_layer_not_guessed():
    sources = fixture_sources()
    sources[1]["data"]["rows"] = deepcopy(terminals())
    sources[1]["data"]["rows"][2]["access_layer"] = 17
    result = analyze_joint(sources, full_contract())
    assert any(c["rule"] == "joint_ipc_copper_anchor" and "U1.3" in c["note"] for c in result["checks"])
    assert not any(c["complete"] for c in result["electrical"])
    for electrical in result["electrical"]:
        assert next(r for r in electrical["terminal_mapping"] if r["record"]["pin"] == "3")["layers"] == []


def test_copper_difference_is_detected_not_hidden_by_other_source():
    sources = fixture_sources(short=True)
    sources[2]["data"]["films"][0]["geometry_wkb"] = box(-.5, -.5, 5.5, 4.5).wkb_hex
    result = analyze_joint(sources, full_contract())
    assert any(c["rule"] == "joint_copper_equivalence" and c["status"] == "fail" for c in result["checks"])
    assert result["copper_comparisons"][0]["difference_area_mm2"] > 0


def test_joint_budget_is_explicit_and_original_data_unchanged():
    sources = fixture_sources()
    before = deepcopy(sources)
    result = analyze_joint(sources, limits=ScanLimits(max_candidates=1, max_findings=2))
    assert not result["complete"] and any("预算" in g for g in result["gaps"])
    assert sources == before


def test_contract_binds_hash_step_and_rejects_unknown_scale(tmp_path):
    p = tmp_path/"board.zip"
    p.write_bytes(b"source")
    sources = [dict(id="odb", kind="odb", path=str(p), fingerprints=capture_sources([p]), data=dict(selected_step="pcb"))]
    entry = dict(path=str(p), sha256=sources[0]["fingerprints"][0]["sha256"], step="pcb", board_id="P1", revision="A", source="signed drawing")
    contract = dict(schema_version=1, sources=[entry])
    bind_declarations(sources, contract)
    assert sources[0]["declaration"]["revision"] == "A"
    for changes, match in ((dict(sha256="0"*64), "哈希"), (dict(step="panel"), "Step")):
        bad = dict(schema_version=1, sources=[dict(entry, **changes)])
        with pytest.raises(ValueError, match=match):
            bind_declarations(sources, bad)
    with pytest.raises(ValueError, match="缩放"):
        validate_contract(dict(schema_version=1, sources=[dict(entry, transform=dict(scale=25.4))]))
    with pytest.raises(ValueError, match="一一"):
        validate_contract(dict(schema_version=1, sources=[dict(entry, layer_map=dict(top=1, bottom=1))]))


def test_native_same_brd_hash_is_identity_not_automatic_registration():
    sources = fixture_sources(declarations=False)
    for source in sources:
        source["source_brd_sha256"] = "a"*64
        source["native_run"] = True
    result = analyze_joint(sources)
    assert next(r for r in result["registrations"] if r["source_id"] == "ipc")["status"] == "verified"
    assert next(r for r in result["registrations"] if r["source_id"] == "gerber")["status"] == "review"
    assert not result["copper_comparisons"]


def test_joint_application_real_mixed_sources_report_contains_evidence(tmp_path):
    from tools.test_pcb_batch_import import files
    from tools.test_pcb_two_routes import settings
    from src.application.pcb_import_plan import plan_inputs, import_plan
    from src.application.qt_workbench import analyze_source
    from src.application.reports import export_report
    from openpyxl import load_workbook
    odb, art, bom, coords = files(tmp_path)
    batch = import_plan(plan_inputs([odb, art, bom, coords]))
    s = settings(tmp_path)
    s.update(multi_source=True, supplements=batch["supplements"], bom_sources=batch["bom"]["input_fingerprints"])
    payload = analyze_source(batch["primary"], s, str(bom))
    assert payload["result"]["joint_analysis"]["object_mappings"]
    path = tmp_path/"joint.xlsx"
    export_report("pcb", path, pcb=payload["result"], board_meta=dict(report_layout="concise", report_style="delivery_v3"))
    book = load_workbook(path)
    assert {"联合来源配准", "联合分析核对", "跨文件对象映射", "联合厂商能力"} <= set(book.sheetnames)
    book.close()
    snapshot = Path(payload["result"]["pcb_run_snapshot"])
    assert '"joint_analysis"' in snapshot.read_text(encoding="utf-8")


def test_brd_only_native_export_collection_failure_stays_incomplete(tmp_path):
    from src.application.pcb_joint_inputs import collect_joint_inputs
    p = tmp_path/"board.brd"
    p.write_bytes(b"bound")
    fingerprints = capture_sources([p])
    record = dict(kind="brd", source=str(p), sources=fingerprints, data={})
    digest = fingerprints[0]["sha256"]
    result = dict(native_extraction=dict(source_brd_sha256=digest, components=[], objects={}), input_brd_sha256=digest)
    evidence, _, errors = collect_joint_inputs([record], {str(p): result})
    assert evidence[0]["source_brd_sha256"] == digest
    assert {e["stage"] for e in errors} == {"gerber", "odb", "ipc356"}


def test_capability_ledger_does_not_infer_production_measurements():
    from src.application.pcb_joint_analysis import capability_ledger
    capability = dict(drill=dict(hole_wall_roughness=dict(value=30, unit="um")), plating=dict(plating_uniformity=dict(value=12, unit="um")))
    ledger = capability_ledger(dict(factory="hongban", items=[]), dict(status="review"), capability)
    assert all(r["measured"] is None and not r["complete"] and r["status"] == "missing" and "检测报告" in r["missing"] for r in ledger["rows"])


def test_joint_gui_tables_invalidate_with_inputs(tmp_path):
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    app = QApplication.instance() or QApplication([])
    w = QtWorkbench()
    try:
        w.joint_model.replace([dict(rule="net_open", status="review")])
        w.mapping_model.replace([dict(kind="terminal", key="U1.1")])
        w.capability_evidence_model.replace([dict(label="line width")])
        w.invalidate()
        assert w.joint_model.rowCount() == w.mapping_model.rowCount() == w.capability_evidence_model.rowCount() == 0
    finally:
        w.close()
        app.processEvents()


def test_brd_only_all_native_exports_are_read_back_into_joint_graph(tmp_path):
    from src.application.pcb_joint_inputs import collect_joint_inputs
    from src.adapters.manufacturing_export import export_brd_manufacturing
    from tools.test_manufacturing_pipeline import native_fixture, fake_run, fake_gerber
    from gerbonara.ipc356 import Netlist, TestRecord, PadType
    from gerbonara.cam import FileSettings
    from gerbonara.utils import MM
    board, editor = native_fixture(tmp_path)
    def zero_gerber(*args):
        exported=fake_gerber(*args)
        for file in exported["files"]:
            p=Path(file)
            p.write_text("G04 File Origin: Cadence Allegro*\nG04 Offset: (0.0 0.0)*\nG04 Rotation: 0.0*\nG04 Mirror: No*\n"+p.read_text(),encoding="utf-8")
        return exported
    with patch("src.gerber_export.export_brd_gerbers", side_effect=zero_gerber), patch("src.manufacturing_export._run", side_effect=fake_run):
        manifest = export_brd_manufacturing(board, tmp_path/"exports", str(editor), str(tmp_path/"brd2odb.exe"))
    ipc = tmp_path/"native.ipc"
    data = Netlist(test_records=[TestRecord(pad_type=PadType.SMD_PAD, net_name=r["net"], ref_des=r["refdes"], pin_num=r["pin"],
                         x=r["x_mm"], y=r["y_mm"], w=.5, h=.5, access_layer=1, unit=MM) for r in terminals()])
    for row in data.test_records:
        row.leftover = ""  # upstream writer's dataclass spelling differs
    data.save(ipc, settings=FileSettings(unit=MM))
    with ipc.open("a") as stream:
        stream.write("\n999\n")
    sources = capture_sources([board])
    digest = sources[0]["sha256"]
    auxiliary = dict(source_brd_sha256=digest, artifacts=capture_sources([ipc]), stages=dict(ipc356=dict(status="exported", path=str(ipc))))
    native = dict(source_brd_sha256=digest, unit="mm", components_complete=True, components=[dict(refdes="U1")],
                  objects=dict(pins=terminals(), complete=dict(pins=True)))
    result = dict(native_extraction=native, input_brd_sha256=digest, manufacturing_export=manifest, brd_auxiliary_export=auxiliary,
                  analyzed_design=dict(layer_count=2))
    record = dict(kind="brd", source=str(board), sources=sources, data={})
    evidence, snapshots, errors = collect_joint_inputs([record], {str(board): result})
    assert {r["kind"] for r in evidence} == {"brd", "gerber", "odb", "ipc356"}
    assert all(r["source_brd_sha256"] == digest for r in evidence)
    assert not errors
    assert next(s for s in evidence if s["kind"] == "gerber")["data"]["holes"]
    from src.infrastructure.snapshots import verify_sources
    verify_sources(snapshots)
    joint = analyze_joint(evidence)
    assert len(joint["registrations"]) == 4
    assert joint["object_mappings"] and joint["status"] == "review"  # deliberately unrelated synthetic geometries


def test_conflicting_layers_and_missing_bottom_never_grant_complete_network():
    sources = fixture_sources(short=True)
    sources[0]["data"]["copper_layer_count"] = 2
    result = analyze_joint(sources, full_contract())
    assert any(c["rule"] == "joint_layer_inventory" and c["status"] == "review" for c in result["checks"])
    assert all(not e["complete"] for e in result["electrical"])
    sources = fixture_sources(short=True)
    sources[0]["declaration"]["layer_map"] = dict(top=2)
    result = analyze_joint(sources, full_contract())
    assert any(c["rule"] == "joint_layer_map" and c["status"] == "review" for c in result["checks"])
    assert all(e["copper_source_id"] != "odb" for e in result["electrical"])


def test_controls_cannot_override_named_pin_coordinates():
    sources = fixture_sources()
    sources[1]["data"]["rows"] = deepcopy(terminals())
    sources[1]["data"]["rows"][2]["x_mm"] = 1
    sources[1]["declaration"]["control_points"] = deepcopy(sources[2]["declaration"]["control_points"])
    result = analyze_joint(sources, full_contract())
    assert next(r for r in result["registrations"] if r["source_id"] == "ipc")["status"] == "conflict"
    assert not result["electrical"]


def test_complete_capability_inventory_keeps_thickness_bands_and_composites():
    from src.domain.pcb_capability_evidence import capability_specs
    capability = dict(trace=dict(min_line_spacing_by_copper=[dict(copper_max_um=25, line_um=60, space_um=60)]),
                      drill=dict(pth_drill_tol=dict(round_mil=3, slot_width_mil=3)), lamination=dict(board_thickness=dict(min_mm=.4, max_mm=3)))
    specs = capability_specs(capability)
    assert {"trace/min_line_spacing_by_copper/0", "drill/pth_drill_tol", "lamination/board_thickness"} <= specs.keys()


def test_verified_stackup_complement_runs_real_supplier_engine(tmp_path):
    from src.application.pcb_joint_capability import evaluate_verified_stackups
    from src.application.pcb_joint_inputs import source_record
    from src.application.qt_workbench import import_source
    from tools.test_pcb_object_checks import odb_job
    path = tmp_path/"job.zip"
    odb_job(path)
    source = source_record(import_source(path, "odb"))
    board = tmp_path/"board.brd"
    board.write_bytes(b"synthetic")
    donor = dict(id="brd", kind="brd", path=str(board), fingerprints=capture_sources([board]), data=dict(layer_count=2,
        stackup=[dict(index=1,name="TOP",copper_um=35),dict(index=2,name="BOTTOM",copper_um=35)],
        analyzed_design=dict(copper_um=35)))
    joint = dict(registrations=[dict(source_id=sid, status="verified", product_status="verified") for sid in ("brd", source["id"])])
    settings = dict(factory="sihui",board_type="rigid",level="standard",options={})
    outcomes = evaluate_verified_stackups([donor,source],joint,settings)
    assert len(outcomes) == 1 and outcomes[0]["status"] == "checked"
    assert outcomes[0]["result"]["factory"] == "sihui"
    from src.domain.stackup import copper_layers
    assert outcomes[0]["result"]["analyzed_design"]["stackup"] == copper_layers(donor["data"],35)
    assert "_native_payload" not in outcomes[0]["result"]["analyzed_design"]
    joint["registrations"][1]["product_status"] = "review"
    assert evaluate_verified_stackups([donor,source],joint,settings) == []


def test_joint_manufacturing_mask_difference_is_not_ignored():
    sources = fixture_sources(short=True)
    for source in (sources[0], sources[2]):
        source["data"]["films"].append(dict(name="mask",role="mask" if source["kind"] == "odb" else "mask_top",side="TOP",status="parsed",records=[],
                                              geometry_wkb=box(0,0,1 if source["kind"] == "odb" else 2,1).wkb_hex))
    result = analyze_joint(sources, full_contract())
    assert any(c["rule"] == "joint_manufacturing_equivalence" and c["status"] == "fail" and c["scope"] == "mask_top" for c in result["checks"])


def test_native_brd_hole_semantics_only_borrowed_after_unique_nc_match():
    sources = fixture_sources(short=True)
    donor = dict(id="brd",kind="brd",path="board.brd",fingerprints=[],source_brd_sha256="h",data=dict(
        pins=terminals(),components=[],layer_count=1,stackup=[dict(index=1,name="TOP"),dict(index=2,name="BOTTOM")],
        holes=[dict(x_mm=0,y_mm=0,drill_mm=.2,plated=True,start_layer="TOP",end_layer="BOTTOM",net="A")]))
    sources = [donor]+sources
    for source in sources:
        source["source_brd_sha256"] = "h"
        source["native_run"] = True
    sources[3]["data"]["holes"] = [dict(id="h1",x_mm=0,y_mm=0,diameter_mm=.2,geometry_wkb=Point(0,0).buffer(.1).wkb_hex)]
    result = analyze_joint(sources)
    assert any(c["rule"] == "joint_native_hole_evidence" and c["status"] == "pass" for c in result["checks"])
    sources[3]["data"]["holes"].append(deepcopy(sources[3]["data"]["holes"][0]))
    result = analyze_joint(sources)
    assert not any(c["rule"] == "joint_native_hole_evidence" for c in result["checks"])


def test_joint_diagnostic_exercises_actual_four_format_readers():
    from src.application.joint_diagnostic import joint_acceptance
    diagnostic = joint_acceptance()
    assert diagnostic["valid"] and all(diagnostic["checks"].values())


def test_joint_template_requires_explicit_identity_and_forbids_overwrite(tmp_path):
    from src.application.pcb_joint_analysis import save_joint_template, read_joint_contract
    from src.application.qt_workbench import import_source
    from tools.test_pcb_object_checks import odb_job
    import json
    p=tmp_path/"board.zip";odb_job(p)
    record=import_source(p,"odb")
    template=tmp_path/"joint.json"
    save_joint_template(template,[record])
    with pytest.raises(ValueError,match="board_id"):
        read_joint_contract(template)
    data=json.loads(template.read_text(encoding="utf-8"))
    data["sources"][0].update(board_id="P1",revision="A",source="engineering approval")
    valid=tmp_path/"confirmed.json";valid.write_text(json.dumps(data),encoding="utf-8")
    assert read_joint_contract(valid)["contract"]["sources"][0]["revision"]=="A"
    with pytest.raises(FileExistsError):
        save_joint_template(template,[record])
    with pytest.raises(ValueError,match="覆盖"):
        save_joint_template(p,[record])


def test_native_hash_does_not_erase_conflicting_revision_declarations():
    sources=fixture_sources()
    for source in sources:
        source["source_brd_sha256"]="a"*64
    sources[1]["declaration"]["revision"]="B"
    assert product_identity(sources[1],sources[0])["status"]=="conflict"


def test_reference_nonzero_transform_and_unknown_step_rejected(tmp_path):
    from src.application.pcb_joint_analysis import _verify_reference_contract
    sources=fixture_sources()
    sources[0]["declaration"]["transform"]=dict(dx_mm=1)
    with pytest.raises(ValueError,match="参考"):
        _verify_reference_contract(sources)
    p=tmp_path/"bom.csv";p.write_text("refdes\nR1\n",encoding="utf-8")
    snapshot=capture_sources([p])[0]
    source=dict(id="bom",kind="bom",path=str(p),fingerprints=[snapshot],data={})
    with pytest.raises(ValueError,match="虚构"):
        bind_declarations([source],dict(schema_version=1,sources=[dict(path=str(p),sha256=snapshot["sha256"],board_id="P1",revision="A",source="review",step="panel")]))


def test_late_gerber_transform_invalidates_native_zero_origin(tmp_path):
    from tools.test_pcb_geometry_checks import region,rectangle
    from src.adapters.gerber_analysis import read_film
    p=tmp_path/"TOP.gbr"
    header="G04 File Origin: Cadence Allegro*\nG04 Offset: (0 0)*\nG04 Rotation: 0*\nG04 Mirror: No*\n"
    text=region(rectangle(0,0,1,1),"Copper,L1,Top")
    p.write_text(header+text,encoding="utf-8")
    assert read_film(p)["native_zero_transform"]
    # A late transform is either rejected by the parser or invalidates alignment.
    p.write_text(header+text.replace("M02*",("G04 "+"x"*100+"*\n")*210+"%LMX*%\nM02*"),encoding="utf-8")
    try:
        late=read_film(p)
    except ValueError as exc:
        assert "未识别命令" in str(exc)
    else:
        assert not late["native_zero_transform"]


def test_ipc_via_maps_only_unique_plated_actual_hole():
    sources=fixture_sources(short=True)
    hole=dict(id="V1",x_mm=1,y_mm=1,diameter_mm=.2,geometry_wkb=Point(1,1).buffer(.1).wkb_hex,plated=True,start_layer=1,end_layer=2)
    sources[0]["data"]["holes"]=[hole]
    via=dict(kind="VIA",refdes="VIA",pin="",x_mm=1,y_mm=1,net="A",hole_diameter_mm=.2,plated=True)
    sources[1]["data"]["rows"]=deepcopy(terminals())+[via]
    result=analyze_joint(sources)
    assert any(r["kind"]=="ipc_via_hole" for r in result["object_mappings"])
    # Actual source has no second copper layer: the span cannot be certified.
    assert any(c["rule"]=="joint_ipc_via_scope" and c["status"]=="review" for c in result["checks"])


@pytest.mark.parametrize("statement,expected",[("%IR0*IPPOS*OFA0.00000B0.00000*MIA0B0*SFA1.00000B1.00000*%",True),
    ("%OFA1.0B0*%",False),("%SFA1B2*%",False),("%MIA1B0*%",False),("%LR90*%",False),("%LMN*%",True),("%LMX*%",False)])
def test_combined_standard_image_transform_contract(statement,expected):
    from src.adapters.gerber_analysis import _identity_image_transform
    assert _identity_image_transform(statement) is expected


def test_deep_measurement_timeout_returns_explicit_incomplete(tmp_path):
    from src.application.deep_manufacturing import import_deep_source,analyze_deep_source,DeepRequest
    from tools.test_pcb_object_checks import odb_job
    from src.infrastructure.isolated import isolated_call as real_call
    p=tmp_path/"board.zip";odb_job(p)
    imported=import_deep_source(p,"odb")
    def isolated(module,name,*args,**kwargs):
        if module in ("src.domain.layer_measurements","src.domain.net_connectivity"):
            raise ValueError("解析超过20s预算，子进程已终止；检查未完成")
        return real_call(module,name,*args,**kwargs)
    with patch("src.infrastructure.isolated.isolated_call",side_effect=isolated):
        payload=analyze_deep_source(imported,DeepRequest(str(p),"odb"))
    assert all(not row["stats"]["complete"] for row in payload["result"]["layer_measurements"])
    assert not payload["result"]["connectivity"]["complete"]
    assert not payload["result"]["releasable"]
    assert any("预算" in note for note in payload["result"]["release_blockers"])


def test_native_bottom_role_uses_verified_layer_count_not_guessed_two():
    from src.domain.pcb_joint import layer_map
    source=dict(kind="gerber",data=dict(layer_count=6,films=[dict(name="BOTTOM.art",role="copper_bottom",copper_index=None)]))
    mapping,missing=layer_map(source)
    assert mapping=={"BOTTOM.art":6} and not missing
    source["data"].pop("layer_count")
    mapping,missing=layer_map(source)
    assert not mapping and missing


def test_filtered_feature_projection_retains_all_later_clear_operations():
    from src.domain.feature_ownership import surviving_features
    old=box(0,0,1,1)
    film=dict(geometry_wkb=old.wkb_hex,records=[dict(index=0,polarity="P",geometry_wkb=old.wkb_hex,net="OLD"),
        dict(index=1,polarity="N",geometry_wkb=old.wkb_hex),dict(index=2,polarity="P",geometry_wkb=old.wkb_hex,net="NEW")])
    assert not list(surviving_features(film,lambda r:r.get("net")=="OLD"))
    assert len(list(surviving_features(film,lambda r:r.get("net")=="NEW")))==1


def test_ipc_cadence_long_net_alias_resolved_without_losing_original(tmp_path):
    from src.adapters.pcb_supplements import read_ipc356
    from gerbonara.ipc356 import Netlist,TestRecord,PadType
    from gerbonara.cam import FileSettings
    from gerbonara.utils import MM
    p=tmp_path/"net.ipc"
    row=TestRecord(pad_type=PadType.SMD_PAD,net_name="m0001",ref_des="U1",pin_num="1",x=0,y=0,unit=MM)
    row.leftover=""
    Netlist(test_records=[row]).save(p,settings=FileSettings(unit=MM))
    text=p.read_text(encoding="utf-8")
    p.write_text("P  NNAMEm0001 MCU_WAKEUP_MONITOR_3V3\n"+text+"\n999\n",encoding="utf-8")
    data=read_ipc356(p)
    assert data["rows"][0]["net"]=="MCU_WAKEUP_MONITOR_3V3"
    assert data["rows"][0]["raw_net"]=="m0001"
    assert data["net_aliases"]=={"m0001":"MCU_WAKEUP_MONITOR_3V3"}


def test_ipc_six_layer_access_uses_actual_layer_not_top_bottom_assumption():
    sources=fixture_sources(short=True)
    for source in (sources[0],sources[2]):
        source["data"]["copper_layer_count"]=6
        first=source["data"]["films"][0]
        source["data"]["films"]=[dict(first,name="L"+str(i),copper_index=i) for i in range(1,7)]
    sources[1]["data"]["rows"]=deepcopy(terminals())
    for row in sources[1]["data"]["rows"]:row["access_layer"]=6
    result=analyze_joint(sources)
    assert result["electrical"]
    assert all(r["layers"]==["L6"] for e in result["electrical"] for r in e["terminal_mapping"])
