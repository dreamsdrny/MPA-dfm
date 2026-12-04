"""Network locate window: filtering, detail rendering, canvas and lifecycle.

The dialog is a presentation layer over a net inventory.  These tests pin the
"zero vs unknown" presentation rules (missing geometry is never drawn as if it
were located) and the single-source coordinate ownership.
"""
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tools.tk_env import tk_unavailable


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError as exc:
        if not tk_unavailable(exc):
            raise
        pytest.skip(f"Tcl/Tk 初始化资源不可用：{exc}")
    r.withdraw()
    yield r
    try:
        r.destroy()
    except tk.TclError:
        pass


class Tasks:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def submit(self, key, work, done=None, failed=None, final=None):
        self.calls.append(key)
        if self.fail:
            if failed:
                failed("boom")
            return
        result = work()
        if done:
            done(result)
        if final:
            final()


def trace_item(net="GND", x1=0, y1=0, x2=10, y2=0, width=0.2, layer="TOP"):
    return {"net": net, "kind": "TRACE", "layer": layer, "x1_mm": x1,
            "y1_mm": y1, "x2_mm": x2, "y2_mm": y2, "width_mm": width,
            "length_mm": 10}


def pin_item(net="GND", x=0, y=0, layer="TOP", refdes="R1", pin="1"):
    return {"net": net, "kind": "PIN", "layer": layer, "x_mm": x, "y_mm": y,
            "w_mm": 0.5, "h_mm": 0.5, "refdes": refdes, "pin": pin}


def via_item(net="GND", x=1, y=1):
    return {"net": net, "kind": "VIA", "x_mm": x, "y_mm": y, "w_mm": 0.3,
            "h_mm": 0.3, "padstack": "V1"}


def shape_item(net="GND", x=2, y=2):
    return {"net": net, "kind": "SHAPE", "x_mm": x, "y_mm": y, "w_mm": 1.0,
            "h_mm": 1.0, "layer": "TOP"}


def net(name="GND", items=None, **overrides):
    data = {
        "name": name, "class": "GND", "impedance_ohm": None, "pair": "",
        "pins": 1, "vias": 0, "traces": 0, "layers": ["TOP"], "sides": [],
        "trace_length_mm": 0.0, "width_min_mm": None, "width_max_mm": None,
        "bbox": {"x_min": -0.25, "y_min": -0.25, "x_max": 0.25,
                 "y_max": 0.25, "w_mm": 0.5, "h_mm": 0.5},
        "center": {"x": 0.0, "y": 0.0}, "has_geometry": True,
        "items": [pin_item(name)] if items is None else items,
    }
    data.update(overrides)
    return data


def inventory(nets=None, warnings=None, board=None, sources=None,
              name_source="BRD", has_geometry=True):
    nets = [net()] if nets is None else nets
    return {
        "ok": True, "nets": nets, "net_count": len(nets),
        "geometry_net_count": sum(1 for n in nets if n.get("has_geometry")),
        "has_geometry": has_geometry, "name_source": name_source,
        "sources": sources if sources is not None else [
            {"file": "Net.xml", "kind": "auto", "count": 1, "nets": 1}],
        "warnings": warnings or [],
        "board": board or {"ok": False, "outline": []},
    }


def make_dialog(root, inv=None, provider=None, brd_path="", out_dir="", files=None):
    from src.ui.net_locate_dialog import NetLocateDialog

    dlg = NetLocateDialog(root, brd_path=brd_path, out_dir=out_dir, files=files,
                          inventory=inv if provider is None else None,
                          inventory_provider=provider)
    dlg.tasks = Tasks()
    return dlg


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def test_fmt_and_safe_filename():
    from src.ui import net_locate_dialog as mod

    assert mod._fmt(None) == "—"
    assert mod._fmt("") == "—"
    assert mod._fmt(1.234) == "1.23"
    assert mod._fmt("abc") == "abc"
    assert mod._fmt(0) == "0.00"
    assert mod._safe_filename("A/B:C*?") == "A_B_C_"
    assert mod._safe_filename("") == "net"
    assert mod._safe_filename("///") == "_"


def test_clear_tree_skips_empty():
    from src.ui import net_locate_dialog as mod

    class Tree:
        def __init__(self):
            self.deleted = None

        def get_children(self):
            return ()

        def delete(self, *items):
            self.deleted = items

    tree = Tree()
    mod._clear_tree(tree)
    assert tree.deleted is None


# --------------------------------------------------------------------------
# loading / sources
# --------------------------------------------------------------------------
def test_empty_inventory_states(root):
    dlg = make_dialog(root, inv=None)
    try:
        assert not dlg.tree.get_children()
        assert "尚无语" in dlg.count_var.get().replace("尚无网络快照", "尚无语")
        assert "请执行 PCB 分析" in dlg.status_var.get()
        assert "旧网络数据自动清除" in dlg.hint_var.get()
        assert not dlg.source_inventories
    finally:
        dlg._close()


def test_load_inventory_net_list_and_first_selection(root):
    inv = inventory(nets=[net("GND"), net("VCC", has_geometry=False,
                                            bbox=None, center=None,
                                            items=[])])
    dlg = make_dialog(root, inv=inv)
    try:
        dlg.win.update()
        assert list(dlg.tree.get_children()) == ["GND", "VCC"]
        assert "网络 2 个" in dlg.status_var.get()
        assert dlg.selected is not None and dlg.selected["name"] == "GND"
    finally:
        dlg._close()


def test_load_inventory_warnings_and_no_geometry(root):
    inv = inventory(nets=[net("N1", has_geometry=False, bbox=None,
                              center=None, items=[])],
                    warnings=["no net"], has_geometry=False)
    dlg = make_dialog(root, inv=inv)
    try:
        assert "无明确网络坐标" in dlg.status_var.get()
        assert dlg.hint_var.get().startswith("提示")
        assert list(dlg.tree.get_children()) == ["N1"]
    finally:
        dlg._close()


def test_inventory_provider_and_alternatives(root):
    alt = inventory(nets=[net("A")], name_source="SRC_A")
    main = inventory(nets=[net("B")], name_source="SRC_B")
    main["alternatives"] = [alt, main]
    dlg = make_dialog(root, provider=lambda: main)
    try:
        assert len(dlg.source_combo.cget("values")) == 2
        labels = list(dlg.source_combo.cget("values"))
        assert dlg.source_choice.get() == labels[1]

        dlg.source_choice.set(labels[0])
        dlg._source_selected()
        assert dlg.inv["name_source"] == "SRC_A"
        assert list(dlg.tree.get_children()) == ["A"]

        dlg.source_choice.set("missing")
        dlg._source_selected()
        assert dlg.inv["name_source"] == "SRC_A"
    finally:
        dlg._close()


def test_show_sources_variants(root):
    from src.ui import net_locate_dialog as mod

    dlg = make_dialog(root, inv=None)
    try:
        with patch.object(mod.messagebox, "showinfo") as info:
            dlg._show_sources()
            info.assert_called_once()
    finally:
        dlg._close()

    inv = inventory(sources=[
        {"file": "a.csv", "kind": "trace", "count": 3, "nets": 2},
        {"file": "b.csv", "kind": "pads", "error": "bad rows"},
    ], warnings=["w1"], board={"ok": True, "width_mm": 10, "height_mm": 20})
    dlg = make_dialog(root, inv=inv)
    try:
        with patch.object(mod.messagebox, "showinfo") as info:
            dlg._show_sources()
            text = info.call_args[0][1]
        assert "a.csv" in text and "错误: bad rows" in text
        assert "板框参照" in text and "w1" in text
    finally:
        dlg._close()

    inv = inventory(sources=[])
    dlg = make_dialog(root, inv=inv)
    try:
        with patch.object(mod.messagebox, "showinfo") as info:
            dlg._show_sources()
            text = info.call_args[0][1]
        assert "没有找到带 NET" in text
    finally:
        dlg._close()


def test_failed_load(root):
    from src.ui import net_locate_dialog as mod

    dlg = make_dialog(root, inv=inventory())
    try:
        with patch.object(mod.messagebox, "showerror") as err:
            dlg._failed(RuntimeError("bad"))
            err.assert_called_once()
        assert dlg.status_var.get() == "读取失败"
    finally:
        dlg._close()


# --------------------------------------------------------------------------
# filtering
# --------------------------------------------------------------------------
def test_quick_and_reset_filter(root):
    dlg = make_dialog(root, inv=inventory(
        nets=[net("MIPI_TX"), net("GND")]))
    try:
        dlg._quick_filter("MIP")
        assert dlg.filter_var.get() == "MIP"
        assert list(dlg.tree.get_children()) == ["MIPI_TX"]

        dlg.diff_only.set(True)
        dlg._reset_filter()
        assert dlg.filter_var.get() == ""
        assert not dlg.diff_only.get()
        assert not dlg.only_geom.get()
        assert list(dlg.tree.get_children()) == ["MIPI_TX", "GND"]
    finally:
        dlg._close()


def test_apply_filter_no_inventory_and_only_geometry(root):
    dlg = make_dialog(root, inv=None)
    try:
        dlg._apply_filter()
        assert dlg.filtered == []
    finally:
        dlg._close()

    dlg = make_dialog(root, inv=inventory(nets=[
        net("A"), net("B", has_geometry=False, bbox=None, center=None, items=[])]))
    try:
        dlg.only_geom.set(True)
        dlg._apply_filter()
        assert [n["name"] for n in dlg.filtered] == ["A"]
    finally:
        dlg._close()


def test_apply_filter_diff_only_and_empty(root):
    dlg = make_dialog(root, inv=inventory(nets=[net("D_P"), net("D_N", pair="D")]))
    try:
        dlg.diff_only.set(True)
        dlg._apply_filter()
        assert [n["name"] for n in dlg.filtered] == ["D_N"]
    finally:
        dlg._close()

    dlg = make_dialog(root, inv=inventory(nets=[net("GND")]))
    try:
        dlg.filter_var.set("ZZZ")
        dlg._apply_filter()
        assert dlg.filtered == []
        assert dlg.selected is None
        assert dlg.selection_text.get().startswith("请选择网络")
    finally:
        dlg._close()


def test_apply_filter_truncates_tree_rows(root, monkeypatch):
    from src.ui import net_locate_dialog as mod

    monkeypatch.setattr(mod, "_MAX_TREE_ROWS", 1)
    dlg = make_dialog(root, inv=inventory(nets=[net("A"), net("B")]))
    try:
        dlg._apply_filter()
        assert list(dlg.tree.get_children()) == ["A"]
        assert "只显示前 1" in dlg.count_var.get()
    finally:
        dlg._close()


def test_filter_key_debounces(root):
    dlg = make_dialog(root, inv=inventory())
    try:
        dlg._on_filter_key()
        assert dlg._filter_job is not None
        first = dlg._filter_job
        dlg._on_filter_key()
        assert dlg._filter_job is not None and dlg._filter_job != first
        dlg._filter_job = "already-invalid"
        dlg._on_filter_key()
    finally:
        dlg._close()


def test_insert_net_tagging_and_length_display(root):
    dlg = make_dialog(root, inv=inventory(nets=[net("GND")]))
    try:
        dlg.tree.delete(*dlg.tree.get_children())
        dlg._insert_net(net("T1", traces=2, trace_length_mm=3.5))
        dlg._insert_net(net("N1", has_geometry=False))
        dlg._insert_net(net("D1", pair="D"))
        values = dlg.tree.item("T1", "values")
        assert values[5] == "3.50"
        assert dlg.tree.item("N1", "tags") == ("nogeom",)
        assert dlg.tree.item("D1", "tags") == ("diff",)
        dlg.tree.delete(*dlg.tree.get_children())
        dlg._insert_net(net("N2", traces=0))
        assert dlg.tree.item("N2", "values")[5] == "未获取"
    finally:
        dlg._close()


# --------------------------------------------------------------------------
# selection and detail
# --------------------------------------------------------------------------
def test_on_select_and_preview_tab(root):
    dlg = make_dialog(root, inv=inventory(nets=[net("GND")]))
    try:
        dlg.tree.selection_remove(*dlg.tree.selection())
        dlg.selected = None
        dlg._on_select()
        assert dlg.selected is None  # unchanged when no selection

        dlg.tree.selection_set("GND")
        dlg._on_select()
        assert dlg.selected["name"] == "GND"

        dlg._select_preview_tab()
        assert dlg.detail_tabs.select() == str(dlg.preview_tab)

        dlg.selected = None
        dlg._select_preview_tab()
    finally:
        dlg._close()


def test_render_detail_full_fields(root):
    items = [trace_item(), pin_item(), via_item(), shape_item()]
    full = net("GND", items=items, impedance_ohm=50.0,
               pair="GND_D", layers=["TOP", "BOTTOM"], traces=1,
               trace_length_mm=10.0, width_min_mm=0.1, width_max_mm=0.2,
               pins=1, vias=1)
    full["class"] = "POWER"
    dlg = make_dialog(root, inv=inventory(nets=[full]))
    try:
        dlg.selected = full
        dlg._render_detail()
        assert dlg._summary_vars["class"].get().endswith("50Ω")
        assert dlg._summary_vars["pair"].get() == "GND_D"
        assert dlg._summary_vars["layers"].get() == "TOP / BOTTOM"
        assert "~" in dlg._summary_vars["range_x"].get()
        assert "×" in dlg._summary_vars["size"].get()
        assert dlg._summary_vars["length"].get() == "10.00"
        assert "0.100 ~ 0.200" in dlg._summary_vars["width"].get()
        rows = dlg.items_tree.get_children()
        assert len(rows) == 4
        values = [dlg.items_tree.item(r, "values") for r in rows]
        assert values[0][0] == "走线"
        assert values[1][0] == "引脚"
        assert values[2][0] == "过孔"
        assert values[3][0] == "铜图元"
        assert values[1][7] == "R1.1"
    finally:
        dlg._close()


def test_render_detail_minimal_unknowns(root):
    minimal = net("M", items=[], layers=[], traces=0, width_min_mm=None,
                  bbox=None, center=None)
    minimal["has_geometry"] = False
    dlg = make_dialog(root, inv=inventory(nets=[minimal]))
    try:
        dlg.selected = minimal
        dlg._render_detail()
        assert dlg._summary_vars["range_x"].get() == "—"
        assert dlg._summary_vars["size"].get() == "—"
        assert dlg._summary_vars["center"].get() == "—"
        assert dlg._summary_vars["length"].get() == "未获取"
        assert dlg._summary_vars["width"].get() == "—"
        assert dlg._summary_vars["layers"].get() == "—"
    finally:
        dlg._close()


def test_render_detail_no_selection(root):
    dlg = make_dialog(root, inv=inventory())
    try:
        dlg.selected = None
        dlg._render_detail()
        assert dlg.selection_text.get().startswith("请选择网络")
        assert not dlg.items_tree.get_children()
    finally:
        dlg._close()


def test_render_detail_truncates_items(root, monkeypatch):
    from src.ui import net_locate_dialog as mod

    monkeypatch.setattr(mod, "_MAX_ITEM_ROWS", 1)
    many = net("GND", items=[pin_item(), pin_item(pin="2")])
    dlg = make_dialog(root, inv=inventory(nets=[many]))
    try:
        dlg.selected = many
        dlg._render_detail()
        rows = dlg.items_tree.get_children()
        assert len(rows) == 2
        assert dlg.items_tree.item(rows[-1], "values")[0] == "…"
    finally:
        dlg._close()


# --------------------------------------------------------------------------
# canvas
# --------------------------------------------------------------------------
def test_redraw_canvas_without_canvas_and_without_net(root):
    dlg = make_dialog(root, inv=inventory())
    try:
        dlg.canvas = None
        dlg._redraw_canvas()
        dlg.canvas = tk.Canvas(dlg.win)
        dlg.selected = None
        dlg._redraw_canvas()
        assert dlg.canvas.find_all()
    finally:
        dlg._close()


def test_redraw_canvas_net_without_bbox(root):
    no_bbox = net("N", bbox=None, items=[], has_geometry=False)
    dlg = make_dialog(root, inv=inventory(nets=[no_bbox]))
    try:
        dlg.selected = no_bbox
        dlg._redraw_canvas()
        texts = [dlg.canvas.itemcget(i, "text") for i in dlg.canvas.find_all()
                 if dlg.canvas.type(i) == "text"]
        assert any("没有带 NET" in t for t in texts)
    finally:
        dlg._close()


def test_redraw_canvas_draws_items_outline_and_culls(root):
    items = [
        trace_item(x1=0, y1=0, x2=5, y2=0),
        trace_item(x1=None, y1=0, x2=5, y2=0),
        trace_item(x1=1000, y1=1000, x2=1001, y2=1001),
        pin_item(x=1, y=1), via_item(x=1, y=1), shape_item(x=1, y=1),
        pin_item(x=None, y=1),
        {"kind": "UNKNOWN", "x_mm": 1, "y_mm": 1},
    ]
    outline = [[(0, 0), (20, 0), (20, 20), (0, 20), (0, 0)]]
    inv = inventory(nets=[net("GND", items=items)],
                    board={"ok": True, "outline": outline})
    dlg = make_dialog(root, inv=inv)
    try:
        dlg.canvas.configure(width=300, height=200)
        dlg.canvas.pack()
        dlg.win.update_idletasks()
        dlg.selected = dlg.nets[0]
        dlg.fit_board.set(True)
        dlg.show_outline.set(True)
        dlg._redraw_canvas()
        assert dlg.canvas.find_all()

        dlg.show_outline.set(False)
        dlg.fit_board.set(False)
        dlg._redraw_canvas()
        assert dlg.canvas.find_all()
    finally:
        dlg._close()


def test_canvas_zoom_pan_and_resize(root):
    dlg = make_dialog(root, inv=inventory(nets=[net("GND")]))
    try:
        dlg.selected = dlg.nets[0]
        dlg._redraw_canvas()
        dlg._zoom(1.25)
        assert dlg.zoom_text.get().endswith("%")
        dlg._wheel_zoom(SimpleNamespace(delta=120, x=1, y=1))
        dlg._wheel_zoom(SimpleNamespace(delta=-120, x=1, y=1))
        dlg._fit_view()
        assert dlg.zoom_text.get() == "100%"

        dlg._pan_start(SimpleNamespace(x=10, y=10))
        assert dlg._pan_anchor == (10, 10)
        dlg._pan_move(SimpleNamespace(x=20, y=20))
        assert dlg._pan_anchor == (20, 20)
        dlg._pan_move(SimpleNamespace(x=30, y=30))
        dlg._pan_anchor = None
        dlg._pan_move(SimpleNamespace(x=40, y=40))

        dlg._on_canvas_resize()
        dlg._on_canvas_resize()
        dlg._schedule_canvas()
        assert dlg._canvas_job is not None
    finally:
        dlg._close()


def test_layer_color_is_stable():
    from src.ui.net_locate_dialog import _LAYER_COLORS, NetLocateDialog

    dlg = object.__new__(NetLocateDialog)
    dlg._layer_colors = {}
    first = dlg._layer_color("TOP")
    assert dlg._layer_color("TOP") == first
    assert dlg._layer_color("BOTTOM") != first
    for i in range(len(_LAYER_COLORS) + 2):
        dlg._layer_color(f"L{i}")


def test_resize_net_columns(root):
    dlg = make_dialog(root, inv=inventory())
    try:
        dlg._resize_net_columns(SimpleNamespace(width=1200))
        assert int(float(dlg.tree.column("name", "width"))) > 100
        dlg._resize_net_columns(SimpleNamespace(width=10))
        assert int(float(dlg.tree.column("name", "width"))) >= 100
    finally:
        dlg._close()


# --------------------------------------------------------------------------
# fullscreen
# --------------------------------------------------------------------------
def test_fullscreen_toggle_and_exit(root):
    dlg = make_dialog(root, inv=inventory())
    try:
        dlg.win.attributes = lambda *a: None
        dlg.win.state = lambda *a: "normal"
        dlg.win.geometry = lambda *a: "100x100+0+0"
        assert dlg._toggle_fullscreen() == "break"
        assert dlg._fullscreen is True
        assert "退出全屏" in dlg.fullscreen_button.cget("text")
        assert dlg._toggle_fullscreen() == "break"
        assert dlg._fullscreen is False
        assert "全屏" in dlg.fullscreen_button.cget("text")
        dlg._exit_fullscreen()
    finally:
        dlg._close()


def test_fullscreen_restores_zoomed_state(root):
    dlg = make_dialog(root, inv=inventory())
    try:
        states = []
        dlg.win.attributes = lambda *a: None
        dlg.win.state = lambda value=None: (states.append(value) or "normal")
        dlg.win.geometry = lambda *a: "100x100+0+0"
        dlg._toggle_fullscreen()
        dlg._restore_state = "zoomed"
        dlg._exit_fullscreen()
        assert "zoomed" in states
    finally:
        dlg._close()


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------
def test_export_csv_no_selection_cancel_success_and_error(root, tmp_path):
    from src.ui import net_locate_dialog as mod

    dlg = make_dialog(root, inv=inventory())
    try:
        dlg.selected = None
        with patch.object(mod.messagebox, "showinfo") as info:
            dlg._export_csv()
            info.assert_called_once()

        dlg.selected = dlg.nets[0]
        with patch.object(mod.filedialog, "asksaveasfilename", return_value=""):
            dlg._export_csv()
        assert not dlg.tasks.calls

        target = str(tmp_path / "net.csv")
        with patch.object(mod.filedialog, "asksaveasfilename", return_value=target):
            with patch.object(mod.messagebox, "showinfo") as info:
                dlg._export_csv()
                info.assert_called_once()
        assert dlg.tasks.calls == ["net-report"]
        assert (tmp_path / "net.csv").exists()

        dlg.tasks = Tasks(fail=True)
        with patch.object(mod.filedialog, "asksaveasfilename", return_value=target):
            with patch.object(mod.messagebox, "showerror") as err:
                dlg._export_csv()
                err.assert_called_once()
    finally:
        dlg._close()


# --------------------------------------------------------------------------
# lifecycle and re-use
# --------------------------------------------------------------------------
def test_destroy_ignores_other_widgets_and_cancels_jobs(root):
    dlg = make_dialog(root, inv=inventory())
    try:
        dlg._filter_job = dlg.win.after(10000, lambda: None)
        dlg._canvas_job = dlg.win.after(10000, lambda: None)
        dlg._on_destroy(SimpleNamespace(widget=root))
        assert dlg._alive is True
        dlg._on_destroy(SimpleNamespace(widget=dlg.win))
        assert dlg._alive is False
        assert dlg._filter_job is None and dlg._canvas_job is None
    finally:
        dlg._close()


def test_close_is_idempotent(root):
    dlg = make_dialog(root, inv=inventory())
    dlg._close()
    dlg._close()
    assert dlg._alive is False


def test_open_net_locate_reuses_same_board(root, tmp_path):
    from src.ui.net_locate_dialog import open_net_locate

    board = str(tmp_path / "b.brd")
    first = open_net_locate(root, brd_path=board, inventory=inventory(nets=[net("A")]))
    try:
        second = open_net_locate(root, brd_path=board,
                                 inventory=inventory(nets=[net("B")]))
        assert second is first
        assert list(second.tree.get_children()) == ["B"]
        assert second.inventory_provider is None
    finally:
        first._close()


def test_open_net_locate_replaces_different_board(root, tmp_path):
    from src.ui.net_locate_dialog import open_net_locate

    first = open_net_locate(root, brd_path=str(tmp_path / "a.brd"),
                            inventory=inventory(nets=[net("A")]))
    try:
        second = open_net_locate(root, brd_path=str(tmp_path / "b.brd"),
                                 inventory=inventory(nets=[net("B")]))
        try:
            assert second is not first
            assert first._alive is False
            assert list(second.tree.get_children()) == ["B"]
        finally:
            second._close()
    finally:
        first._close()


def test_open_net_locate_recovers_from_unassignable_master(root, tmp_path):
    from src.ui import net_locate_dialog as mod

    class Master:
        def __setattr__(self, name, value):
            if name == "_net_locate_dialog":
                raise RuntimeError("no attribute")
            super().__setattr__(name, value)

    master = Master()
    with patch.object(mod, "NetLocateDialog") as dialog_cls:
        dialog_cls.return_value = SimpleNamespace(_alive=True)
        result = mod.open_net_locate(master, brd_path="x")
    assert result is dialog_cls.return_value


def test_dialog_files_and_out_dir_defaults(root, tmp_path):
    board = str(tmp_path / "b.brd")
    Path(board).write_text("x", encoding="utf-8")
    dlg = make_dialog(root, inv=inventory(), brd_path=board, files=["", "a"])
    try:
        assert dlg.out_dir == str(tmp_path)
        assert dlg.files == ["a"]
        assert dlg.brd_path == board
    finally:
        dlg._close()
