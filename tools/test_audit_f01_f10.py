"""Concrete F01-F10 regressions from the read-only audit, synthetic files only."""
from datetime import date, timedelta
import json
import sys
import threading
import time
from unittest.mock import patch

import pytest
from shapely.geometry import box
from tools.brd_bom_fixtures import bound_design


@pytest.mark.parametrize("role,suffix", [("Soldermask,Top", "gts"), ("Soldermask,Bot", "gbs"),
                                        ("Paste,Top", "gtp"), ("Legend,Top", "gto")])
def test_f01_non_copper_never_participates_in_profile_clearance(tmp_path, role, suffix):
    from src.gerber_analysis import read_film
    from src.domain.hole_manufacturing import scan_hole_manufacturing
    p = tmp_path / ("board." + suffix)
    p.write_text(f"%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,{role}*%\n%ADD10C,.6*%\nD10*\nX5000000Y5000000D03*\nM02*\n")
    film = read_film(p)
    assert film["copper_index"] is None
    forged = dict(film, copper_index=1)  # second boundary must also reject wrong role
    result = scan_hole_manufacturing([], [forged], 2, {"hole_process_rules": {"source": "synthetic", "profile_copper_min_mm": .2}}, box(0, 0, 5.2, 10))
    assert not any(r["rule"] == "profile_copper" for r in result["measurements"])


def test_f01_real_copper_violation_is_preserved():
    from src.domain.hole_manufacturing import scan_hole_manufacturing
    r = scan_hole_manufacturing([], [dict(role="copper_top", copper_index=1, geometry=box(4.9, 4, 5.3, 5), path="synthetic")],
        2, {"hole_process_rules": {"source": "test", "profile_copper_min_mm": .2}}, box(0, 0, 5.2, 10))
    assert any(row["status"] == "fail" for row in r["measurements"])


@pytest.mark.parametrize("role,expect_mask", [("copper_L2", None), ("copper_top", "mask_top"), ("copper_bottom", "mask_bottom")])
def test_f02_inner_via_does_not_use_bottom_mask(role, expect_mask):
    from src.domain.pcb_objects import scan_object_checks
    from src.domain.layout_geometry import ScanLimits
    from src.adapters.object_configuration import object_rules
    films = {role: dict(role=role, path="copper", geometry=box(0, 0, 10, 10))}
    for mask in ("mask_top", "mask_bottom"):
        films[mask] = dict(role=mask, path=mask, geometry=box(4.9, 4.9, 5.1, 5.1))
    r = scan_object_checks(films, [], [dict(id="V", layer=role, geometry=box(4.8, 4.8, 5.2, 5.2), mask_policy="tented")],
                          ScanLimits(), rule_bundle=object_rules({"via_to_mask_mm": .1}))
    findings = [row for row in r["checks"] if row["field"] == "object_via_mask_spacing"]
    assert [row["layer"] for row in findings] == ([expect_mask] if expect_mask else [])


def bom_doc():
    return dict(rows=[dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False, dnp_explicit=True)],
                warnings=[], input_fingerprints=[dict(path="synthetic.csv", sha256="test")])


def test_f03_missing_cad_fields_not_matched_and_original_side_preserved(tmp_path):
    from src.application.smt_bom import compare_bom
    r = compare_bom(bom_doc(), bound_design(tmp_path, [dict(refdes="R1")]))
    assert r["matched"] == 0 and r["rows"][0]["status"] == "review"
    assert all(r["rows"][0]["field_states"][k] == "missing" for k in ("footprint","side","part_number","dnp"))
    assert r["rows"][0]["refdes_status"] == "associated"
    assert r["rows"][0]["verification"]["material"] == "unverified"
    assert r["rows"][0]["bom_side"] == "TOP" and r["rows"][0]["cad_side"] == ""
    assert all(row["status"] == "review" for row in r["findings"])


def test_f03_dnp_conflict_duplicate_and_positive_match(tmp_path):
    from src.application.smt_bom import compare_bom
    cad = dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False)
    good = compare_bom(bom_doc(), bound_design(tmp_path, [cad]))
    assert good["matched"] == 1 and not good["findings"]
    bad = compare_bom(bom_doc(), bound_design(tmp_path, [dict(cad, dnp=True)]))
    assert bad["matched"] == 0 and any(r["status"] == "fail" and "DNP" in r["reason"] for r in bad["findings"])
    duplicate = compare_bom(bom_doc(), bound_design(tmp_path, [dict(cad, footprint="WRONG"), dict(cad, refdes="r1")]))
    assert duplicate["matched"] == 0 and duplicate["duplicate_cad_refdes"] == ["R1"]
    assert len(duplicate["rows"][0]["cad_records"]) == 2


def test_f04_bom_merge_updates_normalized_verdict_and_all_reports(tmp_path):
    from src.application.source_bundle import attach_bom
    from src.application.common import attach_summary
    from src.dfm_engine import analyze_design
    from src.application.reports import export_report
    p = tmp_path / "bom.csv"
    p.write_text("refdes,part_number,footprint,side,dnp\nR1,A,WRONG,BOTTOM,false\n")
    result = attach_bom(attach_summary("pcb", analyze_design({})), str(p),
        bound_design(tmp_path, [dict(refdes="R1", part_number="A", footprint="0402", side="TOP", dnp=False)]))
    assert result["verdict_code"] == result["_analysis"]["verdict"] == "fail"
    assert result["_analysis"]["coverage"]["total"] == len(result["items"])
    assert any(s["path"] == str(p.resolve()) for s in result["_analysis"]["sources"])
    export_report("pcb", tmp_path / "report.json", pcb=result)
    doc = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert doc["pcb"]["_analysis"]["verdict"] == doc["pcb"]["verdict_code"]


def test_f05_f06_native_plus_external_retains_sources_without_duplicate_brd_parameters(tmp_path):
    from tools.test_manufacturing_pipeline import native_fixture, fake_run, fake_gerber
    from tools.test_pcb_geometry_checks import region, rectangle
    from src.application.contracts import PCBAnalysisRequest
    from src.application.pcb_workflow import run_pcb_analysis
    from src.application.geometry_view import result_view
    from src.brd_input import brd_signature
    board, editor = native_fixture(tmp_path)
    external = tmp_path / "external"
    external.mkdir()
    for suffix, role in (("gtl", "Copper,L1,Top"), ("gbl", "Copper,L2,Bot")):
        (external / ("board." + suffix)).write_text(region(rectangle(1, 1, 9, 9), role))
    req = PCBAnalysisRequest(str(board), dict(_brd_signature=brd_signature(board), layer_count=2, copper_um=35),
        extract_native=False, gerber_dir=str(external), editor_path=str(editor), output_dir=str(tmp_path / "out"))
    with patch("src.gerber_export.export_brd_gerbers", side_effect=fake_gerber), patch("src.manufacturing_export._run", side_effect=fake_run), \
            patch("src.manufacturing_export.discover_odb_exporter", return_value=""):
        r = run_pcb_analysis(req)
    extra = r["external_gerber_result"]
    assert extra["gerber_folder"] == str(external.resolve())
    assert all(i.get("source") == "Gerber" or i.get("source") == "统一检查状态" for i in extra["items"])
    native_id, external_id = r["primary_gerber_source_id"], extra["primary_gerber_source_id"]
    assert native_id != external_id
    r["problem_locations"] = [dict(item="NATIVE", x_mm=1, y_mm=1, source_id=native_id, coordinate_frame_id=native_id),
        dict(item="EXTERNAL", x_mm=8, y_mm=8, source_id=external_id, coordinate_frame_id=external_id),
        dict(item="UNKNOWN", x_mm=5, y_mm=5)]
    for sid, label in ((native_id, "NATIVE"), (external_id, "EXTERNAL")):
        view = result_view(r, "gerber", source_id=sid)
        assert [p["label"] for p in view["model"]["issues"]] == [label]


def test_f07_template_never_touches_preexisting_sibling(tmp_path):
    from src.application.rule_templates import save_template, template_path
    sibling = tmp_path / ".saved.json.tmp"
    sibling.write_text("USER DATA")
    save_template("assembly", tmp_path / "saved.json")
    assert sibling.read_text() == "USER DATA"
    assert (tmp_path / "saved.json").read_bytes() == template_path("assembly").read_bytes()
    assert not list(tmp_path.glob(".mpa-template-*"))


@pytest.mark.parametrize("budget,value", [("MAX_BOM_ROWS", 1), ("MAX_BOM_COLUMNS", 1), ("MAX_BOM_CELLS", 2), ("MAX_CELL_CHARS", 2), ("MAX_BOM_BYTES", 2)])
def test_f08_csv_budgets_fail_closed(tmp_path, budget, value):
    from src.adapters.bom_reader import read_bom
    p = tmp_path / "bom.csv"
    p.write_text("refdes,part_number\nR1,ABC\nR2,DEF\n")
    with patch("src.adapters.bom_reader." + budget, value), pytest.raises(ValueError, match="预算"):
        read_bom(p)


def test_f08_xlsx_zip_and_dimensions_bounded(tmp_path):
    from openpyxl import Workbook
    from src.adapters.bom_reader import read_bom
    p = tmp_path / "bom.xlsx"
    wb = Workbook()
    wb.active.append(["refdes", "part_number"])
    wb.active.append(["R1", "A"])
    wb.save(p)
    wb.close()
    for budget, value in (("MAX_BOM_ROWS", 1), ("MAX_BOM_COLUMNS", 1), ("MAX_SHEETS", 0), ("MAX_XLSX_EXPANDED", 1)):
        with patch("src.adapters.bom_reader." + budget, value), pytest.raises(ValueError, match="预算"):
            read_bom(p)


def test_f08_isolated_parser_success_timeout_and_cancel(tmp_path):
    from src.infrastructure.isolated import isolated_call
    from src.infrastructure.cancellation import CancellationToken, task_scope, TaskCancelled
    p = tmp_path / "bom.csv"
    p.write_text("refdes,part_number\nR1,A\n")
    result = isolated_call("src.adapters.bom_reader", "_read_bom", (str(p), True), force=True)
    assert len(result["rows"]) == 1
    with pytest.raises(ValueError, match="预算"):
        isolated_call("time", "sleep", (5,), timeout=.1, force=True)
    token = CancellationToken()
    timer = threading.Timer(.1, token.cancel)
    timer.start()
    try:
        with pytest.raises(TaskCancelled), task_scope(token):
            isolated_call("time", "sleep", (5,), force=True)
    finally:
        timer.join()


def test_f10_cancel_or_expiry_prevents_publication_and_rolls_back(tmp_path):
    from src.infrastructure.cancellation import CancellationToken, task_scope, TaskCancelled
    from src.infrastructure.publication import publish_files
    p = tmp_path / "source"
    p.write_bytes(b"DATA")
    for token in (CancellationToken(), CancellationToken((date.today() - timedelta(days=1)).isoformat())):
        token.cancel()
        with pytest.raises(TaskCancelled), task_scope(token):
            publish_files([(p, tmp_path / "never-published")])
        assert not (tmp_path / "never-published").exists()
    token = CancellationToken()
    def copy(source, target, length):
        target.write(source.read())
        token.cancel()
    with pytest.raises(TaskCancelled), task_scope(token):
        publish_files([(p, tmp_path / "rollback")], copier=copy)
    assert not (tmp_path / "rollback").exists()


def test_f10_owned_process_cancel_stops_its_child(tmp_path):
    from src.infrastructure.processes import run_owned
    from src.infrastructure.cancellation import CancellationToken, task_scope, TaskCancelled
    token = CancellationToken()
    timer = threading.Timer(.25, token.cancel)
    timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(TaskCancelled), task_scope(token):
            run_owned([sys.executable, "-c", "import time;time.sleep(20)"], tmp_path, 30)
    finally:
        timer.join()
    assert time.monotonic() - started < 8


def test_f09_bom_gui_paging_preserves_all_records():
    from tools.test_workbench_ui import WorkbenchUI
    case = WorkbenchUI()
    case.setUp()
    try:
        ui = case.dialog
        ui.last_result = dict(bom_analysis=dict(total=501, cad_total=501, matched=0, findings=[],
            rows=[dict(refdes=f"R{i}", part_number="A", footprint="0402", side="TOP", status="review", issues=["CAD DNP missing"])
                  for i in range(501)]))
        ui._refresh_bom_results()
        assert len(ui.bom_result_tree.get_children()) == 100
        for _ in range(5):
            ui._turn_bom_page(1)
        assert len(ui.bom_result_tree.get_children()) == 1
        assert ui.bom_result_tree.item(ui.bom_result_tree.get_children()[0], "values")[0] == "R500"
        assert len(ui.last_result["bom_analysis"]["rows"]) == 501
    finally:
        case.tearDown()


def test_f09_archive_detection_runs_off_ui_thread(tmp_path):
    from tools.test_workbench_ui import WorkbenchUI
    case = WorkbenchUI()
    case.setUp()
    ui = case.dialog
    threads = []
    p = tmp_path / "input.zip"
    p.write_bytes(b"synthetic")
    def classify(_path):
        threads.append(threading.get_ident())
        return True
    try:
        with patch("src.ui.dfm_dialog.filedialog.askopenfilename", return_value=str(p)), \
                patch("src.application.source_bundle.is_odb_source", side_effect=classify), \
                patch.object(ui, "_load_odb_source") as adopted:
            ui._import_pcb_file()
            case.wait(lambda: not ui.tasks.pending, timeout=5)
            adopted.assert_called_once_with(str(p))
        assert threads and all(t != threading.get_ident() for t in threads)
    finally:
        case.tearDown()


def test_f10_close_cancels_running_worker_before_publish(tmp_path):
    from tools.test_workbench_ui import WorkbenchUI
    from src.infrastructure.cancellation import checkpoint
    from src.infrastructure.publication import publish_files
    case = WorkbenchUI()
    case.setUp()
    ui = case.dialog
    entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
    source = tmp_path / "source"
    source.write_bytes(b"test")
    def work():
        entered.set()
        release.wait(5)
        try:
            checkpoint()
            publish_files([(source, tmp_path / "forbidden")])
        finally:
            stopped.set()
    try:
        ui.tasks.submit("cancel-example", work, lambda _: None, lambda _: None)
        assert entered.wait(3)
        ui._finish_close()
        release.set()
        assert stopped.wait(3)
        assert not (tmp_path / "forbidden").exists()
    finally:
        release.set()
        case.tearDown()


def test_f06_explicit_external_selection_never_force_reexports(tmp_path):
    from src.application.pcb_workflow import _analyze_external
    from src.application.contracts import PCBAnalysisRequest
    from tools.test_gerber_standalone import films
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic")
    external = tmp_path / "films"
    films(external)
    request = PCBAnalysisRequest(str(board), {}, gerber_dir=str(external), auto_manufacturing=False,
                                 auto_gerber=True, extract_native=False)
    with patch("src.gerber_export.export_brd_gerbers") as export:
        result = _analyze_external(request, {}, dict(board_type="rigid", capability_level="standard", factory="hongban"), None)
        export.assert_not_called()
    assert result["gerber_folder"] == str(external.resolve())


def test_examples_cover_f01_through_f10(tmp_path):
    from src.ui.audit_fix_diagnostic import check_audit_fixes
    result = check_audit_fixes(tmp_path / "evidence.json")
    assert result["valid"] and not result["real_board_tested"]
    assert {f"F{i:02d}" for i in range(1, 11)} <= set(result["cases"])


def test_f05_report_grouping_never_combines_unaligned_sources():
    from src.domain.pcb_issues import group_issues
    issues = [dict(code=s, rule="same rule", category="Gerber", severity="高", measured=.1,
                   required=.2, unit="mm", count=1, source_id=s, coordinate_frame_id=s) for s in ("A", "B")]
    groups = group_issues(issues)
    assert len(groups) == 2 and {r["source_id"] for r in groups} == {"A", "B"}


def test_f05_point_routes_to_its_source_not_another_active_view():
    from tools.test_workbench_ui import WorkbenchUI
    case = WorkbenchUI()
    case.setUp()
    ui = case.dialog
    try:
        ui.last_result = dict(geometry_sources={"B": dict(kind="odb", coordinate_frame_id="B", path="synthetic")})
        ui.layout_source_choices = {"ODB source B": "B"}
        point = dict(source_id="B", coordinate_frame_id="B", x_mm=1, y_mm=1, brd_alignment=False)
        with patch.object(ui, "_open_viewer") as view, patch.object(ui, "_start_editor") as editor:
            ui._open_problem_point(point)
            view.assert_called_once_with("odb", analysis=True)
            editor.assert_not_called()
        assert ui.layout_source_id.get() == "ODB source B"
        with patch.object(ui, "_open_viewer") as view:
            ui._open_problem_point(dict(point, coordinate_frame_id="WRONG"))
            view.assert_not_called()
    finally:
        case.tearDown()


def test_f10_cancel_after_worker_finished_prevents_success_callback():
    from tools.test_workbench_ui import WorkbenchUI
    case = WorkbenchUI()
    case.setUp()
    ui = case.dialog
    successes, failures = [], []
    try:
        ui.tasks.submit("delayed-delivery", lambda: "complete", successes.append, failures.append)
        deadline = time.monotonic() + 3
        while ui.tasks.queue.empty() and time.monotonic() < deadline:
            time.sleep(.01)
        assert not ui.tasks.queue.empty()
        ui.tasks.cancel_all()
        case.wait(lambda: not ui.tasks.pending)
        assert not successes and failures
    finally:
        case.tearDown()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job descendant lifecycle")
def test_f10_job_close_stops_exporter_descendants(tmp_path):
    from src.infrastructure.processes import run_owned
    marker = tmp_path / "descendant_must_not_publish"
    child_script = "import time,pathlib;time.sleep(1.5);pathlib.Path(" + repr(str(marker)) + ").write_text('unexpected')"
    parent_script = "import subprocess,sys;subprocess.Popen([sys.executable,'-c'," + repr(child_script) + "]);import time;time.sleep(.2)"
    code, _ = run_owned([sys.executable, "-c", parent_script], tmp_path, 10)
    assert code == 0
    time.sleep(1.7)  # bounded observation of a known synthetic child, not background-job polling
    assert not marker.exists()
