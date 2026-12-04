"""Remaining legacy CLI branches: pipeline, DFM file mode, pick and summaries.

`main()` is a large dispatcher.  The first CLI test file covers the safe
read-only branches; this one drives the branches that write reports, plus the
error/empty-result paths, all inside pytest temp directories.  Authorization is
patched because the test host has no issuer.
"""
import json
import sys
from pathlib import Path

import pytest

from src.adapters.checklist_reader import create_demo_template
from src.application import legacy_cli
from tools.make_demo_brd import write_demo


@pytest.fixture(autouse=True)
def no_license(monkeypatch):
    import src.bootstrap as bootstrap

    monkeypatch.setattr(bootstrap, "prepare_startup", lambda **kwargs: None)


def _main(monkeypatch, *argv, launcher=None):
    monkeypatch.setattr(sys, "argv", ["main.py", *map(str, argv)])
    return legacy_cli.main(ui_launcher=launcher)


def _fake_skill(**kwargs):
    path = kwargs.get("output_path")
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("skill", encoding="utf-8")
    return "skill"


def test_app_dir_honours_frozen_executable(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    executable = tmp_path / "app" / "Evan.exe"
    monkeypatch.setattr(sys, "executable", str(executable))
    assert legacy_cli._app_dir() == str(executable.parent)


def test_run_pipeline_demo_writes_reports(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(legacy_cli, "generate_skill_script", _fake_skill)
    result = legacy_cli.run_pipeline(use_demo=True, output_dir=str(tmp_path))
    assert result["board_info"]["net_count"] == len(legacy_cli.DEMO_NETS)
    assert (tmp_path / "constraint_report.xlsx").exists()
    assert (tmp_path / "constraint_report.txt").exists()
    assert (tmp_path / "constraint_data.json").exists()
    payload = json.loads((tmp_path / "constraint_data.json").read_text(encoding="utf-8"))
    assert payload["board_info"]["board_name"] == "860-000776_PSE_Board"
    out = capsys.readouterr().out
    assert "Execution Complete" in out


def test_run_pipeline_default_output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy_cli, "_app_dir", lambda: str(tmp_path))
    monkeypatch.setattr(legacy_cli, "generate_skill_script", _fake_skill)
    result = legacy_cli.run_pipeline(use_demo=True)
    assert result["output_dir"] == str(tmp_path / "output")
    assert (tmp_path / "output" / "constraint_report.xlsx").exists()


def test_run_pipeline_normalizes_unknown_level(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(legacy_cli, "generate_skill_script", _fake_skill)
    legacy_cli.run_pipeline(use_demo=True, output_dir=str(tmp_path),
                            capability_level="advanced")
    assert "DFM制程能力校验" in capsys.readouterr().out


def test_run_pipeline_reads_brd_and_checklist(tmp_path, monkeypatch):
    demo = write_demo(str(tmp_path / "demo"), variants=False)
    template = create_demo_template(str(tmp_path / "checklist.xlsx"))
    monkeypatch.setattr(legacy_cli, "generate_skill_script", _fake_skill)
    result = legacy_cli.run_pipeline(
        brd_path=demo["brd"], output_dir=str(tmp_path / "out"),
        checklist_path=template, checker_name="QA",
        capability_level="standard", factory="hongban", board_type="rigid")
    assert result["board_info"]["board_name"]
    assert list((tmp_path / "out").glob("*_filled.xlsx"))
    assert (tmp_path / "out" / "constraint_report.xlsx").exists()


def test_run_pipeline_reports_missing_brd(tmp_path, capsys):
    result = legacy_cli.run_pipeline(brd_path=str(tmp_path / "missing.brd"),
                                     output_dir=str(tmp_path / "out"))
    assert "error" in result
    assert "[ERROR]" in capsys.readouterr().out
    assert not (tmp_path / "out" / "constraint_report.xlsx").exists()


def test_cli_defaults_to_demo_pipeline(monkeypatch):
    calls = []
    monkeypatch.setattr(legacy_cli, "run_pipeline", lambda **kwargs: calls.append(kwargs))
    _main(monkeypatch)
    assert calls and calls[0]["use_demo"] is True
    assert calls[0]["brd_path"] is None


def test_cli_dfm_file_writes_reports(tmp_path, monkeypatch, capsys):
    design = tmp_path / "design.json"
    design.write_text(json.dumps({
        "board_name": "DEMO", "board_size": [100, 80],
        "min_line_width": 0.15, "min_spacing": 0.15,
        "min_mech_drill": 0.3, "max_mech_drill": 3.2,
        "board_thickness": 1.6, "copper_um": 35,
    }), encoding="utf-8")
    _main(monkeypatch, "--dfm", design, "--output", tmp_path / "out",
          "--factory", "sihui", "--board-type", "flex", "--copper", "50")
    assert (tmp_path / "out" / "dfm_analysis.json").exists()
    assert (tmp_path / "out" / "dfm_report.xlsx").exists()
    assert (tmp_path / "out" / "dfm_report.txt").exists()
    out = capsys.readouterr().out
    assert "DFM制程能力分析报告" in out
    assert "详细报告(JSON)" in out
    payload = json.loads((tmp_path / "out" / "dfm_analysis.json").read_text(encoding="utf-8"))
    assert payload["copper_um"] == 50


def test_cli_template_info_missing_and_fill_checklist_missing(tmp_path, monkeypatch):
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--template-info", tmp_path / "missing.xlsx")
    assert raised.value.code == 1

    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--fill-checklist", tmp_path / "missing.xlsx")
    assert raised.value.code == 1


def test_cli_template_info_warning_branch(tmp_path, monkeypatch, capsys):
    target = tmp_path / "template.xlsx"
    target.write_bytes(b"placeholder")
    monkeypatch.setattr("src.application.checklist.inspect_template", lambda path: {
        "path": str(path), "sheet": "Checklist", "header_row": 1,
        "method": "header", "columns": {"no": 1, "item": 2}, "count": 2,
        "numbered": 1, "rule_count": 3, "config_path": None,
        "warnings": ["缺少签核列"],
    })
    _main(monkeypatch, "--template-info", target)
    out = capsys.readouterr().out
    assert "警告:" in out
    assert "缺少签核列" in out


def test_cli_pick_writes_locations(tmp_path, monkeypatch, capsys):
    demo = write_demo(str(tmp_path / "demo"), variants=False)
    _main(monkeypatch, "--pick", demo["brd"], "--output", tmp_path / "out",
          "--pick-files", demo["place_txt.txt"], demo["demo.drl"])
    out = capsys.readouterr().out
    assert "定位清单:" in out
    assert (tmp_path / "out" / "定位清单.xlsx").exists()


def test_cli_analyze_missing_result_exits(tmp_path, monkeypatch):
    brd = tmp_path / "board.brd"
    brd.write_bytes(b"binary")
    monkeypatch.setattr("src.application.brd_analysis.run_brd_analysis",
                        lambda request, log=None: {"ok": False, "error": "boom"})
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--analyze", brd, "--output", tmp_path / "out")
    assert raised.value.code == 1


def test_cli_analyze_summarises_fake_bundle(tmp_path, monkeypatch, capsys):
    brd = tmp_path / "board.brd"
    brd.write_bytes(b"binary")
    bundle = {
        "ok": True,
        "board": {"board_name": "FAKE", "layer_count": 8, "net_count": 10,
                  "part_count": 20},
        "stats": {"pass": 1, "fail": 2, "warn": 3, "info": 4,
                  "unavailable": 5, "total": 15},
        "results": [{"status": "fail", "status_label": "不符合", "name_cn": "测试",
                     "summary": "摘要", "missing": ["缺少 DRC"]}],
        "catalog_errors": ["broken module"],
        "artifacts": [{"kind": "gerber", "path": f"p{i}"} for i in range(42)],
        "csv_files": ["a.csv"],
    }
    monkeypatch.setattr("src.application.brd_analysis.run_brd_analysis",
                        lambda request, log=None: bundle)
    monkeypatch.setattr("src.application.reports.export_brd_report",
                        lambda *args, **kwargs: {"xlsx": "x", "txt": "t",
                                                 "html": "h", "json": "j",
                                                 "csv": "dir", "csv_files": ["a"]})
    _main(monkeypatch, "--analyze", brd, "--output", tmp_path / "out",
          "--analyze-files", "extra.rpt")
    out = capsys.readouterr().out
    assert "部分类别模块未加载" in out
    assert "另有 2 个" in out
    assert "CSV   dir" in out
    assert "数据不足的 1 项" in out


def test_cli_store_check_prints_pairs_and_exits_on_fail(tmp_path, monkeypatch, capsys):
    bundle = {
        "pairs": [{"brd": {"name": "A.brd"}, "bom": {"name": "A.xlsx"},
                  "verdict_label": "不符合",
                  "checks": [{"status_label": "FAIL", "name": "位号", "detail": "缺 R1"}],
                  "reconciliation": {"missing_in_bom": [{"refdes": "R1"}],
                                     "missing_in_brd": [{"refdes": "R2"}],
                                     "conflicts": [{"refdes": "R3", "field": "value"}]}}],
        "unmatched_brd": [{"name": "B.brd", "reason": "无配对 BOM"}],
        "unmatched_bom": [],
        "warnings": ["示例警告"],
        "verdict": "fail",
    }
    monkeypatch.setattr("src.application.store.run_check",
                        lambda **kwargs: bundle)
    monkeypatch.setattr("src.application.store.summary_lines",
                        lambda value: ["示例摘要"])
    monkeypatch.setattr("src.application.reports.export_store_report",
                        lambda value, out: {"xlsx": "x", "txt": "t",
                                            "html": "h", "json": "j"})
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--store-check", "--store-out", tmp_path / "out")
    assert raised.value.code == 1
    out = capsys.readouterr().out
    assert "BOM 漏项: R1" in out
    assert "BOM 多出: R2" in out
    assert "属性冲突: R3(value)" in out
    assert "未配对" in out
    assert "示例警告" in out


def test_cli_input_project_prints_bom_checks(tmp_path, monkeypatch, capsys):
    project = {
        "bom_checks": [{"reconciliation": {
            "status": "warn",
            "summary": {"brd_count": 3, "bom_count": 2, "matched_count": 1,
                        "missing_in_bom_count": 1, "missing_in_brd_count": 1,
                        "conflict_count": 1},
            "missing_in_bom": [{"refdes": "R1"}],
            "missing_in_brd": [{"refdes": "R2"}],
        }}],
        "supplements": [{"status": "ok"}],
    }
    monkeypatch.setattr("src.design_inputs.load_project",
                        lambda path, supplements: project)
    target = tmp_path / "model.json"
    _main(monkeypatch, "--input-project", tmp_path / "board.brd",
          "--bom", tmp_path / "bom.csv", "--input-json", target)
    out = capsys.readouterr().out
    assert "BOM 核对 warn" in out
    assert "BOM 漏项示例: R1" in out
    assert "BOM 多出示例: R2" in out
    assert json.loads(target.read_text(encoding="utf-8"))["bom_checks"]

    _main(monkeypatch, "--input-project", tmp_path / "board.brd")
    assert "bom_checks" in capsys.readouterr().out


def test_cli_input_project_supplement_error_exits(tmp_path, monkeypatch):
    monkeypatch.setattr("src.design_inputs.load_project",
                        lambda path, supplements: {"bom_checks": [],
                                                   "supplements": [{"status": "error"}]})
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--input-project", tmp_path / "board.brd",
              "--input-json", tmp_path / "model.json")
    assert raised.value.code == 1


def test_cli_input_project_parse_failure_exits(tmp_path, monkeypatch, capsys):
    def broken(path, supplements):
        raise ValueError("bad project")

    monkeypatch.setattr("src.design_inputs.load_project", broken)
    with pytest.raises(SystemExit) as raised:
        _main(monkeypatch, "--input-project", tmp_path / "board.brd")
    assert raised.value.code == 1
    assert "输入资料解析失败" in capsys.readouterr().err
