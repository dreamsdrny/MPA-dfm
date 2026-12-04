"""Behaviour of the two auxiliary Tk dialogs (component stats, store check).

Both windows are thin shells over application services.  These tests drive the
widget state directly with representative inventories/bundles: the goal is to
pin the displayed wording (unknown stays unknown, differences are separated
from matches) and the guarded actions, without starting real background work.
"""
import tkinter as tk

import pytest

from src.ui import component_stats_dialog as csd
from src.ui import store_dialog as sd


@pytest.fixture(scope="module")
def root():
    try:
        window = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - no display on this host
        pytest.skip(str(exc))
    window.withdraw()
    yield window
    window.destroy()


# ------------------------------------------------------------ helpers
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
    for module in (csd, sd):
        monkeypatch.setattr(module, "messagebox", box)
        monkeypatch.setattr(module, "filedialog", box)
    return box


def _component_inventory():
    return {
        "ok": True,
        "has_partxml": False,
        "warnings": ["Part.xml 缺失，清单来自导出"],
        "sources": [
            {"file": "evan_components.csv", "kind": "元件坐标导出", "count": 3},
            {"file": "evan_pads.csv", "kind": "焊盘导出", "count": 8},
        ],
        "stats": {
            "total": 3,
            "category_count": 2,
            "sides": {"TOP": 2, "BOTTOM": 1, "未知": 0},
            "with_coords": 2,
            "estimated_coords": 1,
            "with_package": 2,
            "total_pins": 8,
            "pins_known": 2,
            "export_only": ["R3"],
            "part_only": [],
            "categories": [
                {"name": "电阻", "count": 2, "share": 66.7, "examples": ["R1", "R2"]},
                {"name": "未分类", "count": 1, "share": 33.3, "examples": ["J9"]},
            ],
        },
        "components": COMPONENTS,
    }


COMPONENTS = [
    {"refdes": "R1", "category": "电阻", "prefix": "R", "package": "0402",
     "side": "TOP", "x_mm": 1.0, "y_mm": 2.0, "pin_count": 2, "has_coords": True,
     "estimated_coord": False, "coord_source": "evan_components.csv",
     "padstacks": ["S0402"], "in_partxml": False,
     "sources": ["元件坐标导出", "焊盘导出"]},
    {"refdes": "R2", "category": "电阻", "prefix": "R", "package": None, "side": None,
     "x_mm": None, "y_mm": "n/a", "pin_count": None, "has_coords": False,
     "estimated_coord": False, "in_partxml": True, "sources": []},
    {"refdes": "J9", "category": "未分类", "prefix": "J", "package": "HDR",
     "side": "BOTTOM", "x_mm": 5.0, "y_mm": 5.0, "pin_count": 4, "has_coords": True,
     "estimated_coord": True, "in_partxml": False, "sources": ["Placement"]},
]


def _make_component_dialog(root, alerts, inventory=None):
    dialog = csd.ComponentStatsDialog(root)
    dialog.tasks.submit = lambda *args, **kwargs: True
    if inventory is not None:
        dialog._loaded(inventory)
    return dialog


# ------------------------------------------------------------ component unit helpers
@pytest.mark.parametrize("value,expected", [
    (None, "—"), ("", "—"), (1, "1.00"), ("2.345", "2.35"), ("n/a", "n/a"),
    (3, "3.0"),
])
def test_component_fmt_keeps_unknown_visible(value, expected):
    digits = 1 if value == 3 else 2
    assert csd._fmt(value, digits=digits) == expected


@pytest.mark.parametrize("comp,expected", [
    ({"in_partxml": True, "sources": ["焊盘导出"]}, "Part.xml + 焊盘"),
    ({"sources": ["元件坐标导出", "Placement", "元件坐标导出"]}, "坐标 + Placement"),
    ({}, "—"),
])
def test_component_source_text_merges_duplicates(comp, expected):
    assert csd._source_text(comp) == expected


def test_component_dialog_without_input_explains_what_to_do(root, alerts):
    dialog = _make_component_dialog(root, alerts)
    try:
        assert "没有 BRD 文件" in dialog.status_var.get()
        assert dialog.inv is None
    finally:
        dialog._close()


def test_component_dialog_loads_kpis_categories_and_rows(root, alerts, monkeypatch):
    monkeypatch.setattr(csd.component_stats, "find_components",
                        lambda inv, query="", category="": list(COMPONENTS))
    dialog = _make_component_dialog(root, alerts, _component_inventory())
    try:
        assert dialog.kpi["total"].get() == "3"
        assert dialog.kpi["cats"].get() == "2 类"
        assert dialog.kpi["top"].get() == "2"
        assert dialog.kpi["pins"].get() == "8"
        assert "无 Part.xml" in dialog.status_var.get()
        assert "Part.xml 缺失" in dialog.hint_var.get()
        assert dialog.cat_tree.get_children() == ("__all__", "电阻", "未分类")
        assert dialog.tree.get_children() == ("R1", "R2", "J9")
        values = dialog.tree.item("R2", "values")
        assert values[2] == "—" and values[3] == "未知"   # package / side unknown
        assert "只显示" not in dialog.count_var.get()
        assert "显示 3 / 3" in dialog.count_var.get()
    finally:
        dialog._close()


def test_component_dialog_filters_by_category_and_query(root, alerts, monkeypatch):
    def find(inv, query="", category=""):
        rows = COMPONENTS
        if category:
            rows = [row for row in rows if row["category"] == category]
        if query:
            rows = [row for row in rows if query.lower() in row["refdes"].lower()]
        return list(rows)

    monkeypatch.setattr(csd.component_stats, "find_components", find)
    dialog = _make_component_dialog(root, alerts, _component_inventory())
    try:
        dialog.category = "电阻"
        dialog._apply_filter()
        assert dialog.tree.get_children() == ("R1", "R2")
        assert "电阻 · 显示 2 / 3" in dialog.count_var.get()

        dialog.category = ""
        dialog.search_var.set("J9")
        dialog._apply_filter()
        assert dialog.tree.get_children() == ("J9",)
        assert "搜索「J9」" in dialog.count_var.get()

        dialog.search_var.set("nope")
        dialog._apply_filter()
        assert "没有匹配的器件" in dialog.row_info_var.get()

        dialog.search_var.set("R*")
        dialog._reset_filter()
        assert dialog.category == "" and dialog.search_var.get() == ""
        assert dialog.tree.selection() == ("R1",)
    finally:
        dialog._close()


def test_component_dialog_row_selection_shows_evidence(root, alerts, monkeypatch):
    monkeypatch.setattr(csd.component_stats, "find_components",
                        lambda *a, **k: list(COMPONENTS))
    dialog = _make_component_dialog(root, alerts, _component_inventory())
    try:
        dialog.tree.selection_set("R1")
        dialog._on_row()
        text = dialog.row_info_var.get()
        assert "R1" in text and "S0402" in text and "Part.xml" not in text
        assert "X 1.00 / Y 2.00" in text

        dialog.tree.selection_set("R2")
        dialog._on_row()
        assert "封装未知" in dialog.row_info_var.get()
        assert "面别未知" in dialog.row_info_var.get()
        assert "引脚未知" in dialog.row_info_var.get()

        dialog.tree.selection_set("J9")
        dialog._on_row()
        assert "坐标=焊盘中心推算" in dialog.row_info_var.get()

        dialog.tree.selection_remove(*dialog.tree.selection())
        dialog._on_row()
        assert dialog.row_info_var.get() == ""
    finally:
        dialog._close()


def test_component_dialog_ignores_selection_of_unknown_refdes(root, alerts, monkeypatch):
    monkeypatch.setattr(csd.component_stats, "find_components",
                        lambda *a, **k: list(COMPONENTS))
    dialog = _make_component_dialog(root, alerts, _component_inventory())
    try:
        dialog.rows = []
        dialog.tree.selection_set("R1")
        dialog._on_row()
        assert dialog.row_info_var.get() == ""
    finally:
        dialog._close()


def test_component_dialog_shows_sources_and_export_guard(root, alerts):
    dialog = _make_component_dialog(root, alerts)
    try:
        dialog._show_sources()
        assert alerts.calls[-1][1][1] == "还没有读取到数据"
        dialog._export_excel()
        assert alerts.calls[-1][1][1] == "还没有可导出的器件数据"
    finally:
        dialog._close()


def test_component_dialog_sources_dialog_lists_counts(root, alerts):
    dialog = _make_component_dialog(root, alerts, _component_inventory())
    try:
        dialog._show_sources()
        name, args, _kwargs = alerts.calls[-1]
        assert name == "showinfo"
        text = args[1]
        assert "evan_components.csv [元件坐标导出] 3 条" in text
        assert "只在导出文件、不在 Part.xml: 1 个 (R3)" in text
        assert "Part.xml: 没有" in text
    finally:
        dialog._close()


def test_component_dialog_export_chooses_writer_from_suffix(root, alerts, monkeypatch):
    calls = []

    def fake_submit(key, work, done, failed):
        calls.append((key, work()))
        return True

    monkeypatch.setattr(csd.component_stats, "export_component_csv",
                        lambda inv, path: str(path) + ".csv")
    monkeypatch.setattr(csd.component_stats, "export_component_excel",
                        lambda inv, path: str(path) + ".xlsx")
    dialog = _make_component_dialog(root, alerts, _component_inventory())
    try:
        dialog.tasks.submit = fake_submit
        alerts.asksaveasfilename = None
        csd.filedialog.asksaveasfilename = lambda **kw: "out/report.csv"
        dialog._export_excel()
        assert calls[-1][1].endswith(".csv")
        csd.filedialog.asksaveasfilename = lambda **kw: ""
        dialog._export_excel()
        assert len(calls) == 1  # cancelled save dialog does nothing
    finally:
        dialog._close()


def test_component_dialog_add_files_deduplicates(root, alerts):
    dialog = _make_component_dialog(root, alerts)
    try:
        dialog.tasks.submit = lambda *a, **k: True
        alerts.askopenfilenames = None
        csd.filedialog.askopenfilenames = lambda **kw: ("a.csv", "a.csv", "b.csv")
        dialog._add_files()
        assert dialog.files == ["a.csv", "b.csv"]
        csd.filedialog.askopenfilenames = lambda **kw: ()
        dialog._add_files()
        assert dialog.files == ["a.csv", "b.csv"]
    finally:
        dialog._close()


def test_component_dialog_skill_bundle_errors_and_clipboard(root, alerts, monkeypatch, tmp_path):
    from src.application import cad_tools

    dialog = _make_component_dialog(root, alerts)
    dialog.out_dir = str(tmp_path)
    try:
        monkeypatch.setattr(cad_tools, "write_bundle", lambda target: {
            "il": r"C:\x\bridge.il"})
        dialog._gen_skill()
        assert alerts.calls[-1][0] == "showinfo"
        assert "SKILL 脚本已生成" in alerts.calls[-1][1][0]

        def boom(_target):
            raise OSError("disk full")

        monkeypatch.setattr(cad_tools, "write_bundle", boom)
        dialog._gen_skill()
        assert alerts.calls[-1][0] == "showerror"
        assert "disk full" in alerts.calls[-1][1][1]
    finally:
        dialog._close()


def test_component_dialog_failure_and_poll_queue(root, alerts):
    dialog = _make_component_dialog(root, alerts)
    try:
        dialog._failed(RuntimeError("bad file"))
        assert dialog.status_var.get() == "读取失败"
        assert "bad file" in dialog.hint_var.get()

        dialog._alive = True
        dialog._polling = False
        dialog._queue.put(("ok", _component_inventory()))
        dialog._poll()
        assert dialog.inv is not None

        dialog._queue.put(("err", RuntimeError("boom")))
        dialog._poll()
        assert dialog.status_var.get() == "读取失败"
        assert dialog.hint_var.get() == "boom"
    finally:
        dialog._close()


def test_component_dialog_search_key_debounces(root, alerts, monkeypatch):
    monkeypatch.setattr(csd.component_stats, "find_components",
                        lambda *a, **k: list(COMPONENTS))
    dialog = _make_component_dialog(root, alerts, _component_inventory())
    try:
        dialog._on_search_key()
        assert dialog._search_job is not None
        dialog.win.after_cancel(dialog._search_job)
        dialog._search_job = None
    finally:
        dialog._close()


def test_component_dialog_reuses_open_window_per_brd(root, alerts, tmp_path, monkeypatch):
    monkeypatch.setattr(csd.ComponentStatsDialog, "_start_load", lambda self: None)
    first = csd.open_component_stats(root, brd_path=str(tmp_path / "a.brd"))
    try:
        again = csd.open_component_stats(root, brd_path=str(tmp_path / "a.brd"))
        assert again is first
        second = csd.open_component_stats(root, brd_path=str(tmp_path / "b.brd"))
        assert second is not first
        assert first._alive is False
        second._close()
    finally:
        if first._alive:
            first._close()


# ------------------------------------------------------------ store dialog
BUNDLE = {
    "verdict": "warn",
    "verdict_label": "需确认",
    "dirs": {"brd": "store-brd", "bom": "store-bom"},
    "stats": {"pair_count": 1, "pass": 0, "warn": 1, "fail": 0},
    "warnings": ["BOM 版本偏旧"],
    "pairs": [{
        "brd": {"name": "S-860.brd", "part_number": "S-860", "rev": "A"},
        "bom": {"name": "S-860.xlsx", "part_number": "S-860", "rev": "B",
                "summary": {"rows": 2}},
        "verdict": "warn", "verdict_label": "需确认",
        "match_reasons": ["料号相同"],
        "checks": [
            {"status": "pass", "status_label": "通过", "name": "料号", "detail": "一致"},
            {"status": "warn", "status_label": "需确认", "name": "版本", "detail": "A/B"},
            {"status": "unavailable", "status_label": "数据不足", "name": "非电气", "detail": "无 BOM 字段"},
        ],
        "warnings": ["位号格式有歧义"],
        "reconciliation": {
            "rows": [
                {"refdes": "R1", "status": "matched", "in_brd": True, "in_bom": True,
                 "package": "0402", "brd": {"part_number": "S-860"},
                 "bom": {"part_number": "S-860", "manufacturer_part_number": "M1",
                         "value": "10k"}},
                {"refdes": "R2", "status": "missing_in_bom", "in_brd": True,
                 "in_bom": False},
                {"refdes": "R3", "status": "conflict", "in_brd": True, "in_bom": True,
                 "bom": {"value": "1k"}},
                {"refdes": "R4", "status": "unverified", "in_brd": True, "in_bom": True},
            ],
            "missing_in_bom": [{"refdes": "R2"}],
            "missing_in_brd": [{"refdes": "R9"}],
            "conflicts": [{"refdes": "R3", "field": "value"}],
        },
    }],
    "unmatched_brd": [{"name": "orphan.brd", "reason": "文件名无共同数字"}],
    "unmatched_bom": [{"name": "orphan.xlsx", "reason": "无法配对"}],
}


def _make_store_dialog(root, tmp_path):
    dialog = sd.StoreCheckDialog(root, brd_dir=str(tmp_path), bom_dir=str(tmp_path),
                                 out_dir=str(tmp_path))
    dialog.tasks.submit = lambda *args, **kwargs: True
    return dialog


def test_store_dialog_defaults_and_close(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        assert dialog.brd_dir.get() == str(tmp_path)
        assert dialog.status_var.get() == "就绪"
        assert str(dialog.report_btn["state"]) == "disabled"
        dialog.close()
    finally:
        if dialog.top.winfo_exists():
            dialog.top.destroy()


def test_store_dialog_applies_bundle_with_matches_and_gaps(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        lines = []
        dialog._append_log = lambda text, tag=None: lines.append((text, tag))
        dialog._apply_bundle(BUNDLE)
        assert dialog.pair_tree.get_children() == ("0", "I001", "I002")
        assert dialog.pair_tree.item("0", "values")[:3] == (
            "S-860.brd", "S-860.xlsx", "需确认")
        assert dialog.pair_tree.item("I001", "values")[1] == "(未配对)"
        assert dialog.pair_tree.item("I002", "values")[0] == "(未配对)"
        assert "配对 1 对" in dialog.status_var.get()
        assert ("[注意] BOM 版本偏旧", "warn") in lines
        assert str(dialog.report_btn["state"]) == "normal"
        assert dialog.pair_tree.selection() == ("0",)
        detail = dialog.detail.get("1.0", tk.END)
        assert "S-860.brd  ↔  S-860.xlsx" in detail
        assert "料号: BRD S-860 / BOM S-860" in detail
        assert "✔ [通过] 料号: 一致" in detail
        assert "! [需确认] 版本: A/B" in detail
        assert "— [数据不足] 非电气: 无 BOM 字段" in detail
        assert "BOM 漏项: R2" in detail
        assert "BOM 多出: R9" in detail
        assert "属性冲突: R3(value)" in detail
        assert "位号格式有歧义" in detail
    finally:
        dialog.close()


def test_store_dialog_filters_reference_rows(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        dialog._apply_bundle(BUNDLE)
        assert len(dialog.ref_tree.get_children()) == 4
        assert dialog.refdes_hint["text"] == "显示 4 / 4 个位号"

        dialog.filter_var.set("只看差异")
        dialog._fill_refdes()
        values = [dialog.ref_tree.item(i, "values") for i in dialog.ref_tree.get_children()]
        assert [row[0] for row in values] == ["R2", "R3"]
        assert values[0][1] == "BOM 漏项"
        assert values[1][1] == "属性冲突"

        dialog.filter_var.set("只看未核对")
        dialog._fill_refdes()
        assert [dialog.ref_tree.item(i, "values")[0]
                for i in dialog.ref_tree.get_children()] == ["R4"]

        dialog.pair_tree.selection_remove(*dialog.pair_tree.selection())
        dialog._fill_refdes()
        assert dialog.refdes_hint["text"] == "先选一对已配对的 BRD/BOM"
        dialog._show_pair()
        assert "这一行没有配对的 BOM/BRD" in dialog.detail.get("1.0", tk.END)
    finally:
        dialog.close()


def test_store_dialog_current_pair_rejects_non_numeric_iid(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        dialog._apply_bundle(BUNDLE)
        dialog.pair_tree.insert("", "end", iid="x", values=("a", "b", "c"))
        dialog.pair_tree.selection_set("x")
        assert dialog._current_pair() is None
        dialog.pair_tree.insert("", "end", iid="5", values=("a", "b", "c"))
        dialog.pair_tree.selection_set("5")   # numeric but out of range
        assert dialog._current_pair() is None
        dialog.pair_tree.selection_set("I001")  # unmatched row: not an index
        assert dialog._current_pair() is None
        dialog.pair_tree.selection_set("0")
        assert dialog._current_pair() is BUNDLE["pairs"][0]
        dialog.bundle = None
        assert dialog._current_pair() is None
    finally:
        dialog.close()


def test_store_dialog_run_validates_directories(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        dialog.brd_dir.set(str(tmp_path / "missing"))
        dialog._run()
        assert alerts.calls[-1][0] == "showwarning"
        assert "BRD 目录不存在" in alerts.calls[-1][1][1]

        dialog.brd_dir.set(str(tmp_path))
        dialog.bom_dir.set("")
        dialog._run()
        assert "BOM 目录不存在" in alerts.calls[-1][1][1]
    finally:
        dialog.close()


def test_store_dialog_run_submits_and_guards_stale_result(root, tmp_path, alerts, monkeypatch):
    submitted = []
    dialog = _make_store_dialog(root, tmp_path)
    try:
        dialog.tasks.submit = lambda key, work, done, failed, finished=None: (
            submitted.append((key, done, failed, finished)) or True)
        dialog._run()
        key, done, _failed, finished = submitted[-1]
        assert key == "store-check"
        assert dialog._busy is True
        finished()
        assert dialog._busy is False
        assert dialog.progress.winfo_manager() == ""

        dialog.brd_dir.set(str(tmp_path / "other"))
        done(BUNDLE)
        assert "目录已变化" in dialog.status_var.get()
    finally:
        dialog.close()


def test_store_dialog_run_applies_fresh_bundle(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        submitted = []
        dialog.tasks.submit = lambda key, work, done, failed, finished=None: (
            submitted.append(done) or True)
        lines = []
        dialog._append_log = lambda text, tag=None: lines.append((text, tag))
        dialog._run()
        submitted[-1](BUNDLE)
        assert dialog.bundle is BUNDLE
        assert dialog.status_var.get().startswith("完成: 配对 1 对")
        assert any(tag == "warn" for _text, tag in lines)
    finally:
        dialog.close()


def test_store_dialog_export_guards_and_submits(root, tmp_path, alerts, monkeypatch):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        dialog._export()
        assert alerts.calls[-1][0] == "showinfo"

        dialog.bundle = BUNDLE
        dialog._bundle_token = (str(tmp_path), str(tmp_path))
        dialog.brd_dir.set(str(tmp_path / "other"))
        dialog._export()
        assert "目录已变化" in dialog.status_var.get()

        dialog.brd_dir.set(str(tmp_path))
        submitted = []
        dialog.tasks.submit = lambda key, work, done, failed, finished=None: (
            submitted.append((key, work, done)) or True)
        monkeypatch.setattr(sd, "export_store_report",
                            lambda bundle, out_dir: {"xlsx": "r.xlsx", "txt": "r.txt"})
        dialog._export()
        assert submitted[-1][0] == "store-report"
        assert submitted[-1][1]() == {"xlsx": "r.xlsx", "txt": "r.txt"}
        submitted[-1][2]({"xlsx": "r.xlsx"})
        assert alerts.calls[-1][0] == "showinfo"
        assert "r.xlsx" in alerts.calls[-1][1][1]
    finally:
        dialog.close()


def test_store_dialog_browse_and_open_output(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        sd.filedialog.askdirectory = lambda **kw: str(tmp_path / "picked")
        dialog._browse_brd_dir()
        dialog._browse_bom_dir()
        dialog._browse_out()
        assert dialog.brd_dir.get().endswith("picked")
        assert dialog.bom_dir.get().endswith("picked")
        assert dialog.out_dir.get().endswith("picked")

        dialog.out_dir.set(str(tmp_path / "nope"))
        dialog._open_out()
        assert alerts.calls[-1][0] == "showwarning"
    finally:
        dialog.close()


def test_store_dialog_log_queue_and_callback_errors(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        seen = []
        dialog.log = lambda text, tag=None: seen.append((text, tag))
        dialog._post_log("one", "info")
        dialog._poll_logs()
        assert seen == [("one", "info")]

        dialog.log = None
        dialog._append_log("ignored")   # no log callback must not raise
        dialog._on_callback_error(ValueError, ValueError("bad"), None)
        assert seen == [("one", "info")]
    finally:
        dialog.close()


def test_store_dialog_close_asks_when_busy(root, tmp_path, alerts):
    dialog = _make_store_dialog(root, tmp_path)
    try:
        dialog._busy = True
        sd.messagebox.askyesno = lambda *a, **k: False
        dialog.close()
        assert dialog.top.winfo_exists()
        sd.messagebox.askyesno = lambda *a, **k: True
        dialog.close()
        assert not dialog.top.winfo_exists()
    finally:
        if dialog.top.winfo_exists():
            dialog.top.destroy()


def test_open_store_check_returns_dialog(root, tmp_path, alerts):
    dialog = sd.open_store_check(root, brd_dir=str(tmp_path), bom_dir=str(tmp_path),
                                 out_dir=str(tmp_path))
    try:
        assert isinstance(dialog, sd.StoreCheckDialog)
    finally:
        dialog.close()
