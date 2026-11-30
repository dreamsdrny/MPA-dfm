"""Section-owned controls and elastic content for the 0.0.1 desktop layout.

No analysis defaults or verdicts are changed here. Large windows give evidence
tables more room; small windows retain scrollable access to every control.
"""
import tkinter as tk
from tkinter import ttk

from src.ui.responsive import FlowBar, scroll_workbench
from src.ui.theme import Card


def build_source_details(dialog, parent):
    notebook = dialog.source_details = ttk.Notebook(parent)
    notebook.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
    graphics = ttk.Frame(notebook, style="Card.TFrame", padding=8)
    cad = dialog.cad_options = ttk.Frame(notebook, style="Card.TFrame", padding=8)
    geometry = dialog.geometry_options = ttk.Frame(notebook, style="Card.TFrame", padding=8)
    for page, label in ((graphics, "图形资料"), (cad, "CAD / 导出"), (geometry, "补充几何")):
        notebook.add(page, text=label)
    graphics = scroll_workbench(graphics, minimum=300)
    cad = scroll_workbench(cad, minimum=300)
    geometry = scroll_workbench(geometry, minimum=300)
    dialog._build_viewer_sources(graphics)
    ttk.Label(graphics, text="仅查看不参与判定；参与分析须使用同版本资料并确认用途。",
              style="CardHint.TLabel", wraplength=320).pack(fill=tk.X, pady=12)
    ttk.Checkbutton(cad, text="BRD 自动导出制造资料后分析", variable=dialog.auto_manufacturing,
                    style="Card.TCheckbutton").pack(anchor=tk.W)
    ttk.Checkbutton(cad, text="每次从 BRD 重新导出 Gerber", variable=dialog.auto_gerber,
                    style="Card.TCheckbutton").pack(anchor=tk.W, pady=4)
    for label, var, command in (("PCB Editor", dialog.editor_path, dialog._configure_editor),
                                 ("ODB++ 导出器", dialog.odb_exporter, dialog._configure_odb_exporter)):
        ttk.Label(cad, text=label, style="FieldLabel.TLabel").pack(anchor=tk.W, pady=(10, 2))
        ttk.Entry(cad, textvariable=var, width=20).pack(fill=tk.X)
        ttk.Button(cad, text="选择程序…", command=command).pack(anchor=tk.E, pady=4)
    ttk.Label(cad, text="离线提取使用 extracta；仅显式定位/打开时启动 Editor。",
              style="CardHint.TLabel", wraplength=320).pack(fill=tk.X, pady=8)
    ttk.Label(geometry, text="同版补充几何 JSON", style="FieldLabel.TLabel").pack(anchor=tk.W)
    ttk.Entry(geometry, textvariable=dialog.geometry_data, width=20).pack(fill=tk.X, pady=6)
    actions = FlowBar(geometry, style="Card.TFrame")
    actions.pack(fill=tk.X)
    actions.add(ttk.Button(actions, text="导入 JSON…", command=dialog._browse_geometry_data))
    actions.add(ttk.Button(actions, text="生成绑定模板…", command=dialog._create_geometry_template))
    ttk.Label(geometry, text="同版 ODB++ 对象资料", style="FieldLabel.TLabel").pack(anchor=tk.W, pady=(12, 2))
    ttk.Entry(geometry, textvariable=dialog.odb_path, width=20).pack(fill=tk.X)
    ttk.Button(geometry, text="选择对象资料…", command=dialog._browse_odb).pack(anchor=tk.E, pady=6)
    ttk.Label(geometry, text="step（多板时必须明确）", style="CardHint.TLabel").pack(anchor=tk.W)
    ttk.Entry(geometry, textvariable=dialog.odb_step, width=14).pack(fill=tk.X, pady=4)
    ttk.Label(geometry, text="与 BRD 对齐/来源验证失败的对象不用于定位；缺规则保持未判定。",
              style="CardHint.TLabel", wraplength=320).pack(fill=tk.X, pady=8)
    # The default conditions tab now uses its spare height to expose actual
    # source/confirmation state instead of a large blank notebook panel.
    basic = dialog.params.sections.nametowidget(dialog.params.sections.tabs()[0])
    # One short row of three conditions at desktop widths, not two sparse rows.
    options = dialog.params.level_combo.master.master
    options.columnconfigure(2, weight=1)
    dialog.params.level_combo.master.grid_configure(row=0, column=2)
    for child in options.winfo_children():
        if isinstance(child, ttk.Label):
            child.grid_configure(row=1, columnspan=3)
            child.configure(wraplength=370)
    ttk.Label(basic, text="输入采用状态", style="FieldLabel.TLabel").pack(anchor=tk.W, pady=(8, 4))
    host = ttk.Frame(basic, style="Card.TFrame")
    host.pack(fill=tk.BOTH, expand=True)
    tree = dialog.input_state_tree = ttk.Treeview(host, columns=("field", "state"), show="headings", height=3)
    tree.heading("field", text="输入项")
    tree.heading("state", text="当前状态 / 采用依据")
    tree.column("field", width=110, minwidth=85, stretch=False)
    tree.column("state", width=240, minwidth=180)
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scrollbar = ttk.Scrollbar(host, command=tree.yview)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    tree.configure(yscrollcommand=scrollbar.set)
    for key, label in (("source", "主资料"), ("layers", "铜层数"), ("copper", "外层铜厚"),
                        ("geometry", "制造几何"), ("policy", "判定门槛")):
        tree.insert("", "end", iid=key, values=(label, "未获取"))


def build_stage_details(dialog, parent):
    card = dialog.stage_card = Card(parent, "实际执行阶段", "仅记录本轮真实阶段；未执行、失败、覆盖缺口分别保留。")
    card.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
    host = ttk.Frame(card.content, style="Card.TFrame")
    host.pack(fill=tk.BOTH, expand=True)
    tree = dialog.stage_tree = ttk.Treeview(host, columns=("number", "stage", "state"), show="headings", height=5)
    for key, title, width in (("number", "顺序", 60), ("stage", "本轮阶段", 490), ("state", "执行状态", 190)):
        tree.heading(key, text=title)
        tree.column(key, width=width, minwidth=50, stretch=key == "stage")
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scroll = ttk.Scrollbar(host, command=tree.yview)
    scroll.pack(side=tk.RIGHT, fill=tk.Y)
    tree.configure(yscrollcommand=scroll.set)
    tree.insert("", "end", iid="idle", values=("—", "尚未执行；在顶部选择范围并执行", "未执行"))
    ttk.Label(card.content, text="阶段完成不等于制造通过；独立 Gerber 缺 BRD 时 SMT 未执行。",
              style="CardHint.TLabel").pack(anchor=tk.W, pady=(6, 0))


def refresh_details(dialog):
    if hasattr(dialog, "input_state_tree"):
        tree = dialog.input_state_tree
        source = dialog.brd_path.get().strip() or dialog.pcb_gerber_source.get().strip() or dialog.odb_path.get().strip()
        states = {
            "source": "已导入 BRD" if dialog.brd_info else
                      ("已导入 ODB++" if dialog.gerber_panel.source_kind == "odb" else "已导入 Gerber") if dialog.gerber_panel.info else "未导入",
            "layers": dialog.params.entries["layer_count"].get() or "未获取 / 未确认",
            "copper": (dialog.params.copper_um.get() + " μm · " +
                       {"manual": "人工确认", "brd": "BRD 设计值"}.get(dialog.params.copper_origin, "未确认"))
                       if dialog.params.copper_um.get() else "未获取 / 未确认",
            "geometry": "已取得分析快照" if dialog.last_result else "执行后核对实际几何" if source else "未取得",
            "policy": "缺资料、部分检查不可全板放行",
        }
        for key, value in states.items():
            old = tree.item(key, "values")
            if old and old[1] != value:
                tree.set(key, "state", value)
    if not hasattr(dialog, "stage_tree"):
        return
    matrix = dialog.progress_matrix
    signature = (tuple(matrix.stages), frozenset(matrix.completed), frozenset(matrix.skipped), matrix.active, matrix.state)
    if signature == getattr(dialog, "_stage_table_signature", None):
        return
    dialog._stage_table_signature = signature
    tree = dialog.stage_tree
    tree.delete(*tree.get_children())
    for index, stage in enumerate(matrix.stages):
        if matrix.state == "idle":
            state = "未执行 / 结果已过期"
        elif stage in matrix.skipped:
            state = "未执行 / 资料缺口"
        elif stage in matrix.completed:
            state = "已完成阶段（非判定）"
        elif index == matrix.active:
            state = {"running": "执行中", "error": "失败 / 未完成", "partial": "部分完成 / 待复核"}.get(matrix.state, "未完成")
        else:
            state = "未执行"
        tree.insert("", "end", values=(index + 1, dialog.progress_step_labels.get(stage, stage), state))
    if not matrix.stages:
        tree.insert("", "end", values=("—", "尚未执行；在顶部选择范围并执行", "未执行"))


def build_location_options(dialog, parent):
    pane = dialog.location_options = ttk.Frame(parent, padding=8, style="Card.TFrame")
    actions = FlowBar(pane, style="Card.TFrame")
    actions.pack(fill=tk.X)
    actions.add(ttk.Label(actions, text="器件坐标来源"))
    actions.add(ttk.Entry(actions, textvariable=dialog.coordinate_dir, width=24))
    actions.add(ttk.Button(actions, text="选择目录…", command=dialog._browse_coordinates))
    actions.add(ttk.Button(actions, text="导入 COMP_XY…", command=dialog._import_comp_xy))
    actions.add(ttk.Button(actions, text="生成坐标脚本…", command=dialog._generate_coordinates))
    actions.add(ttk.Button(actions, text="网络定位…", command=dialog._open_net_locate))
    actions.add(ttk.Button(actions, text="打开 BRD", command=dialog._open_export_editor))
    actions.add(ttk.Checkbutton(actions, text="选点同步 Allegro", variable=dialog.sync_editor))
    actions.add(ttk.Checkbutton(actions, text="并排显示", variable=dialog.beside_editor))
    ttk.Label(pane, textvariable=dialog.editor_status, style="CardHint.TLabel").pack(anchor=tk.W, pady=4)


def build_report_preferences(dialog, parent):
    row = FlowBar(parent, style="Card.TFrame")
    row.pack(fill=tk.X, pady=8)
    row.add(ttk.Checkbutton(row, text="报告隐藏低优先级", variable=dialog.hide_low_priority))
    row.add(ttk.Label(row, text="界面语言"))
    language = row.add(ttk.Combobox(row, textvariable=dialog.language, values=("中文", "English"), state="readonly", width=9))
    language.bind("<<ComboboxSelected>>", lambda _event: dialog._apply_language())
    row.add(ttk.Label(row, text="主题"))
    theme = row.add(ttk.Combobox(row, textvariable=dialog.color_mode, values=("Light", "Dark"), state="readonly", width=8))
    theme.bind("<<ComboboxSelected>>", lambda _event: dialog._apply_color_mode())
    row.add(ttk.Button(row, text="使用帮助（F1）", command=dialog._show_help))
