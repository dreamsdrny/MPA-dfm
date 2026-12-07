"""BRD-based simple layer context and one Issue summary row per silk family."""
from copy import deepcopy

import pytest
from openpyxl import load_workbook

from src.domain.stackup_reference import basic_stackup, map_reference
from src.adapters.report_families import consolidate_report_families
from src.adapters.review_report import build_review_workbook, review_entries
from src.domain.finding_identity import tag_finding


def stack(count=6):
    return [dict(index=i, name="TOP" if i == 1 else "BOTTOM" if i == count else f"L{i:02}_GND",
                 copper_um=42.926 if i in (1, count) else 35.0012, thickness_basis="design_stackup")
            for i in range(1, count+1)]


def films(count=6):
    return [dict(name=f"L{i}.art", role="copper_top" if i == 1 else "copper_bottom" if i == count else f"copper_L{i}",
                 copper_index=None if i in (1, count) else i) for i in range(1, count+1)]


def test_simple_brd_stackup_no_impedance_laminate_assumptions():
    design = dict(layer_count=6, stackup=stack())
    before = deepcopy(design)
    checked = basic_stackup(design)
    assert checked["status"] == "consistent" and checked["count"] == 6
    assert "不推断阻抗" in checked["note"] and design == before
    assert basic_stackup(dict(layer_count=6))["status"] == "partial"
    assert basic_stackup({})["status"] == "missing"
    design["stackup"][2]["copper_um"] = None
    assert basic_stackup(design)["status"] == "partial"


@pytest.mark.parametrize("kind", ["count", "duplicate", "negative"])
def test_obvious_stackup_conflicts_are_not_suppressed(kind):
    design = dict(layer_count=6, stackup=stack())
    if kind == "count": design["layer_count"] = 8
    elif kind == "duplicate": design["stackup"][2]["index"] = 2
    else: design["stackup"][2]["copper_um"] = -1
    assert basic_stackup(design)["status"] == "conflict"


def test_reference_maps_by_layers_not_coordinates_or_default_copper():
    reference = dict(layer_count=6, stackup=stack())
    layout = dict(films=films())
    result = map_reference(reference, layout)
    assert result["status"] == "reference" and result["stackup"] == stack()
    assert "未证明" in result["note"]
    assert map_reference(reference, dict(films=films(4)))["status"] == "partial"
    assert map_reference(reference, dict(films=films(8)))["status"] == "conflict"
    layout["films"][2]["copper_index"] = 2
    assert map_reference(reference, layout)["status"] == "conflict"
    own = stack(); own[2]["copper_um"] = 35.
    assert map_reference(reference, dict(films=films(), stackup=own))["status"] == "consistent"
    own[2]["copper_um"] = 100.
    assert map_reference(reference, dict(films=films(), stackup=own))["status"] == "conflict"


def test_source_bound_reference_rejects_changed_board(tmp_path):
    from src.application.brd_stackup_reference import reference_from_result, apply_reference
    from src.infrastructure.snapshots import capture_sources
    path = tmp_path / "board.brd"; path.write_bytes(b"synthetic")
    source = capture_sources([path])[0]
    native = dict(source_brd=str(path), source_brd_sha256=source["sha256"])
    result = dict(input_brd=str(path), input_brd_sha256=source["sha256"], native_extraction=native,
        analyzed_design=dict(layer_count=6, stackup=stack()))
    reference = reference_from_result(result)
    design = dict(_selected_brd_stackup_reference=reference)
    assessment = apply_reference(design, dict(films=films()))
    assert assessment["status"] == "reference" and design["layer_count"] == 6
    assert not any(k.startswith("_brd") for k in design)
    assert not design.get("_native_payload") and "_selected_brd_stackup_reference" not in design
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="哈希不一致"):
        reference_from_result(result)
    with pytest.raises(ValueError, match="变化"):
        apply_reference(dict(_selected_brd_stackup_reference=reference), dict(films=films()))


def pcb_fixture():
    points = []
    issues = []
    for i, (owner, layer, limit, status) in enumerate((("A", "silkscreen_top", .15, "fail"),
            ("B", "silkscreen_bottom", .1, "warn_limit"), ("B", "silkscreen_top", .15, "fail"))):
        point = tag_finding(dict(field="gerber_silk_mask", item="Gerber 丝印到阻焊开窗", layer=layer,
            required=limit, measured=.02, unit="mm", status=status, source_id=owner, coordinate_frame_id=owner,
            source=owner+".art", x_mm=i+1., y_mm=2., object_id=str(i)))
        points.append(point)
        issues.append(dict(rule=point["item"], field=point["field"], severity="高" if status == "fail" else "中",
            status=status, code=f"S{i}", required=limit, unit="mm", source_id=owner, coordinate_frame_id=owner,
            layer=layer, member_ids=[point["finding_id"]], description=f"original reason {i}", picture=False))
    return dict(verdict="需复核", items=[], issues=issues, problem_locations=points)


def test_report_only_consolidation_keeps_all_limits_sources_and_worst_status():
    pcb = pcb_fixture(); before = deepcopy(pcb)
    entries = review_entries(pcb)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["label"] == "丝印到阻焊开窗" and len(entry["members"]) == 3
    assert entry["status"] == "fail" and entry["severity"] == "高"
    assert {m["source_id"] for m in entry["members"]} == {"A", "B"}
    assert {m["required"] for m in entry["members"]} == {.1, .15}
    assert {m["finding_id"] for m in entry["members"]} == {p["finding_id"] for p in pcb["problem_locations"]}
    assert pcb == before


@pytest.mark.parametrize("style", ["delivery_v2", "delivery_v3", "review"])
def test_one_summary_row_and_complete_layer_position_detail_roundtrip(tmp_path, style):
    pcb = pcb_fixture(); before = deepcopy(pcb)
    wb = build_review_workbook("pcb", pcb, board_meta=dict(report_style=style))
    assert wb["Issue summary"].max_row == 2
    assert "Issue1" in wb and "Issue2" not in wb
    text = "\n".join(str(c.value or "") for row in wb["Issue1"] for c in row)
    assert "silkscreen_top" in text and "silkscreen_bottom" in text
    assert "A.art" in text and "B.art" in text
    path = tmp_path / "summary.xlsx"; wb.save(path); wb.close()
    loaded = load_workbook(path, read_only=True)
    assert loaded["Issue summary"].max_row == 2
    loaded.close()
    assert pcb == before


def test_different_problem_families_are_not_name_collapsed():
    entries = [dict(scope="PCB", label="丝印到板边", field="gerber_silk_edge", members=[dict(field="gerber_silk_edge")]),
               dict(scope="PCB", label="丝印到阻焊开窗", field="gerber_silk_mask", members=[dict(field="gerber_silk_mask")])]
    assert len(consolidate_report_families(entries)) == 2


def test_stackup_summary_diagnostic(tmp_path):
    from src.application.stackup_summary_diagnostic import check_stackup_summary
    result = check_stackup_summary(output_dir=tmp_path)
    assert result["valid"] and all(result["checks"].values())


def test_selected_brd_runs_first_and_reference_reaches_other_source(tmp_path, monkeypatch):
    from src.application.pcb_multi_source import analyze_sources
    from src.adapters.pcb_configuration import capability_fingerprint
    from src.infrastructure.snapshots import capture_sources
    board = tmp_path / "selected.brd"; board.write_bytes(b"native")
    cam = tmp_path / "cam.zip"; cam.write_bytes(b"cam")
    brd = dict(kind="brd", source=str(board), sources=capture_sources([board]), data={})
    gerber = dict(kind="gerber", source=str(cam), sources=capture_sources([cam]), data={})
    calls = []
    def run(record, settings, *args, **kwargs):
        calls.append((record["kind"], deepcopy(settings.get("design", {}))))
        result = dict(factory="hongban", rule_sha256=capability_fingerprint(), items=[], issues=[],
            input_fingerprints=record["sources"], release_blockers=[], inspection_states=[], geometry_coverage=[])
        if record["kind"] == "brd":
            result.update(input_brd=str(board), input_brd_sha256=brd["sources"][0]["sha256"],
                native_extraction=dict(source_brd=str(board), source_brd_sha256=brd["sources"][0]["sha256"]),
                analyzed_design=dict(layer_count=6, stackup=stack()))
        return dict(result=result)
    monkeypatch.setattr("src.application.qt_workbench.analyze_source", run)
    monkeypatch.setattr("src.application.pcb_joint_analysis.attach_joint_analysis", lambda payload, *a, **k: payload)
    result = analyze_sources(gerber, dict(factory="hongban", board_type="rigid", level="standard",
        supplements=[brd], options={}, design={}))
    assert [c[0] for c in calls] == ["brd", "gerber"]
    assert calls[1][1]["_selected_brd_stackup_reference"]["layer_count"] == 6
    assert result["result"]["analyzed_design"]["layer_count"] == 6


def test_real_manufacturing_engine_uses_reference_without_cad_or_xy(tmp_path):
    from src.application.deep_manufacturing import DeepRequest, import_deep_source, analyze_deep_source
    from src.infrastructure.snapshots import capture_sources
    from tools.test_pcb_object_checks import odb_job
    board = tmp_path / "board.brd"; board.write_bytes(b"synthetic")
    job = tmp_path / "job.zip"; odb_job(job)
    imported = import_deep_source(job, "odb")
    ref = dict(source=str(board), sources=capture_sources([board]), layer_count=2, stackup=stack(2))
    design = dict(_selected_brd_stackup_reference=ref)
    result = analyze_deep_source(imported, DeepRequest(str(job), "odb", design=design,
        options=dict(scan_limits=dict(max_candidates=10000, max_findings=100))))["result"]
    assert result["stackup_reference_assessment"]["status"] == "reference"
    assert result["analyzed_design"]["layer_count"] == 2
    assert len(result["analyzed_design"]["stackup"]) == 2
    assert result["analyzed_design"]["stackup"][0]["copper_um"] == 42.926
    assert not result["analyzed_design"].get("_native_payload") and not result["releasable"]
    assert any(s["path"] == str(board) for s in result["input_fingerprints"])
    assert "未证明" in result["stackup_reference_assessment"]["note"]
