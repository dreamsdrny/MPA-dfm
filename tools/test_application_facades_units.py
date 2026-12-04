"""Thin application facades: report use cases, net selection and preferences.

These modules mostly coordinate lower layers.  The tests assert the visible
contract (output paths, source protection, selected net, persisted JSON) with
synthetic data.  Heavy format writers are replaced by small fakes so a failure
points at the facade rather than at openpyxl/HTML rendering.
"""
import json
import os
from pathlib import Path

import pytest

from src.adapters import readers
from src.application import checklist_workflow, net_locate
from src.application import reports as report_app
from src.infrastructure import preferences
from src.infrastructure.snapshots import capture_sources
from tools.make_demo_brd import write_demo


# --------------------------------------------------------------------------- report use cases
def _write_text(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("content", encoding="utf-8")
    return str(path)


def test_export_report_rejects_gerber_writes_over_source(tmp_path, monkeypatch):
    source = tmp_path / "films" / "top.gtl"
    source.parent.mkdir()
    source.write_text("%FS*%", encoding="utf-8")
    calls = []
    monkeypatch.setattr(report_app.reports, "export_workbench",
                        lambda *args, **kwargs: calls.append(args))
    fingerprint = [{"path": str(source)}]

    with pytest.raises(ValueError, match="不能覆盖"):
        report_app.export_report("pcb", str(source),
                                 pcb={"analysis_mode": "gerber_only",
                                      "input_fingerprints": fingerprint})
    with pytest.raises(ValueError, match="不能覆盖"):
        report_app.export_report("pcb", str(source.parent / "x.xlsx"),
                                 pcb={"analysis_mode": "gerber_only",
                                      "input_fingerprints": [{"path": str(source.parent)}]})
    assert calls == []


def test_export_report_rejects_stale_brd_snapshot(tmp_path, monkeypatch):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    monkeypatch.setattr("src.application.board_inputs.content_sha256",
                        lambda path: "actual")
    with pytest.raises(ValueError, match="快照不一致"):
        report_app.export_report("pcb", str(tmp_path / "r.xlsx"),
                                 pcb={"input_brd_sha256": "old"},
                                 board_meta={"brd_path": str(board)})


def test_export_report_clears_unrelated_payload(monkeypatch):
    captured = {}
    monkeypatch.setattr(report_app.reports, "export_workbench",
                        lambda kind, path, **data: captured.update(
                            kind=kind, path=path, data=data) or "ok")
    result = report_app.export_report("pcb", "out.xlsx", pcb={"a": 1},
                                      smt={"b": 2}, board_meta={"m": 1})
    assert result == "ok"
    assert captured["data"]["smt"] is None
    assert captured["data"]["pcb"] == {"a": 1}

    report_app.export_report("smt", "out.xlsx", pcb={"a": 1}, smt={"b": 2})
    assert captured["data"]["pcb"] is None
    assert captured["data"]["smt"] == {"b": 2}


def test_export_brd_report_publishes_staged_files(tmp_path, monkeypatch):
    def fake_export(bundle, temp, base_name, formats):
        return {"txt": _write_text(Path(temp) / "brd.txt")}

    monkeypatch.setattr(report_app.reports, "export_brd", fake_export)
    result = report_app.export_brd_report({"input_fingerprints": []},
                                          str(tmp_path / "out"),
                                          base_name="DEMO", formats=["txt"])
    assert Path(result["txt"]).exists()
    assert Path(result["txt"]).parent == tmp_path / "out"


def test_export_coordination_and_preview(tmp_path, monkeypatch):
    source = tmp_path / "source.txt"
    source.write_text("x", encoding="utf-8")
    project = {"sources": capture_sources([str(source)])}

    def fake_export(project, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("report", encoding="utf-8")
        return {"html": str(path)}

    monkeypatch.setattr(report_app.reports, "export_manufacturing", fake_export)
    result = report_app.export_coordination(project, str(tmp_path / "out" / "coord.html"))
    assert Path(result["html"]).exists()

    monkeypatch.setattr(report_app.reports, "preview_manufacturing",
                        lambda project, path, refdes: str(path))
    preview = report_app.preview_coordination(project, "U1")
    assert preview.endswith("preview.html")


def test_export_coordination_requires_sources(tmp_path):
    with pytest.raises(ValueError, match="缺少版本快照"):
        report_app.export_coordination({}, str(tmp_path / "out.html"))
    with pytest.raises(ValueError, match="缺少版本快照"):
        report_app.preview_coordination({})


def test_export_store_report_stages_files(tmp_path, monkeypatch):
    def fake_write(bundle, out_dir):
        return {"txt": _write_text(Path(out_dir) / "store.txt")}

    monkeypatch.setattr("src.adapters.store_report.write_report", fake_write)
    result = report_app.export_store_report({"input_fingerprints": []},
                                            str(tmp_path / "out"))
    assert Path(result["txt"]).exists()


def test_template_writers_create_real_files(tmp_path, monkeypatch):
    monkeypatch.setattr("src.pcb_geometry_data.geometry_template",
                        lambda board, directory: {"board": board, "dir": directory})
    geometry = report_app.write_geometry_template("board.brd", "films",
                                                  str(tmp_path / "geometry.json"))
    assert json.loads(Path(geometry).read_text(encoding="utf-8"))["board"] == "board.brd"

    demo = write_demo(str(tmp_path / "demo"), variants=False)
    monkeypatch.setattr("src.application.smt_workflow.evidence_template",
                        lambda board: {"board": board})
    smt = report_app.write_smt_template(demo["brd"], str(tmp_path / "smt.json"))
    assert json.loads(Path(smt).read_text(encoding="utf-8"))["board"] == demo["brd"]

    assembly = report_app.write_assembly_rule_template(str(tmp_path / "assembly.json"))
    payload = json.loads(Path(assembly).read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["assembly_rules"]["toe_max_mm"] is None

    step = tmp_path / "board.step"
    step.write_text("ISO-10303-21;", encoding="utf-8")
    monkeypatch.setattr("src.adapters.smt_evidence.sha256_file", lambda path: "hash")
    monkeypatch.setattr("src.adapters.step_reader.parse_step",
                        lambda path: {"products": ["PRODUCT"]})
    model = report_app.write_step_model_template(demo["brd"], str(step),
                                                  str(tmp_path / "step.json"))
    data = json.loads(Path(model).read_text(encoding="utf-8"))
    assert data["brd_sha256"] == "hash"
    assert data["available_step_products"] == ["PRODUCT"]


# --------------------------------------------------------------------------- net selection
def test_attach_network_inventory_prefers_geometry_and_records_alternatives():
    result = {"network_inventories": [
        {"name_source": "names-only", "net_count": 3, "has_geometry": False},
        {"name_source": "with-geometry", "net_count": 1, "has_geometry": True},
    ], "input_fingerprints": [{"path": "p"}]}
    updated = net_locate.attach_network_inventory(result)
    chosen = updated["net_inventory"]
    assert chosen["name_source"] == "with-geometry"
    assert chosen["brd_path"] == ""
    assert chosen["input_fingerprints"] == [{"path": "p"}]
    assert "存在多个独立来源" in chosen["warnings"][-1]


def test_attach_network_inventory_falls_back_to_names_then_warning():
    result = {"network_inventories": [
        {"name_source": "names-only", "net_count": 2, "has_geometry": False},
    ]}
    chosen = net_locate.attach_network_inventory(result)["net_inventory"]
    assert chosen["name_source"] == "names-only"

    empty = net_locate.attach_network_inventory({"network_inventories": []})["net_inventory"]
    assert empty["ok"] is False
    assert "未含可识别的网络名" in empty["warnings"][0]


def test_attach_network_inventory_adds_native_candidate(tmp_path):
    demo = write_demo(str(tmp_path / "demo"), variants=False)
    result = {"native_extraction": {"objects": {
        "pins": [{"net": "GND", "x_mm": 1, "y_mm": 2, "refdes": "U1", "pin": "1"}]}},
        "network_inventories": []}
    chosen = net_locate.attach_network_inventory(result, brd_path=demo["brd"])["net_inventory"]
    assert chosen["brd_path"] == demo["brd"]
    assert chosen["alternatives"]


def test_native_inventory_collects_pins_vias_and_traces():
    from src.adapters.net_inventory import native_inventory

    payload = {"objects": {
        "pins": [{"net": "GND", "x_mm": 1, "y_mm": 2, "refdes": "U1", "pin": "1"},
                 {"net": "", "x_mm": 9, "y_mm": 9}],
        "vias": [{"net": "VCC", "x_mm": 3, "y_mm": 4}],
        "traces": [{"net": "GND", "points": [[0, 0], [1, 1], [2, 2]],
                    "width_mm": 0.2, "layer": "TOP"}],
    }}
    result = native_inventory(payload)
    assert result["net_count"] >= 2
    kinds = {item["kind"] for net in result["nets"] for item in net["items"]}
    assert {"PIN", "VIA", "TRACE"} <= kinds
    assert any("不等于完整跨层连通性" in warning for warning in result["warnings"])


def test_native_inventory_warns_when_no_attributed_items():
    from src.adapters.net_inventory import native_inventory

    result = native_inventory({"objects": {"pins": [{"net": ""}]}})
    assert any("未取得带网络的原生坐标" in warning for warning in result["warnings"])


def test_net_locate_facade_wrappers(tmp_path):
    loaded = net_locate.load_net_inventory("", ())
    assert loaded["ok"] is False and loaded["input_fingerprints"] == []

    nets = [{"name": "GND", "has_geometry": True, "pair": ""},
            {"name": "VCC", "has_geometry": False, "pair": "P"}]
    inventory = {"nets": nets}
    assert [net["name"] for net in net_locate.find_nets(inventory, "gn")]
    assert net_locate.find_nets(inventory, "*C", diff_only=True) == [nets[1]]
    assert net_locate.find_nets(inventory, "", only_geometry=True) == [nets[0]]

    net = {"name": "GND", "items": [
        {"kind": "TRACE", "layer": "TOP", "x1_mm": 0, "y1_mm": 0,
         "x2_mm": 1, "y2_mm": 1, "width_mm": 0.2},
        {"kind": "PIN", "refdes": "U1", "pin": "1", "x_mm": 1, "y_mm": 1},
    ]}
    target = tmp_path / "net.csv"
    assert net_locate.export_net_csv(net, str(target)) == str(target)
    assert target.exists() and "GND" in target.read_text(encoding="utf-8-sig")
    with pytest.raises(ValueError, match="没有选中"):
        net_locate.export_net_csv({}, str(tmp_path / "empty.csv"))

    traces = tmp_path / "evan_traces.csv"
    traces.write_text("UNITS,millimeters,3,1000\n"
                      "KIND,LAYER,WIDTH_UU,X1_UU,Y1_UU,X2_UU,Y2_UU,NET\n"
                      "TRACE,TOP,0.2,0,0,3,4,GND\n", encoding="utf-8")
    parsed = net_locate.parse_traces_csv(str(traces))
    assert parsed["ok"] is True and parsed["items"][0]["length_mm"] == 5.0
    assert net_locate.parse_traces_csv(str(tmp_path / "missing.csv"))["ok"] is False


# --------------------------------------------------------------------------- adapters/readers.py
def test_readers_dispatch_and_import_mode(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("src.adapters.brd_reader.extract_brd_design",
                        lambda path, include_geometry=True: calls.append(
                            (path, include_geometry)) or {"path": path})
    assert readers.read_brd_design("a.brd") == {"path": "a.brd"}
    assert readers.read_brd_import("a.brd") == {"path": "a.brd"}
    assert calls[-1] == ("a.brd", False)

    monkeypatch.setattr(readers, "read_checklist_template", lambda path: {"template": path})
    monkeypatch.setattr("src.adapters.smt_configuration.load_smt_profile",
                        lambda path: {"smt": path})
    monkeypatch.setattr("src.design_inputs.bom.read_bom", lambda path: {"bom": path})
    monkeypatch.setattr("src.design_inputs.gerber_package.parse_gerber_package",
                        lambda path: {"gerber": path})
    monkeypatch.setattr("src.design_inputs.odb.parse_odb", lambda path: {"odb": path})

    assert readers.read_checklist_template("c.xlsx") == {"template": "c.xlsx"}
    assert readers.read_smt_profile("s.json") == {"smt": "s.json"}
    assert readers.read_input("x", "bom") == {"bom": "x"}
    assert readers.read_input("x", "gerber") == {"gerber": "x"}
    assert readers.read_input("x", "odb") == {"odb": "x"}
    assert readers.read_input("x", "excel") == {"template": "x"}
    assert readers.read_input("x", "brd") == {"path": "x"}
    with pytest.raises(ValueError, match="未注册的输入格式"):
        readers.read_input("x", "step")


# --------------------------------------------------------------------------- preferences.py
def test_preferences_roundtrip_and_corrupt_file(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    path = Path(preferences.prefs_path())
    assert path.parent.name == "Evan_BRD"

    preferences.save_prefs({"brd": "a.brd", "recent": ["x"]})
    assert preferences.load_prefs() == {"brd": "a.brd", "recent": ["x"]}

    path.write_text("[1, 2]", encoding="utf-8")
    assert preferences.load_prefs() == {}
    path.write_text("{not json", encoding="utf-8")
    assert preferences.load_prefs() == {}
    path.write_text("\ufeff{\"brd\": \"bom\"}", encoding="utf-8")
    assert preferences.load_prefs() == {"brd": "bom"}


def test_preferences_save_swallows_errors(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(blocker))
    preferences.save_prefs({"a": 1})  # parent is a file: OSError is swallowed

    monkeypatch.setattr(preferences, "prefs_path", lambda: str(tmp_path / "bad.json"))
    preferences.save_prefs({"a": object()})  # TypeError is swallowed
    assert not (tmp_path / "bad.json").exists()


def test_preferences_path_falls_back_to_home(monkeypatch):
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(preferences.os.path, "expanduser", lambda value: "HOME")
    assert preferences.prefs_path() == os.path.join("HOME", "Evan_BRD", "ui_state.json")


# --------------------------------------------------------------------------- checklist workflow
def test_checklist_workflow_reads_real_brd_and_logs(tmp_path):
    demo = write_demo(str(tmp_path / "demo"), variants=False)
    nets = tmp_path / "nets.json"
    nets.write_text(json.dumps(["GND", "VCC", "CLK"]), encoding="utf-8")
    logs = []
    result = checklist_workflow.run(
        brd_path=demo["brd"], nets_path=str(nets),
        output_dir=str(tmp_path / "out"), copper_um="35",
        log=lambda text, tag=None: logs.append((text, tag)))
    assert result["board_info"]["net_count"] == 3
    assert result["files"]["filled"] and Path(result["files"]["filled"]).exists()
    assert logs and logs[0][1] == "info"
    assert any("网络 3" in text for text, _ in logs)
    assert result["design"]["board_type"] == "rigid"


def test_checklist_workflow_error_paths(monkeypatch):
    with pytest.raises(RuntimeError):
        checklist_workflow._read_board(brd_path="missing.brd", nets_path="", demo=False)
    assert checklist_workflow._read_design("missing.brd") == ({}, {})


def test_checklist_workflow_extra_facts_branches():
    facts = checklist_workflow._design_extra_facts({
        "spacing_csets": {
            "DEFAULT": {"LINE_TO_LINE_SPACING": 0.2, "TRACE_SPACING": 1},
            "3W_CLOCK": {"LINE_TO_LINE_SPACING": 0.15},
            "IGNORED": "not-a-dict",
        },
        "via_padstacks": ["a", "b"],
        "impedance": {"target": 50},
        "part_count": 5,
        "hole_count": 6,
        "drill_spans": [1, 2],
    })
    assert facts["spacing_rule_count"] == 2
    assert facts["spacing_rule_min"] == 0.15
    assert facts["has_3w_rule"] == 1
    assert facts["spacing_3w"] == 0.15
    assert facts["impedance_rule_count"] == 1
    assert facts["via_padstack_count"] == 2
    assert (facts["part_count"], facts["hole_count"], facts["drill_span_count"]) == (5, 6, 2)
    assert checklist_workflow._design_extra_facts({}) == {}
