"""Automatic analysis -> display snapshots and explicit network identities."""
from copy import deepcopy
from unittest.mock import patch

import pytest

from src.application.parameter_snapshot import build_parameter_snapshot
from src.application.gerber_analysis import GerberAnalysisRequest, import_gerber, run_gerber_analysis
from src.application.source_bundle import import_odb, run_independent
from src.adapters.net_inventory import native_inventory
from tools.test_pcb_object_checks import odb_job


def x2_films(folder, *, attributes=True, region=False):
    folder.mkdir()
    header = "%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,Copper,L1,Top*%\n%ADD10C,0.12*%\nD10*\n"
    net = "%TO.N,GND*%\n" if attributes else ""
    content = "X1000000Y2000000D02*\nX4000000Y2000000D01*\n"
    if region:
        content = "G36*\nX1000000Y1000000D02*\nX3000000Y1000000D01*\nX3000000Y3000000D01*\nX1000000Y3000000D01*\nX1000000Y1000000D01*\nG37*\n"
    (folder / "top.gtl").write_text(header + net + content + "M02*\n", encoding="utf-8")


def test_projection_retains_zero_unknown_and_never_uses_capability_as_value():
    source = dict(analyzed_design=dict(layer_count=2), items=[dict(field="min_spacing", capability=.1)],
                  manufacturing_measurements=[dict(check_key="silkscreen_clearance", measured=0, source="film", layer="top")])
    before = deepcopy(source)
    snapshot = build_parameter_snapshot(source)
    assert snapshot["fields"]["layer_count"]["value"] == 2
    assert snapshot["fields"]["min_spacing"]["value"] is None
    assert snapshot["fields"]["silkscreen_clearance"]["value"] == 0
    assert snapshot["fields"]["silkscreen_clearance"]["complete"] is False
    assert snapshot["special"]["panelized"]["value"] is None
    assert source == before


@pytest.mark.parametrize("region", [False, True])
def test_real_x2_parser_and_full_analysis_populate_network_snapshot(tmp_path, region):
    folder = tmp_path / "films"
    x2_films(folder, region=region)
    info = import_gerber(folder)
    result = run_gerber_analysis(GerberAnalysisRequest(str(folder), tuple(info["input_fingerprints"])))
    inv = result["net_inventory"]
    assert inv["net_count"] == 1 and inv["nets"][0]["name"] == "GND"
    assert inv["nets"][0]["bbox"]["w_mm"] > 1
    assert inv["nets"][0]["pins"] == 0 and inv["nets"][0]["vias"] == 0
    assert result["parameter_snapshot"]["fields"]["layer_count"]["value"] == 1
    if not region:
        assert result["parameter_snapshot"]["fields"]["min_line_width"]["value"] == pytest.approx(.12)


def test_plain_gerber_never_fabricates_networks(tmp_path):
    folder = tmp_path / "films"
    x2_films(folder, attributes=False)
    info = import_gerber(folder)
    result = run_gerber_analysis(GerberAnalysisRequest(str(folder), tuple(info["input_fingerprints"])))
    assert result["net_inventory"]["nets"] == []
    assert "不含网络名" in result["net_inventory"]["warnings"][0]


def test_odb_analysis_automatically_exposes_eda_networks_and_coordinates(tmp_path):
    path = tmp_path / "job.zip"
    odb_job(path)
    info = import_odb(path)
    result = run_independent(GerberAnalysisRequest(str(path), tuple(info["input_fingerprints"])), kind="odb")
    assert {n["name"] for n in result["net_inventory"]["nets"]} == {"GND", "VCC"}
    assert result["net_inventory"]["geometry_net_count"] == 2
    assert result["parameter_snapshot"]["fields"]["layer_count"]["value"] == 2


def test_native_networks_use_this_run_objects_not_nearby_csv(tmp_path):
    (tmp_path / "evan_pads.csv").write_text("STALE_NET")
    payload = dict(objects=dict(pins=[dict(net="BRD_GND", refdes="R1", pin="1", x_mm=-2, y_mm=0)],
        traces=[dict(net="BRD_GND", layer="TOP", width_mm=.1, points=[[-2, 0], [3, 0]])]))
    inv = native_inventory(payload)
    assert [n["name"] for n in inv["nets"]] == ["BRD_GND"]
    assert inv["nets"][0]["bbox"]["w_mm"] == 5
    assert inv["nets"][0]["trace_length_mm"] == 5


def test_rerun_missing_native_scalar_clears_previous_extraction():
    from src.application.brd_extraction import enrich_design
    design = dict(comp_count=5, _sources=dict(comp_count=dict(source="BRD extracta comp_count")))
    result = enrich_design(design, dict(status="unavailable", directory="new-run", updates={}))
    assert "comp_count" not in result
    assert "comp_count" not in result["_sources"]


def test_auto_diagnostic_requires_license_before_any_gui(tmp_path):
    from evan_dfm import main
    from src.integrity import IntegrityError
    with patch("src.bootstrap.prepare_startup", side_effect=IntegrityError("expired")), patch("evan_dfm.tk.Tk") as gui:
        assert main(["--check-auto-parameters", str(tmp_path / "check.json")]) == 1
    gui.assert_not_called()


@pytest.fixture
def root():
    import tkinter as tk
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    window.withdraw()
    yield window
    try:
        window.destroy()
    except tk.TclError:
        # Standalone DFM owns and destroys the root at close.
        return


def test_all_form_rows_visible_and_backfill_never_changes_analysis_input(root):
    from src.ui.dfm_params import ParamPanel
    panel = ParamPanel(root, lambda: None, lambda: None, unified=True)
    panel._set("layer_count", 2)
    panel.set_origin("layer_count", "brd")
    panel._render_fields()
    before = panel.read_design()
    snapshot = build_parameter_snapshot(dict(analyzed_design=before,
        manufacturing_measurements=[dict(check_key="solder_mask_bridge", measured=0, source="X2", layer="top")]))
    panel.apply_analysis_snapshot(snapshot)
    assert all(panel._visible(key) for key in panel.entries)
    assert panel.display_entries["solder_mask_bridge"].get() == "0"
    assert panel.display_entries["resin_plug_depth_percent"].get() == "未获取"
    assert panel.read_design() == before
    assert panel.flag_displays["panelized"].get() == "未获取"
    panel.clear_observations()
    assert panel.display_entries["solder_mask_bridge"].get() == "未获取"
    panel.destroy()


def test_network_window_has_no_import_or_skill_actions_and_updates_in_place(root):
    from src.ui.net_locate_dialog import NetLocateDialog
    inv = native_inventory(dict(objects=dict(pins=[dict(net="GND", x_mm=0, y_mm=0)])))
    dialog = NetLocateDialog(root, inventory=inv)
    def texts(widget):
        found = []
        try:
            found.append(str(widget.cget("text")))
        except Exception:
            pass
        return found + [v for child in widget.winfo_children() for v in texts(child)]
    assert "导入坐标文件" not in texts(dialog.win)
    assert "生成 SKILL 脚本" not in texts(dialog.win)
    assert list(dialog.tree.get_children()) == ["GND"]
    dialog.accept_inventory(None)
    assert not dialog.tree.get_children()
    dialog.accept_inventory(inv)
    assert list(dialog.tree.get_children()) == ["GND"]
    dialog._close()


def test_brd_pipeline_to_gui_snapshot_keeps_revision_and_input_consistent(tmp_path, root):
    # Real BRD workflow and UI completion; native exporters simulated only.
    from src.application.brd_pipeline import run_brd_pipeline
    from src.application.contracts import PCBAnalysisRequest
    from src.brd_input import content_sha256, brd_signature
    from tools.test_manufacturing_pipeline import native_fixture, fake_run, fake_gerber
    board, editor = native_fixture(tmp_path)
    extraction_dir = tmp_path / "extract"
    extraction_dir.mkdir()
    native = dict(status="partial", source_brd_sha256=content_sha256(board), components_complete=True,
        components=[], directory=str(extraction_dir), warnings=[], unit="mm", updates=dict(layer_count=2, comp_count=0),
        objects=dict(pins=[dict(net="AUTO_NET", x_mm=1, y_mm=2)]))
    request = PCBAnalysisRequest(str(board), dict(_brd_sha256=content_sha256(board), _brd_signature=brd_signature(board)),
        native_data=native, output_dir=str(tmp_path / "out"), editor_path=str(editor),
        odb_exporter=str(tmp_path / "brd2odb.exe"), allow_partial_sources=True)
    with patch("src.gerber_export.export_brd_gerbers", side_effect=fake_gerber), patch("src.manufacturing_export._run", side_effect=fake_run):
        result = run_brd_pipeline(request)
    assert result["parameter_snapshot"]["fields"]["layer_count"]["value"] == 2
    assert "AUTO_NET" in {n["name"] for n in result["net_inventory"]["nets"]}
    from src.ui.dfm_dialog import DFMDialog
    with patch("src.ui.prefs.load_prefs", return_value={}), patch("src.ui.prefs.save_prefs"):
        dialog = DFMDialog(root, standalone=True, auto_process_brd=False)
        revision = dialog._input_revision
        dialog._apply_analysis_snapshot(result)
        assert dialog._input_revision == revision
        assert dialog.params.display_entries["layer_count"].get() == "2"
        dialog._finish_close()
