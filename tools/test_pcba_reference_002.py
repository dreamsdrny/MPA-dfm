"""S-860-000546 reference families: synthetic evidence, never customer verdicts."""
from copy import deepcopy
import json

import pytest
from shapely.geometry import Point, box

from src.domain.pcba_reference import CHECKS, geometry_digest, scan_pcba_reference
from src.domain.layout_geometry import ScanLimits, nearby_pairs


def rectangle(x, y, w=2, h=1):
    return list(box(x, y, x+w, y+h).exterior.coords)


def fixture():
    copper = box(0, 0, 2, 1).union(box(3, 0, 5, 1)).union(box(7, 0, 9, 1))
    films = {"copper_top": dict(role="copper_top", path="SYNTHETIC_TOP", geometry=copper, brd_alignment=False)}
    raw = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
               source="SYNTHETIC_DATASHEET", revision="TEST", geometry_sha256=geometry_digest(films))
    options = dict(pcba_requirements=raw, pad_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
        pads=[dict(refdes="SH2", pin="1", id="SH2.1", layer=1, outline=rectangle(0, 0))]),
        component_packages={"R480":"0402"})
    return films, options


def run(options=None, films=None, holes=(), max_candidates=1000):
    default_films, default_options = fixture()
    options = default_options if options is None else options
    films = default_films if films is None else films
    findings, coverage, errors = [], [], []
    def emit(film, point, name, field, actual, required, status, note, **attrs):
        findings.append(dict(field=field, measured=actual, required=required, status=status, note=note,
            x_mm=point.x, y_mm=point.y, layer=film["role"], source=film["path"], **attrs))
    def pairs(shapes, distance, rule):
        yield from nearby_pairs(shapes, distance, ScanLimits(max_candidates=max_candidates))
    scan_pcba_reference(films, list(holes), options, [{"index":1},{"index":2}], emit, pairs, coverage, errors)
    return findings, coverage, errors


def confirmed(**kwargs):
    return dict(refdes="SH2", pin="1", side="TOP", confirmed=True, **kwargs)


def test_missing_evidence_exposes_all_nine_not_pass():
    findings, coverage, errors = run({})
    assert not findings and not errors
    from src.domain.pcba_assembly import CHECKS as ASSEMBLY_CHECKS
    from src.domain.pcba_739 import CHECKS as EXTRA_CHECKS
    assert {r["rule"] for r in coverage if r["status"] == "missing"} == (
        {"pcba_"+k for k in CHECKS} | {"assembly_"+k for k in ASSEMBLY_CHECKS} | {'assembly_'+k for k in EXTRA_CHECKS})
    assert all(r["status"] != "pass" for r in coverage)


def test_package_mismatch_from_explicit_package_not_mpn():
    films, options = fixture()
    options["pcba_requirements"]["components"] = [dict(refdes="R480", expected_package="1206", confirmed=True)]
    findings, coverage, _ = run(options, films)
    assert not findings
    assert any(r.get("finding_status") == "warn_limit" and "1206" in r["note"] for r in coverage)
    options["pcba_requirements"]["components"][0].update(expected_package="04-02", mpn="1206")
    assert not any(r.get("finding_status") for r in run(options, films)[1])


def test_gasket_width_uses_this_datasheet_and_actual_copper():
    films, options = fixture()
    options["pcba_requirements"]["pads"] = [confirmed(min_width_mm=2.5, width_direction=[1, 0])]
    found = run(options, films)[0]
    assert found[0]["field"] == "pcba_gasket_pad_width" and found[0]["measured"] == 2
    assert found[0]["required"] == 2.5 and found[0]["status"] == "fail"
    options["pcba_requirements"]["pads"][0]["min_width_mm"] = 1.8
    assert not run(options, films)[0]


def test_heel_max_not_confused_with_toe():
    films, options = fixture()
    options["pcba_requirements"]["pads"] = [confirmed(heel_max_mm=.5,
        lead_outline=rectangle(.75, 0, 1, 1), toe_direction=[1, 0])]
    found = run(options, films)[0]
    assert found[0]["field"] == "pcba_heel_max" and found[0]["measured"] == .75
    assert found[0]["comparison"] == "max" and found[0]["status"] == "fail"


def test_missing_smt_pad_is_final_copper_absence_not_mask_absence():
    films, options = fixture()
    options["pcba_requirements"]["pads"] = [confirmed(refdes_override="unused")]
    row = options["pcba_requirements"]["pads"][0]
    row.update(refdes="D15", smd=True, expected_outline=rectangle(12, 0))
    found = run(options, films)[0]
    assert found[0]["field"] == "pcba_missing_pad" and found[0]["refdes"] == "D15"
    assert found[0]["unit"] == "count" and found[0]["status"] == "fail"
    row["expected_outline"] = rectangle(0, 0)
    assert not run(options, films)[0]


def test_shield_via_requires_filled_and_capped_and_source_not_blanket_pass():
    films, options = fixture()
    options["pcba_requirements"]["pads"] = [confirmed(role="shield")]
    hole = dict(id="V1", start_layer=1, end_layer=2, plated=True, alignment_confirmed=True,
                geometry=Point(1, .5).buffer(.1))
    holes = [(dict(path="SYNTHETIC_DRILL"), hole)]
    assert run(options, films, holes)[0][0]["field"] == "pcba_shield_via"
    hole.update(resin_filled=True, capped=True)
    assert run(options, films, holes)[0]  # No process evidence source.
    hole["process_source"] = "SYNTHETIC_HOLE_PLAN"
    assert not run(options, films, holes)[0]
    hole["start_layer"] = 2
    assert not run(options, films, holes)[0]


def test_unknown_hole_plating_is_review_not_silent_pass():
    films, options = fixture()
    options["pcba_requirements"]["pads"] = [confirmed(role="shield")]
    hole = dict(start_layer=1, end_layer=2, plated=None, alignment_confirmed=True, geometry=Point(1, .5).buffer(.1))
    found, _, _ = run(options, films, [(dict(path="SYNTHETIC_DRILL"), hole)])
    assert found[0]["status"] == "warn_limit" and "镀覆未知" in found[0]["note"]


def test_component_spacing_only_same_side_real_body():
    films, options = fixture()
    options["pcba_requirements"]["bodies"] = [confirmed(outline=rectangle(0, 0), spacing_mm=.254),
        dict(refdes="C61", side="TOP", outline=rectangle(2.1, 0), spacing_mm=.254, confirmed=True)]
    found = run(options, films)[0]
    assert found[0]["field"] == "pcba_component_spacing" and found[0]["measured"] == pytest.approx(.1)
    options["pcba_requirements"]["bodies"][1]["side"] = "BOTTOM"
    assert not run(options, films)[0]


def test_shield_registration_compares_full_outline():
    films, options = fixture()
    options["pcba_requirements"]["shields"] = [confirmed(outline=rectangle(0, 0),
        reference_outline=rectangle(.5, 0), max_offset_mm=.1, reference_source="SYNTHETIC_APPROVED_MODEL")]
    found = run(options, films)[0]
    assert found[0]["field"] == "pcba_shield_registration" and found[0]["measured"] == .5
    assert found[0]["status"] == "warn_limit"


def test_colay_reports_different_ref_same_side_not_same_pin_duplicate():
    films, options = fixture()
    pads = options["pad_geometry"]["pads"]
    pads.append(dict(pads[0], refdes="U19", pin="2"))
    found = run(options, films)[0]
    assert len(found) == 1 and found[0]["field"] == "pcba_colay"
    assert found[0]["status"] == "warn_limit"
    pads[1]["refdes"] = "SH2"
    assert not run(options, films)[0]


@pytest.mark.parametrize("field,value", [("geometry_sha256", "bad"), ("alignment_confirmed", False), ("source", "")])
def test_unverified_or_wrong_source_does_not_hard_judge(field, value):
    films, options = fixture()
    options["pcba_requirements"]["pads"] = [confirmed(min_width_mm=2.5, width_direction=[1, 0])]
    options["pcba_requirements"][field] = value
    found, _, errors = run(options, films)
    assert not found and errors


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), -1, "bad"])
def test_invalid_dimensions_fail_clearly(value):
    films, options = fixture()
    options["pcba_requirements"]["pads"] = [confirmed(min_width_mm=value, width_direction=[1, 0])]
    with pytest.raises(ValueError):run(options, films)


def test_panel_explicit_declaration_not_guessed_from_board_size():
    _, coverage, _ = run(dict(panel_declaration=dict(is_panel=False, source="SYNTHETIC_SINGLE_BOARD")))
    panel = next(r for r in coverage if r["rule"] == "pcba_panel_information")
    assert panel["checked"] == 1 and panel["status"] != "pass"


def test_report_families_fold_exact_duplicates_keep_limits_sources_status():
    from src.adapters.report_families import consolidate_report_families
    member = dict(field="layer_min_line_width", x_mm=1, y_mm=2, measured=.04, required=.07, status="warn_limit",
                  source="SYNTHETIC_A", source_id="A", coordinate_frame_id="A", layer="L1", unit="mm")
    entries = [dict(scope="PCB", field="layer_min_line_width", label="L1 描画线宽", status="warn_limit", severity="中",
                    picture=True, members=[member, deepcopy(member), dict(member, required=.08), dict(member, source_id="B"),
                                           dict(member, status="fail")])]
    before = deepcopy(entries)
    groups = consolidate_report_families(entries)
    assert entries == before and len(groups) == 1
    assert len(groups[0]["members"]) == 4 and groups[0]["repeated_records"] == 1
    assert groups[0]["status"] == "fail"
    assert {m["required"] for m in groups[0]["members"]} == {.07, .08}


def test_report_gap_does_not_merge_into_fail():
    from src.adapters.report_families import consolidate_report_families
    entries = [dict(scope="PCB", field="pcba_missing_pad", label="SMT焊盘缺失", status=s, severity="中")
               for s in ("fail", "info")]
    assert len(consolidate_report_families(entries)) == 2


def test_statistics_recompute_all_severities_after_merge():
    from src.domain.verdict import finalize_verdict
    result = dict(items=[dict(status="fail")], issues=[dict(severity=s) for s in ("危险", "高", "中", "低", "关闭")])
    finalize_verdict(result)
    assert result["issue_summary"] == {"危险":1,"高":1,"中":1,"低":1,"关闭":1,"总计":5}
    assert result["risk"]["risk_level"] == "危险" and result["risk"]["verdict"] == result["verdict"]


def test_template_ui_input_and_content_binding(tmp_path):
    from src.application.reports import write_pcba_reference_template
    from src.application.qt_settings import read_options
    _, coverage, _ = run()
    path = tmp_path/"reference.json"
    write_pcba_reference_template(path, dict(geometry_coverage=coverage))
    loaded = read_options(path)["pcba_requirements"]
    assert loaded["geometry_sha256"] == geometry_digest(fixture()[0])
    assert not loaded["alignment_confirmed"] and not loaded["pads"]
    assert json.loads(path.read_text(encoding="utf-8"))["instructions"]


def test_pcb_route_runs_reference_without_smt_and_exports_pending_panel(tmp_path):
    from tools.test_gerber_standalone import films, analyze
    from src.adapters.review_report import build_review_workbook
    films(tmp_path/"films")
    result = analyze(tmp_path/"films")
    fields = {r.get("field") for r in result["issues"]}
    assert "pcba_panel_information" in fields and "pcba_missing_pad" in fields
    assert not result["releasable"]
    workbook = build_review_workbook("pcb", result, board_meta=dict(report_style="delivery_v3"))
    summary = "\n".join(str(c.value) for row in workbook["Issue summary"] for c in row)
    assert "Panel资料完整性" in summary
    workbook.save(tmp_path/"report.xlsx");workbook.close()


def test_frozen_diagnostic_contract():
    from src.application.pcba_reference_diagnostic import check_pcba_reference
    result = check_pcba_reference()
    assert result["valid"] and all(result["checks"].values())


def test_normalized_ipc_actual_parser_rectangular_pad_and_missing_pad(tmp_path):
    from tools.test_deep_manufacturing_qt import ipc_fixture
    from src.adapters.ipc2581_reader import parse_ipc2581
    from src.adapters.normalized_manufacturing import scan_normalized_layout
    from src.dfm_engine import load_capability
    path = ipc_fixture(tmp_path/"SYNTHETIC_PCBA.xml")
    text = path.read_text(encoding="utf-8").replace('<Circle diameter="0.6"/>', '<RectCenter width="2" height="1"/>')
    text = text.replace('<Step name="PCB">', '<Step name="PCB"><Component refDes="R1" packageRef="0402" layerRef="TOP" mountType="SMT"><Location x="0" y="0"/></Component>')
    path.write_text(text, encoding="utf-8")
    layout = parse_ipc2581(path)
    capability = load_capability("rigid", "standard", "hongban")
    design = dict(layer_count=2, copper_um=35)
    first = scan_normalized_layout(layout, design, capability)
    binding = next(r["geometry_sha256"] for r in first["coverage"] if r["rule"] == "pcba_geometry_binding")
    options = dict(pcba_requirements=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
        geometry_sha256=binding, source="SYNTHETIC_DATASHEET", pads=[
            dict(refdes="R1",pin="1",side="TOP",confirmed=True,min_width_mm=2.5,width_direction=[1,0]),
            dict(refdes="D15",pin="1",side="TOP",confirmed=True,smd=True,expected_outline=rectangle(6,2))],
        components=[dict(refdes="R1",confirmed=True,expected_package="1206")]))
    result = scan_normalized_layout(layout, design, capability, options)
    fields = {r["field"] for r in result["checks"]}
    assert {"pcba_gasket_pad_width", "pcba_missing_pad"} <= fields
    assert any(r.get("finding_status") == "warn_limit" and "0402" in r["note"] for r in result["coverage"])


def test_report_reduces_across_layer_width_checks_preserving_positions():
    from src.adapters.review_report import review_entries, build_review_workbook
    from src.domain.finding_identity import tag_finding
    points = [tag_finding(dict(field="layer_min_line_width", item=f"L{i} 描画线宽", measured=.04, capability=.07,
        source=f"SYNTHETIC_L{i}", source_id="S", coordinate_frame_id="S", x_mm=i, y_mm=i,
        layer=f"L{i}", unit="mm", status="warn_limit")) for i in range(1,5)]
    issues = [dict(code=f"DEEP-{i}", rule=p["item"], field=p["field"], measured=p["measured"], required=.07,
        unit="mm", severity="中", status="warn_limit", layer=p["layer"], source_id="S", coordinate_frame_id="S",
        member_ids=[p["finding_id"]]) for i,p in enumerate(points,1)]
    pcb = dict(issues=issues, problem_locations=points, verdict="需复核", items=[])
    before = deepcopy(pcb)
    entries = review_entries(pcb)
    assert len(entries)==1 and len(entries[0]["members"])==4
    workbook = build_review_workbook("pcb",pcb,board_meta=dict(report_style="delivery_v3"))
    assert workbook["Issue summary"].max_row==2 and "Issue2" not in workbook
    assert workbook["Issue summary"]["F2"].value==4
    evidence="\n".join(c.comment.text for row in workbook["Issue1"] for c in row if c.comment)
    assert all(p["finding_id"] in evidence for p in points)
    assert pcb==before
    workbook.close()


def test_pcba_budget_does_not_return_false_pass():
    from src.domain.layout_geometry import ScanLimits
    films, options = fixture()
    options["pad_geometry"]["pads"] *= 3
    with pytest.raises(ValueError, match="预算"):
        scan_pcba_reference(films, [], options, [dict(index=1),dict(index=2)],
            lambda *a,**k:None, lambda *a:iter(()), [], [], ScanLimits(max_candidates=1))


def test_pipeline_keeps_prior_checks_and_nine_gaps_on_pcba_budget(tmp_path):
    from tools.test_pcb_geometry_checks import setup_films, pad_options
    from src.adapters.gerber_analysis import analyze_gerbers
    setup_films(tmp_path)
    options = pad_options();options["scan_limits"] = dict(max_candidates=1)
    bundle = analyze_gerbers(tmp_path, layer_count=2, geometry_options=options)
    assert any("PCBA" in e and "预算" in e for e in bundle["errors"])
    assert any("焊盘网络连通候选超过" in e for e in bundle["errors"])
    interrupted = [r for r in bundle["geometry_coverage"] if r["rule"].startswith("pcba_")]
    assert {r["rule"] for r in interrupted} == {"pcba_"+k for k in CHECKS}
    assert all(r["status"] == "incomplete" for r in interrupted)


def test_pcba_template_menu_uses_current_result_binding(tmp_path):
    from unittest.mock import patch
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    from tools.test_qt_workbench_units import FakeTasks
    app = QApplication.instance() or QApplication([])
    window = QtWorkbench();window.tasks = FakeTasks()
    _, coverage, _ = run()
    window.controller.accept_payload(dict(result=dict(geometry_coverage=coverage)))
    target = tmp_path/"ui_template.json"
    try:
        with patch("src.ui.qt_workbench.QFileDialog.getSaveFileName",return_value=(str(target),"JSON")):
            window.save_pcba_reference()
        document = json.loads(target.read_text(encoding="utf-8"))
        assert document["geometry_options"]["pcba_requirements"]["geometry_sha256"] == geometry_digest(fixture()[0])
        assert "pcba-template" in window.tasks.calls
    finally:
        window.close();app.processEvents()
