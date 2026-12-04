"""Packaged GUI acceptance flows with faked Tk and dialog plumbing.

The real acceptance drivers are also run in a subprocess by another test file.
These in-process cases pin the control flow and honesty guards without opening
a desktop or executing a CAD editor.
"""
from types import SimpleNamespace

import tkinter
import pytest

from src.ui import pcb_diagnostic


class Var:
    def __init__(self, value=None):
        self.value = value

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class Root:
    def __init__(self):
        self.destroyed = False
        self.state_value = "withdrawn"

    def withdraw(self):
        pass

    def state(self):
        return self.state_value

    def update(self):
        pass

    def update_idletasks(self):
        pass

    def winfo_exists(self):
        return not self.destroyed

    def destroy(self):
        self.destroyed = True


class Children:
    def __init__(self, rows):
        self.rows = rows

    def get_children(self):
        return list(self.rows)


class Results:
    def __init__(self):
        self.tree = Children(["row1"])
        self.location_tree = Children(["loc1", "loc2"])
        self._items = [1, 2, 3]
        self.page_size = 50
        self.width = 300
        self.height = 200

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height


class Workbench:
    def __init__(self):
        self.width = 400
        self.height = 300

    def select(self, page):
        self.selected = page

    def tab(self, tab, option):
        return tab

    def tabs(self):
        return ["PCB", "Gerber"]

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height


class Smt:
    def __init__(self, result, bom):
        self.bom_path = Var("")
        self.last_result = result
        self.assembly_tree = Children(["a", "b"])
        self._bom = bom

    def run(self):
        pass

    def _browse_bom(self):
        self.bom_path.set(self._bom)


class Sheet:
    _images = [1, 2, 3]


class Workbook:
    sheetnames = ["Issue summary", "概览"]

    def __getitem__(self, name):
        return Sheet()

    def close(self):
        pass


def install(monkeypatch, behavior):
    created = []

    class FakeDialog:
        def __init__(self, root, **kwargs):
            if behavior.get("launch_editor"):
                from src.ui.dfm_dialog import AllegroSession
                AllegroSession("editor", "board")
            self.root = root
            self.sync_editor = Var()
            self.brd_path = Var()
            self.auto_manufacturing = Var()
            self.tasks = SimpleNamespace(pending=set())
            self._loading = False
            self._brd_error = "负载失败"
            self.brd_info = None
            self._pcb_state = "idle"
            self.last_result = None
            self.params = SimpleNamespace(board_type=Var(), sync_levels=lambda: None)
            self.results = Results()
            self.gerber_panel = SimpleNamespace(results=self.results)
            self.brd_body = SimpleNamespace()
            self.workbench = Workbench()
            self.smt = Smt(behavior.get("smt_result"), behavior.get("bom"))
            self.status_var = Var("ready")
            self.closed = False
            created.append(self)
            if behavior.get("dialog_fails"):
                raise RuntimeError("dialog boom")

        def _load_from_brd(self):
            if behavior.get("callback_error"):
                self.root.report_callback_exception("type", "load failed")
                return
            self.brd_info = behavior.get("brd_info", {"units": "mm"})

        def _load_gerber_source(self, path):
            self.gerber_loaded = path

        def _run(self):
            if behavior.get("run_fails"):
                raise RuntimeError("run boom")
            self.last_result = behavior.get("result")
            self._pcb_state = "complete" if behavior.get("result") else "idle"
            if behavior.get("change_bounds"):
                self.results.width = 999

        def _finish_close(self):
            self.closed = True

    monkeypatch.setattr("src.ui.dfm_dialog.DFMDialog", FakeDialog)
    monkeypatch.setattr(tkinter, "Tk", lambda: Root())
    monkeypatch.setattr("openpyxl.load_workbook", lambda path: Workbook())
    calls = []
    monkeypatch.setattr("src.application.reports.export_report",
                        lambda kind, path, **kwargs: calls.append((kind, str(path))))
    return created, calls


def smt_result(**extra):
    data = {
        "verdict": "通过",
        "assembly_findings": [
            {"refdes": "U1", "other_refdes": "U1", "pin": "11", "other_pin": "12"},
            {"refdes": "U2", "other_refdes": "U3", "pin": "1", "other_pin": "2"},
        ],
        "bom_analysis": {"total": 2, "alternate_records": 1},
        "assembly_coverage": [{"check_key": "a"}],
        "assembly_errors": ["warning"],
    }
    data.update(extra)
    return data


def pcb_result(**extra):
    data = {
        "analysis_mode": "brd",
        "verdict": "通过",
        "board_name": "board",
        "geometry_executed": True,
        "manufacturing_export": {"stages": {"gerber": {"status": "ok"}}},
        "component_coordinates": [{"refdes": "R1"}, {"refdes": "R2"}],
        "copper_um": 35,
        "stackup": [{"index": 1}],
        "gerber_preview": "preview.png",
    }
    data.update(extra)
    return data


def source_files(tmp_path):
    board = tmp_path / "board.brd"
    board.write_text("fixture", encoding="utf-8")
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes\nR1\n", encoding="utf-8")
    return board, bom


def output_path(tmp_path, name="pcb.xlsx"):
    folder = tmp_path / "out"
    folder.mkdir(exist_ok=True)
    return folder / name


def test_packaged_smt_acceptance_uses_bom_and_reports_pin_issue(tmp_path, monkeypatch):
    board, bom = source_files(tmp_path)
    created, calls = install(monkeypatch, {"smt_result": smt_result(), "bom": str(bom)})
    result = pcb_diagnostic.check_packaged_smt_board(output_path(tmp_path, "smt.xlsx"),
                                                    str(board), str(bom))
    assert result["valid"] is True
    assert result["bom_imported"] is True
    assert result["bom_total"] == 2 and result["alternate_records"] == 1
    assert result["target_pin_issues"] == [smt_result()["assembly_findings"][0]]
    assert result["images"] == 3
    assert result["sheets"] == ["Issue summary", "概览"]
    assert result["editor_launches"] == []
    assert result["callback_errors"] == []
    assert result["source_unchanged"] is True
    assert calls == [("smt", str(output_path(tmp_path, "smt.xlsx").with_suffix(".xlsx")))]
    assert created[0].closed is True


def test_packaged_smt_requires_board(tmp_path):
    with pytest.raises(ValueError, match="必须选择BRD"):
        pcb_diagnostic.check_packaged_smt_board(tmp_path / "out.xlsx", "")


def test_packaged_smt_destroys_root_when_dialog_creation_fails(tmp_path, monkeypatch):
    board, _ = source_files(tmp_path)
    install(monkeypatch, {"dialog_fails": True})
    with pytest.raises(RuntimeError, match="dialog boom"):
        pcb_diagnostic.check_packaged_smt_board(output_path(tmp_path, "smt.xlsx"), str(board))


def test_packaged_pcb_acceptance_runs_combined_smt_and_dfm(tmp_path, monkeypatch):
    board, bom = source_files(tmp_path)
    created, calls = install(monkeypatch, {
        "result": pcb_result(),
        "smt_result": smt_result(),
        "bom": str(bom),
    })
    payload = pcb_diagnostic.check_packaged_pcb(
        output_path(tmp_path, "pcb.xlsx"), board=str(board), smt=True, bom=str(bom))
    assert payload["valid"] is True
    assert payload["input_brd"] == str(board)
    assert payload["verdict"] == "通过"
    assert payload["pcb_state"] == "complete"
    assert payload["shared_result_panel"] is True
    assert payload["tabs"] == ["PCB", "Gerber"]
    assert payload["total_result_items"] == 3
    assert payload["component_coordinate_count"] == 2
    assert payload["stages"] == {"gerber": "ok"}
    assert payload["smt"]["combined_pictures"] == 3
    assert payload["smt"]["bom_count"] == 2
    assert payload["smt"]["coverage_count"] == 1
    assert payload["editor_launches"] == []
    assert payload["callback_errors"] == []
    assert payload["source_unchanged"] is True
    assert [kind for kind, _ in calls] == ["pcb", "smt", "dfm"]
    assert created[0].closed is True


def test_packaged_pcb_requires_input_and_protects_sources(tmp_path):
    with pytest.raises(ValueError, match="需提供 --brd 或 --gerber"):
        pcb_diagnostic.check_packaged_pcb(tmp_path / "out.xlsx")

    board, _ = source_files(tmp_path)
    with pytest.raises(ValueError, match="不得覆盖源资料"):
        pcb_diagnostic.check_packaged_pcb(board, board=str(board))

    folder = tmp_path / "films"
    folder.mkdir()
    with pytest.raises(ValueError, match="不得覆盖源资料"):
        pcb_diagnostic.check_packaged_pcb(folder / "out.xlsx", gerber=str(folder))


def test_packaged_pcb_rejects_incomplete_result(tmp_path, monkeypatch):
    board, _ = source_files(tmp_path)
    install(monkeypatch, {"result": None})
    with pytest.raises(ValueError, match="未产生已完成的结果"):
        pcb_diagnostic.check_packaged_pcb(output_path(tmp_path), board=str(board))


def test_packaged_pcb_rejects_layout_change(tmp_path, monkeypatch):
    board, _ = source_files(tmp_path)
    install(monkeypatch, {"result": pcb_result(), "change_bounds": True})
    with pytest.raises(ValueError, match="布局尺寸变化"):
        pcb_diagnostic.check_packaged_pcb(output_path(tmp_path), board=str(board))


def test_packaged_pcb_rejects_editor_launch(tmp_path, monkeypatch):
    board, _ = source_files(tmp_path)
    install(monkeypatch, {"result": pcb_result(), "launch_editor": True})
    with pytest.raises(ValueError, match="不应启动图形 Editor"):
        pcb_diagnostic.check_packaged_pcb(output_path(tmp_path), board=str(board))


def test_packaged_pcb_reports_callback_error(tmp_path, monkeypatch):
    board, _ = source_files(tmp_path)
    install(monkeypatch, {"result": pcb_result(), "callback_error": True})
    with pytest.raises(ValueError, match="界面分析异常"):
        pcb_diagnostic.check_packaged_pcb(output_path(tmp_path), board=str(board))


def test_packaged_pcb_destroys_root_when_dialog_creation_fails(tmp_path, monkeypatch):
    board, _ = source_files(tmp_path)
    install(monkeypatch, {"dialog_fails": True})
    with pytest.raises(RuntimeError, match="dialog boom"):
        pcb_diagnostic.check_packaged_pcb(output_path(tmp_path), board=str(board))
