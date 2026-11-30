"""MPA's original settings/result split, independent of the R18 sidebar layout."""
import tkinter as tk
from tkinter import ttk


class ClassicWorkspace(ttk.Notebook):
    def __init__(self, master, on_page):
        super().__init__(master)
        self.pages, self.metadata, self.buttons = {}, {}, {}
        self.on_page = on_page
        self.bind("<<NotebookTabChanged>>", self._selected, add="+")

    def add_page(self, page, key, title, subtitle, group="", symbol=""):
        if key == "issues":
            self.pages[key] = self.pages["sources"]
            return  # original result panel lives beside settings, not on a second page
        shown = "PCB 分析 · BRD / Gerber" if key == "sources" else title
        self.add(page, text=shown)
        self.pages[key] = page
        self.metadata[str(page)] = (key, shown, subtitle)

    def navigate(self, key):
        self.select(self.pages[key])

    def _selected(self, _event=None):
        meta = self.metadata.get(self.select())
        if meta:
            self.on_page(*meta)


def build_classic_shell(dialog):
    header = ttk.Frame(dialog.content, style="Card.TFrame", padding=(14, 10))
    header.pack(fill=tk.X)
    ttk.Label(header, text="Evan MPA-DFM", style="PageTitle.TLabel").pack(side=tk.LEFT)
    dialog.page_title = tk.StringVar(value="PCB 分析 · BRD / Gerber")
    dialog.page_subtitle = tk.StringVar()
    dialog.source_chip = tk.StringVar(value="未选择数据源")
    ttk.Label(header, textvariable=dialog.source_chip, style="CardHint.TLabel").pack(side=tk.LEFT, padx=20)
    dialog.run_button = ttk.Button(header, text="整体分析 · PCB + SMT", style="Primary.TButton",
                                   command=lambda: dialog._run(overall=True))
    dialog.run_button.pack(side=tk.RIGHT)
    ttk.Button(header, text="设置 / 工具", command=dialog._show_tools).pack(side=tk.RIGHT, padx=10)
    dialog.action_bar = header
    dialog.workbench = ClassicWorkspace(dialog.content, dialog._page_changed)
    dialog.workbench.pack(fill=tk.BOTH, expand=True, padx=12, pady=10)
    dialog.data_page = ttk.Frame(dialog.workbench, padding=10)
    split = ttk.Panedwindow(dialog.data_page, orient=tk.HORIZONTAL)
    split.pack(fill=tk.BOTH, expand=True)
    dialog.classic_source_host = ttk.Frame(split, width=390)
    dialog.classic_result_host = ttk.Frame(split, padding=(12, 0, 0, 0))
    split.add(dialog.classic_source_host, weight=0)
    split.add(dialog.classic_result_host, weight=1)
    dialog.report_page = ttk.Frame(dialog.workbench, padding=12)
    dialog.checks_page = ttk.Frame(dialog.workbench, padding=4)
    dialog.rules_page = ttk.Frame(dialog.workbench, padding=4)
    dialog.layout_page = ttk.Frame(dialog.workbench)
    dialog.viewer = None
    dialog._layout_payload = None
    dialog._layout_analysis_bound = False
    dialog._layout_is_demo = False
