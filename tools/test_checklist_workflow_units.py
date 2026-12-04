"""Checklist workflow helpers: demo board, design extraction guards, template warnings."""
import pytest

from src.application import checklist_workflow


def test_read_board_demo_returns_builtin_board():
    board = checklist_workflow._read_board(brd_path="", nets_path="", demo=True)
    assert board["file_path"] == "(demo)"
    assert board["layer_count"] == 8
    assert board["net_count"] > 0
    assert [layer["name"] for layer in board["layers"]][0] == "TOP"


def test_read_design_returns_empty_for_missing_or_failed_extraction(tmp_path, monkeypatch):
    assert checklist_workflow._read_design("") == ({}, {})
    assert checklist_workflow._read_design(str(tmp_path / "missing.brd")) == ({}, {})

    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    monkeypatch.setattr(checklist_workflow, "extract_brd_design",
                        lambda path: {"ok": False, "error": "unsupported"})
    assert checklist_workflow._read_design(str(board)) == ({}, {})

    def broken(path):
        raise RuntimeError("library exploded")

    monkeypatch.setattr(checklist_workflow, "extract_brd_design", broken)
    assert checklist_workflow._read_design(str(board)) == ({}, {})


def test_workflow_demo_uses_builtin_template_and_reports(tmp_path, monkeypatch):
    original = checklist_workflow.read_template
    seen = []

    def with_warning(path, config):
        template = original(path, config)
        template["warnings"] = ["演示模板警告"]
        seen.append(path)
        return template

    monkeypatch.setattr(checklist_workflow, "read_template", with_warning)
    logs = []
    result = checklist_workflow.run(demo=True, output_dir=str(tmp_path / "out"),
                                    log=lambda text, tag=None: logs.append((text, tag)))
    assert seen and seen[0].endswith("demo_checklist.xlsx")
    assert any("演示模板警告" in text for text, _ in logs)
    assert result["files"]["filled"]
