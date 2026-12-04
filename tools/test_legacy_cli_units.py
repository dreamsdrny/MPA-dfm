"""Legacy CLI dispatch and the small adapters around it.

`main()` is the shipped EXE entry point, but most of its branches were only
exercised by hand.  These tests patch the authorization bootstrap (the test
host has no issuer) and drive each safe, non-interactive branch with synthetic
inputs.  They never touch a real customer board and never let the CLI write
outside the pytest temp directory.
"""
import json
import sys
from pathlib import Path

import pytest

from src.application import legacy_cli
from tools.make_demo_brd import write_demo


@pytest.fixture(autouse=True)
def no_license(monkeypatch):
    import src.bootstrap as bootstrap

    monkeypatch.setattr(bootstrap, "prepare_startup", lambda **kwargs: None)


def _main(monkeypatch, *argv, launcher=None):
    monkeypatch.setattr(sys, "argv", ["main.py", *map(str, argv)])
    return legacy_cli.main(ui_launcher=launcher)


def test_cli_lists_capabilities(monkeypatch, capsys):
    _main(monkeypatch, "--list-capabilities")
    out = capsys.readouterr().out
    assert "BRD 分析与输出能力目录" in out
    assert "mfg.artwork" in out


def test_cli_fill_checklist_demo_writes_bundle(monkeypatch, tmp_path):
    _main(monkeypatch, "--fill-checklist", "demo", "--output", tmp_path)
    filled = list(tmp_path.glob("*_filled.xlsx"))
    assert filled, list(tmp_path.iterdir())
    assert (tmp_path / "demo_checklist_checklist_report.xlsx").exists()


def test_cli_template_info_reports_structure(monkeypatch, tmp_path, capsys):
    from src.adapters.checklist_reader import create_demo_template

    template = create_demo_template(str(tmp_path / "demo.xlsx"))
    _main(monkeypatch, "--template-info", template)
    out = capsys.readouterr().out
    assert "Checklist 模板检查" in out
    assert "检查项" in out


def test_cli_dfm_template_prints_json(monkeypatch, capsys):
    _main(monkeypatch, "--dfm", "template")
    payload = json.loads(capsys.readouterr().out)
    assert payload["min_line_width"] == 0.10
    assert payload["board_thickness"] == 1.6


def test_cli_dfm_missing_file_exits(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--dfm", tmp_path / "missing.json")
    assert raised.value.code == 1


def test_cli_export_skill_writes_scripts(monkeypatch, tmp_path, capsys):
    _main(monkeypatch, "--export-skill", tmp_path / "skill")
    out = capsys.readouterr().out
    assert "已生成 SKILL 坐标导出脚本" in out
    assert (tmp_path / "skill" / "evan_pick.il").exists()
    assert (tmp_path / "skill" / "evan_pick.scr").exists()


def test_cli_gui_without_launcher_is_rejected(monkeypatch):
    with pytest.raises(ValueError, match="根入口"):
        _main(monkeypatch, "--gui")


def test_cli_gui_uses_supplied_launcher(monkeypatch):
    calls = []
    _main(monkeypatch, "--gui", launcher=lambda: calls.append("gui"))
    assert calls == ["gui"]


def test_cli_brd_and_nets_are_mutually_exclusive(monkeypatch, tmp_path):
    nets = tmp_path / "nets.json"
    nets.write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--brd", tmp_path / "a.brd", "--nets", nets)
    assert raised.value.code == 1


def test_cli_store_check_empty_library_stays_unavailable(monkeypatch, tmp_path, capsys):
    for name in ("brd", "bom"):
        (tmp_path / name).mkdir()
    _main(monkeypatch, "--store-check", "--store-root", tmp_path,
          "--store-brd-dir", tmp_path / "brd", "--store-bom-dir", tmp_path / "bom",
          "--store-out", tmp_path / "out")
    out = capsys.readouterr().out
    assert "资料库联动检查" in out
    assert "0 个 BRD" in out or "BRD 0" in out
    assert (tmp_path / "out").exists()


def test_cli_input_project_writes_model(monkeypatch, tmp_path, capsys):
    paths = write_demo(str(tmp_path / "demo"), variants=True)
    target = tmp_path / "model.json"
    _main(monkeypatch, "--input-project", paths["brd"], "--input-json", target)
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["primary"]["kind"] == "brd"
    assert payload["primary"]["source"]["path"].endswith("DEMO_BOARD.brd")
    assert len(payload["primary"]["component_records"]) >= 1
    assert payload["supplements"] == []
    assert "统一输入模型已写入" in capsys.readouterr().out


def test_cli_analyze_runs_capabilities_and_writes_reports(monkeypatch, tmp_path, capsys):
    paths = write_demo(str(tmp_path / "demo"), variants=False)
    _main(monkeypatch, "--analyze", paths["brd"], "--output", tmp_path / "out",
          "--analyze-only", "drc.width", "drc.via", "mfg.bom",
          "--analyze-formats", "json")
    out = capsys.readouterr().out
    assert "BRD 分析与输出" in out
    assert "结论:" in out
    assert list((tmp_path / "out").glob("*.json"))


def test_cli_analyze_missing_brd_exits(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--analyze", tmp_path / "missing.brd")
    assert raised.value.code == 1


def test_cli_nets_file_runs_constraint_pipeline(monkeypatch, tmp_path, capsys):
    nets = tmp_path / "nets.json"
    nets.write_text(json.dumps(["GND", "VCC", "CLK_25MHZ"]), encoding="utf-8")
    monkeypatch.setattr(legacy_cli, "generate_skill_script", lambda **kwargs: "skill")
    _main(monkeypatch, "--nets", nets, "--output", tmp_path / "out")
    out = capsys.readouterr().out
    assert "[DONE]" in out
    assert (tmp_path / "out" / "constraint_report.xlsx").exists()
    assert (tmp_path / "out" / "constraint_report.txt").exists()
