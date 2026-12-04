"""Explicit source/BOM imports for one analysis, with source-bound validity."""
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk


class SourceBundleControls:
    def _build_bundle_controls(self):
        self._odb_info = None
        self.odb_row = ttk.Frame(self.source_inputs, style="Card.TFrame")
        self.odb_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(self.odb_row, text="ODB++", style="FieldLabel.TLabel", width=7).pack(side=tk.LEFT)
        ttk.Entry(self.odb_row, textvariable=self.odb_path, width=18).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 5))
        self.odb_import_button = ttk.Button(self.odb_row, text="导入…", command=self._import_odb_source)
        self.odb_import_button.pack(side=tk.LEFT)
        self.bom_row = ttk.Frame(self.source_inputs, style="Card.TFrame")
        self.bom_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(self.bom_row, text="BOM", style="FieldLabel.TLabel", width=7).pack(side=tk.LEFT)
        self.bom_path_entry = ttk.Entry(self.bom_row, textvariable=self.smt.bom_path, width=18, state="readonly")
        self.bom_path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 5))
        self.bom_import_button = ttk.Button(self.bom_row, text="导入 BOM…", command=self.smt._browse_bom)
        self.bom_import_button.pack(side=tk.LEFT)
        ttk.Button(self.bom_row, text="清除", command=lambda: self.smt.bom_path.set("")).pack(side=tk.LEFT, padx=(4, 0))
        self.smt.bom_path.trace_add("write", self._invalidate_results)
        self.gerber_panel.bundle_inputs = self._bundle_inputs
        self.odb_path.trace_add("write", self._odb_path_edited)
        self.bom_results_tab = ttk.Frame(self.results.nb, padding=8)
        self.results.nb.add(self.bom_results_tab, text="BOM / BRD 器件核对")
        self.bom_result_summary = tk.StringVar(value="导入BOM与当前.brd器件核对；BRD器件未提取时不使用ODB++代替")
        ttk.Label(self.bom_results_tab, textvariable=self.bom_result_summary, style="CardHint.TLabel").pack(fill=tk.X, pady=(0, 6))
        host = ttk.Frame(self.bom_results_tab)
        self._bom_page = 0
        pager = ttk.Frame(self.bom_results_tab)
        pager.pack(fill=tk.X)
        self.bom_page_status = tk.StringVar()
        ttk.Label(pager, textvariable=self.bom_page_status).pack(side=tk.LEFT)
        ttk.Button(pager, text="上一页", command=lambda: self._turn_bom_page(-1)).pack(side=tk.RIGHT)
        ttk.Button(pager, text="下一页", command=lambda: self._turn_bom_page(1)).pack(side=tk.RIGHT)
        host.pack(fill=tk.BOTH, expand=True)
        columns = ("refdes", "part_number", "footprint", "side", "status", "issues")
        self.bom_result_tree = ttk.Treeview(host, columns=columns, show="headings")
        for key, label, width in zip(columns, ("位号", "料号", "封装", "面别", "核对状态", "问题 / 依据"), (90, 160, 150, 70, 100, 400)):
            self.bom_result_tree.heading(key, text=label)
            self.bom_result_tree.column(key, width=width, minwidth=60)
        self.bom_result_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll = ttk.Scrollbar(host, command=self.bom_result_tree.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.bom_result_tree.configure(yscrollcommand=scroll.set)

    def _refresh_bom_results(self):
        result = self.last_result
        if not hasattr(self, "bom_result_tree") or getattr(self, "_bom_display_result", None) is result:
            return
        self._bom_display_result = result
        self._bom_page = 0
        self._render_bom_page()

    def _turn_bom_page(self, delta):
        rows = ((self.last_result or {}).get("bom_analysis") or {}).get("rows", [])
        self._bom_page = min(max(0, self._bom_page + delta), max(0, (len(rows) - 1) // 100))
        self._render_bom_page()

    def _render_bom_page(self):
        result = self.last_result
        self.bom_result_tree.delete(*self.bom_result_tree.get_children())
        analysis = (result or {}).get("bom_analysis")
        if not analysis:
            self.bom_page_status.set("尚无BOM结果")
            self.bom_result_summary.set("本轮未选择BOM，器件用料核对已跳过；BRD设计和制造检查可独立执行" if (result or {}).get("bom_optional") else "未生成BOM核对结果；导入BOM后重新执行，未知不放行")
            return
        self.bom_result_summary.set(f"BOM Layout范围 {analysis.get('placement_total',analysis['total'])} · BRD {analysis.get('brd_total', analysis.get('cad_total', 0))} 器件 · 位号关联 {analysis.get('refdes_matched',analysis['matched'])} · 非贴装 {analysis.get('nonplacement_total',0)}；料号/装配/物理模型分层记录")
        if analysis.get("inventory_reason"):
            self.bom_result_summary.set(self.bom_result_summary.get()+"；"+analysis["inventory_reason"])
        rows = analysis["rows"]
        self.bom_page_status.set(f"第 {self._bom_page+1}/{max(1, (len(rows)+99)//100)} 页 · 每页100条 · 完整记录保留在报告")
        for row in rows[self._bom_page*100:(self._bom_page+1)*100]:
            self.bom_result_tree.insert("", "end", values=(row["refdes"], row.get("part_number", ""),
                row.get("footprint", ""), "BOM:"+row.get("bom_side", row.get("side", ""))+" / BRD:"+row.get("brd_side", row.get("cad_side", "")),
                {"review":"待复核", "conflict":"冲突", "matched":"位号/已提供字段无冲突", "not_applicable":"无板上位置，不适用", "dnp":"DNP一致", "brd_only":"仅BRD存在"}.get(row["status"], row["status"]),
                "分类："+{"component":"普通器件", "mechanical":"机构件", "fiducial":"定位标记", "dnp":"不贴件"}.get(row.get("object_role", "component"), row.get("object_role", ""))+"；"+"；".join(row.get("issues", []))))

    def _odb_path_edited(self, *_):
        if self._changing_board:
            return
        if self.gerber_panel.source_kind == "odb" and self.odb_path.get().strip() != self.gerber_panel.source.get():
            self.gerber_panel.info = None
            self.gerber_panel.invalidate()

    def _import_odb_source(self):
        path = filedialog.askopenfilename(parent=self.win, title="导入 ODB++ 归档（可独立分析）",
                                          filetypes=[("ODB++", "*.zip *.tgz *.tar *.gz")])
        if not path:
            path = filedialog.askdirectory(parent=self.win, title="或选择 ODB++ Job 目录")
        if path:
            self._load_odb_source(path)

    def _load_odb_source(self, path):
        if self._pcb_inputs_busy():
            return
        # Successful import below replaces this candidate; failed imports cannot
        # make a typed path look successfully validated.
        from src.application.source_bundle import import_odb
        revision = self._input_revision
        step = self.odb_step.get().strip() or None
        def done(info):
            if revision != self._input_revision:
                self.status_var.set("ODB++读取期间输入变化，未采用旧资料")
                return
            self.odb_path.set(info["source_path"])
            self.odb_step.set(info["selected_step"])
            self._odb_info = info
            if self.brd_path.get().strip():
                # SMT chooses ODB as its final-film source explicitly; PCB
                # still checks both Gerber and ODB independently.
                self.smt.gerber_path.set("")
                self.smt.gerber_confirmed.set(False)
                self.smt.odb_path.set(info["source_path"])
                self.smt.odb_step.set(info["selected_step"])
                self.smt.odb_confirmed.set(False)
            if not self.brd_path.get().strip() and (not self.gerber_panel.info or self.gerber_panel.source_kind == "odb"):
                self.gerber_panel.load(info["source_path"], kind="odb", step=info["selected_step"])
            self.status_var.set("ODB++已导入；将按已导入资料分别检查，未确认版本/坐标不跨文件叠加")
            self._refresh_action_states()
        self.tasks.submit("source-odb-import", lambda: import_odb(path, step), done,
                           lambda error: messagebox.showerror("ODB++导入失败", error, parent=self.win))

    def _bundle_inputs(self):
        bom = self.smt.bom_path.get().strip()
        odb = self.odb_path.get().strip()
        data = {}
        if bom:
            data["bom_path"] = bom
        if odb:
            info = self._odb_info
            if not info or Path(info["source_path"]).resolve() != Path(odb).resolve():
                raise ValueError("请先通过数据源的ODB++导入入口成功读取当前资料")
            data.update(odb_step=self.odb_step.get().strip() or None, odb_sources=tuple(deepcopy(info["input_fingerprints"])))
            if self.gerber_panel.source_kind != "odb":
                data["odb_path"] = odb
        return data

    def _check_license_expiry(self):
        """Offline expiry check while open; not a promise of tamper-proof time."""
        context = getattr(self.win, "_startup_context", None)
        if not context:
            return True  # source/UI unit tests are composed without a deployment
        from src.infrastructure.runtime_license import require_current_license
        try:
            require_current_license(context.deployment["license"])
            return True
        except ValueError as exc:
            self.run_button.configure(state=tk.DISABLED)
            self.tasks.cancel_all()  # cancellation must precede a blocking native message box
            if hasattr(self, "impedance_panel"):
                self.impedance_panel.tasks.cancel_all()
            messagebox.showerror("授权不可用", str(exc) + "\n软件将关闭，请联系发行管理员。", parent=self.win)
            self._finish_close()
            return False
