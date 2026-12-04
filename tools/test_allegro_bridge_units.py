"""Allegro editor discovery, cross-probe mailbox and export validation.

No real Cadence installation is required.  The editor process is faked so the
tests verify arguments and read-only intent without launching CAD.
"""
import os
from pathlib import Path

import pytest

from src.adapters import allegro_bridge
from src.adapters.allegro_bridge import (
    AllegroSession,
    arrange_editor,
    discover_editor,
    point_mm,
)


def make_editor(folder, name="allegro.exe"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"")
    return path


def test_discover_editor_prefers_valid_configured_path(tmp_path):
    editor = make_editor(tmp_path / "Cadence")
    assert discover_editor(str(editor)) == str(editor.resolve())


def test_discover_editor_ignores_bad_configured_path(tmp_path, monkeypatch):
    other = make_editor(tmp_path / "path")
    monkeypatch.setattr(allegro_bridge.shutil, "which",
                        lambda name: str(other) if name == "allegro.exe" else None)
    assert discover_editor("not-an-editor.txt") == str(other.resolve())


def test_discover_editor_uses_cadence_environment(tmp_path, monkeypatch):
    editor = make_editor(tmp_path / "cds" / "tools" / "bin")
    monkeypatch.setattr(allegro_bridge.shutil, "which", lambda name: None)
    monkeypatch.setenv("CDSROOT", str(tmp_path / "cds"))
    monkeypatch.delenv("ALLEGRO_HOME", raising=False)
    monkeypatch.delenv("CDS_INST_DIR", raising=False)
    monkeypatch.setattr(Path, "is_dir", lambda self: False)
    assert discover_editor() == str(editor.resolve())


def test_discover_editor_returns_empty_when_nothing_exists(monkeypatch):
    monkeypatch.setattr(allegro_bridge.shutil, "which", lambda name: None)
    for key in ("CDSROOT", "ALLEGRO_HOME", "CDS_INST_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(Path, "is_dir", lambda self: False)
    assert discover_editor() == ""


def test_point_mm_validates_coordinates():
    assert point_mm({"x_mm": "1.5", "y_mm": 2}) == (1.5, 2.0)
    with pytest.raises(ValueError, match="没有可定位"):
        point_mm({"x_mm": 1})
    with pytest.raises(ValueError, match="有限数值"):
        point_mm({"x_mm": float("nan"), "y_mm": 1})


def test_session_rejects_missing_board_or_editor(tmp_path):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    with pytest.raises(ValueError, match="BRD 文件不存在"):
        AllegroSession(str(tmp_path / "missing.brd"), str(editor))
    with pytest.raises(ValueError, match="有效的 Allegro"):
        AllegroSession(str(board), str(tmp_path / "missing.exe"))


def test_session_prepare_without_export(tmp_path):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    session = AllegroSession(str(board), str(editor), bridge_dir=str(tmp_path / "bridge"))
    script = session.prepare()
    text = Path(script).read_text(encoding="mbcs" if os.name == "nt" else "utf-8")
    assert "skill load(" in text
    assert "evan_dfm_connect" in text
    assert "EXPORT_FAILED" not in text
    assert not session.ack.exists()


def test_session_prepare_with_export_writes_bundle(tmp_path, monkeypatch):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    il = tmp_path / "export.il"
    geometry = tmp_path / "geometry.il"
    il.write_text("", encoding="ascii")
    geometry.write_text("", encoding="ascii")
    monkeypatch.setattr("src.allegro_skill.write_bundle",
                        lambda folder: {"il": str(il), "geometry_il": str(geometry)})
    session = AllegroSession(str(board), str(editor), bridge_dir=str(tmp_path / "bridge"))
    script = session.prepare(export_dir=str(tmp_path / "out"))
    text = Path(script).read_text(encoding="mbcs" if os.name == "nt" else "utf-8")
    assert "evan_pick_all" in text and "evan_geometry_all" in text
    assert session.export_dir == str((tmp_path / "out").resolve())


def test_session_launch_starts_readonly_editor(tmp_path, monkeypatch):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    captured = {}

    class FakeProcess:
        pid = 4321

    def fake_popen(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(allegro_bridge.subprocess, "Popen", fake_popen)
    session = AllegroSession(str(board), str(editor), bridge_dir=str(tmp_path / "bridge"))
    session.prepare()
    assert session.launch() == 4321
    assert "-readonly" in captured["args"]
    assert captured["args"][-1] == session.brd_path
    assert (session.folder / "launch.log").exists()


def test_session_validate_export_requires_complete_csvs(tmp_path):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    session = AllegroSession(str(board), str(editor), bridge_dir=str(tmp_path / "bridge"))
    with pytest.raises(ValueError, match="没有坐标导出目录"):
        session.validate_export()

    export = tmp_path / "export"
    export.mkdir()
    session.export_dir = str(export)
    with pytest.raises(OSError):
        session.validate_export()

    (export / "evan_pick.log").write_text("DONE: ok\n", encoding="utf-8")
    for name in ("evan_components.csv", "evan_holes.csv", "evan_pads.csv", "evan_traces.csv"):
        (export / name).write_text("UNITS,mm\nheader\n", encoding="utf-8")
    assert session.validate_export() == str(export)

    (export / "evan_pick.log").write_text("ERROR: bad\n", encoding="utf-8")
    with pytest.raises(ValueError, match="坐标导出不完整"):
        session.validate_export()

    (export / "evan_pick.log").write_text("DONE: ok\n", encoding="utf-8")
    (export / "evan_holes.csv").write_text("REFDES,X\nR1,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="缺少单位或表头"):
        session.validate_export()


def test_session_locate_and_status_roundtrip(tmp_path):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    session = AllegroSession(str(board), str(editor), bridge_dir=str(tmp_path / "bridge"))
    assert session.status() == (None, "WAITING")
    assert session.locate({"x_mm": 1.25, "y_mm": 2.5}) == 1
    assert "1 1.250000000 2.500000000 2.500000000" in session.request.read_text(encoding="ascii")

    session.ack.write_text("1 LOCATED\n", encoding="ascii")
    assert session.status() == (1, "LOCATED")
    session.ack.write_text("broken\n", encoding="ascii")
    assert session.status() == (None, "WAITING")
    session.ack.write_text("1\n", encoding="ascii")
    assert session.status() == (None, "WAITING")


def test_session_locate_rejects_bad_radius_and_point(tmp_path):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    session = AllegroSession(str(board), str(editor), bridge_dir=str(tmp_path / "bridge"))
    with pytest.raises(ValueError, match="半径必须大于 0"):
        session.locate({"x_mm": 1, "y_mm": 1}, radius_mm=0)
    with pytest.raises(ValueError, match="半径必须大于 0"):
        session.locate({"x_mm": 1, "y_mm": 1}, radius_mm=float("inf"))
    with pytest.raises(ValueError, match="没有可定位"):
        session.locate({})


def test_session_running_reflects_process_state(tmp_path, monkeypatch):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    editor = make_editor(tmp_path / "Cadence")
    session = AllegroSession(str(board), str(editor), bridge_dir=str(tmp_path / "bridge"))
    assert session.running() is False

    class Alive:
        def poll(self):
            return None

    class Dead:
        def poll(self):
            return 0

    session.process = Alive()
    assert session.running() is True
    session.process = Dead()
    assert session.running() is False


def test_arrange_editor_is_a_noop_off_windows(monkeypatch):
    monkeypatch.setattr(allegro_bridge.os, "name", "posix")
    assert arrange_editor(1, 2) is False
