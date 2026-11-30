"""Sidebar navigation with a real Notebook API, but only one visible page selector.

Keeping the native notebook preserves existing controller/diagnostic entry points;
page IDs, not screen positions, own navigation and active state.
"""
import tkinter as tk
from tkinter import ttk
class Workspace(ttk.Notebook):
    def __init__(self, master, sidebar, on_page=None):
        style = ttk.Style(master)
        style.layout("Workspace.TNotebook.Tab", [])
        style.configure("Workspace.TNotebook", borderwidth=0, tabmargins=0)
        style.layout("Workspace.TNotebook", [("Notebook.client", {"sticky": "nswe", "border": 0})])
        super().__init__(master, style="Workspace.TNotebook")
        self.sidebar = sidebar
        self.on_page = on_page
        self.pages = {}
        self.buttons = {}
        self.metadata = {}
        self._groups = set()
        self.bind("<<NotebookTabChanged>>", self._selected, add="+")

    def add_page(self, page, key, title, subtitle, group="分析", symbol="◇"):
        self.add(page, text=title)
        self.pages[key] = page
        self.metadata[str(page)] = (key, title, subtitle)
        if group not in self._groups:
            ttk.Label(self.sidebar, text=group, style="NavSection.TLabel").pack(
                fill=tk.X, padx=18, pady=(12, 3))
            self._groups.add(group)
        button = ttk.Button(self.sidebar, text=f"{symbol}   {title}", style="Nav.TButton",
                            command=lambda: self.select(page))
        button.pack(fill=tk.X, padx=10, pady=1)
        self.buttons[key] = button

    def navigate(self, key):
        self.select(self.pages[key])

    def _selected(self, _event=None):
        metadata = self.metadata.get(self.select())
        if not metadata:
            return
        key, title, subtitle = metadata
        for name, button in self.buttons.items():
            button.configure(style="Active.Nav.TButton" if name == key else "Nav.TButton")
        if self.on_page:
            self.on_page(key, title, subtitle)


def build_shell(dialog):
    """Build one sidebar, one action header and a page host. No business state."""
    outer = dialog.content
    sidebar = ttk.Frame(outer, style="Sidebar.TFrame", width=204)
    sidebar.pack(side=tk.LEFT, fill=tk.Y)
    sidebar.pack_propagate(False)
    brand = ttk.Frame(sidebar, style="Sidebar.TFrame", padding=(20, 22, 12, 10))
    brand.pack(fill=tk.X)
    ttk.Label(brand, text="◈  Evan MPA", style="Brand.TLabel").pack(anchor=tk.W)
    ttk.Label(brand, text="PCB / SMT · 制造验证", style="NavSection.TLabel").pack(anchor=tk.W, pady=(6, 0))
    footer = ttk.Frame(sidebar, style="Sidebar.TFrame", padding=12)
    footer.pack(side=tk.BOTTOM, fill=tk.X)
    ttk.Button(footer, text="☼   切换主题", style="Nav.TButton", command=dialog._toggle_theme).pack(fill=tk.X)
    from src.application.version import BUILD_ID
    ttk.Label(footer, text=BUILD_ID.rsplit("-", 1)[-1] + " · EVAN", style="NavSection.TLabel").pack(anchor=tk.W, padx=10, pady=8)
    dialog.nav_host = ttk.Frame(sidebar, style="Sidebar.TFrame")
    dialog.nav_host.pack(fill=tk.BOTH, expand=True)
    dialog.content = ttk.Frame(outer)
    dialog.content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    header = ttk.Frame(dialog.content, style="Card.TFrame", padding=(22, 12))
    header.pack(fill=tk.X)
    heading = ttk.Frame(header, style="Card.TFrame")
    heading.pack(side=tk.LEFT, fill=tk.X, expand=True)
    dialog.page_title = tk.StringVar(value="项目总览")
    dialog.page_subtitle = tk.StringVar(value="同一批资料 · 同一轮结果 · 未知不放行")
    ttk.Label(heading, textvariable=dialog.page_title, style="PageTitle.TLabel").pack(anchor=tk.W)
    sub = ttk.Label(heading, textvariable=dialog.page_subtitle, style="CardHint.TLabel")
    sub.pack(anchor=tk.W, pady=(3, 0))
    heading.bind("<Configure>", lambda event: sub.configure(wraplength=max(160, event.width - 16)))
    dialog.source_chip = tk.StringVar(value="未选择数据源")
    ttk.Label(header, textvariable=dialog.source_chip, style="Chip.TLabel").pack(side=tk.LEFT, padx=12)
    dialog.action_bar = header
    dialog.run_button = ttk.Button(header, text="整体分析 · PCB + SMT", style="Primary.TButton",
                                   command=lambda: dialog._run(overall=True))
    dialog.run_button.pack(side=tk.RIGHT)
    ttk.Separator(dialog.content).pack(fill=tk.X)
    dialog.workbench = Workspace(dialog.content, dialog.nav_host, dialog._page_changed)
    dialog.workbench.pack(fill=tk.BOTH, expand=True, padx=18, pady=16)
    dialog.data_page = ttk.Frame(dialog.workbench, padding=2)
    dialog.report_page = ttk.Frame(dialog.workbench, padding=12)
    dialog.checks_page = ttk.Frame(dialog.workbench, padding=4)
    dialog.rules_page = ttk.Frame(dialog.workbench, padding=4)
    dialog.layout_page = ttk.Frame(dialog.workbench)
    dialog.viewer = None
    dialog._layout_payload = None
    dialog._layout_analysis_bound = False
    dialog._layout_is_demo = False


def source_menu(dialog):
    button = ttk.Menubutton(dialog.source_action_host, text="导入资料")
    menu = tk.Menu(button, tearoff=0)
    for label, command in (
        ("导入 PCB 文件 / 压缩包…", dialog._import_pcb_file),
        ("导入 Gerber 目录…", dialog._import_gerber_folder),
        ("导入 ODB++（独立 / 协同分析）…", dialog._import_odb_source),
    ):
        menu.add_command(label=label, command=command)
        dialog._menus.append((menu, menu.index("end"), label))
    button.configure(menu=menu)
    dialog.import_menu = menu
    dialog.import_gerber_button = button
    return button
