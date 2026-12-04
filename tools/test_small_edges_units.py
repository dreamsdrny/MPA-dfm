"""Small adapter/facade edges that do not need real CAD or customer files.

Every external writer is replaced, so the assertions cover the delegation and
error contract rather than document rendering.
"""
import json
import zipfile
from pathlib import Path

import pytest

from src.adapters import cad, reports, readers
from src.adapters.design_snapshot import load_design_snapshot
from src.application import cad_tools
from src.infrastructure import preferences
from src.infrastructure.resources import InputBudgetExceeded


def test_preferences_ignores_unlink_failure(tmp_path, monkeypatch):
    temporary = tmp_path / ".prefs-left.tmp"
    temporary.write_text("x", encoding="utf-8")

    class FakeTemp:
        name = str(temporary)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def write(self, text):
            return len(text)

    monkeypatch.setattr(preferences, "prefs_path", lambda: str(tmp_path / "ui_state.json"))
    monkeypatch.setattr(preferences.tempfile, "NamedTemporaryFile", lambda **kwargs: FakeTemp())
    monkeypatch.setattr(preferences.os, "replace",
                        lambda *args: (_ for _ in ()).throw(OSError("locked")))
    monkeypatch.setattr(preferences.os.path, "exists", lambda path: True)
    monkeypatch.setattr(preferences.os, "unlink",
                        lambda path: (_ for _ in ()).throw(OSError("still locked")))
    preferences.save_prefs({"a": 1})  # both failures are swallowed


def test_cad_export_manufacturing_delegates(monkeypatch):
    seen = {}
    monkeypatch.setattr("src.manufacturing_export.export_brd_manufacturing",
                        lambda path, **options: seen.update(path=path, options=options) or "ok")
    assert cad.export_manufacturing("board.brd", copper=35) == "ok"
    assert seen == {"path": "board.brd", "options": {"copper": 35}}


def test_cad_tools_discover_and_write_bundle(monkeypatch):
    monkeypatch.setattr("src.manufacturing_export.discover_odb_exporter",
                        lambda configured, editor: (configured, editor))
    assert cad_tools.discover_odb_exporter("a", "b") == ("a", "b")

    monkeypatch.setattr("src.allegro_skill.write_bundle", lambda folder: {"folder": folder})
    assert cad_tools.write_bundle("out") == {"folder": "out"}


def test_cad_tools_export_verifies_unchanged_sources(monkeypatch):
    verified = []
    monkeypatch.setattr("src.infrastructure.snapshots.capture_sources", lambda paths: [("fp", paths)])
    monkeypatch.setattr("src.infrastructure.snapshots.verify_sources", lambda sources: verified.append(sources))
    monkeypatch.setattr("src.gerber_export.export_brd_gerbers",
                        lambda path, output, editor: (path, output, editor))
    assert cad_tools.export_brd_gerbers("board.brd", "out", "editor") == ("board.brd", "out", "editor")
    assert verified == [[("fp", ["board.brd"])]]

    monkeypatch.setattr("src.gerber_export.export_brd_gerbers", lambda *args: "done")
    monkeypatch.setattr("src.infrastructure.snapshots.verify_sources",
                        lambda sources: (_ for _ in ()).throw(RuntimeError("changed")))
    with pytest.raises(RuntimeError, match="changed"):
        cad_tools.export_brd_gerbers("board.brd", "out", "editor")


def test_adapter_report_facades_delegate(monkeypatch):
    calls = []
    monkeypatch.setattr("src.adapters.workbench_report.export_report",
                        lambda kind, path, **data: calls.append(("workbench", kind, path, data)) or "w")
    assert reports.export_workbench("pcb", "a.xlsx", pcb={}) == "w"
    assert calls[-1][0] == "workbench"

    monkeypatch.setattr("src.brd_analysis.write_reports",
                        lambda bundle, out, base_name="", formats=None: calls.append(("brd", base_name)) or "b")
    assert reports.export_brd({}, "out", "base") == "b"
    assert calls[-1] == ("brd", "base")

    monkeypatch.setattr("src.adapters.coordination_report.export_coordination",
                        lambda project, path: calls.append(("coord", path)) or "c")
    assert reports.export_manufacturing({}, "report.xlsx") == "c"

    monkeypatch.setattr("src.adapters.coordination_report.write_coordination_preview",
                        lambda project, path, refdes: calls.append(("preview", refdes)) or "p")
    assert reports.preview_manufacturing({}, "preview.html", "U1") == "p"
    assert calls[-1] == ("preview", "U1")


def test_reader_facades_delegate(monkeypatch):
    monkeypatch.setattr("src.adapters.brd_reader.extract_brd_design",
                        lambda path, **kwargs: {"path": path, "kwargs": kwargs})
    assert readers.read_brd_design("board.brd") == {"path": "board.brd", "kwargs": {}}
    assert readers.read_brd_import("board.brd") == {"path": "board.brd",
                                                    "kwargs": {"include_geometry": False}}

    monkeypatch.setattr("src.adapters.checklist_reader.read_template", lambda path: ("template", path))
    assert readers.read_checklist_template("c.xlsx") == ("template", "c.xlsx")

    monkeypatch.setattr("src.adapters.smt_configuration.load_smt_profile", lambda path: ("smt", path))
    assert readers.read_smt_profile("smt.yaml") == ("smt", "smt.yaml")


def test_read_input_routes_each_kind(monkeypatch):
    monkeypatch.setattr(readers, "read_brd_design", lambda path: ("brd", path))
    monkeypatch.setattr(readers, "read_checklist_template", lambda path: ("excel", path))
    monkeypatch.setattr("src.design_inputs.bom.read_bom", lambda path: ("bom", path))
    monkeypatch.setattr("src.design_inputs.gerber_package.parse_gerber_package", lambda path: ("gerber", path))
    monkeypatch.setattr("src.design_inputs.odb.parse_odb", lambda path: ("odb", path))
    assert readers.read_input("x", "brd") == ("brd", "x")
    assert readers.read_input("x", "bom") == ("bom", "x")
    assert readers.read_input("x", "gerber") == ("gerber", "x")
    assert readers.read_input("x", "odb") == ("odb", "x")
    assert readers.read_input("x", "excel") == ("excel", "x")
    with pytest.raises(ValueError):
        readers.read_input("x", "dwg")


def write_zip(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)


def test_load_design_snapshot_returns_none_for_missing_or_plain_files(tmp_path):
    assert load_design_snapshot(str(tmp_path / "missing.brd")) is None
    plain = tmp_path / "plain.brd"
    plain.write_bytes(b"not a zip")
    assert load_design_snapshot(str(plain)) is None


def test_load_design_snapshot_reads_design_json(tmp_path):
    path = tmp_path / "board.brd"
    doc = {"design": {"layers": 8}}
    write_zip(path, {"nested/design.json": json.dumps(doc)})
    assert load_design_snapshot(str(path)) == doc


def test_load_design_snapshot_prefers_json_fallback_and_rejects_arrays(tmp_path):
    path = tmp_path / "array.brd"
    write_zip(path, {"first.bin": "x", "other.json": "[1, 2]"})
    assert load_design_snapshot(str(path)) is None


def test_load_design_snapshot_rejects_empty_and_corrupt_archives(tmp_path):
    empty = tmp_path / "empty.brd"
    write_zip(empty, {})
    assert load_design_snapshot(str(empty)) is None

    corrupt = tmp_path / "corrupt.brd"
    corrupt.write_bytes(b"PK\x03\x04broken")
    assert load_design_snapshot(str(corrupt)) is None


def test_load_design_snapshot_enforces_uncompressed_budget(tmp_path):
    path = tmp_path / "big.brd"
    write_zip(path, {"design.json": "x" * 32})
    with pytest.raises(InputBudgetExceeded):
        from src.adapters.design_snapshot import _decode_snapshot
        _decode_snapshot(path.read_bytes(), entry_limit=4)
