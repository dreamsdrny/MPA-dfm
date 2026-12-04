"""Cheap guards in the packaged acceptance drivers.

The expensive UI paths are exercised once, through a subprocess, in
``test_acceptance_diagnostics.py``.  These tests cover only the fast input
validation in front of them: missing inputs and outputs that would overwrite a
source.  That keeps the safety checks covered without starting a GUI.
"""
from pathlib import Path

import pytest

from src.ui.pcb_diagnostic import check_packaged_pcb, check_packaged_smt_board


def test_packaged_pcb_requires_an_input(tmp_path):
    with pytest.raises(ValueError, match="需提供"):
        check_packaged_pcb(str(tmp_path / "report.xlsx"))


def test_packaged_pcb_rejects_output_equal_to_a_source(tmp_path):
    board = tmp_path / "board.brd"
    board.write_bytes(b"binary")
    with pytest.raises(ValueError, match="覆盖源资料"):
        check_packaged_pcb(str(board), board=str(board))


def test_packaged_pcb_rejects_output_inside_a_source_directory(tmp_path):
    films = tmp_path / "films"
    films.mkdir()
    with pytest.raises(ValueError, match="覆盖源资料"):
        check_packaged_pcb(str(films / "report.xlsx"), gerber=str(films))


def test_smt_acceptance_requires_a_board(tmp_path):
    with pytest.raises(ValueError, match="SMT验收必须选择BRD"):
        check_packaged_smt_board(str(tmp_path / "report.xlsx"), "")
