"""Coordinate-locate window: source discovery, guarded run and result log.

The window is a read-only presentation layer over `src.pick`: it must never
invent coordinates.  The tests therefore focus on the two honest states — no
source at all (offer the SKILL export) and a finished bundle (show counts and
write paths) — plus the lifecycle/polling glue.
"""
import tkinter as tk

import pytest

from src.ui import dfm_locate


@pytest.fixture(scope="module")
def root():
    try:
        window = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - no display on this host
        pytest.skip(str(exc))
    window.withdraw()
    yield window
    window.destroy()


class Box:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
        return record


@pytest.fixture
def alerts(monkeypatch):
    box = Box()
    monkeypatch.setattr(dfm_locate, "messagebox", box)
    monkeypatch.setattr(dfm_locate, "filedialog", box)
    return box


@pytest.fixture(autouse=True)
def quiet_scan(monkeypatch):
    """Never let the window inspect the real workspace during unit tests."""
    monkeypatch.setattr(dfm_locate.pick, "discover_sources",
                        lambda brd, extra: [])


def _dialog(root, tmp_path, brd_path=""):
    dialog = dfm_locate.LocateDialog(root, brd_path=brd_path, out_dir=str(tmp_path))
    dialog.tasks.submit = lambda *args, **kwargs: True
    return dialog


def _bundle(tmp_path):
    return {
        "out_dir": str(tmp_path),
        "inventory": {"components": [{"refdes": "U1"}], "holes": [{"x_mm": 1}]},
        "located": [
            {"item": "过孔环宽", "status": "fail", "count": 2, "note": "孔位命中",
             "coords": [{"x_mm": 1.234, "y_mm": 2.345, "drill_mm": 0.3,
                         "padstack": "VIA60"}]},
            {"item": "丝印压焊盘", "status": "warn", "count": None, "note": "无法定位"},
        ],
        "paths": {"xlsx": str(tmp_path / "定位.xlsx"), "txt": str(tmp_path / "定位.txt")},
    }


def test_locate_without_brd_explains_missing_source(root, tmp_path, alerts):
    dialog = _dialog(root, tmp_path)
    try:
        assert dialog.status_var.get() == "没有坐标来源: 数量可知, 坐标需在 PCB Editor 导出"
        assert dialog.tree.get_children() == ()
        dialog._run()
        assert alerts.calls[-1][0] == "showwarning"
        assert "没有 BRD 文件" in alerts.calls[-1][1][1]
    finally:
        dialog.win.destroy()


def test_locate_scan_lists_discovered_sources(root, tmp_path, alerts, monkeypatch):
    monkeypatch.setattr(dfm_locate.pick, "discover_sources", lambda brd, extra: [
        {"path": str(tmp_path / "evan_components.csv"), "kind": "skill"},
        {"path": str(tmp_path / "place_txt.txt"), "kind": "placement"},
        {"path": str(tmp_path / "board.drl"), "kind": "excellon"},
        {"path": str(tmp_path / "custom.xyz"), "kind": "custom"},
    ])
    dialog = _dialog(root, tmp_path, brd_path=str(tmp_path / "board.brd"))
    try:
        labels = [dialog.tree.item(i, "values")[1] for i in dialog.tree.get_children()]
        assert labels == ["SKILL 导出", "Placement 导出", "钻孔文件", "custom"]
        assert "发现 4 个坐标来源" in dialog.status_var.get()
    finally:
        dialog.win.destroy()


def test_locate_add_files_skips_duplicates(root, tmp_path, alerts, monkeypatch):
    monkeypatch.setattr(dfm_locate.pick, "discover_sources",
                        lambda brd, extra: [{"path": str(tmp_path / "a.csv"),
                                             "kind": "skill"}])
    dialog = _dialog(root, tmp_path, brd_path=str(tmp_path / "board.brd"))
    try:
        dfm_locate.filedialog.askopenfilenames = lambda **kw: (
            str(tmp_path / "a.csv"), str(tmp_path / "b.drl"))
        dialog._add_files()
        assert [row["path"] for row in dialog.sources] == [str(tmp_path / "a.csv")]
        assert dialog.files == [str(tmp_path / "a.csv"), str(tmp_path / "b.drl")]
        shown = [dialog.tree.item(i, "values")[0] for i in dialog.tree.get_children()]
        assert shown == [str(tmp_path / "a.csv"), str(tmp_path / "b.drl")]

        dfm_locate.filedialog.askopenfilenames = lambda **kw: ()
        dialog._add_files()
        assert len(dialog.files) == 2
    finally:
        dialog.win.destroy()


def test_locate_run_without_sources_offers_skill_export(root, tmp_path, alerts, monkeypatch):
    dialog = _dialog(root, tmp_path, brd_path=str(tmp_path / "board.brd"))
    calls = []
    monkeypatch.setattr(dialog, "_gen_skill", lambda: calls.append("skill"))
    dfm_locate.messagebox.askyesno = lambda *a, **k: False
    dialog._run()
    assert calls == []
    dfm_locate.messagebox.askyesno = lambda *a, **k: True
    dialog._run()
    assert calls == ["skill"]
    dialog.win.destroy()


def test_locate_run_submits_and_polls_failure(root, tmp_path, alerts):
    dialog = _dialog(root, tmp_path, brd_path=str(tmp_path / "board.brd"))
    try:
        dialog.files = ["coords.csv"]
        submitted = []
        dialog.tasks.submit = lambda key, work, done, failed, finished=None: (
            submitted.append((key, done, failed, finished)) or True)
        dialog._run()
        assert submitted[-1][0] == "locate"
        assert dialog._busy is True
        dialog._queue.put(("error", RuntimeError("bad drill")))
        dialog._poll_queue()
        assert dialog.status_var.get() == "定位失败"
        assert alerts.calls[-1][0] == "showerror"
        submitted[-1][3]()
        assert dialog._busy is False
    finally:
        dialog.win.destroy()


def test_locate_poll_queue_done_enters_result_bundle(root, tmp_path, alerts):
    dialog = _dialog(root, tmp_path, brd_path=str(tmp_path / "board.brd"))
    try:
        bundle = _bundle(tmp_path)
        dialog._queue.put(("done", bundle))
        dialog._poll_queue()
        assert dialog.last_bundle is bundle
        assert dialog.status_var.get() == f"已生成: {tmp_path}"
        assert str(dialog.open_btn["state"]) == "normal"
        assert alerts.calls[-1][0] == "showinfo"
        dialog._queue.put(("done", {"out_dir": str(tmp_path), "inventory": {},
                                    "located": [], "paths": {}}))
        dialog._poll_queue()
        assert str(dialog.open_btn["state"]) == "normal"  # stays enabled once set
    finally:
        dialog.win.destroy()


def test_locate_done_logs_coordinates_and_notes(root, tmp_path, alerts):
    dialog = _dialog(root, tmp_path)
    try:
        logged = []
        dialog.log.append = lambda text, tag=None: logged.append((text, tag))
        dialog._done(_bundle(tmp_path))
        text = "\n".join(line for line, _tag in logged)
        assert "元件坐标 1 条 / 孔位 1 条" in text
        assert "[FAIL] 过孔环宽: 命中 2 个孔 (孔位命中)" in text
        assert "X=1.234  Y=2.345  钻=0.3  VIA60" in text
        assert "[WARN] 丝印压焊盘: 无法定位" in text
        assert "xlsx:" in text
    finally:
        dialog.win.destroy()


def test_locate_failed_sets_error_state(root, tmp_path, alerts):
    dialog = _dialog(root, tmp_path)
    try:
        logged = []
        dialog.log.append = lambda text, tag=None: logged.append((text, tag))
        dialog._failed(RuntimeError("boom"))
        assert dialog._busy is False
        assert dialog.status_var.get() == "定位失败"
        assert ("失败: boom", "error") in logged
        assert alerts.calls[-1][0] == "showerror"
    finally:
        dialog.win.destroy()


def test_locate_gen_skill_writes_bundle_and_reports_failure(root, tmp_path, alerts, monkeypatch):
    dialog = _dialog(root, tmp_path)
    try:
        logged = []
        dialog.log.append = lambda text, tag=None: logged.append((text, tag))
        monkeypatch.setattr(dfm_locate, "write_bundle", lambda target: {
            "il": r"C:\x\bridge.il", "scr": r"C:\x\locate.scr", "readme": "readme"})
        monkeypatch.setattr(dfm_locate.os, "startfile", lambda target: None)
        dialog._gen_skill()
        assert dialog.status_var.get() == "SKILL 脚本已生成, 命令已复制"
        text = "\n".join(line for line, _tag in logged)
        assert 'skill load("C:/x/bridge.il")' in text
        assert "readme" in text

        def boom(_target):
            raise OSError("no space")

        monkeypatch.setattr(dfm_locate, "write_bundle", boom)
        dialog._gen_skill()
        assert alerts.calls[-1][0] == "showerror"
        assert "no space" in alerts.calls[-1][1][1]
    finally:
        dialog.win.destroy()


def test_locate_open_dir_prefers_last_bundle_and_reports_error(root, tmp_path, alerts, monkeypatch):
    dialog = _dialog(root, tmp_path)
    try:
        opened = []
        monkeypatch.setattr(dfm_locate.os, "startfile", lambda target: opened.append(target))
        dialog._open_dir()
        assert opened == [str(tmp_path)]
        dialog.last_bundle = {"out_dir": str(tmp_path / "result")}
        dialog._open_dir()
        assert opened[-1] == str(tmp_path / "result")

        def boom(_target):
            raise OSError("missing")

        monkeypatch.setattr(dfm_locate.os, "startfile", boom)
        dialog._open_dir()
        assert alerts.calls[-1][0] == "showerror"
    finally:
        dialog.win.destroy()


def test_open_locate_returns_configured_dialog(root, tmp_path, alerts):
    dialog = dfm_locate.open_locate(root, brd_path="", out_dir=str(tmp_path),
                                    board_type="flex", level="advanced",
                                    factory="other")
    try:
        assert isinstance(dialog, dfm_locate.LocateDialog)
        assert dialog.board_type == "flex"
        assert dialog.level == "advanced"
        assert dialog.factory == "other"
    finally:
        dialog.win.destroy()
