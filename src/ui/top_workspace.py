"""White MPA workspace: five top-level sections and one execution control.

Native notebook pages retain the controller API, but only the section bar owns
primary navigation. SMT/rules/CAD are secondary check pages, not extra primaries.
"""
import tkinter as tk
from tkinter import ttk


SECTIONS = (("sources", "数据源"), ("checks", "检查"), ("issues", "问题"),
            ("board", "版图"), ("report", "报告"))
CHECK_PAGES = (("checks", "执行进度"), ("smt", "SMT 条件与明细"),
               ("rules", "规则来源"), ("traces", "走线工具"))
SCOPES = {"PCB + SMT": "overall", "仅 PCB": "pcb", "仅 SMT": "smt"}


class TopWorkspace(ttk.Notebook):
    def __init__(self, master, on_page):
        style = ttk.Style(master)
        style.layout("TopWorkspace.TNotebook.Tab", [])
        style.configure("TopWorkspace.TNotebook", borderwidth=0, tabmargins=0)
        style.layout("TopWorkspace.TNotebook", [("Notebook.client", {"sticky": "nswe", "border": 0})])
        super().__init__(master, style="TopWorkspace.TNotebook")
        self.pages, self.metadata, self.buttons = {}, {}, {}
        self.on_page = on_page
        self.nav = ttk.Frame(master, style="Card.TFrame", padding=(18, 4))
        self.nav.pack(fill=tk.X)
        for key, title in SECTIONS:
            button = ttk.Button(self.nav, text=title, style="SectionNav.TButton",
                                command=lambda key=key: self.navigate(key))
            button.pack(side=tk.LEFT, padx=(0, 10))
            self.buttons[key] = button
        self.check_nav = ttk.Frame(master, padding=(18, 6))
        self.check_buttons = {}
        for key, title in CHECK_PAGES:
            button = ttk.Button(self.check_nav, text=title, style="Ghost.TButton",
                                command=lambda key=key: self.navigate(key))
            button.pack(side=tk.LEFT, padx=(0, 8))
            self.check_buttons[key] = button
        self.bind("<<NotebookTabChanged>>", self._selected, add="+")

    def add_page(self, page, key, title, subtitle, group="", symbol=""):
        self.pages[key] = page
        # Overview and checks share one progress/result page, not two copies.
        if str(page) not in self.metadata:
            self.add(page, text=title)
        self.metadata[str(page)] = (key, title, subtitle)

    def navigate(self, key):
        self.select(self.pages[key])

    def _selected(self, _event=None):
        meta = self.metadata.get(self.select())
        if not meta:
            return
        key, title, subtitle = meta
        section = "checks" if key in ("home", "checks", "smt", "rules", "traces") else key
        for name, button in self.buttons.items():
            button.configure(style="Selected.SectionNav.TButton" if name == section else "SectionNav.TButton")
        if section == "checks":
            if not self.check_nav.winfo_manager():
                self.check_nav.pack(fill=tk.X, before=self)
        else:
            self.check_nav.pack_forget()
        for name, button in self.check_buttons.items():
            button.configure(style="Secondary.TButton" if name == key else "Ghost.TButton")
        if self.on_page:
            self.on_page(key, title, subtitle)


def build_top_shell(dialog):
    header = ttk.Frame(dialog.content, style="Card.TFrame", padding=(20, 12))
    header.pack(fill=tk.X)
    header.columnconfigure(1, weight=1)
    ttk.Label(header, text="Evan MPA-DFM", style="PageTitle.TLabel").grid(row=0, column=0, sticky="w")
    dialog.page_title = tk.StringVar(value="数据源")
    dialog.page_subtitle = tk.StringVar()
    dialog.source_chip = tk.StringVar(value="未选择数据源")
    chip = ttk.Label(header, textvariable=dialog.source_chip, style="CardHint.TLabel", width=24)
    chip.grid(row=0, column=1, sticky="w", padx=20)
    dialog.execution_scope = tk.StringVar(value="PCB + SMT")
    dialog.execution_scope_combo = ttk.Combobox(header, textvariable=dialog.execution_scope,
                                               values=tuple(SCOPES), state="readonly", width=12)
    dialog.execution_scope_combo.grid(row=0, column=2, padx=(8, 8))
    dialog.execution_scope.trace_add("write", lambda *_: dialog._refresh_execution_control())
    dialog.run_button = ttk.Button(header, text="整体分析 · PCB + SMT", style="Primary.TButton",
                                   command=dialog._execute_selected_scope)
    dialog.run_button.grid(row=0, column=3, padx=(0, 8))
    dialog.win.bind("<F5>", dialog._execute_selected_scope, add="+")
    dialog.action_bar = header
    dialog.workbench = TopWorkspace(dialog.content, dialog._page_changed)
    dialog.workbench.pack(fill=tk.BOTH, expand=True, padx=18, pady=(8, 14))
    dialog.data_page = ttk.Frame(dialog.workbench, padding=4)
    dialog.report_page = ttk.Frame(dialog.workbench, padding=8)
    dialog.checks_page = ttk.Frame(dialog.workbench, padding=4)
    dialog.rules_page = ttk.Frame(dialog.workbench, padding=4)
    dialog.layout_page = ttk.Frame(dialog.workbench)
    dialog.viewer = None
    dialog._layout_payload = None
    dialog._layout_analysis_bound = False
    dialog._layout_is_demo = False
