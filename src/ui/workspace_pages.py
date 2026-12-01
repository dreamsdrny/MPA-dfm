"""Presentation-only workspace pages. Analysis services remain in DFMDialog."""
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from src.ui.theme import Card


class WorkspacePages:
    def _build_viewer_sources(self, parent):
        self.viewer_models = {
            kind: dict(status=tk.StringVar(value="未导入"), loaded=None, source="", pending=False,
                       purpose=tk.StringVar(value="仅查看"), buttons=[])
            for kind in ("gerber", "odb")
        }
        ttk.Separator(parent).pack(fill=tk.X, pady=10)
        ttk.Label(parent, text="制造图形资料", style="CardTitle.TLabel").pack(anchor=tk.W)
        self.viewer_kind = tk.StringVar(value="Gerber")
        choice = ttk.Combobox(parent, textvariable=self.viewer_kind, values=("Gerber", "ODB++"),
                              state="readonly", width=12)
        choice.pack(anchor=tk.W, pady=8)
        self.viewer_purpose_combo = ttk.Combobox(parent, textvariable=self.viewer_models["gerber"]["purpose"],
                                                values=("仅查看", "参与本轮分析"), state="readonly", width=18)
        self.viewer_purpose_combo.pack(anchor=tk.W)
        self.viewer_status_label = ttk.Label(parent, textvariable=self.viewer_models["gerber"]["status"],
                                             style="CardHint.TLabel", wraplength=320)
        self.viewer_status_label.pack(fill=tk.X, pady=8)
        self.viewer_step_row = ttk.Frame(parent, style="Card.TFrame")
        ttk.Label(self.viewer_step_row, text="ODB++ step", style="CardHint.TLabel").pack(side=tk.LEFT)
        ttk.Entry(self.viewer_step_row, textvariable=self.odb_step, width=12).pack(side=tk.LEFT, padx=6)
        from src.ui.responsive import FlowBar
        actions = FlowBar(parent, style="Card.TFrame")
        actions.pack(fill=tk.X)
        actions.add(ttk.Button(actions, text="读取图形…", command=lambda: self._import_viewer(self._viewer_kind())))
        actions.add(ttk.Button(actions, text="应用所选用途", command=lambda: self._apply_viewer_input(self._viewer_kind())))
        self.viewer_open_button = actions.add(ttk.Button(actions, text="版图定位 →", command=lambda: self._open_viewer(self._viewer_kind())))
        choice.bind("<<ComboboxSelected>>", lambda _event: self._viewer_source_changed())

    def _viewer_kind(self):
        return "odb" if self.viewer_kind.get() == "ODB++" else "gerber"

    def _viewer_source_changed(self):
        state = self.viewer_models[self._viewer_kind()]
        self.viewer_purpose_combo.configure(textvariable=state["purpose"])
        label = self.viewer_status_label
        if hasattr(label, "_i18n_original_var"):
            # The old mirror's trace must be removed on destroy, not retained
            # when switching kinds (which would restore the previous status).
            old = label
            label = ttk.Label(old.master, textvariable=state["status"], style="CardHint.TLabel", wraplength=320)
            label.pack(before=old, fill=tk.X, pady=8)
            old.destroy()
            self.viewer_status_label = label
        else:
            label.configure(textvariable=state["status"])
        if self._viewer_kind() == "odb":
            self.viewer_step_row.pack(after=self.viewer_status_label, fill=tk.X, pady=(0, 8))
        else:
            self.viewer_step_row.pack_forget()
        self._refresh_action_states()

    def _build_layout_page(self):
        from src.ui.geometry_viewer import GeometryViewer
        from src.ui.responsive import FlowBar
        bar = FlowBar(self.layout_page, padding=(0, 0, 0, 8))
        bar.pack(fill=tk.X)
        self.network_locate_button = bar.add(ttk.Button(bar, text="网络定位…", style="Primary.TButton",
                                                        command=self._open_net_locate))
        self.layout_kind = tk.StringVar(value="Gerber")
        self.layout_source_id = tk.StringVar()
        self.layout_source_choices = {}
        bar.add(ttk.Combobox(bar, textvariable=self.layout_kind, values=("Gerber", "ODB++"),
                            state="readonly", width=12))
        bar.add(ttk.Button(bar, text="载入本轮结果", command=lambda: self._open_viewer(
            "odb" if self.layout_kind.get() == "ODB++" else "gerber", analysis=True)))
        self.layout_source_combo = bar.add(ttk.Combobox(bar, textvariable=self.layout_source_id,
            values=(), state="readonly", width=28))
        bar.add(ttk.Button(bar, text="演示板", command=self._show_layout_demo))
        bar.add(ttk.Button(bar, text="独立窗口 ↗", command=self._detach_layout))
        if self._top_layout:
            bar.add(ttk.Button(bar, text="Allegro / 坐标…", command=self._toggle_location_options))
            from src.ui.compact_workspace import build_location_options
            build_location_options(self, self.layout_page)
        self.viewer = GeometryViewer(self.layout_page)
        self.viewer.pack(fill=tk.BOTH, expand=True)
        self.win.bind("<Escape>", self._layout_escape, add="+")
        self.win.bind("<F11>", self._layout_fullscreen, add="+")

    def _toggle_location_options(self, show=None):
        pane = self.location_options
        visible = bool(pane.winfo_manager())
        if show is True or not visible:
            pane.pack(fill=tk.X, before=self.viewer)
        else:
            pane.pack_forget()

    def _layout_escape(self, _event=None):
        if self.viewer._fullscreen:
            self.viewer._exit_fullscreen()
            return "break"

    def _layout_fullscreen(self, _event=None):
        if self.workbench.select() == str(self.layout_page):
            self.viewer.toggle_fullscreen()
            return "break"

    def _show_layout_demo(self):
        from src.ui.viewer_demo import demo_model
        self.viewer.set_model(demo_model(), "演示数据 · 合成几何与示例问题 · 仅用于交互展示，不参与分析与报告")
        self._layout_is_demo = True
        self._layout_analysis_bound = False
        self._layout_payload = None
        self._layout_kind_loaded = None
        self.workbench.navigate("board")

    def _detach_layout(self):
        if not self.viewer.model:
            self.status_var.set("先载入本轮结果或演示板，再打开独立窗口")
            return
        if self._layout_is_demo:
            from src.ui.geometry_viewer import open_viewer
            return open_viewer(self.win, self.viewer.model, "演示版图 · 不参与判定", self.viewer.status_var.get())
        kind = self._layout_kind_loaded
        payload = self._layout_payload
        if payload:
            return self._verify_viewer(kind, payload, lambda: self._show_viewer(kind, payload, detached=True))

    def _clear_analysis_layout(self):
        if self._layout_analysis_bound and self.viewer:
            self.viewer.clear_model("分析输入已变化 · 请重新分析后载入本轮底图")
            self._layout_payload = None
            self._layout_analysis_bound = False

    def _reject_layout_source(self, loaded):
        if loaded is not None and self._layout_payload is loaded and self.viewer:
            self.viewer.clear_model("来源已变化 · 旧底图已清除，请重新读取")
            self._layout_payload = None

    def _build_rules_page(self):
        card = Card(self.rules_page, "规则与能力来源", "显示正式能力源；不引入参考程序的判定逻辑或预设通过值。")
        card.pack(fill=tk.X)
        self.rules_context = tk.StringVar()
        ttk.Label(card.content, textvariable=self.rules_context, style="Card.TLabel", wraplength=850,
                   justify=tk.LEFT).pack(anchor=tk.W, pady=12)
        ttk.Label(card.content, text="PCB 板厂 / 板型 / 等级在「数据源」维护。SMT 能力及产线在「SMT 装配」维护。\n"
                  "能力库未接入、资料未取得或部分检查均保留缺口；不能因成功导入变为通过。",
                  style="CardHint.TLabel", wraplength=850).pack(anchor=tk.W)

    def _build_report_page(self):
        from src.ui.responsive import scroll_workbench
        parent = scroll_workbench(self.report_page, minimum=820) if self._top_layout else self.report_page
        card = Card(parent, "分析报告", "一次选择报告内容和格式；只导出当前有效快照，不额外生成旁路文件。")
        card.pack(fill=tk.BOTH, expand=True)
        self.analysis_export_button = ttk.Button(card.content, text="导出分析报告…", style="Primary.TButton",
                                                 command=self._export_analysis)
        self.analysis_export_button.pack(anchor=tk.W, pady=(8, 18))
        if not self._top_layout:
            ttk.Label(card.content, textvariable=self.overview_vars["overall"], style="CardTitle.TLabel",
                        wraplength=850).pack(anchor=tk.W, pady=10)
        for text in ("综合报告 / PCB / SMT：按本轮已有结果开放", "一个问题组、一张代表图，明细页保留全部坐标与来源",
                     "未判定与缺口不会被展示分组抵消；报告完成不等于制造放行"):
            ttk.Label(card.content, text=text, style="CardHint.TLabel", wraplength=850).pack(anchor=tk.W, pady=10)
        if self._top_layout:
            from src.ui.compact_workspace import build_report_preferences
            build_report_preferences(self, card.content)

    def _refresh_workspace_context(self):
        if hasattr(self, "layout_source_combo"):
            registry = (self.last_result or {}).get("geometry_sources", {})
            choices = {f"{r['kind']} · {Path(r['path']).name} · {key[-6:]}": key for key, r in registry.items()}
            if choices != self.layout_source_choices:
                self.layout_source_choices = choices
                self.layout_source_combo.configure(values=tuple(choices))
                if self.layout_source_id.get() not in choices:
                    self.layout_source_id.set("")
        source = self.brd_path.get() or self.pcb_gerber_source.get() or self.odb_path.get()
        import os
        self.source_chip.set(os.path.basename(source)[:28] if source else "未选择数据源")
        if hasattr(self, "rules_context"):
            self.rules_context.set(f"PCB   {self.params.factory.get()} / {self.params.board_type.get()} / {self.params.level.get()}\n\n"
                                   f"SMT   {self.smt.meta.get()}")
        if hasattr(self, "viewer_open_button"):
            state = self.viewer_models[self._viewer_kind()]
            self.viewer_open_button.configure(state=tk.NORMAL if (state["loaded"] or self.last_result)
                                              and not state["pending"] else tk.DISABLED)
