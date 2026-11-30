"""Start the real native workflow once after a successful, still-current BRD read."""
import tkinter as tk
from tkinter import ttk


class BRDAutoFlow:
    def _cancel_brd_auto(self):
        job = getattr(self, "_brd_auto_job", None)
        if job is not None:
            self.win.after_cancel(job)
            self._brd_auto_job = None

    def _queue_brd_auto(self, token):
        if not self.auto_process_brd:
            return
        self._cancel_brd_auto()
        # A new BRD import always requests fresh native manufacture. Explicit
        # supplementary sources remain additional independent checks.
        self.auto_manufacturing.set(True)
        self.auto_gerber.set(True)
        revision = self._input_revision
        path = self.brd_path.get().strip()
        signature = self._loaded_signature
        self.brd_auto_status.set("BRD读取完成 → 等待后台导出 Gerber / NC / ODB++、提取与比对…")

        def start():
            self._brd_auto_job = None
            if (not self._alive or token != self._load_token or revision != self._input_revision
                    or path != self.brd_path.get().strip() or signature != self._loaded_signature
                    or self._brd_block_reason()):
                self.brd_auto_status.set("输入已变化；未自动执行旧BRD，请重新读取或手动执行")
                return
            # Queue delivery and task completion are separate Tk callbacks.
            # Never start a native export while the import worker still runs.
            if self.tasks.pending:
                self._brd_auto_job = self.win.after(60, start)
                return
            self.brd_auto_status.set("自动处理中：BRD快照 → 原生提取 → 设计/BOM检查 → 制造导出 → 几何/一致性 → 汇总")
            overall = self.execution_scope.get() == "PCB + SMT" if self._top_layout else True
            self._run(overall=overall)
            self._refresh_action_states()

        self._brd_auto_job = self.win.after(60, start)

    def _build_brd_auto_status(self, parent):
        self.brd_auto_status = tk.StringVar(value="BRD成功读取后自动提取、设计/BOM核对，再导出Gerber/NC/ODB++复核；BOM可不导入，导出需本机原生工具与有效许可。")
        label = ttk.Label(parent, textvariable=self.brd_auto_status, style="CardHint.TLabel",
                          wraplength=700, justify=tk.LEFT)
        label.pack(fill=tk.X, pady=(6, 0))
        parent.bind("<Configure>", lambda event: label.configure(wraplength=max(250, event.width - 20)), add="+")
        self.native_gerber_status = tk.StringVar()
        output_label = ttk.Label(parent, textvariable=self.native_gerber_status, style="CardHint.TLabel",
                                 wraplength=700, justify=tk.LEFT)
        output_label.pack(fill=tk.X, pady=(2, 0))
        parent.bind("<Configure>", lambda event: output_label.configure(wraplength=max(250, event.width - 20)), add="+")

    def _show_native_output(self, result):
        manifest = result.get("manufacturing_export") or {}
        stage = manifest.get("stages", {}).get("gerber", {})
        if not stage:
            return
        if stage.get("status") == "exported":
            self.native_gerber_status.set("本轮自动Gerber：" + stage.get("directory", ""))
            self.brd_auto_status.set(f"Gerber已导出 {len(stage.get('files', []))} 个文件，已提取并比对；仍需评审问题/覆盖缺口")
        else:
            self.native_gerber_status.set("Gerber未生成：" + (stage.get("error") or stage.get("status", "未执行")))
            self.brd_auto_status.set("自动处理结束但Gerber导出未完成；请检查Artwork定义/工具/许可，缺口不等于通过")
