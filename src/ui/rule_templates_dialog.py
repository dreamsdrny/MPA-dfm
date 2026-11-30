"""Explicitly save the rule/BOM templates that ship inside the executable."""
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from src.application.rule_templates import TEMPLATES, save_template


def _extension(name):
    return Path(name).suffix.lower()


def _filetypes(name):
    return [("CSV", "*.csv")] if _extension(name) == ".csv" else [("JSON", "*.json")]


def open_rule_templates(parent):
    """Show a small saver; templates stay inert until the user imports them."""
    existing = getattr(parent, "_rule_templates_window", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_set()
        return existing
    win = tk.Toplevel(parent)
    win.title("规则 / BOM 模板")
    win.transient(parent)
    win.resizable(False, False)
    parent._rule_templates_window = win
    body = ttk.Frame(win, padding=18)
    body.pack(fill=tk.BOTH, expand=True)
    ttk.Label(body, text="内置模板", style="PageTitle.TLabel").pack(anchor=tk.W)
    ttk.Label(body, text=("模板随程序提供，不会自动参与判定。保存后请填写板厂/工艺文件的真实数值，"
                          "再按对应入口导入；未导入或未绑定的项目仍保持未判定。"),
              style="CardHint.TLabel", wraplength=430, justify=tk.LEFT).pack(anchor=tk.W, pady=(6, 12))
    for key, (name, label) in TEMPLATES.items():
        row = ttk.Frame(body)
        row.pack(fill=tk.X, pady=4)
        ttk.Label(row, text=label, width=18).pack(side=tk.LEFT)
        ttk.Label(row, text=name, style="CardHint.TLabel").pack(side=tk.LEFT, fill=tk.X, expand=True)

        def save(template_key=key, template_name=name):
            path = filedialog.asksaveasfilename(
                parent=win, title=f"保存 {template_name}", initialfile=template_name,
                defaultextension=_extension(template_name), filetypes=_filetypes(template_name))
            if not path:
                return
            try:
                written = save_template(template_key, path)
            except (OSError, ValueError) as exc:
                messagebox.showerror("模板保存失败", str(exc), parent=win)
                return
            messagebox.showinfo("模板已保存",
                                f"{written}\n\n模板不会自动套用；请填写真实规则后显式导入。",
                                parent=win)

        ttk.Button(row, text="另存为…", command=save).pack(side=tk.LEFT, padx=(10, 0))
    ttk.Button(body, text="关闭", command=win.destroy).pack(anchor=tk.E, pady=(14, 0))
    return win
