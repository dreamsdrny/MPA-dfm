"""Application-layer wrappers, synthetic fixtures and legacy facades.

Every module here is either a thin adapter around a real service or a
synthetic acceptance fixture.  The tests use small real inputs (a one-part
`.brd` archive, an empty store, temporary Gerber job) instead of mocking the
parsers, because the wrapper's only job is to keep provenance honest: capture
source fingerprints before the work and refuse to export afterwards if the
inputs changed.
"""
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.application import component_stats as component_app
from src.application import impedance as impedance_app
from src.application import store as store_app
from src.application.auto_parameters_fixture import prepare_automatic_fixture
from src.application.gerber_diagnostic import check_packaged_gerber
from src.application.native_board_view import native_board_model
from src.application.pcb_routes_fixture import create_pcb_routes_fixture
from src.infrastructure.ui_log import append, initialize
from src.pcb_geometry_checks import supplemental_checks
from src.smt_object_checks import check_extended_objects


# ------------------------------------------------------------ component stats
def _part_archive(folder, refs=("R1", "C1", "U1")):
    path = Path(folder) / "PART.brd"
    part = ('<?xml version="1.0"?><root>'
            + "".join(f'<o N="{ref}"/>' for ref in refs) + "</root>")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Header.xml", '<?xml version="1.0"?><root version="17.4"/>')
        archive.writestr("objects/Design.xml", '<?xml version="1.0"?><root><o N="PART"/></root>')
        archive.writestr("objects/Part.xml", part)
    return path


def test_component_load_captures_fingerprints_and_delegates_find(tmp_path):
    board = _part_archive(tmp_path)
    inv = component_app.load_component_inventory(str(board))
    assert inv["ok"] is True
    assert inv["stats"]["total"] == 3
    assert inv["input_fingerprints"][0]["path"] == str(board.resolve())
    assert [row["refdes"] for row in component_app.find_components(inv, "R*")] == ["R1"]


def test_component_export_refuses_when_source_changed(tmp_path):
    board = _part_archive(tmp_path)
    inv = component_app.load_component_inventory(str(board))
    out = tmp_path / "parts.csv"
    wrote = component_app.export_component_csv(inv, str(out))
    assert Path(wrote).exists() and Path(wrote).read_text(encoding="utf-8-sig")

    _part_archive(tmp_path, refs=("R1", "C1", "U1", "R2"))
    with pytest.raises(ValueError, match="已变化"):
        component_app.export_component_excel(inv, str(tmp_path / "parts.xlsx"))


def test_component_excel_export_writes_workbook(tmp_path):
    inv = component_app.load_component_inventory(str(_part_archive(tmp_path)))
    out = tmp_path / "parts.xlsx"
    wrote = component_app.export_component_excel(inv, str(out))
    import openpyxl
    workbook = openpyxl.load_workbook(wrote)
    try:
        assert workbook.sheetnames[:3] == ["汇总", "分类", "明细"]
    finally:
        workbook.close()


# -------------------------------------------------------------------- store
def test_store_paths_and_summary_lines(tmp_path):
    paths = store_app.store_paths(root=str(tmp_path))
    assert paths["root"] == str(tmp_path)
    assert set(paths) >= {"brd", "bom", "out"}
    bundle = {"dirs": {"brd": "B", "bom": "M"},
              "stats": {"brd_count": 1, "bom_count": 2, "pair_count": 1,
                        "pass": 1, "warn": 0, "fail": 0},
              "verdict_label": "通过"}
    lines = store_app.summary_lines(bundle)
    assert lines[0].startswith("资料库: B (1 个 BRD)")
    assert "配对: 1 对" in lines[1]


def test_store_run_check_empty_library_stays_unavailable(tmp_path):
    brd = tmp_path / "brd"
    bom = tmp_path / "bom"
    brd.mkdir()
    bom.mkdir()
    bundle = store_app.run_check(brd_dir=str(brd), bom_dir=str(bom))
    assert bundle["stats"]["pair_count"] == 0
    assert bundle["input_fingerprints"][0]["type"] == "directory"


# ---------------------------------------------------------------- impedance
def test_impedance_facade_delegates_to_native_commands(tmp_path, monkeypatch):
    import src.impedance as impl
    import src.impedance_plugin as plugin

    monkeypatch.setattr(impl, "read_catalogue", lambda folder: {"folder": str(folder)})
    monkeypatch.setattr(impl, "read_results", lambda folder: ["result"])
    monkeypatch.setattr(plugin, "write_plugin", lambda folder: "plugin")
    monkeypatch.setattr(plugin, "write_action", lambda folder, **opts: opts)
    monkeypatch.setattr(plugin, "prepare_load_script", lambda folder: "script")
    monkeypatch.setattr(plugin, "quote_skill", lambda value: f'"{value}"')

    assert impedance_app.read_catalogue(tmp_path) == {"folder": str(tmp_path)}
    assert impedance_app.read_results(tmp_path) == ["result"]
    assert impedance_app.write_plugin(tmp_path) == "plugin"
    assert impedance_app.write_action(tmp_path, mode="x") == {"mode": "x"}
    assert impedance_app.prepare_load_script(tmp_path) == "script"
    assert impedance_app.quote_skill("a b") == '"a b"'


def test_impedance_script_and_session_helpers(tmp_path):
    script = tmp_path / "load.il"
    script.write_text('skill load("bridge.il")\n', encoding="utf-8")
    assert impedance_app.load_script_text(str(script)).startswith("skill load")

    (tmp_path / "session.json").write_text(json.dumps({"token": "tok-1"}),
                                           encoding="utf-8")
    assert impedance_app.session_token(str(tmp_path)) == "tok-1"


# --------------------------------------------------------- packaged gerber
def test_packaged_gerber_acceptance_uses_synthetic_layers_only(tmp_path):
    result = check_packaged_gerber(tmp_path / "acceptance" / "out.xlsx")
    assert result["synthetic_data"] is True
    assert result["brd_required"] is False and result["cadence_required"] is False
    assert result["layers"] == 6
    assert result["geometry_executed"] is True
    assert result["releasable"] is False           # never fabricate a full release
    assert result["issue_pages"] > 0
    assert result["coverage_sheet"] is True
    assert result["coverage_counts_match"] is True
    assert result["coverage_judged_match"] is True
    assert Path(result["report"]).exists()
    assert "Issue summary" in result["sheets"]


# --------------------------------------------------------------- fixtures
def test_pcb_routes_fixture_writes_two_route_inputs(tmp_path):
    job, bom, coordinates = create_pcb_routes_fixture(tmp_path)
    assert job.name == "SYNTHETIC_ODB_ONLY"
    assert (job / "steps" / "pcb" / "layers" / "top" / "features").exists()
    assert bom.read_text(encoding="utf-8").startswith("refdes,footprint")
    assert "TEST_R1" in coordinates.read_text(encoding="utf-8")


def test_auto_parameters_fixture_populates_all_three_routes(tmp_path):
    folder = tmp_path / "auto"
    folder.mkdir()
    result, native, odb = prepare_automatic_fixture(folder)
    assert result["net_inventory"]["nets"][0]["name"] == "AUTO_GND"
    assert result["parameter_snapshot"]["fields"]["min_line_width"]["value"] == pytest.approx(0.12)
    assert native["nets"][0]["name"] == "BRD_AUTO"
    assert odb["nets"][0]["name"] == "ODB_AUTO" and odb["has_geometry"]


# ---------------------------------------------------------- native view
def test_native_board_model_without_native_objects_is_none():
    assert native_board_model({}) is None


def test_native_board_model_maps_bounds_traces_and_outline():
    result = {
        "input_brd": "a.brd",
        "input_fingerprints": [{"path": "a.brd"}],
        "native_extraction": {"objects": {
            "bounds": [{"outline": [[0, 0], [1, 0], [1, 1], [0, 1]]}],
            "traces": [{"points": [[0, 0], [1, 1]]}],
            "board_outline": [[0, 0], [2, 0], [2, 2], [0, 2]],
        }},
    }
    model = native_board_model(result)
    roles = [layer["role"] for layer in model["layers"]]
    assert roles == ["component", "copper", "outline"]
    from src.application.source_identity import geometry_identity
    assert model["coordinate_frame_id"] == geometry_identity(result["input_brd"],"brd")
    assert model["input_fingerprints"] == [{"path": "a.brd"}]
    assert any("不等于完整最终铜" in note for note in model["notes"])


# -------------------------------------------------- facade rule bundles
def test_pcb_geometry_facade_runs_with_empty_evidence():
    coverage = []
    assert supplemental_checks(
        {}, [], None, {}, [], {}, SimpleNamespace(max_candidates=1000),
        lambda *args, **kwargs: None, [], coverage, []) is None


def test_pcb_geometry_facade_rejects_rules_changing_mid_run(monkeypatch):
    from src.adapters import object_configuration

    calls = []
    original = object_configuration.object_rules

    def changing(rules):
        calls.append(rules)
        base = original(None)
        return (base[0], base[1], base[2], base[3], f"run-{len(calls)}")

    monkeypatch.setattr(object_configuration, "object_rules", changing)
    import src.pcb_geometry_checks as facade
    with pytest.raises(ValueError, match="对象规则在分析期间变化"):
        facade.supplemental_checks(
            {}, [], None, {}, [], {"object_rules": {}}, SimpleNamespace(max_candidates=1),
            lambda *args, **kwargs: None, [], [], [])


def test_smt_object_facade_accepts_empty_evidence():
    assert check_extended_objects({}, {}, {}, "test", [], None) is None


# ------------------------------------------------------------- ui log
def test_ui_log_initialize_and_append(tmp_path):
    path = tmp_path / "ui.log"
    assert initialize(path) == str(path)
    assert path.read_text(encoding="utf-8") == ""
    append(path, "hello", "warn")
    append(path, "plain")
    append(None, "ignored")
    text = path.read_text(encoding="utf-8")
    assert text == "[warn] hello\n[info] plain\n"


def test_ui_log_swallows_os_errors(tmp_path):
    assert initialize(tmp_path / "missing" / "x.log") is None
    append(tmp_path / "missing" / "x.log", "text")   # must not raise
    assert not (tmp_path / "missing" / "x.log").exists()


# --------------------------------------------------------- legacy aliases
def test_legacy_facades_forward_to_new_locations():
    import src.brd_analysis.cat_assembly  # noqa: F401
    import src.brd_analysis.cat_electrical  # noqa: F401
    import src.brd_analysis.cat_manufacturing  # noqa: F401
    import src.brd_analysis.cat_mcad  # noqa: F401
    import src.brd_analysis.cat_physical  # noqa: F401
    import src.brd_analysis.cat_reports  # noqa: F401
    import src.pad_geometry as pad
    import src.ui_theme as theme
    from src.ui import fields

    assert pad.analyze is not None
    assert theme.COLORS["bg"]
    assert fields.DFM_FIELDS and fields.brd_dfm_fields
