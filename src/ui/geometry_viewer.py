"""Gerber / ODB++ 图形查看器：后台光栅化 + 单张位图替换，避免逐条重绘的卡顿与残影。

渲染只在后台线程算 PNG 字节，Tk 侧只替换一整张图片；视野变化用 after 合并成一次请求，
过期帧按 revision 丢弃，所以拖动、滚轮放大不会留下上一帧，也不会排队几十次重绘。
"""
import queue
import threading
from copy import deepcopy
from io import BytesIO

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from src.application.geometry_view import pan_viewport, viewport, zoom_viewport
from src.ui.theme import COLORS

ROLE_LABELS = {"copper": "铜层", "mask": "阻焊", "paste": "锡膏", "silkscreen": "丝印",
               "outline": "板框", "drill": "钻孔", "unknown": "其他"}


class GeometryViewer(ttk.Frame):
    def __init__(self, master, on_close=None):
        super().__init__(master, style="Card.TFrame", padding=(8, 6))
        self.on_close = on_close
        self.model = None
        self.area = None
        self.revision = 0
        self._job = None
        self._settle_job = None
        self._poll_id = None
        self._photo = None
        self._drag = None
        self._alive = True
        self._fullscreen = False
        self._window_geometry = None
        self._interactive = False
        self._requests = queue.Queue(maxsize=1)
        self._results = queue.Queue(maxsize=1)
        self._worker = None
        self.bind("<Destroy>", self._destroyed, add="+")

        bar = ttk.Frame(self, style="Card.TFrame", padding=(4, 4, 4, 8))
        bar.pack(fill=tk.X)
        for label, command, width in (("适应窗口", self.fit, 10), ("＋", lambda: self._zoom(1.6), 4),
                                      ("－", lambda: self._zoom(1 / 1.6), 4), ("全屏", self.toggle_fullscreen, 10)):
            ttk.Button(bar, text=label, width=width, command=command).pack(side=tk.LEFT, padx=(0, 4))
        self.scale_var = tk.StringVar(value="未载入图形")
        self.cursor_var = tk.StringVar(value="X —   Y — mm")
        ttk.Label(bar, textvariable=self.cursor_var, style="CardHint.TLabel").pack(side=tk.RIGHT, padx=12)
        ttk.Label(bar, textvariable=self.scale_var, style="CardHint.TLabel").pack(side=tk.RIGHT)
        self.status_var = tk.StringVar(value="滚轮缩放、拖动平移、双击适应窗口；图形仅用于查看，不参与判定")
        ttk.Label(self, textvariable=self.status_var, style="CardHint.TLabel", wraplength=980,
                  justify=tk.LEFT).pack(fill=tk.X, pady=(4, 2))

        body = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)
        side = ttk.Frame(body, style="Card.TFrame", width=248, padding=(0, 0, 8, 0))
        body.add(side, weight=0)
        side.columnconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)
        side.rowconfigure(3, weight=1)
        layer_tools = ttk.Frame(side, style="Card.TFrame")
        layer_tools.grid(row=0, column=0, sticky="ew", pady=(4, 6))
        ttk.Label(layer_tools, text="图层", style="CardTitle.TLabel").pack(side=tk.LEFT)
        layer_actions = ttk.Menubutton(layer_tools, text="显隐 ▾", width=8)
        menu = tk.Menu(layer_actions, tearoff=0)
        for label, mode in (("全部显示", "all"), ("全部隐藏", "none"), ("仅铜层", "copper")):
            menu.add_command(label=label, command=lambda mode=mode: self.set_layer_mode(mode))
        layer_actions.configure(menu=menu)
        layer_actions.pack(side=tk.RIGHT)
        layer_host = ttk.Frame(side, style="Card.TFrame")
        layer_host.grid(row=1, column=0, sticky="nsew")
        self.layers = ttk.Treeview(layer_host, columns=("role", "features", "points"),
                                   displaycolumns=("role",), show="tree headings", height=4)
        self.layers.heading("#0", text="点选切换显隐")
        self.layers.column("#0", width=165, minwidth=100)
        for key, title, width in (("role", "角色", 64), ("features", "图形数", 66), ("points", "显示点数", 78)):
            self.layers.heading(key, text=title)
            self.layers.column(key, width=width, minwidth=44, anchor="e")
        self.layers.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sy = ttk.Scrollbar(layer_host, orient=tk.VERTICAL, command=self.layers.yview)
        sy.pack(side=tk.RIGHT, fill=tk.Y)
        self.layers.configure(yscrollcommand=sy.set)
        self.layers.bind("<Button-1>", self._layer_click)
        issue_tools = ttk.Frame(side, style="Card.TFrame")
        issue_tools.grid(row=2, column=0, sticky="ew", pady=(10, 6))
        ttk.Label(issue_tools, text="问题定位", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(issue_tools, text="›", width=3, command=lambda: self.step_issue(1)).pack(side=tk.RIGHT)
        ttk.Button(issue_tools, text="‹", width=3, command=lambda: self.step_issue(-1)).pack(side=tk.RIGHT, padx=4)
        issue_host = ttk.Frame(side, style="Card.TFrame")
        issue_host.grid(row=3, column=0, sticky="nsew")
        self.issues = ttk.Treeview(issue_host, columns=("item", "xy"), show="headings", height=4)
        for key, title, width in (("item", "问题", 145), ("xy", "X / Y mm", 90)):
            self.issues.heading(key, text=title)
            self.issues.column(key, width=width, minwidth=60)
        self.issues.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sy = ttk.Scrollbar(issue_host, orient=tk.VERTICAL, command=self.issues.yview)
        sy.pack(side=tk.RIGHT, fill=tk.Y)
        self.issues.configure(yscrollcommand=sy.set)
        self.issues.bind("<<TreeviewSelect>>", self._issue_selected)

        self.canvas = tk.Canvas(body, bg="#101820", highlightthickness=1, highlightbackground=COLORS["border"])
        body.add(self.canvas, weight=1)
        self._image = self.canvas.create_image(0, 0, anchor="nw", image="")
        self.canvas.bind("<Configure>", lambda _event: self._schedule())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", lambda event: self._wheel(event, 1.25))
        self.canvas.bind("<Button-5>", lambda event: self._wheel(event, 1 / 1.25))
        self.canvas.bind("<ButtonPress-1>", self._grab)
        self.canvas.bind("<B1-Motion>", self._move)
        self.canvas.bind("<ButtonRelease-1>", lambda _event: self._settle())
        self.canvas.bind("<Double-1>", lambda _event: self.fit())
        self.canvas.bind("<Motion>", self._cursor_moved)
        self.canvas.bind("<Leave>", lambda _event: self.cursor_var.set("X —   Y — mm"))
        self.bind("<KeyRelease-Escape>", lambda _event: self._exit_fullscreen())
        self._empty = self.canvas.create_text(32, 48, anchor="nw", fill="#A7B4C2",
                                             text="尚未载入版图\n\n从数据源读取图形，或载入本轮分析结果。\n也可点击「演示板」查看交互效果。")

    # ------------------------------------------------------------------ 数据
    def set_model(self, model, title=""):
        self.revision += 1
        if self._settle_job is not None:
            self.after_cancel(self._settle_job)
            self._settle_job = None
        self._interactive = False
        self._drag = None
        self.canvas.itemconfigure(self._image,image="")
        self._photo = None
        if self._empty is not None:
            self.canvas.delete(self._empty)
            self._empty = None
        self.model = deepcopy(model)
        model = self.model
        self._source_signature = self._source_stats(model)
        self.area = viewport(model)
        self.layers.delete(*self.layers.get_children())
        for layer in (model or {}).get("layers", []):
            family = str(layer.get("role", "")).split("_")[0].split("/")[-1]
            self.layers.insert("", tk.END, iid=layer["name"],
                               text=("● " if layer.get("visible") else "○ ") + layer["name"],
                               values=(ROLE_LABELS.get(family, family), layer.get("features", 0),
                                       layer.get("points", 0)))
        self.issues.delete(*self.issues.get_children())
        for issue in (model or {}).get("issues", []):
            self.issues.insert("", tk.END, iid=str(issue["index"]),
                               values=(f"{issue['index']}. {issue['label']}", f"{issue['x_mm']:g} / {issue['y_mm']:g}"))
        notes = [str(row) for row in (model or {}).get("notes", [])[:2]]
        warnings = [str(row) for row in (model or {}).get("warnings", [])[:2]]
        text = str(title or "")
        for row in notes + warnings:
            if row not in text:  # 调用方已把说明带进来时不重复拼接
                text = (text + "；" + row) if text else row
        self.status_var.set(text or "滚轮缩放、拖动平移、双击适应窗口；图形仅用于查看，不参与判定")
        self._ensure_worker()
        self._schedule(immediate=True)

    def clear_model(self, message="尚未载入版图"):
        self.revision += 1
        for handle in (self._job, self._settle_job):
            if handle is not None:
                self.after_cancel(handle)
        self._job = self._settle_job = None
        self._interactive = False
        self._drag = None
        self.model = self.area = self._photo = None
        self.canvas.itemconfigure(self._image, image="")
        if self._empty is None:
            self._empty = self.canvas.create_text(32, 48, anchor="nw", fill="#A7B4C2", text=message)
        else:
            self.canvas.itemconfigure(self._empty, text=message, state="normal")
        self.layers.delete(*self.layers.get_children())
        self.issues.delete(*self.issues.get_children())
        self.scale_var.set("未载入图形")
        self.status_var.set(message)

    def _cursor_moved(self, event):
        point = self._to_mm(event.x, event.y)
        if point:
            self.cursor_var.set(f"X {point[0]:.3f}   Y {point[1]:.3f} mm")

    def set_layer_mode(self, mode):
        if not self.model:
            return
        layers = []
        for layer in self.model["layers"]:
            visible = mode == "all" or (mode == "copper" and str(layer.get("role", "")).startswith("copper"))
            layers.append(dict(layer, visible=visible))
            self.layers.item(layer["name"], text=("● " if visible else "○ ") + layer["name"])
        self.model = dict(self.model, layers=layers)
        self._schedule(immediate=True)

    def step_issue(self, delta):
        rows = self.issues.get_children()
        if not rows:
            return
        selected = self.issues.selection()
        index = rows.index(selected[0]) if selected else (-1 if delta > 0 else 0)
        item = rows[(index+delta) % len(rows)]
        self.issues.selection_set(item)
        self.issues.see(item)

    def visible_layer_names(self):
        if not self.model:
            return []
        return [layer["name"] for layer in self.model["layers"] if layer.get("visible")]

    # ------------------------------------------------------------------ 交互
    def fit(self):
        self.area = viewport(self.model)
        self._schedule(immediate=True)

    def _zoom(self, factor, anchor=None):
        if not self.area:
            return
        self.area = zoom_viewport(self.area, factor, anchor)
        self._schedule()

    def _wheel(self, event, factor=None):
        if not self.area:
            return
        self._interactive = True
        self._zoom(factor or (1.25 if event.delta > 0 else 1 / 1.25), self._to_mm(event.x, event.y))
        if self._settle_job is not None:
            self.after_cancel(self._settle_job)
        self._settle_job = self.after(180, self._settle)

    def _grab(self, event):
        self._drag = (event.x, event.y)
        self._interactive = True

    def _move(self, event):
        if not self._drag or not self.area:
            return
        previous = self._to_mm(*self._drag)
        current = self._to_mm(event.x, event.y)
        if previous is None or current is None:
            return
        self.area = pan_viewport(self.area, (previous[0]-current[0], previous[1]-current[1]))
        self._drag = (event.x, event.y)
        self._schedule()

    def _settle(self):
        if self._settle_job is not None:
            self.after_cancel(self._settle_job)
            self._settle_job = None
        self._drag = None
        self._interactive = False
        self._schedule(immediate=True)

    def _to_mm(self, px, py):
        if not self.area:
            return None
        width = max(self.canvas.winfo_width(), 64)
        height = max(self.canvas.winfo_height(), 64)
        scale = min((width - 16) / max(self.area[2] - self.area[0], 1e-6),
                    (height - 40) / max(self.area[3] - self.area[1], 1e-6))
        offset_x = (width - (self.area[2] - self.area[0]) * scale) / 2
        offset_y = (height - (self.area[3] - self.area[1]) * scale) / 2 + 16
        return (self.area[0] + (px - offset_x) / scale, self.area[3] - (py - offset_y) / scale)

    def _layer_click(self, event):
        row = self.layers.identify_row(event.y)
        if not row:
            return
        self.toggle_layer(row)

    def toggle_layer(self, name):
        """切换图层显隐；单独暴露给测试与键盘操作，不依赖鼠标命中坐标。"""
        if not self.model:
            return
        layer = next((row for row in self.model["layers"] if row["name"] == name), None)
        if layer is None:
            return
        # Copy-on-write: requests already submitted keep an immutable model view.
        self.model = dict(self.model, layers=[dict(row) for row in self.model["layers"]])
        layer = next(row for row in self.model["layers"] if row["name"] == name)
        layer["visible"] = not layer["visible"]
        if self.layers.exists(name):
            self.layers.item(name, text=("● " if layer["visible"] else "○ ") + name)
        self._schedule(immediate=True)
        return layer["visible"]

    def render_now(self):
        """同步渲染一次（供诊断/测试使用）；正常交互仍走后台线程。"""
        from src.application.geometry_view import render_view
        size = (max(self.canvas.winfo_width(), 64), max(self.canvas.winfo_height(), 64))
        layers = [layer for layer in self.model["layers"] if layer["name"] in self.visible_layer_names()]
        return render_view(self.model, self.area, size, layers=layers)

    def _issue_selected(self, _event=None):
        chosen = self.issues.selection()
        if not chosen or not self.model or not self.area:
            return
        issue = next((row for row in self.model["issues"] if str(row["index"]) == chosen[0]), None)
        if not issue:
            return
        self.focus_point(issue["x_mm"], issue["y_mm"])

    def focus_point(self, x, y):
        if not self.area:
            return
        span = max(self.area[2] - self.area[0], 10) / 4
        self.area = [x-span, y-span, x+span, y+span]
        self._schedule(immediate=True)

    def toggle_fullscreen(self):
        top = self.winfo_toplevel()
        self._fullscreen = not self._fullscreen
        if self._fullscreen:
            self._window_geometry = top.geometry()
        top.attributes("-fullscreen", self._fullscreen)
        if not self._fullscreen:
            top.geometry(self._window_geometry or "1180x760")
        self._schedule(immediate=True)
        return self._fullscreen

    def _exit_fullscreen(self):
        if self._fullscreen:
            self.toggle_fullscreen()

    # ------------------------------------------------------------------ 渲染
    def _schedule(self, immediate=False):
        if not self.model or not self.winfo_exists():
            return
        self.revision += 1  # Invalidate old frame immediately, not after debounce.
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                self._job = None
        self._job = None
        try:
            self._job = self.after(30 if immediate else (60 if self._interactive else 120), self._request)
        except tk.TclError:
            pass

    def _request(self):
        self._job = None
        if not self._alive or not self.model or not self.winfo_exists():
            return
        width = max(self.canvas.winfo_width(), 64)
        height = max(self.canvas.winfo_height(), 64)
        size = (width, height) if not self._interactive else (max(200, width // 3), max(140, height // 3))
        if not self.area:
            return
        self._latest_put(self._requests, (self.revision, list(self.area), tuple(size),
                         tuple(self.visible_layer_names()), self.model, self._interactive))
        self._ensure_worker()

    @staticmethod
    def _latest_put(target, value):
        while True:
            try:
                target.put_nowait(value)
                return
            except queue.Full:
                try:
                    target.get_nowait()
                except queue.Empty:
                    pass

    def _ensure_worker(self):
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._render_loop, daemon=True)
            self._worker.start()
        if self._poll_id is None and self.winfo_exists():
            self._poll_id = self.after(40, self._drain)

    def _render_loop(self):
        from src.application import geometry_view
        while True:
            try:
                revision, area, size, names, model, interactive = self._requests.get(timeout=.25)
            except queue.Empty:
                if not self._alive:
                    return
                continue
            if not self._alive:
                return
            if revision != self.revision:
                continue
            try:
                if model.get("input_fingerprints") and self._source_stats(model) != self._source_signature:
                    raise ValueError("来源已变化，请重新导入；旧问题坐标不叠加到新版本")
                layers = [layer for layer in model["layers"] if layer["name"] in names]
                # 每次按模块属性取函数：测试/诊断替换实现后，后台线程不会继续用旧绑定。
                data, stats = geometry_view.render_view(model, area, size, layers=layers)
                stats["interactive_frame"] = interactive
                outcome = (revision, "ok", data, stats, size)
            except Exception as exc:  # noqa: BLE001  渲染失败要说明原因，不能留旧帧冒充当前视野
                outcome = (revision, "error", str(exc), None, size)
            if revision == self.revision and self._alive:
                self._latest_put(self._results, outcome)

    def _drain(self):
        self._poll_id = None
        if not self._alive:
            return
        latest = None
        while True:
            try:
                outcome = self._results.get_nowait()
            except queue.Empty:
                break
            latest = outcome
        if latest is not None:
            revision, kind, payload, stats, size = latest
            if revision == self.revision and self.winfo_exists():
                if kind == "error":
                    self.canvas.itemconfigure(self._image, image="")
                    self._photo = None
                    self.scale_var.set("渲染失败")
                    self.status_var.set("图形渲染失败：" + payload + "；未显示旧帧冒充当前视野")
                else:
                    try:
                        # 绑定到本画布的 Tcl 解释器，避免多根窗口时图片句柄错位。
                        image = Image.open(BytesIO(payload))
                        if stats.get("interactive_frame"):
                            image = image.resize((max(self.canvas.winfo_width(), 64),
                                                  max(self.canvas.winfo_height(), 64)), Image.Resampling.BILINEAR)
                        new_photo = ImageTk.PhotoImage(image, master=self.canvas)
                        self.canvas.itemconfigure(self._image, image=new_photo)
                        self._photo = new_photo
                        self.canvas.coords(self._image, 0, 0)
                    except tk.TclError as exc:
                        self._photo = None
                        self.status_var.set("图形已渲染但窗口状态变化，未替换画面：" + str(exc))
                        # 不 return：轮询器仍需继续，否则后续帧永远不来
                    self.scale_var.set(f"{size[0]}×{size[1]} px · {stats['mm_per_pixel']:.4f} mm/px · "
                                       f"图层 {stats['drawn_layers']} · 问题 {stats['issues']}"
                                       + (" · 显示已简化" if stats.get("note") else ""))
                    current = (max(self.canvas.winfo_width(), 64), max(self.canvas.winfo_height(), 64))
                    if not stats.get("interactive_frame") and (abs(current[0] - size[0]) > 2 or abs(current[1] - size[1]) > 2):
                        # 首次渲染可能发生在窗口映射前；尺寸变了就自动补一帧，避免留下小图。
                        self._schedule(immediate=True)
        if self._requests.qsize() or self._results.qsize():
            self._poll_id = self.after(20, self._drain)
        else:
            self._poll_id = self.after(80, self._drain)

    def _destroyed(self, event):
        if event.widget is not self:
            return
        self._alive = False
        for handle in (self._job, self._poll_id, self._settle_job):
            if handle is not None:
                try:
                    self.after_cancel(handle)
                except tk.TclError:
                    pass
        self._job = self._poll_id = self._settle_job = None
        if self.on_close:
            self.on_close()

    @staticmethod
    def _source_stats(model):
        from src.application.geometry_view import view_source_stats
        return view_source_stats(model.get("input_fingerprints", []))


class ViewerWindow(tk.Toplevel):
    """独立查看窗口：不挤占主窗口空间，可全屏；关闭只销毁本窗口。"""

    def __init__(self, parent, model, title="图形查看器", subtitle=""):
        super().__init__(parent)
        self.title(title)
        self.geometry("1180x760")
        self.viewer = GeometryViewer(self)
        self.viewer.pack(fill=tk.BOTH, expand=True)
        self.viewer.set_model(model, subtitle)
        self.bind("<Escape>", self._escape)
        self.bind("<F11>", lambda _event: self.viewer.toggle_fullscreen())
        self.transient(parent)

    def _escape(self, _event=None):
        if self.viewer._fullscreen:
            self.viewer._exit_fullscreen()
        else:
            self.destroy()


def open_viewer(parent, model, title="图形查看器", subtitle=""):
    if not model or not model.get("layers"):
        return None
    window = ViewerWindow(parent, model, title, subtitle)
    window.lift()
    return window
