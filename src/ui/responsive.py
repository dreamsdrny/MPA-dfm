"""Scrollable workbench and wrapping toolbars in physical Tk pixels."""
import tkinter as tk
from tkinter import ttk

from src.ui.theme import COLORS


class FlowBar(ttk.Frame):
    """Reflow children at their requested DPI-scaled width, never clip buttons."""
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.bind("<Configure>", self._schedule_layout)
        self._job = None
        self._signature=None
        self.bind("<Destroy>",self._destroyed,add="+")

    def add(self, widget):
        widget.grid(row=0, column=len(self.winfo_children())-1, sticky="w", padx=4, pady=3)
        if self._job is None:self._job=self.after_idle(self._layout)
        return widget

    def _schedule_layout(self, _event=None):
        # Geometry propagation may emit another Configure during grid layout.
        # Never re-enter synchronously inside update_idletasks (resize livelock).
        if self._job is None:
            self._job = self.after(30, self._layout)

    def _layout(self, _event=None):
        self._job=None
        if not self.winfo_exists():
            return
        available = max(self.winfo_width()-20, 200)
        signature=(available,tuple((c.winfo_reqwidth(), getattr(c, "_flow_hidden", False)) for c in self.winfo_children()))
        if signature==self._signature:return
        self._signature=signature
        for column_id in range(len(self.winfo_children())):
            self.columnconfigure(column_id,minsize=0,weight=0)
        row = column = used = 0
        for child in self.winfo_children():
            if getattr(child, "_flow_hidden", False):
                child.grid_remove()
                continue
            width = child.winfo_reqwidth()+10
            if used and used+width > available:
                row += 1
                column = used = 0
            existing=child.grid_info()
            if existing.get("row")!=row or existing.get("column")!=column:
                child.grid(row=row, column=column, sticky="w", padx=4, pady=3)
            used += width
            column += 1

    def _destroyed(self,event):
        if event.widget is self and self._job:
            self.after_cancel(self._job);self._job=None


def scroll_workbench(master, minimum=760):
    frame = ttk.Frame(master)
    frame.pack(fill=tk.BOTH, expand=True)
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    canvas = tk.Canvas(frame, highlightthickness=0, borderwidth=0, relief="flat", bg=COLORS["bg"])
    canvas.grid(row=0, column=0, sticky="nsew")
    vertical = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal = ttk.Scrollbar(frame, orient="horizontal", command=canvas.xview)
    horizontal.grid(row=1, column=0, sticky="ew")
    canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    content = ttk.Frame(canvas)
    content.scroll_canvas = canvas
    window = canvas.create_window(0, 0, window=content, anchor="nw")

    def resized(event=None):
        # Small screens retain a scrollable logical workspace instead of hiding controls.
        width=max(canvas.winfo_width(),minimum)
        height=max(canvas.winfo_height(),content.winfo_reqheight())
        if int(float(canvas.itemcget(window,"width")))!=width or int(float(canvas.itemcget(window,"height")))!=height:
            canvas.itemconfigure(window,width=width,height=height)
        canvas.configure(scrollregion=canvas.bbox("all"))
        if content.winfo_reqheight() > canvas.winfo_height()+2:
            vertical.grid()
        else:
            vertical.grid_remove()
        if minimum > canvas.winfo_width()+2:
            horizontal.grid()
        else:
            horizontal.grid_remove()
    content.bind("<Configure>", resized)
    canvas.bind("<Configure>", resized)
    def wheel(event):
        canvas.yview_scroll(-int(event.delta/120), "units")
    canvas.bind("<MouseWheel>", wheel)
    return content


def wrap_label(label, container, margin=20):
    def resized(event):
        width=max(120,event.width-margin)
        if int(label.cget("wraplength") or 0)!=width:label.configure(wraplength=width)
    container.bind("<Configure>", resized, add="+")
