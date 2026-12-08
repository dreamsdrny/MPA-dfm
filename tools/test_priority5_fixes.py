"""P1/P2 regressions: source binding, deep Issues, sparse spans and Qt budgets."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import threading

import pytest
from shapely.geometry import Point, box

from src.application.deep_manufacturing import DeepRequest, analyze_deep_source, import_deep_source, _connectivity_inputs
from src.infrastructure.snapshots import capture_sources
from tools.test_deep_manufacturing_qt import ipc_fixture, wait


@pytest.fixture
def config_copy(tmp_path, monkeypatch):
    """Use real rules in an isolated unsigned copy; never alter production YAML."""
    import shutil
    import src.adapters.pcb_configuration as config
    original = config.configuration_root()
    target = tmp_path / "configuration"
    shutil.copytree(original, target)
    (target / "integrity_manifest.json").unlink(missing_ok=True)
    monkeypatch.setattr(config, "configuration_root", lambda: target)
    monkeypatch.setattr("src.adapters.design_configuration.configuration_root", lambda: target)
    monkeypatch.setattr("src.integrity.verify_config_if_initialized", lambda _: None)
    return target


def test_p2_deep_issue_status_and_engineering_report_preserve_warn_limit(tmp_path):
    from src.application.reports import export_report
    from openpyxl import load_workbook
    path = ipc_fixture(tmp_path / "status.xml")
    result = analyze_deep_source(import_deep_source(path, "ipc2581"), DeepRequest(str(path), "ipc2581"))["result"]
    from src.application.priority5_diagnostic import check_priority5
    assert all(check_priority5(result).values())
    issue = next(i for i in result["issues"] if i.get("field") == "net_open")
    location = next(p for p in result["problem_locations"] if p.get("finding_id") in issue["member_ids"])
    assert issue["status"] == location["status"] == "warn_limit"
    assert issue["source_id"] == location["source_id"]
    report = tmp_path / "engineering.xlsx"
    export_report("pcb", report, pcb=result, board_meta=dict(report_layout="engineering"))
    book = load_workbook(report)
    try:
        rows = [tuple(c.value for c in row) for row in book["Issue summary"]]
        matching = [row for row in rows if "网络开路" in " ".join(map(str, row))]
        assert matching and all("warn_limit" in row and "打开" not in row for row in matching)
    finally:
        book.close()


def test_p1_brd_deep_issues_merge_with_members_without_replacing_native_results(tmp_path):
    from src.application.qt_workbench import _analyze_source
    from src.application.pcb_inputs import brd_design_values
    from src.dfm_engine import analyze_design
    from src.domain.pcb_issues import make_issue, issue_locations
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic native board")
    path = ipc_fixture(tmp_path / "native-output.xml")
    deep = analyze_deep_source(import_deep_source(path, "ipc2581"), DeepRequest(str(path), "ipc2581"))
    record = dict(kind="brd", source=str(board), sources=capture_sources([board]),
                  data=dict(_import_signature="synthetic", _import_sha256="synthetic"))
    native = analyze_design(dict(layer_count=2))
    native_issue = make_issue("NATIVE-1", "原生检查", "原生范围保留", "中", "synthetic", status="warn_limit")
    native["issues"].append(native_issue)
    manifest=dict(source_unchanged=True,brd=str(board),brd_sha256=record["sources"][0]["sha256"],
                  directory=str(tmp_path),artifacts=capture_sources([path]),stages=dict(odb=dict(
                      status="exported",path=str(path),files=[str(path)],source_brd_sha256=record["sources"][0]["sha256"])))
    native.update(input_fingerprints=record["sources"], analyzed_design=dict(layer_count=2),
                  manufacturing_export=manifest)
    settings = dict(factory="hongban", board_type="rigid", level="standard", output_dir=str(tmp_path / "out"))
    with patch("src.application.pcb_inputs.brd_design_values", return_value=brd_design_values(dict(layer_count=2))), \
            patch("src.application.board_inputs.prepare_deferred_geometry", side_effect=lambda _, d: d), \
            patch("src.application.brd_pipeline.run_brd_pipeline", return_value=deepcopy(native)), \
            patch("src.application.qt_workbench.import_deep_source", return_value=import_deep_source(path, "ipc2581")), \
            patch("src.application.qt_workbench.analyze_deep_source", return_value=deepcopy(deep)), \
            patch("src.application.pcb_materials.attach_materials", side_effect=lambda payload, *a, **k: payload):
        result = _analyze_source(record, settings)["result"]
    assert native_issue in result["issues"]
    issue = next(i for i in result["issues"] if i.get("field") == "net_open")
    original = next(i for i in deep["result"]["issues"] if i.get("field") == "net_open")
    assert issue == original
    members = issue_locations(issue, result["problem_locations"], with_coordinates=False)
    assert {m["finding_id"] for m in members} == set(issue["member_ids"])
    assert all(m["coordinate_frame_id"] == issue["coordinate_frame_id"] for m in members)
    assert result["issue_summary"]["总计"] == len(result["issues"])
    assert not result["releasable"]
    from src.application.reports import export_report
    from openpyxl import load_workbook
    target = tmp_path / "brd-review.xlsx"
    export_report("pcb", target, pcb=result, board_meta=dict(report_layout="concise", report_style="delivery_v3"))
    book = load_workbook(target)
    try:
        assert any("网络开路" in " ".join(str(c.value) for c in row) for row in book["Issue summary"])
    finally:
        book.close()


@pytest.mark.parametrize("kind", ["ipc2581", "odb", "gerber"])
def test_p1_design_rules_bind_results_and_reject_stale_export(tmp_path, config_copy, kind):
    from src.application.pcb_workflow import verify_analysis_sources
    from src.application.reports import export_report
    if kind == "ipc2581":
        path = ipc_fixture(tmp_path / "bound.xml")
    elif kind == "odb":
        from tools.test_pcb_object_checks import odb_job
        path = tmp_path / "job.zip"
        odb_job(path)
    else:
        from tools.test_auto_parameters_network import x2_films
        path = tmp_path / "films"
        x2_films(path)
    result = analyze_deep_source(import_deep_source(path, kind), DeepRequest(str(path), kind))["result"]
    rule = config_copy / "internal/pcb/pcb_design_rules.yaml"
    expected = capture_sources([rule])[0]
    assert expected in result["input_fingerprints"]
    verify_analysis_sources(result)
    rule.write_bytes(rule.read_bytes() + b"\n# changed rule file\n")
    with pytest.raises(ValueError, match="变化"):
        verify_analysis_sources(result)
    report = tmp_path / "stale.xlsx"
    with pytest.raises(ValueError, match="变化"):
        export_report("pcb", report, pcb=result)
    assert not report.exists()


def test_p1_normalized_scanner_rejects_rules_changed_during_scan(tmp_path, config_copy):
    import src.adapters.normalized_manufacturing as normalized
    from src.domain.layout_checks import scan_layout_checks
    imported = import_deep_source(ipc_fixture(tmp_path / "changed.xml"), "ipc2581")
    rule = config_copy / "internal/pcb/pcb_design_rules.yaml"
    def changed(*args, **kwargs):
        result = scan_layout_checks(*args, **kwargs)
        rule.write_bytes(rule.read_bytes() + b"\n# changed during scan\n")
        return result
    with patch.object(normalized, "scan_layout_checks", side_effect=changed):
        with pytest.raises(ValueError, match="变化"):
            normalized.scan_normalized_layout(imported["data"], dict(layer_count=2), {})


def test_p1_deep_rejects_rule_change_after_normalized_scan(tmp_path, config_copy):
    path = ipc_fixture(tmp_path / "late.xml")
    rule = config_copy / "internal/pcb/pcb_design_rules.yaml"
    from src.domain.net_connectivity import check_connectivity
    def changed(*args, **kwargs):
        result = check_connectivity(*args, **kwargs)
        rule.write_bytes(rule.read_bytes() + b"\n# changed during connectivity\n")
        return result
    with patch("src.domain.net_connectivity.check_connectivity", side_effect=changed):
        with pytest.raises(ValueError, match="变化"):
            analyze_deep_source(import_deep_source(path, "ipc2581"), DeepRequest(str(path), "ipc2581"))


def test_p1_normalized_bundle_keeps_rule_fingerprint_after_attachment(tmp_path, config_copy):
    from src.adapters.normalized_manufacturing import scan_normalized_layout
    from src.adapters.gerber_analysis import attach_gerber_result
    path = ipc_fixture(tmp_path / "bundle.xml")
    bundle = scan_normalized_layout(import_deep_source(path, "ipc2581")["data"], dict(layer_count=2), {})
    rule = config_copy / "internal/pcb/pcb_design_rules.yaml"
    expected = capture_sources([rule])[0]
    assert expected in bundle["input_fingerprints"]
    attached = attach_gerber_result(dict(items=[], issues=[]), bundle, "mm")
    assert expected in attached["input_fingerprints"]


def sparse_layout():
    copper = box(-1, -1, 1, 1)
    films = [dict(name=name, role="copper", copper_index=index, status="parsed", geometry_wkb=copper.wkb_hex,
                  records=[dict(geometry_wkb=copper.wkb_hex, polarity="P", net="GND", refdes=ref, pin="1")])
             for name, index, ref in (("TOP", 1, "R1"), ("BOTTOM", 4, "R2"))]
    return dict(films=films, copper_layer_count=4, holes=[dict(id="V1", start_layer=1, end_layer=4,
                plated=True, net="GND", geometry_wkb=Point(0, 0).buffer(.2).wkb_hex)],
                logical_nets=dict(GND=[dict(refdes="R1", pin="1"), dict(refdes="R2", pin="1")]))


def test_p2_sparse_artwork_keeps_explicit_barrel_but_not_full_coverage():
    from src.domain.net_connectivity import check_connectivity
    inputs = _connectivity_inputs(sparse_layout())
    assert inputs[2][0]["layers"] == ["TOP", "BOTTOM"]
    assert inputs[2][0]["missing_span_layers"] == 2
    result = check_connectivity(*inputs, declarations=dict(logical_complete=True, geometry_complete=True,
                               barrels_complete=True, net_ties_complete=True))
    assert not any(f["check_key"] == "net_open" for f in result["findings"])
    assert not result["complete"] and any("跨度缺少铜层图形" in g for g in result["gaps"])


@pytest.mark.parametrize("start,end,plated", [(0,4,True),(1,5,True),(4,1,True),(True,4,True),(1,4,None),(1,4,False)])
def test_p2_invalid_or_unplated_span_never_guesses_connection(start, end, plated):
    from src.domain.net_connectivity import check_connectivity
    layout = sparse_layout()
    layout["holes"][0].update(start_layer=start, end_layer=end, plated=plated)
    result = check_connectivity(*_connectivity_inputs(layout))
    assert any(f["check_key"] == "net_open" for f in result["findings"])
    assert not result["complete"]


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_p2_qt_configured_worker_and_pending_limit_is_enforced(app):
    from src.ui.qt_tasks import QtTasks
    tasks = QtTasks(max_workers=1, max_pending=2)
    started = threading.Event()
    release = threading.Event()
    seen = []
    def work(_):
        seen.append("started")
        started.set()
        assert release.wait(5)
        return 1
    errors = []
    try:
        assert tasks.pool.maxThreadCount() == 1 and tasks.max_pending == 2
        assert tasks.submit("first", work, lambda _: None, errors.append)
        assert started.wait(2)
        assert tasks.submit("queued", work, lambda _: None, errors.append)
        assert not tasks.submit("over-limit", work, lambda _: None, errors.append)
        assert not tasks.submit("first", work, lambda _: None, errors.append)
        assert seen == ["started"]
        release.set()
        wait(app, lambda: not tasks.pending)
        assert len(seen) == 2 and not errors
    finally:
        release.set()
        tasks.pool.waitForDone(5000)


def test_p2_workbench_and_network_use_startup_limits(app, tmp_path):
    from src.adapters.configuration import RuntimeConfig
    from src.ui.qt_workbench import QtWorkbench, NetworkDialog
    context = SimpleNamespace(config=RuntimeConfig(max_workers=1, max_pending=2),
                              deployment=dict(license=dict(starts="2026-01-01", expires="2099-01-01")))
    window = QtWorkbench(context)
    network = NetworkDialog(dict(nets=[]), window)
    try:
        for tasks in (window.tasks, network.tasks):
            assert tasks.pool.maxThreadCount() == 1 and tasks.max_pending == 2
    finally:
        network.close()
        window.close()
        app.processEvents()


@pytest.mark.parametrize("limits", [dict(max_workers=0), dict(max_workers=True), dict(max_workers=33),
                                     dict(max_pending=0), dict(max_pending=True), dict(max_pending=1025)])
def test_p2_invalid_qt_limits_rejected(app, limits):
    from src.ui.qt_tasks import QtTasks
    with pytest.raises(ValueError):
        QtTasks(**limits)
