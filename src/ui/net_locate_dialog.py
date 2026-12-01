"""网络定位窗口 (界面二 Evan_DFM 的子窗口).

用途
----
在 Evan_DFM 里按网络名查位置: 选中一个网络, 直接给出
    坐标范围 (X/Y min~max) / 中心 / 外框长宽 / 走线总长 / 线宽 / 层 / 引脚与过孔坐标
并在画布上画出该网络的走线、引脚、过孔和包络框（保留来源坐标原点）。

数据口径
--------
网络名及坐标由 PCB 分析自动提取，窗口只消费本轮快照。
支持 BRD 原生对象/Net.xml、ODB++ EDA/FID、Gerber X2 .N。
普通 Gerber 无网络属性时明确显示未获取，不猜网络，不扫描邻近 CSV。

本文件只做界面与线程调度, 解析/聚合在 src/net_locate.py。
"""
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from src.application import net_locate
from src.ui.tasks import TaskRunner
from src.ui.theme import COLORS, Card, apply_theme, fonts, apply_app_icon
from src.ui.responsive import FlowBar
from src.ui.net_viewport import NetViewport

# 走线/引脚配色 (按层名稳定分配)
_LAYER_COLORS = ("#2563EB", "#DC2626", "#15803D", "#B45309", "#7C3AED",
                 "#0891B2", "#DB2777", "#4B5563")

_MAX_TREE_ROWS = 3000
_MAX_ITEM_ROWS = 2000


def _fmt(value, digits=2, dash="—"):
    if value is None or value == "":
        return dash
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def _safe_filename(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", name or "net") or "net"


def _clear_tree(tree) -> None:
    items = tree.get_children()
    if items:
        tree.delete(*items)


class NetLocateDialog:
    """按网络名定位坐标/尺寸的子窗口 (非模态, 可一直开着对照)。"""

    def __init__(self, master, brd_path: str = "", out_dir: str = "", files=None,
                 inventory=None, inventory_provider=None):
        self.brd_path = brd_path or ""
        self.out_dir = out_dir or (os.path.dirname(os.path.abspath(self.brd_path))
                                   if self.brd_path else os.getcwd())
        self.files = [p for p in (files or []) if p]
        self.inventory_provider = inventory_provider
        self.analysis_inventory = inventory
        self.inv = None
        self.nets = []
        self.nets_by_name = {}
        self.filtered = []
        self.selected = None
        self._alive = True
        self._filter_job = None
        self._canvas_job = None
        self.viewport = NetViewport()
        self._fullscreen = False
        self._restore_geometry = None
        self._restore_state = "normal"
        self._pan_anchor = None

        self.win = tk.Toplevel(master)
        self.win.title("网络定位 - 按网络名查坐标 / 位置 / 外框尺寸 (mm)")
        screen_w, screen_h = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        width, height = min(1260, screen_w-40), min(820, screen_h-100)
        self.win.geometry(f"{width}x{height}+{max(0, (screen_w-width)//2)}+{max(0, (screen_h-height)//2-20)}")
        self.win.minsize(min(900, width), min(600, height))
        self.win.configure(bg=COLORS["bg"])
        self.win.protocol("WM_DELETE_WINDOW", self._close)
        self.win.bind("<Destroy>", self._on_destroy, add="+")
        self._fonts = fonts(self.win)
        apply_theme(self.win)
        apply_app_icon(self.win)
        # Independent resizable window: transient utility windows cannot always
        # maximize/enter fullscreen on Windows.
        self.win.bind("<F11>", self._toggle_fullscreen)
        self.win.bind("<Escape>", self._exit_fullscreen)

        self.status_var = tk.StringVar(value="就绪")
        self.hint_var = tk.StringVar(value="")
        self.filter_var = tk.StringVar(value="")
        self.only_geom = tk.BooleanVar(value=False)
        self.diff_only = tk.BooleanVar(value=False)
        self.show_outline = tk.BooleanVar(value=True)
        self.fit_board = tk.BooleanVar(value=False)
        self.count_var = tk.StringVar(value="")
        self._summary_vars = {}
        self._layer_colors = {}
        self.source_choice = tk.StringVar(value="")
        self.source_inventories = {}
        self.zoom_text = tk.StringVar(value="100%")
        self.selection_text = tk.StringVar(value="请选择网络；图形保留原始毫米坐标")

        self._build()
        self.tasks = TaskRunner(self.win)
        self._load_revision = 0
        self._start_load()

    # ------------------------------------------------------------ 组装
    def _build(self):
        self._build_header()

        ttk.Label(self.win, textvariable=self.status_var, style="Status.TLabel",
                  anchor=tk.W).pack(fill=tk.X, side=tk.BOTTOM)

        self.panes = tk.PanedWindow(self.win, orient=tk.HORIZONTAL, sashwidth=8,
                                   bg=COLORS["border"], bd=0, opaqueresize=False)
        self.panes.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        left = Card(self.panes, "网络清单", padding=10)
        right = Card(self.panes, "选中网络", padding=10)
        self.panes.add(left, minsize=280, width=440, stretch="never")
        self.panes.add(right, minsize=380, stretch="always")
        self.left_panel, self.right_panel = left, right

        self._build_filter(left.content)
        self._build_net_list(left.content)
        self.selection_label = ttk.Label(right.content, textvariable=self.selection_text,
                                         style="Value.TLabel", wraplength=500, justify=tk.LEFT)
        self.selection_label.pack(fill=tk.X, pady=(0, 8))
        right.content.bind("<Configure>", lambda event: self.selection_label.configure(
            wraplength=max(160, event.width-20)), add="+")
        self.detail_tabs = ttk.Notebook(right.content)
        self.detail_tabs.pack(fill=tk.BOTH, expand=True)
        self.preview_tab = ttk.Frame(self.detail_tabs, padding=6, style="Card.TFrame")
        self.coordinates_tab = ttk.Frame(self.detail_tabs, padding=6, style="Card.TFrame")
        self.summary_tab = ttk.Frame(self.detail_tabs, padding=6, style="Card.TFrame")
        for page, title in ((self.preview_tab, "图形预览"), (self.coordinates_tab, "逐项坐标"),
                            (self.summary_tab, "网络详情")):
            self.detail_tabs.add(page, text=title)
        self._build_summary(self.summary_tab)
        self._build_items(self.coordinates_tab)
        self._build_canvas(self.preview_tab)

    def _build_header(self):
        hdr = tk.Frame(self.win, bg=COLORS["header"])
        hdr.pack(fill=tk.X)

        box = tk.Frame(hdr, bg=COLORS["header"])
        box.pack(fill=tk.X, padx=16, pady=9)
        tk.Label(box, text="网络定位", bg=COLORS["header"],
                 fg=COLORS["header_text"], font=self._fonts["title"]).pack(anchor=tk.W)
        subtitle = tk.Label(box, text="按网络名查坐标 / 位置 / 外框长宽 (mm) · 使用本轮分析快照，无需手工导出",
                 bg=COLORS["header"], fg=COLORS["header_muted"],
                 font=self._fonts["subtitle"], anchor="w", justify="left", wraplength=680)
        subtitle.pack(anchor=tk.W, pady=(2, 0))
        box.bind("<Configure>", lambda event: subtitle.configure(wraplength=max(200, event.width-10)))

        actions = FlowBar(self.win, padding=(10, 3))
        actions.pack(fill=tk.X)
        self.fullscreen_button = actions.add(ttk.Button(actions, text="全屏 (F11)", command=self._toggle_fullscreen))
        actions.add(ttk.Button(actions, text="刷新快照", command=self._start_load))
        actions.add(ttk.Button(actions, text="数据来源", command=self._show_sources))
        actions.add(ttk.Button(actions, text="关闭", command=self._close))

    def _build_filter(self, parent):
        box = ttk.Frame(parent, style="Card.TFrame")
        box.pack(fill=tk.X, pady=(0, 8))
        self.source_combo = ttk.Combobox(box, textvariable=self.source_choice, state="readonly")
        self.source_combo.pack(fill=tk.X, pady=(0, 6))
        self.source_combo.bind("<<ComboboxSelected>>", self._source_selected)

        line1 = ttk.Frame(box, style="Card.TFrame")
        line1.pack(fill=tk.X)
        ttk.Label(line1, text="网络名筛选", style="FieldLabel.TLabel").pack(side=tk.LEFT)
        entry = ttk.Entry(line1, textvariable=self.filter_var)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
        entry.bind("<KeyRelease>", self._on_filter_key)
        entry.bind("<Return>", lambda e: self._apply_filter())

        line2 = FlowBar(box, style="Card.TFrame")
        line2.pack(fill=tk.X, pady=(6, 0))
        line2.add(ttk.Button(line2, text="MIPI/MIPN", style="Ghost.TButton",
                   command=lambda: self._quick_filter("MIP")))
        line2.add(ttk.Checkbutton(line2, text="只看差分对", variable=self.diff_only,
                         style="Card.TCheckbutton",
                         command=self._apply_filter))
        line2.add(ttk.Checkbutton(line2, text="只看有坐标", variable=self.only_geom,
                         style="Card.TCheckbutton",
                         command=self._apply_filter))
        line2.add(ttk.Button(line2, text="重置", style="Ghost.TButton", command=self._reset_filter))

    def _build_net_list(self, parent):
        head = ttk.Frame(parent, style="Card.TFrame")
        head.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(head, textvariable=self.count_var, style="CardHint.TLabel").pack(anchor=tk.W)
        hint = ttk.Label(head, textvariable=self.hint_var, style="CardHint.TLabel",
                         wraplength=380, justify=tk.LEFT)
        hint.pack(fill=tk.X)
        head.bind("<Configure>", lambda event: hint.configure(wraplength=max(120, event.width-12)))

        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill=tk.BOTH, expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        cols = (
            ("name", "网络名", 222, 150, "w"),
            ("class", "分类", 72, 56, "center"),
            ("pins", "引脚", 46, 40, "center"),
            ("vias", "过孔", 46, 40, "center"),
            ("traces", "走线", 46, 40, "center"),
            ("length", "长度mm", 62, 52, "e"),
        )
        self.tree = ttk.Treeview(frame, columns=[c[0] for c in cols],
                                 show="headings", height=12, selectmode="browse")
        for cid, head_text, width, minwidth, anchor in cols:
            self.tree.heading(cid, text=head_text)
            self.tree.column(cid, width=width, minwidth=minwidth, anchor=anchor)
        vsb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.tree.yview)
        hsb = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self.tree.tag_configure("nogeom", foreground=COLORS["faint"])
        self.tree.tag_configure("diff", foreground=COLORS["primary_dark"])
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda e: self._select_preview_tab())
        self.tree.bind("<Configure>", self._resize_net_columns)

    def _resize_net_columns(self, event):
        # Keep counts visible at ordinary widths; long names retain horizontal
        # scrolling instead of forcing the whole window beyond the display.
        minimum = {"name": 100, "class": 64, "pins": 38, "vias": 38, "traces": 38, "length": 65}
        available = max(event.width-4, sum(minimum.values()))
        spare = available-sum(minimum.values())
        for key, width in minimum.items():
            width += spare if key == "name" else 0
            self.tree.column(key, width=width, minwidth=minimum[key], stretch=False)

    def _build_summary(self, parent):
        from src.ui.responsive import scroll_workbench
        parent = scroll_workbench(parent, minimum=300)
        grid = ttk.Frame(parent, style="Card.TFrame")
        grid.pack(fill=tk.X, pady=(0, 4))
        fields = (
            ("name", "网络"), ("class", "分类/阻抗"), ("pair", "差分对"),
            ("layers", "层"), ("range_x", "X 范围"), ("range_y", "Y 范围"),
            ("size", "外框 宽×高"), ("center", "中心"), ("length", "走线总长"),
            ("width", "线宽"), ("counts", "引脚/孔/线"), ("source", "来源"),
        )
        for idx, (key, label) in enumerate(fields):
            row, col = idx, 0
            cell = ttk.Frame(grid, style="Card.TFrame")
            cell.grid(row=row, column=col, sticky="we", padx=(0, 10), pady=(0, 3))
            ttk.Label(cell, text=label + ":", style="FieldLabel.TLabel").pack(side=tk.LEFT)
            var = tk.StringVar(value="—")
            value_label = ttk.Label(cell, textvariable=var, style="Value.TLabel", anchor=tk.W,
                                    justify=tk.LEFT, wraplength=380)
            value_label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 0))
            cell.bind("<Configure>", lambda event, label=value_label: label.configure(
                wraplength=max(100, event.width-120)))
            self._summary_vars[key] = var
        grid.columnconfigure(0, weight=1)

    def _build_items(self, parent):
        bar = ttk.Frame(parent, style="Card.TFrame")
        bar.pack(fill=tk.X, pady=(2, 4))
        ttk.Label(bar, text="逐项坐标", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(bar, text="导出当前网络 CSV", style="Ghost.TButton",
                   command=self._export_csv).pack(side=tk.RIGHT)

        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill=tk.BOTH, expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        cols = (
            ("kind", "类型", 58, 48, "center"),
            ("layer", "层/面", 58, 46, "center"),
            ("x", "X(mm)", 68, 54, "e"),
            ("y", "Y(mm)", 68, 54, "e"),
            ("w", "宽(mm)", 58, 46, "e"),
            ("h", "高(mm)", 58, 46, "e"),
            ("length", "长(mm)", 62, 50, "e"),
            ("ref", "位号/引脚", 112, 70, "w"),
            ("pad", "焊盘栈", 74, 56, "w"),
        )
        self.items_tree = ttk.Treeview(frame, columns=[c[0] for c in cols],
                                       show="headings", height=5, selectmode="browse")
        for cid, head_text, width, minwidth, anchor in cols:
            self.items_tree.heading(cid, text=head_text)
            self.items_tree.column(cid, width=width, minwidth=minwidth, anchor=anchor)
        vsb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.items_tree.yview)
        hsb = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=self.items_tree.xview)
        self.items_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.items_tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="we")

    def _build_canvas(self, parent):
        bar = FlowBar(parent, style="Card.TFrame")
        bar.pack(fill=tk.X, pady=(6, 4))
        self.zoom_in_button = bar.add(ttk.Button(bar, text="放大 +", command=lambda: self._zoom(1.25)))
        self.zoom_out_button = bar.add(ttk.Button(bar, text="缩小 −", command=lambda: self._zoom(.8)))
        self.fit_button = bar.add(ttk.Button(bar, text="适应视图", command=self._fit_view))
        bar.add(ttk.Label(bar, textvariable=self.zoom_text))
        bar.add(ttk.Checkbutton(bar, text="显示板框", variable=self.show_outline,
                         style="Card.TCheckbutton",
                         command=self._redraw_canvas))
        bar.add(ttk.Checkbutton(bar, text="整板视野", variable=self.fit_board,
                         style="Card.TCheckbutton",
                         command=self._fit_view))
        ttk.Label(parent, text="滚轮缩放 · 左键拖动平移 · 双击适应视图 · F11 全屏 / Esc 退出 · 单位 mm，Y 向上",
                  style="CardHint.TLabel", wraplength=500).pack(fill=tk.X, pady=(0, 4))
        self.canvas = tk.Canvas(parent, bg="#FFFFFF", highlightthickness=1,
                                highlightbackground=COLORS["border"], bd=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind("<MouseWheel>", self._wheel_zoom)
        self.canvas.bind("<ButtonPress-1>", self._pan_start)
        self.canvas.bind("<B1-Motion>", self._pan_move)
        self.canvas.bind("<ButtonRelease-1>", lambda _event: setattr(self, "_pan_anchor", None))
        self.canvas.bind("<Double-1>", self._fit_view)

    # ------------------------------------------------------------ 读取
    def _start_load(self):
        inv = self.inventory_provider() if self.inventory_provider else self.analysis_inventory
        self.accept_inventory(inv)

    def accept_inventory(self, inv):
        self.analysis_inventory = inv
        self._clear_detail()
        _clear_tree(self.tree)
        self.inv = inv
        self.nets = []
        self.nets_by_name = {}
        self.source_inventories = {}
        if inv is None:
            self.source_choice.set("")
            self.source_combo.configure(values=())
            self.count_var.set("本轮尚无网络快照")
            self.status_var.set("请执行 PCB 分析；完成后自动显示网络名和可用坐标")
            self.hint_var.set("输入变化或重新分析时旧网络数据自动清除")
            return
        alternatives = inv.get("alternatives") or [inv]
        for index, candidate in enumerate(alternatives, 1):
            label = f"{index}. {candidate.get('name_source') or '未取得网络'}"
            self.source_inventories[label] = candidate
        self.source_combo.configure(values=tuple(self.source_inventories))
        self.source_choice.set(next((key for key, value in self.source_inventories.items()
                                     if value.get("name_source") == inv.get("name_source")), ""))
        self._loaded(inv)

    def _source_selected(self, _event=None):
        candidate = self.source_inventories.get(self.source_choice.get())
        if candidate is not None:
            self._clear_detail()
            self._loaded(candidate)

    def _loaded(self, inv):
        self.inv = inv
        self.nets = inv.get("nets") or []
        self.nets_by_name = {n["name"]: n for n in self.nets}
        self._apply_filter()

        geo = inv.get("geometry_net_count") or 0
        sources = inv.get("sources") or []
        text = f"网络 {len(self.nets)} 个 · 有坐标 {geo} 个 · 本轮来源 {len(sources)} 个"
        if not inv.get("has_geometry"):
            text += " · 无明确网络坐标；详见来源提示，不猜测网络归属"
        self.status_var.set(text)
        warnings = inv.get("warnings") or []
        if warnings:
            self.hint_var.set("提示: " + warnings[0])
        else:
            self.hint_var.set("")

        first = next((n for n in self.nets if n.get("has_geometry")), None)
        if first is None:
            first = self.nets[0] if self.nets else None
        if first:
            self.tree.selection_set(first["name"])
            self.tree.focus(first["name"])
            self.tree.see(first["name"])

    def _failed(self, exc):
        self.status_var.set("读取失败")
        self.hint_var.set(str(exc))
        messagebox.showerror("网络定位", f"读取网络/坐标失败:\n{exc}", parent=self.win)

    # ------------------------------------------------------------ 筛选
    def _on_filter_key(self, _event=None):
        if self._filter_job is not None:
            try:
                self.win.after_cancel(self._filter_job)
            except tk.TclError:
                pass
        self._filter_job = self.win.after(220, self._apply_filter)

    def _quick_filter(self, text):
        self.filter_var.set(text)
        self.only_geom.set(False)
        self.diff_only.set(False)
        self._apply_filter()

    def _reset_filter(self):
        self.filter_var.set("")
        self.only_geom.set(False)
        self.diff_only.set(False)
        self._apply_filter()

    def _apply_filter(self):
        self._filter_job = None
        if not self.inv:
            return
        selected = self.selected["name"] if self.selected else ""
        self.filtered = net_locate.find_nets(
            self.inv, self.filter_var.get(), only_geometry=self.only_geom.get(),
            diff_only=self.diff_only.get())
        _clear_tree(self.tree)
        shown = self.filtered[:_MAX_TREE_ROWS]
        for net in shown:
            self._insert_net(net)
        suffix = ""
        if len(self.filtered) > len(shown):
            suffix = f" (只显示前 {_MAX_TREE_ROWS} 个)"
        self.count_var.set(f"显示 {len(shown)} / 共 {len(self.nets)} 个网络{suffix}")

        keep_name = selected if selected in {n["name"] for n in self.filtered} else ""
        if not keep_name and self.filtered:
            keep_name = self.filtered[0]["name"]
        if keep_name and keep_name in self.nets_by_name:
            try:
                self.tree.selection_set(keep_name)
                self.tree.focus(keep_name)
                self.tree.see(keep_name)
            except tk.TclError:
                pass
        elif not self.filtered:
            self._clear_detail()

    def _insert_net(self, net):
        tags = []
        if not net.get("has_geometry"):
            tags.append("nogeom")
        if net.get("pair"):
            tags.append("diff")
        self.tree.insert("", tk.END, iid=net["name"], tags=tuple(tags), values=(
            net["name"], net.get("class") or "—",
            net.get("pins", 0), net.get("vias", 0), net.get("traces", 0),
            _fmt(net.get("trace_length_mm"), 2) if net.get("traces") else "未获取",
        ))

    # ------------------------------------------------------------ 选中
    def _on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        self.selected = self.nets_by_name.get(sel[0])
        self._render_detail()

    def _select_preview_tab(self):
        if self.selected:
            self.detail_tabs.select(self.preview_tab)
            self._fit_view()

    def _clear_detail(self):
        self.selected = None
        self.viewport.reset()
        self.zoom_text.set("100%")
        self.selection_text.set("请选择网络；图形保留来源坐标原点")
        for var in self._summary_vars.values():
            var.set("—")
        _clear_tree(self.items_tree)
        self.canvas.delete("all")

    def _render_detail(self):
        net = self.selected
        if not net:
            self._clear_detail()
            return
        bbox = net.get("bbox") or {}
        center = net.get("center") or {}
        imp = net.get("impedance_ohm")
        class_text = net.get("class") or "—"
        if imp:
            class_text += f" · {imp:g}Ω"
        self._summary_vars["name"].set(net["name"])
        self._summary_vars["class"].set(class_text)
        self._summary_vars["pair"].set(net.get("pair") or "—")
        self._summary_vars["layers"].set(" / ".join(net.get("layers") or []) or "—")
        self._summary_vars["range_x"].set(
            f"{_fmt(bbox.get('x_min'))} ~ {_fmt(bbox.get('x_max'))}" if bbox else "—")
        self._summary_vars["range_y"].set(
            f"{_fmt(bbox.get('y_min'))} ~ {_fmt(bbox.get('y_max'))}" if bbox else "—")
        self._summary_vars["size"].set(
            f"{_fmt(bbox.get('w_mm'))} × {_fmt(bbox.get('h_mm'))}" if bbox else "—")
        self._summary_vars["center"].set(
            f"({_fmt(center.get('x'))}, {_fmt(center.get('y'))})" if center else "—")
        self._summary_vars["length"].set(_fmt(net.get("trace_length_mm")))
        if not net.get("traces"):
            self._summary_vars["length"].set("未获取")
        if net.get("width_min_mm") is not None:
            self._summary_vars["width"].set(
                f"{_fmt(net['width_min_mm'], 3)} ~ {_fmt(net['width_max_mm'], 3)}")
        else:
            self._summary_vars["width"].set("—")
        self._summary_vars["counts"].set(
            f"{net.get('pins', 0)} / {net.get('vias', 0)} / {net.get('traces', 0)}")
        sources = (self.inv or {}).get("sources") or []
        self._summary_vars["source"].set(f"{len(sources)} 个文件")
        self.selection_text.set(f"{net['name']}  ·  外框 {self._summary_vars['size'].get()} mm  ·  中心 {self._summary_vars['center'].get()}")
        self.viewport.reset()
        self.zoom_text.set("100%")

        _clear_tree(self.items_tree)
        items = net.get("items") or []
        for item in items[:_MAX_ITEM_ROWS]:
            kind = item.get("kind", "")
            if kind == "TRACE":
                self.items_tree.insert("", tk.END, values=(
                    "走线", item.get("layer", "—"),
                    _fmt(item.get("x1_mm")), _fmt(item.get("y1_mm")),
                    _fmt(item.get("width_mm"), 3), "",
                    _fmt(item.get("length_mm")), "", ""))
            else:
                ref = item.get("refdes", "")
                if item.get("pin"):
                    ref = f"{ref}.{item['pin']}" if ref else str(item["pin"])
                self.items_tree.insert("", tk.END, values=(
                    "引脚" if kind == "PIN" else "铜图元" if kind == "SHAPE" else "过孔",
                    item.get("layer") or item.get("side") or "—",
                    _fmt(item.get("x_mm")), _fmt(item.get("y_mm")),
                    _fmt(item.get("w_mm")), _fmt(item.get("h_mm")), "",
                    ref, item.get("padstack", "")))
        if len(items) > _MAX_ITEM_ROWS:
            self.items_tree.insert("", tk.END, values=(
                "…", "", "", "", "", "", "",
                f"共 {len(items)} 项, 只显示前 {_MAX_ITEM_ROWS} 项", ""))

        self._redraw_canvas()

    # ------------------------------------------------------------ 画布
    def _toggle_fullscreen(self, _event=None):
        if self._fullscreen:
            return self._exit_fullscreen()
        self._restore_geometry = self.win.geometry()
        self._restore_state = self.win.state()
        self.win.attributes("-fullscreen", True)
        self._fullscreen = True
        self.fullscreen_button.configure(text="退出全屏 (Esc)")
        return "break"

    def _exit_fullscreen(self, _event=None):
        if self._fullscreen:
            self.win.attributes("-fullscreen", False)
            self.win.state("normal")
            if self._restore_geometry:
                self.win.geometry(self._restore_geometry)
            if self._restore_state == "zoomed":
                self.win.state("zoomed")
            self._fullscreen = False
            self.fullscreen_button.configure(text="全屏 (F11)")
        return "break"

    def _fit_view(self, _event=None):
        self.viewport.reset()
        self.zoom_text.set("100%")
        self._redraw_canvas()
        return "break"

    def _zoom(self, factor, anchor=None):
        self.viewport.zoom_by(factor, anchor)
        self.zoom_text.set(f"{self.viewport.zoom*100:.0f}%")
        self._redraw_canvas()
        return "break"

    def _wheel_zoom(self, event):
        return self._zoom(1.25 if event.delta > 0 else .8, (event.x, event.y))

    def _pan_start(self, event):
        self.canvas.focus_set()
        self._pan_anchor = (event.x, event.y)

    def _pan_move(self, event):
        if self._pan_anchor is not None:
            x, y = self._pan_anchor
            self.viewport.pan_by(event.x-x, event.y-y)
            self._pan_anchor = (event.x, event.y)
            self._schedule_canvas()

    def _schedule_canvas(self):
        if self._canvas_job is None:
            self._canvas_job = self.win.after(25, self._redraw_canvas)

    def _on_canvas_resize(self, _event=None):
        if self._canvas_job is not None:
            try:
                self.win.after_cancel(self._canvas_job)
            except tk.TclError:
                pass
        # Resize must use the final widget size before its next paint. A delayed
        # 120ms draw left old scale/content clipped in the newly sized canvas.
        self._canvas_job = self.win.after_idle(self._redraw_canvas)

    def _layer_color(self, layer: str) -> str:
        if layer not in self._layer_colors:
            self._layer_colors[layer] = _LAYER_COLORS[
                len(self._layer_colors) % len(_LAYER_COLORS)]
        return self._layer_colors[layer]

    def _redraw_canvas(self):
        if self._canvas_job is not None:
            self.win.after_cancel(self._canvas_job)
        self._canvas_job = None
        canvas = getattr(self, "canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        net = self.selected
        if not net:
            canvas.create_text(16, 16, anchor=tk.NW, text="选中一个网络后在这里看图形",
                               fill=COLORS["muted"], font=self._fonts["ui"])
            return
        bbox = net.get("bbox")
        if not bbox:
            canvas.create_text(16, 16, anchor=tk.NW,
                                text=f"网络 {net['name']} 没有带 NET 的坐标数据\n"
                                     "本轮原生提取/ODB++/Gerber X2 未提供明确网络坐标；不会猜测位置",
                               fill=COLORS["warn"], font=self._fonts["ui"], width=520)
            return

        width = max(canvas.winfo_width(), 200)
        height = max(canvas.winfo_height(), 160)
        board = (self.inv or {}).get("board") or {}
        outline = (board.get("outline") or []) if self.show_outline.get() else []
        wx0, wy0, wx1, wy1 = bbox["x_min"], bbox["y_min"], bbox["x_max"], bbox["y_max"]
        # 默认只框住网络 (小网络才看得见); 勾「整板视野」才缩到整板
        if self.fit_board.get() and outline:
            xs = [p[0] for line in outline for p in line]
            ys = [p[1] for line in outline for p in line]
            if xs and ys:
                wx0, wx1 = min(wx0, min(xs)), max(wx1, max(xs))
                wy0, wy1 = min(wy0, min(ys)), max(wy1, max(ys))
        self.viewport.configure((wx0, wy0, wx1, wy1), width, height)
        scale = self.viewport.scale

        def sx(x):
            return self.viewport.screen(x, 0)[0]

        def sy(y):
            return self.viewport.screen(0, y)[1]

        if outline:
            for line in outline:
                pts = []
                for x, y in line:
                    pts.extend((sx(x), sy(y)))
                if len(pts) >= 4:
                    canvas.create_line(*pts, fill="#CBD5E1", width=1)

        for item in net.get("items") or []:
            kind = item.get("kind")
            if kind == "TRACE":
                x1, y1 = item.get("x1_mm"), item.get("y1_mm")
                x2, y2 = item.get("x2_mm"), item.get("y2_mm")
                if None in (x1, y1, x2, y2):
                    continue
                thick = max(1, (item.get("width_mm") or 0.1) * scale)
                if (max(sx(x1), sx(x2))+thick < 0 or min(sx(x1), sx(x2))-thick > width or
                        max(sy(y1), sy(y2))+thick < 0 or min(sy(y1), sy(y2))-thick > height):
                    continue
                canvas.create_line(sx(x1), sy(y1), sx(x2), sy(y2),
                                   fill=self._layer_color(item.get("layer") or "—"),
                                   width=thick, capstyle="round")
            elif kind in ("PIN", "VIA", "SHAPE"):
                x, y = item.get("x_mm"), item.get("y_mm")
                if x is None or y is None:
                    continue
                size = max((item.get("w_mm") or .2)*scale, (item.get("h_mm") or .2)*scale, 8)
                if sx(x)+size < 0 or sx(x)-size > width or sy(y)+size < 0 or sy(y)-size > height:
                    continue
                if kind in ("PIN", "SHAPE"):
                    w = max((item.get("w_mm") or 0.2) * scale, 3)
                    h = max((item.get("h_mm") or 0.2) * scale, 3)
                    canvas.create_rectangle(sx(x) - w / 2, sy(y) - h / 2,
                                            sx(x) + w / 2, sy(y) + h / 2,
                                            outline="#B91C1C", fill="#F87171")
                else:
                    r = 3.5
                    canvas.create_oval(sx(x) - r, sy(y) - r, sx(x) + r, sy(y) + r,
                                       outline="#15803D", fill="#BBF7D0")

        canvas.create_rectangle(sx(bbox["x_min"]), sy(bbox["y_max"]),
                                sx(bbox["x_max"]), sy(bbox["y_min"]),
                                outline=COLORS["primary"], dash=(5, 3), width=1.4, tags=("net-bounds",))
        cx = (bbox["x_min"] + bbox["x_max"]) / 2.0
        cy = (bbox["y_min"] + bbox["y_max"]) / 2.0
        canvas.create_line(sx(cx) - 6, sy(cy), sx(cx) + 6, sy(cy), fill=COLORS["primary"])
        canvas.create_line(sx(cx), sy(cy) - 6, sx(cx), sy(cy) + 6, fill=COLORS["primary"])

        canvas.create_rectangle(0, 0, width, 30, fill="white", outline="")
        canvas.create_text(10, 8, anchor=tk.NW, width=max(100, width-20),
                           text=f"{net['name']}  外框 {_fmt(bbox['w_mm'])} × "
                                f"{_fmt(bbox['h_mm'])} mm  中心 ({_fmt(cx)}, {_fmt(cy)})",
                           fill=COLORS["text"], font=self._fonts["ui_bold"])
        vx0, vy1 = self.viewport.world(0, 0)
        vx1, vy0 = self.viewport.world(width, height)
        canvas.create_rectangle(0, height-26, width, height, fill="white", outline="")
        canvas.create_text(10, height - 8, anchor=tk.SW,
                           text=f"X {_fmt(vx0)}~{_fmt(vx1)}  Y {_fmt(vy0)}~{_fmt(vy1)} mm"
                                f"   (1 px ≈ {1.0 / scale:.3g} mm)",
                           fill=COLORS["muted"], font=self._fonts["small"])

    # ------------------------------------------------------------ 数据来源
    def _show_sources(self):
        inv = self.inv
        if not inv:
            messagebox.showinfo("数据来源", "还没有读取到数据", parent=self.win)
            return
        lines = [f"网络名来源: {inv.get('name_source', '')}", ""]
        lines.append("坐标文件:")
        if inv.get("sources"):
            for src in inv["sources"]:
                state = f"错误: {src['error']}" if src.get("error") else \
                    f"{src.get('count', 0)} 条 / {src.get('nets', 0)} 个网络"
                lines.append(f"  · {src.get('file', '')} [{src.get('kind', '')}] {state}")
        else:
            lines.append("  (没有找到带 NET 的坐标文件)")
        if inv.get("warnings"):
            lines.append("")
            lines.append("说明 / 警告:")
            lines.extend(f"  · {w}" for w in inv["warnings"])
        board = inv.get("board") or {}
        if board.get("ok"):
            lines.append("")
            lines.append(f"板框参照: {board.get('width_mm')} × {board.get('height_mm')} mm")
        messagebox.showinfo("数据来源", "\n".join(lines), parent=self.win)

    # ------------------------------------------------------------ 动作
    def _export_csv(self):
        net = self.selected
        if not net:
            messagebox.showinfo("提示", "请先选中一个网络", parent=self.win)
            return
        path = filedialog.asksaveasfilename(
            title="导出网络坐标",
            defaultextension=".csv",
            initialfile=f"网络_{_safe_filename(net['name'])}.csv",
            filetypes=[("CSV", "*.csv"), ("所有文件", "*.*")], parent=self.win)
        if not path:
            return
        self.tasks.submit("net-report", lambda: net_locate.export_net_csv(net, path),
                          lambda _: messagebox.showinfo("导出完成", f"已导出:\n{path}", parent=self.win),
                          lambda error: messagebox.showerror("导出失败", error, parent=self.win))

    # ------------------------------------------------------------ 生命周期
    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self.win:
            return
        self._alive = False
        for name in ("_filter_job", "_canvas_job"):
            job = getattr(self, name, None)
            if job is not None:
                self.win.after_cancel(job)
                setattr(self, name, None)

    def _close(self):
        self._alive = False
        try:
            self.win.destroy()
        except tk.TclError:
            pass


def open_net_locate(master, brd_path: str = "", out_dir: str = "", files=None,
                    inventory=None, inventory_provider=None):
    """从 Evan_DFM 打开网络定位窗口; 窗口保持非模态, 便于和主界面来回对照。"""
    old = getattr(master, "_net_locate_dialog", None)
    if old is not None and getattr(old, "_alive", False):
        same = os.path.abspath(old.brd_path or "") == os.path.abspath(brd_path or "")
        if same:
            old.inventory_provider = inventory_provider
            old.accept_inventory(inventory)
            try:
                old.win.deiconify()
                old.win.lift()
                old.win.focus_force()
            except tk.TclError:
                pass
            return old
        old._close()
    dialog = NetLocateDialog(master, brd_path=brd_path, out_dir=out_dir, files=files,
                             inventory=inventory, inventory_provider=inventory_provider)
    try:
        master._net_locate_dialog = dialog
    except Exception:  # noqa: BLE001
        pass
    return dialog
