"""SMT workbench panel callbacks, guard rails and rendering.

Every test drives the real Tk widget so the traced variables and pending-task
guards are exercised.  Nothing here runs the actual SMT engine; the workflow
call is stubbed and only the panel contract is asserted.
"""
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tools.tk_env import tk_unavailable


@pytest.fixture(scope="module")
def root():
    try:
        r = tk.Tk()
    except tk.TclError as exc:
        if not tk_unavailable(exc):
            raise
        pytest.skip(f"Tcl/Tk 初始化资源不可用：{exc}")
    r.withdraw()
    yield r
    r.destroy()


class Tasks:
    """Synchronous task double: work runs inline, then done/final."""

    def __init__(self, pending=None):
        self.pending = dict(pending or {})
        self.calls = []

    def submit(self, key, work, done=None, failed=None, final=None):
        self.calls.append(key)
        if key in self.pending:
            return
        self.pending[key] = True
        try:
            result = work()
        except Exception as exc:  # noqa: BLE001
            self.pending.pop(key, None)
            if failed:
                failed(str(exc))
            return
        finally:
            self.pending.pop(key, None)
        if done:
            done(result)
        if final:
            final()


def make_panel(root, tasks=None, design=None, block="", gerber="", pcb=None,
               on_export=None, on_locate=None, on_result_changed=None,
               on_stage=None, embedded=False, doc=None):
    from src.ui.smt_panel import SMTPanel

    tasks = tasks or Tasks()
    design = design if design is not None else {"_input_brd": "b.brd"}
    panel = SMTPanel(
        root, lambda: design, tasks, on_export or (lambda: None),
        on_locate=on_locate, get_gerber=lambda: gerber,
        get_block_reason=lambda: block, on_result_changed=on_result_changed,
        get_pcb_result=lambda: pcb, on_stage=on_stage, embedded=embedded)
    if doc is not None:
        panel.doc = doc
    return panel


def fake_doc():
    return {
        "meta": {"factory": "F", "revision": "R"},
        "path": "p.yaml",
        "profiles": {
            "p1": {"label": "SMT 一线", "rules": [
                {"scope": "design", "field": "min_width", "label": "最小线宽",
                 "unit": "mm"},
                {"scope": "process", "field": "solder", "label": "锡膏",
                 "unit": "mm"},
            ]},
            "p2": {"label": "COB 二线", "rules": [
                {"scope": "design", "field": "min_width", "label": "最小线宽",
                 "unit": "mm"},
            ]},
        },
    }


def minimal_result():
    return {
        "items": [], "assembly_coverage": [], "source_association": {},
        "bom_analysis": {}, "assembly_completeness": {},
        "baseline_result": {}, "baseline_comparison": [],
        "object_findings": [], "assembly_findings": [],
        "profile_label": "SMT", "verdict": "PASS", "risk": "LOW",
        "coverage": 1.0, "inspection_mode": "MODE", "manual_review_count": 0,
        "conclusion_note": "NOTE", "linked_source_fingerprints": [],
        "_source_signature": None,
    }


# --------------------------------------------------------------------------
# profile loading and selection
# --------------------------------------------------------------------------
def test_load_builtin_lijing_and_txd(root):
    panel = make_panel(root)
    try:
        panel.load_builtin()
        assert panel.doc is not None
        assert "Lijing" in panel.doc["meta"]["factory"]
        assert panel.review_tree.get_children()
        assert panel.fields

        panel.supplier.set("同兴达 / TXD")
        panel.load_builtin()
        assert "TXD" in panel.doc["meta"]["factory"]

        panel.supplier.set("未登记厂商")
        before = panel.doc
        panel.load_builtin()
        assert panel.doc is before
        assert "未识别" in panel.summary.get()
    finally:
        panel.destroy()


def test_load_builtin_pending_and_error(root, monkeypatch):
    panel = make_panel(root, tasks=Tasks({"smt-profile": True}))
    try:
        panel.doc = None
        panel.load_builtin()
        assert panel.doc is None
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        import src.ui.smt_panel as mod

        def boom(path):
            raise ValueError("bad yaml")

        monkeypatch.setattr(mod, "load_smt_profile", boom)
        panel.load_builtin()
        assert "内置 SMT 配置加载失败" in panel.summary.get()
    finally:
        panel.destroy()


def test_select_supplier_imports_unknown(root):
    panel = make_panel(root)
    try:
        panel.supplier.set("外部配置")
        called = {}
        panel.import_yaml = lambda: called.setdefault("hit", True)
        panel._select_supplier()
        assert called["hit"] is True

        panel.supplier.set("立景 / Lijing")
        called.clear()
        panel.load_builtin = lambda: called.setdefault("load", True)
        panel._select_supplier()
        assert called["load"] is True
    finally:
        panel.destroy()


def test_apply_profile_and_select_profile(root):
    panel = make_panel(root)
    try:
        panel._apply_profile(fake_doc())
        assert panel.doc["meta"]["factory"] == "F"
        assert panel.combo_label.get() == "SMT 一线"
        assert panel.key.get() == "p1"
        assert len(panel.fields) == 2

        panel.combo_label.set("COB 二线")
        panel._select_profile()
        assert panel.key.get() == "p2"
        assert len(panel.fields) == 1

        panel.combo_label.set("不存在")
        panel._select_profile()
        assert "不在当前能力文件" in panel.summary.get()
    finally:
        panel.destroy()


def test_render_fields_merges_baseline_rules(root):
    panel = make_panel(root)
    try:
        baseline = {"profiles": {"b": {"rules": [
            {"scope": "design", "field": "min_width", "label": "重复", "unit": "mm"},
            {"scope": "design", "field": "extra", "label": "额外", "unit": "mm"},
        ]}}}
        panel.baseline = baseline
        panel._apply_profile(fake_doc())
        keys = set(panel.fields)
        assert ("design", "extra") in keys
        assert ("design", "min_width") in keys
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# templates / browsing
# --------------------------------------------------------------------------
def test_save_template_success_cancel_and_error(root, tmp_path, monkeypatch):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "asksaveasfilename", return_value=""):
            panel._save_template()
        with patch.object(mod.filedialog, "asksaveasfilename",
                          return_value=str(tmp_path / "t.json")):
            with patch("src.application.reports.write_smt_template") as writer:
                panel._save_template()
                writer.assert_called_once()
        assert "模板已生成" in panel.summary.get()

        with patch.object(mod.filedialog, "asksaveasfilename",
                          return_value=str(tmp_path / "t.json")):
            with patch("src.application.reports.write_smt_template",
                       side_effect=OSError("disk")):
                with patch.object(mod.messagebox, "showerror") as err:
                    panel._save_template()
                    err.assert_called_once()
    finally:
        panel.destroy()


def test_browse_helpers_set_paths_and_confirm_flags(root, tmp_path):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        panel.gerber_confirmed.set(True)
        panel.odb_confirmed.set(True)
        with patch.object(mod.filedialog, "askopenfilename", return_value="ev.json"):
            panel._browse_evidence()
        assert panel.evidence_path.get() == "ev.json"

        with patch.object(mod.filedialog, "askdirectory", return_value="gdir"):
            panel._browse_gerber()
        assert panel.gerber_path.get() == "gdir" and not panel.gerber_confirmed.get()

        panel.odb_confirmed.set(True)
        with patch.object(mod.filedialog, "askopenfilename", return_value="job.zip"):
            panel._browse_odb()
        assert panel.odb_path.get() == "job.zip" and not panel.odb_confirmed.get()

        with patch.object(mod.filedialog, "askdirectory", return_value="jobdir"):
            panel._browse_odb_dir()
        assert panel.odb_path.get() == "jobdir"

        with patch.object(mod.filedialog, "askopenfilename", return_value="body.stp"):
            panel._browse_step()
        assert panel.step_path.get() == "body.stp"

        with patch.object(mod.filedialog, "askopenfilename", return_value="map.json"):
            panel._browse_model()
        assert panel.model_path.get() == "map.json"

        with patch.object(mod.filedialog, "askopenfilename", return_value="rules.json"):
            panel._browse_assembly_rules()
        assert panel.assembly_rules_path.get() == "rules.json"

        panel.odb_path.set("x")
        panel.step_path.set("y")
        panel.model_path.set("z")
        panel._clear_supplements()
        assert not panel.odb_path.get() and not panel.step_path.get()
        assert not panel.model_path.get()
    finally:
        panel.destroy()


def test_browse_cancelled_leaves_values(root):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value=""):
            panel._browse_evidence()
            panel._browse_odb()
            panel._browse_step()
            panel._browse_model()
            panel._browse_assembly_rules()
        assert not panel.evidence_path.get()
        assert not panel.odb_path.get()
        assert not panel.step_path.get()
        assert not panel.model_path.get()
    finally:
        panel.destroy()


def test_model_template_validation_cancel_success_and_error(root, tmp_path, monkeypatch):
    import src.ui.smt_panel as mod

    panel = make_panel(root, design={})
    try:
        with patch.object(mod.messagebox, "showerror") as err:
            panel._model_template()
            err.assert_called_once()
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        panel.step_path.set("body.stp")
        with patch.object(mod.filedialog, "asksaveasfilename", return_value=""):
            panel._model_template()

        with patch.object(mod.filedialog, "asksaveasfilename",
                          return_value=str(tmp_path / "m.json")):
            with patch("src.application.reports.write_step_model_template") as writer:
                panel._model_template()
                writer.assert_called_once()

        with patch.object(mod.filedialog, "asksaveasfilename",
                          return_value=str(tmp_path / "m.json")):
            with patch("src.application.reports.write_step_model_template",
                       side_effect=ValueError("bad")):
                with patch.object(mod.messagebox, "showerror") as err:
                    panel._model_template()
                    err.assert_called_once()
    finally:
        panel.destroy()


def test_assembly_rule_template_success_and_error(root, tmp_path):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "asksaveasfilename", return_value=""):
            panel._assembly_rule_template()
        with patch.object(mod.filedialog, "asksaveasfilename",
                          return_value=str(tmp_path / "a.json")):
            with patch("src.application.reports.write_assembly_rule_template") as writer:
                panel._assembly_rule_template()
                writer.assert_called_once()
        assert "模板已生成" in panel.summary.get()

        with patch.object(mod.filedialog, "asksaveasfilename",
                          return_value=str(tmp_path / "a.json")):
            with patch("src.application.reports.write_assembly_rule_template",
                       side_effect=OSError("disk")):
                with patch.object(mod.messagebox, "showerror") as err:
                    panel._assembly_rule_template()
                    err.assert_called_once()
    finally:
        panel.destroy()


def test_toggle_sources(root):
    panel = make_panel(root)
    try:
        panel.sources_frame.pack_forget()
        panel._toggle_sources()
        assert panel.sources_frame.winfo_manager()
        panel._toggle_sources()
        assert not panel.sources_frame.winfo_manager()
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# BOM import
# --------------------------------------------------------------------------
def test_browse_bom_pending_and_cancel(root):
    import src.ui.smt_panel as mod

    panel = make_panel(root, tasks=Tasks({"smt-analysis": True}))
    try:
        with patch.object(mod.filedialog, "askopenfilename") as picker:
            panel._browse_bom()
            picker.assert_not_called()
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value=""):
            panel._browse_bom()
        assert not panel.bom_path.get()
    finally:
        panel.destroy()


def test_browse_bom_success_and_stale_generation(root, tmp_path):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value="bom.csv"):
            with patch("src.application.smt_bom.inspect_bom",
                       return_value={"rows": [1, 2], "stats": {"alternate_records": 3}}):
                panel._browse_bom()
        assert panel.bom_path.get() == "bom.csv"
        assert "2 个位号" in panel.summary.get()
    finally:
        panel.destroy()

    # Generation moves while the worker is in flight: old result must be dropped.
    tasks = Tasks()

    def stale_submit(key, work, done=None, failed=None, final=None):
        panel._bom_import_generation += 1
        result = work()
        done(result)
        if final:
            final()

    tasks.submit = stale_submit
    panel = make_panel(root, tasks=tasks)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value="bom.csv"):
            with patch("src.application.smt_bom.inspect_bom",
                       return_value={"rows": [1], "stats": {}}):
                panel._browse_bom()
        assert not panel.bom_path.get()
        assert "未采用旧导入结果" in panel.summary.get()
    finally:
        panel.destroy()


def test_browse_bom_worker_error(root):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value="bom.csv"):
            with patch("src.application.smt_bom.inspect_bom",
                       side_effect=ValueError("bad bom")):
                with patch.object(mod.messagebox, "showerror") as err:
                    panel._browse_bom()
                    err.assert_called_once()
        assert panel.bom_button.cget("state") != "disabled"
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# YAML import
# --------------------------------------------------------------------------
def test_import_yaml_cancel_success_and_stale(root):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value=""):
            panel.import_yaml()
        assert panel.doc is None
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value="p.yaml"):
            with patch.object(mod, "load_smt_profile", return_value=fake_doc()):
                panel.import_yaml()
        assert panel.supplier.get() == "外部配置"
        assert panel.key.get() == "p1"
    finally:
        panel.destroy()

    # Revision changes while the config loads -> discard.
    tasks = Tasks()

    def stale_submit(key, work, done=None, failed=None, final=None):
        panel.invalidate()
        done(work())

    tasks.submit = stale_submit
    panel = make_panel(root, tasks=tasks)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value="p.yaml"):
            with patch.object(mod, "load_smt_profile", return_value=fake_doc()):
                panel.import_yaml()
        assert panel.doc is None
        assert "配置读取期间输入已变化" in panel.summary.get()
    finally:
        panel.destroy()


def test_import_yaml_error(root):
    import src.ui.smt_panel as mod

    panel = make_panel(root)
    try:
        with patch.object(mod.filedialog, "askopenfilename", return_value="p.yaml"):
            with patch.object(mod, "load_smt_profile", side_effect=ValueError("bad")):
                with patch.object(mod.messagebox, "showerror") as err:
                    panel.import_yaml()
                    err.assert_called_once()
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# availability / invalidation
# --------------------------------------------------------------------------
def test_refresh_availability_states(root):
    panel = make_panel(root, block="not ready")
    try:
        assert str(panel.run_button.cget("state")) == "disabled"
        assert panel.availability_var.get() == "not ready"
        panel.get_block_reason = lambda: ""
        panel.doc = None
        panel.refresh_availability()
        assert "请导入 SMT 厂商" in panel.availability_var.get()
        panel.doc = fake_doc()
        panel.refresh_availability()
        assert str(panel.run_button.cget("state")) == "normal"
        panel.tasks.pending["smt-analysis"] = True
        panel.refresh_availability()
        assert str(panel.run_button.cget("state")) == "disabled"
    finally:
        panel.destroy()


def test_result_changed_calls_hook(root):
    hits = []
    panel = make_panel(root, on_result_changed=lambda: hits.append(1))
    try:
        panel._result_changed()
        assert hits
    finally:
        panel.destroy()


def test_invalidate_clears_and_optionally_inputs(root):
    panel = make_panel(root)
    try:
        panel._apply_profile(fake_doc())
        panel.last_result = {"x": 1}
        panel.evidence_path.set("e")
        panel.bom_path.set("b")
        panel.gerber_path.set("g")
        panel.gerber_confirmed.set(True)
        panel.assembly_rules_path.set("r")
        panel.odb_path.set("o")
        panel.step_path.set("s")
        panel.model_path.set("m")
        for value, _unit in panel.fields.values():
            value.set("1")
        panel.invalidate()
        assert panel.last_result is None
        assert "输入已变化" in panel.summary.get()
        # ODB/STP supplement line always refreshes even without clearing.
        assert "ODB++" in panel.supplement_paths.get()

        panel.invalidate(clear_inputs=True)
        assert not panel.evidence_path.get()
        assert not panel.bom_path.get()
        assert not panel.gerber_path.get()
        assert not panel.assembly_rules_path.get()
        assert not panel.odb_path.get()
        assert all(not value.get() for value, _unit in panel.fields.values())
    finally:
        panel.destroy()


def test_sources_changed_sets_source_summary(root):
    panel = make_panel(root)
    try:
        panel.bom_path.set("bom.csv")
        panel.gerber_path.set("")
        panel._sources_changed()
        text = panel.source_var.get()
        assert "bom.csv" in text and "优先本次 PCB" in text
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# source change detection
# --------------------------------------------------------------------------
def test_check_source_changes_blocked_and_no_result(root):
    panel = make_panel(root, block="blocked")
    try:
        panel.check_source_changes()
        assert panel.last_result is None
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        panel.check_source_changes()
        assert panel.last_result is None
    finally:
        panel.destroy()


def test_check_source_changes_stat_mismatch_and_ok(root, tmp_path):
    board = tmp_path / "b.brd"
    board.write_text("x", encoding="utf-8")
    panel = make_panel(root)
    try:
        panel.last_result = {
            "linked_source_fingerprints": [{"path": str(board)}],
            "_linked_stat_signature": [(str(board), 999, 999)],
        }
        panel.check_source_changes()
        assert panel.last_result is None
        assert "已变化" in panel.summary.get()
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        stat = board.stat()
        panel.last_result = {
            "linked_source_fingerprints": [{"path": str(board)}],
            "_linked_stat_signature": [(str(board), stat.st_size, stat.st_mtime_ns)],
        }
        with patch("src.application.smt_analysis.verify_profile_sources"):
            panel.check_source_changes()
        assert panel.last_result is not None
    finally:
        panel.destroy()


def test_check_source_changes_stat_oserror_and_profile_failure(root, tmp_path):
    panel = make_panel(root)
    try:
        panel.last_result = {
            "linked_source_fingerprints": [{"path": str(tmp_path / "gone")}],
            "_linked_stat_signature": [("gone", 1, 1)],
        }
        panel.check_source_changes()
        assert panel.last_result is None
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        panel.last_result = {"linked_source_fingerprints": []}
        with patch("src.application.smt_analysis.verify_profile_sources",
                   side_effect=ValueError("changed")):
            panel.check_source_changes()
        assert panel.last_result is None
        assert "能力配置已变化" in panel.summary.get()
    finally:
        panel.destroy()


def test_check_source_changes_evidence_verification(root):
    tasks = Tasks()
    panel = make_panel(root, tasks=tasks)
    try:
        panel.last_result = {"linked_source_fingerprints": []}
        panel._evidence_signature = [("sig",)]
        with patch("src.application.smt_analysis.verify_profile_sources"):
            panel.check_source_changes()
        assert "smt-source-verify" in tasks.calls
    finally:
        panel.destroy()

    # A verification callback that disagrees invalidates the panel.
    tasks = Tasks()
    panel = make_panel(root, tasks=tasks)
    try:
        panel.last_result = {"linked_source_fingerprints": [],
                             "evidence_fingerprints": {}, "input_brd": "b"}
        panel._evidence_signature = [("old",)]

        def fake_submit(key, work, done=None, failed=None, final=None):
            done([("new",)])
            if final:
                final()

        tasks.submit = fake_submit
        with patch("src.application.smt_analysis.verify_profile_sources"):
            with patch("src.application.smt_analysis.source_signature",
                       return_value=[("new",)]):
                panel.check_source_changes()
        assert panel.last_result is None
        assert "输入文件已变化" in panel.summary.get()
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# locating / detail
# --------------------------------------------------------------------------
def test_locate_finding_paths(root):
    located = []
    panel = make_panel(root, on_locate=located.append)
    try:
        panel.last_result = {"object_findings": [
            {"x_mm": 1, "y_mm": 2}, {"x_mm": None, "y_mm": 2}]}
        panel.findings.insert("", "end", iid="0")
        panel.findings.insert("", "end", iid="1")
        panel.findings.selection_set("0")
        panel._locate_finding()
        assert located and located[0]["x_mm"] == 1

        panel.findings.selection_set("1")
        with patch("src.ui.smt_panel.messagebox.showinfo") as info:
            panel._locate_finding()
            info.assert_called_once()
    finally:
        panel.destroy()


def test_show_requirement_and_detail(root):
    panel = make_panel(root)
    try:
        panel._requirements = [{"item": "条目", "supplier_value": "条件",
                                "equipment": "设备", "inspection": "方法",
                                "design_guidance": "建议", "reference": "参考",
                                "reason": "口径"}]
        panel.review_tree.insert("", "end", iid="0")
        panel.review_tree.selection_set("0")
        panel._show_requirement()
        assert "条目" in panel.review_detail.get("1.0", "end")

        panel.last_result = {"items": [{
            "id": "1", "label": "L", "reason": "R", "source": "", "advice": "A",
            "note": "N"}]}
        panel.tree.insert("", "end", iid="0")
        panel.tree.selection_set("0")
        panel.show_detail()
        text = panel.detail.get("1.0", "end")
        assert "未提供" in text and "N" in text
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------
def test_run_guards(root):
    import src.ui.smt_panel as mod

    panel = make_panel(root, tasks=Tasks({"smt-profile": True}))
    try:
        with patch.object(mod.messagebox, "showwarning") as warn:
            panel.run()
            warn.assert_not_called()
    finally:
        panel.destroy()

    panel = make_panel(root, block="blocked")
    try:
        with patch.object(mod.messagebox, "showwarning") as warn:
            panel.run()
            warn.assert_called_once()
    finally:
        panel.destroy()

    panel = make_panel(root)
    try:
        with patch.object(mod.messagebox, "showinfo") as info:
            panel.run()
            info.assert_called_once()
    finally:
        panel.destroy()


def test_run_success_and_stale_and_failure(root, monkeypatch, tmp_path):
    import src.ui.smt_panel as mod

    monkeypatch.setattr(mod, "design_facts", lambda design, fields, overrides: {})
    import src.ui.paths as paths_mod
    monkeypatch.setattr(paths_mod, "default_output_dir", lambda: str(tmp_path))
    stages = []
    panel = make_panel(root, doc=fake_doc(), on_stage=stages.append)
    try:
        result = minimal_result()
        with patch.object(mod, "analyze_smt_workflow", return_value=result) as flow:
            panel.run()
            flow.assert_called_once()
        assert panel.last_result is result
        assert "smt_start" in stages and "smt_done" in stages
    finally:
        panel.destroy()

    # A revision bump mid-run drops the result.
    tasks = Tasks()

    def stale_submit(key, work, done=None, failed=None, final=None):
        panel.invalidate()
        done(work())
        if final:
            final()

    tasks.submit = stale_submit
    panel = make_panel(root, tasks=tasks, doc=fake_doc())
    try:
        with patch.object(mod, "analyze_smt_workflow", return_value=minimal_result()):
            panel.run()
        assert panel.last_result is None
        assert "丢弃过期结果" in panel.summary.get()
    finally:
        panel.destroy()

    # Worker failure reports and emits the failed stage.
    tasks = Tasks()
    panel = make_panel(root, tasks=tasks, doc=fake_doc(), on_stage=stages.append)
    try:
        with patch.object(mod, "analyze_smt_workflow", side_effect=RuntimeError("boom")):
            with patch.object(mod.messagebox, "showerror") as err:
                panel.run()
                err.assert_called_once()
        assert "smt_failed" in stages
    finally:
        panel.destroy()


def test_run_rejects_odb_plus_manual_gerber(root):
    import src.ui.smt_panel as mod

    panel = make_panel(root, doc=fake_doc())
    try:
        panel.odb_path.set("job.zip")
        panel.gerber_path.set("gdir")
        with patch.object(mod.messagebox, "showerror") as err:
            panel.run()
            err.assert_called_once()
    finally:
        panel.destroy()


# --------------------------------------------------------------------------
# capture / accept / render
# --------------------------------------------------------------------------
def test_capture_analysis_validates_and_collects(root, tmp_path, monkeypatch):
    import src.ui.smt_panel as mod
    import src.ui.paths as paths_mod

    monkeypatch.setattr(paths_mod, "default_output_dir", lambda: str(tmp_path))
    panel = make_panel(root)
    try:
        with pytest.raises(ValueError, match="请先选择"):
            panel.capture_analysis()
    finally:
        panel.destroy()

    panel = make_panel(root, doc=fake_doc())
    try:
        panel.odb_path.set("o")
        panel.gerber_path.set("g")
        with pytest.raises(ValueError, match="ODB"):
            panel.capture_analysis()
    finally:
        panel.destroy()

    panel = make_panel(root, doc=fake_doc(), gerber="auto")
    try:
        panel._apply_profile(fake_doc())
        key = next(iter(panel.fields))
        panel.fields[key][0].set("0.1")
        captured = panel.capture_analysis()
        assert captured["doc"] is not panel.doc
        assert captured["gerber_dir"] == "auto"
        assert captured["overrides"]
        assert captured["output_dir"].endswith("SMT_Sources")
    finally:
        panel.destroy()


def test_accept_result_and_render_result(root, tmp_path):
    panel = make_panel(root)
    try:
        result = minimal_result()
        result["assembly_coverage"] = [
            {"label": "L", "phase": "p", "verdict": "pass", "checked": 1,
             "missing": 0, "required_data": "D"}]
        result["source_association"] = {"rows": [
            {"refdes": "R1", "side": "top", "status": "ok", "boundary": "b",
             "category": "0603", "height_mm": None, "issues": ["i1", "i2"]}]}
        result["bom_analysis"] = {"rows": [
            {"refdes": "R2", "side": "top", "status": "matched",
             "footprint": "0603", "part_number": "P", "issues": []}],
            "total": 1, "matched": 1, "dnp": 0, "findings": []}
        result["assembly_completeness"] = {"top": {"a": True, "b": False}}
        result["baseline_result"] = {"items": [
            {"field": "f", "status": "pass", "actual": 1}]}
        result["baseline_comparison"] = [
            {"field": "f", "label": "L", "baseline_limit": 2,
             "supplier_limit": 3, "status": "pass", "unit": "mm",
             "reason": "R"}]
        result["object_findings"] = [
            {"status": "pass", "id": "1", "refdes": "R1", "x_mm": 1, "y_mm": 2}]
        result["assembly_findings"] = []
        result["items"] = [{
            "status": "pass", "label": "L", "actual": 1, "requirement": 1,
            "unit": "mm", "margin": 0, "source": "", "reason": "r",
            "id": "1", "advice": "a", "note": "n"}]
        panel.accept_result(result)
        assert panel.last_result is result
        assert panel.tree.get_children() == ("0",)
        assert panel.source_tree.get_children()
        assert panel.baseline_tree.get_children() == ("0",)
        assert panel.findings.get_children() == ("0",)
        assert "BOM 1 位号" in panel.summary.get()

        panel.baseline_tree.selection_set("0")
        panel._show_baseline()
        assert "能力对比" in panel.detail.get("1.0", "end")
    finally:
        panel.destroy()


def test_render_result_batches_more_than_100(root):
    panel = make_panel(root)
    try:
        result = minimal_result()
        result["items"] = [{
            "status": "pass", "label": f"L{i}", "actual": None,
            "requirement": 1, "unit": "mm", "margin": None, "source": "",
            "reason": "r", "id": str(i), "advice": "a", "note": "n"}
            for i in range(150)]
        panel._render_result(result, panel._revision)
        assert len(panel.tree.get_children()) == 100
        panel.update()
        panel.after(10, lambda: None)
        # Let the scheduled batch run.
        panel.update()
        assert len(panel.tree.get_children()) >= 100
    finally:
        panel.destroy()


def test_destroy_cancels_pending_render(root):
    panel = make_panel(root)
    try:
        panel._render_id = panel.after(10000, lambda: None)
        panel._destroyed(SimpleNamespace(widget=panel))
        assert panel._render_id is None
    finally:
        panel.destroy()


def test_export_delegates(root):
    hits = []
    from src.ui.smt_panel import SMTPanel

    panel = SMTPanel(root, lambda: {}, Tasks(), lambda: hits.append(1))
    try:
        panel.export()
        assert hits == [1]
    finally:
        panel.destroy()


def test_embedded_hides_run_button(root):
    panel = make_panel(root, embedded=True)
    try:
        assert panel.run_button._flow_hidden is True
    finally:
        panel.destroy()
