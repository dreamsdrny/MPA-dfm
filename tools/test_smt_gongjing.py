"""共进 SMT 能力库与专用判定：溯源、分档/冲突口径、缺数据不通过、工作流接线。"""
import json
from hashlib import sha256
from pathlib import Path

import pytest

from src.domain.smt_gongjing import CHECKS, scan_gongjing_checks
from src.domain.smt_rules import analyze_smt, compare_smt_baseline

ROOT = Path(__file__).resolve().parents[1]
SUPPLIER_DIR = ROOT / "config/suppliers/smt"
PROFILE_PATH = SUPPLIER_DIR / "smt_capability_gongjing.yaml"
DESIGN_XLSX = SUPPLIER_DIR / "SMT设计端条件采集表-AI (1).xlsx"
PROCESS_XLSX = SUPPLIER_DIR / "SMT设计端条件采集表-AI (2).xlsx"


def load_profile():
    from src.adapters.smt_configuration import load_smt_profile
    return load_smt_profile(PROFILE_PATH)


def fact(value, unit="mm"):
    return dict(value=value, unit=unit, source="已确认夹具输入")


def facts(**fields):
    return {("design", field): fact(value) for field, value in fields.items()}


def prepared(components=(), outline=True, complete=True):
    data = dict(components=list(components), complete=dict(components=complete))
    if outline:
        data["board_outline"] = [[0, 0], [100, 0], [100, 100], [0, 100]]
    return data


def comp(refdes, category, x0, y0=40, w=6, h=20):
    return dict(refdes=refdes, side="TOP", category=category,
                outline=[[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]])


def coverage_map(scan):
    return {row["check_key"]: row for row in scan["coverage"]}


def finding(scan, key):
    return next((f for f in scan["findings"] if f["id"] == "GJ-" + key), None)


# ---------------------------------------------------------------------------
# 任务一（r2 重写）：只写可执行规则，冲突/不可检查项注释保留
# ---------------------------------------------------------------------------
def test_profile_provenance_and_lean_structure():
    doc = load_profile()
    assert "共进" in doc["meta"]["factory"]
    assert doc["meta"]["revision"] == "2026-12-04-r2"
    assert "source_files" not in doc["meta"]
    assert "requirements" not in doc and "source_workbooks" not in doc
    rules = doc["profiles"]["smt"]["rules"]
    assert len(rules) == 30
    assert all(rule.get("source_cell") for rule in rules)
    for name, digest in doc["meta"]["source_sha256"].items():
        assert sha256((SUPPLIER_DIR / name).read_bytes()).hexdigest() == digest


def test_converter_reproduces_committed_yaml_byte_for_byte():
    from tools.convert_gongjing_survey import convert
    regenerated = convert(DESIGN_XLSX, PROCESS_XLSX)
    assert regenerated == PROFILE_PATH.read_text(encoding="utf-8")


def test_active_rules_are_executable_by_software():
    from src.domain.smt_objects import OBJECT_FIELDS
    from src.domain.smt_extended import FIELDS as EXTENDED_FIELDS
    from src.domain.pcb_inputs import FIELD_META
    manual_design = {"rail_clear_width", "tooling_hole_asymmetry", "stamp_hole_diameter",
                     "stamp_hole_pitch", "stamp_hole_to_pad", "routing_bridge_width"}
    design_input = {"board_size_x", "board_size_y", "board_warpage"}
    executable = OBJECT_FIELDS | EXTENDED_FIELDS | set(FIELD_META) | manual_design | design_input
    doc = load_profile()
    for rule in doc["profiles"]["smt"]["rules"]:
        assert rule["field"] in executable, rule["field"]


def test_conflicting_and_uncheckable_items_commented_not_parsed():
    doc = load_profile()
    fields = {rule["field"] for rule in doc["profiles"]["smt"]["rules"]}
    for excluded in ("component_to_edge", "component_spacing", "bga_pitch", "qfn_pitch",
                     "board_min_size_x", "routing_slot_width", "stencil_thickness",
                     "stencil_area_ratio", "paste_pad_spacing", "depanel_board_thickness",
                     "silkscreen_clearance", "connector_spacing", "chip_to_vcut"):
        assert excluded not in fields
    text = PROFILE_PATH.read_text(encoding="utf-8")
    assert "# [两表冲突]" in text and "# [NA]" in text and "# [制程参数无引擎]" in text
    assert "# - id: GJ-SMT-COMPONENT_TO_EDGE" in text
    assert text.count("# [") == 30


def test_null_rules_are_unconfigured_never_pass():
    doc = load_profile()
    result = analyze_smt(doc, "smt", {})
    null_ids = {r["id"] for r in doc["profiles"]["smt"]["rules"]
                if r["op"] != "range" and r["value"] is None}
    assert null_ids == {"GJ-SMT-BOARD_WARPAGE"}
    by_id = {item["id"]: item for item in result["items"]}
    assert all(by_id[rule_id]["status"] in ("unconfigured", "missing") for rule_id in null_ids)
    assert not any(item["status"] == "pass" for item in result["items"])


def test_baseline_comparison_null_safe():
    from src.adapters.smt_configuration import load_smt_profile
    baseline = load_smt_profile(ROOT / "config/internal/smt/smt_design_rules.yaml")
    rows = compare_smt_baseline(load_profile(), "smt", baseline, "internal_standard")
    assert rows
    assert not any(row["status"] == "pass" and row["supplier_limit"] == "未提供" for row in rows)


# ---------------------------------------------------------------------------
# 任务二：专用分档/冲突判定
# ---------------------------------------------------------------------------
def test_empty_inputs_only_coverage_gaps_no_pass():
    scan = scan_gongjing_checks({}, None)
    assert scan["findings"] == []
    assert set(coverage_map(scan)) == set(CHECKS)
    assert all(row["verdict"] == "review" for row in scan["coverage"])


def test_minimum_board_size_tiers():
    fail = scan_gongjing_checks(facts(board_size_x=40, board_size_y=40))
    assert finding(fail, "vacuum_min_size")["status"] == "fail"
    review = scan_gongjing_checks(facts(board_size_x=60, board_size_y=80))
    assert finding(review, "vacuum_min_size")["status"] == "review"
    ok = scan_gongjing_checks(facts(board_size_x=120, board_size_y=160))
    assert finding(ok, "vacuum_min_size") is None
    assert coverage_map(ok)["gj_vacuum_min_size"]["verdict"] == "within_scope"


def test_process_edge_tier_by_component_category():
    chip = [comp("U1", "chip_0402", 40)]
    other = [comp("J1", "connector", 40)]
    assert finding(scan_gongjing_checks(facts(process_edge_mm=4), prepared(chip)),
                   "process_edge_tier")["status"] == "fail"
    assert finding(scan_gongjing_checks(facts(process_edge_mm=4), prepared(other)),
                   "process_edge_tier")["status"] == "review"
    assert finding(scan_gongjing_checks(facts(process_edge_mm=2), prepared(other)),
                   "process_edge_tier")["status"] == "fail"
    ok = scan_gongjing_checks(facts(process_edge_mm=6), prepared(chip))
    assert coverage_map(ok)["gj_process_edge_tier"]["verdict"] == "within_scope"
    unknown = scan_gongjing_checks(facts(process_edge_mm=4), prepared(chip, complete=False))
    assert finding(unknown, "process_edge_tier")["status"] == "review"


def test_nonchip_to_edge_tiers_and_chip_delegation():
    near = scan_gongjing_checks({}, prepared([comp("J1", "connector", 2)]))
    row = finding(near, "nonchip_to_edge_tier")
    assert row["status"] == "fail" and row["refdes"] == "J1" and row["actual"] == 2.0
    mid = scan_gongjing_checks({}, prepared([comp("J2", "connector", 4)]))
    assert finding(mid, "nonchip_to_edge_tier")["status"] == "review"
    far = scan_gongjing_checks({}, prepared([comp("J3", "connector", 6)]))
    assert finding(far, "nonchip_to_edge_tier") is None
    chip_only = scan_gongjing_checks({}, prepared([comp("U1", "chip_0402", 1)]))
    assert finding(chip_only, "nonchip_to_edge_tier") is None
    assert coverage_map(chip_only)["gj_nonchip_to_edge_tier"]["verdict"] == "review"


def test_warpage_tier_by_thickness():
    def warpage_facts(thickness, value):
        rows = facts(board_thickness=thickness)
        rows[("design", "board_warpage")] = fact(value, "percent")
        return rows
    assert finding(scan_gongjing_checks(warpage_facts(1.6, .6)),
                   "warpage_tier")["status"] == "fail"
    ok = scan_gongjing_checks(warpage_facts(1.0, .6))
    assert coverage_map(ok)["gj_warpage_tier"]["verdict"] == "within_scope"
    assert finding(scan_gongjing_checks(warpage_facts(1.0, .8)),
                   "warpage_tier")["status"] == "fail"
    missing = scan_gongjing_checks(facts(board_thickness=1.6))
    assert coverage_map(missing)["gj_warpage_tier"]["phase"] == "unavailable"


def test_depanel_thickness_window():
    assert finding(scan_gongjing_checks(facts(board_thickness=.5)),
                   "depanel_thickness")["status"] == "review"
    ok = scan_gongjing_checks(facts(board_thickness=1.6))
    assert coverage_map(ok)["gj_depanel_thickness"]["verdict"] == "within_scope"


def test_large_board_carrier_review():
    big = scan_gongjing_checks(facts(board_size_x=450, board_size_y=320))
    assert finding(big, "large_board_carrier")["status"] == "review"
    small = scan_gongjing_checks(facts(board_size_x=300, board_size_y=200))
    assert coverage_map(small)["gj_large_board_carrier"]["verdict"] == "within_scope"


def test_stencil_ratio_conflict_never_quantitative():
    scan = scan_gongjing_checks(facts(board_size_x=120, board_size_y=160))
    row = coverage_map(scan)["gj_stencil_ratio_conflict"]
    assert row["verdict"] == "review" and row["phase"] == "unavailable"
    assert not any(f["field"].startswith("stencil_area") for f in scan["findings"])


# ---------------------------------------------------------------------------
# 工作流接线：选共进即运行专用检查，缺资料不通过
# ---------------------------------------------------------------------------
def test_workflow_without_evidence_runs_gongjing_checks():
    from src.application.smt_workflow import analyze_smt_workflow
    result = analyze_smt_workflow(load_profile(), "smt", facts(board_size_x=40, board_size_y=40))
    keys = {row["check_key"] for row in result["assembly_coverage"]}
    assert set(CHECKS) <= keys
    assert any(f["id"] == "GJ-vacuum_min_size" and f["status"] == "fail"
               for f in result["assembly_findings"])
    assert result["verdict"] == "不符合所选能力"
    assert any(s["check_key"] == "gj_vacuum_min_size" for s in result["inspection_states"])


def test_workflow_with_evidence_measures_nonchip_edge(tmp_path):
    from src.application.smt_workflow import analyze_smt_workflow, evidence_template
    board = tmp_path / "board.brd"
    board.write_bytes(b"gongjing fixture")
    evidence = evidence_template(board)
    evidence.update(_source="fixture", coordinate_alignment_confirmed=True,
                    board_outline=[[0, 0], [100, 0], [100, 100], [0, 100]],
                    components=[comp("J1", "connector", 2)], complete=dict(components=True))
    path = tmp_path / "objects.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")
    result = analyze_smt_workflow(load_profile(), "smt", facts(board_size_x=100, board_size_y=100),
                                  design=dict(_input_brd=str(board)), evidence_path=str(path))
    row = next(f for f in result["assembly_findings"] if f["id"] == "GJ-nonchip_to_edge_tier")
    assert row["status"] == "fail" and row["refdes"] == "J1"
    assert result["verdict"] == "不符合所选能力"


def test_other_factories_do_not_run_gongjing_checks():
    from src.adapters.smt_configuration import load_smt_profile
    from src.application.smt_workflow import analyze_smt_workflow
    lijing = load_smt_profile(SUPPLIER_DIR / "smt_capability_lijing.yaml")
    result = analyze_smt_workflow(lijing, "automotive", facts(board_size_x=40, board_size_y=40))
    assert not any(str(row["check_key"]).startswith("gj_") for row in result["assembly_coverage"])


def test_qt_smt_profiles_loads_gongjing():
    from src.application.qt_workbench import smt_profiles
    doc, baseline = smt_profiles("gongjing")
    assert "共进" in doc["meta"]["factory"]
    assert baseline["profiles"]


# ---------------------------------------------------------------------------
# UI 注册
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def tk_root():
    import tkinter as tk
    from tools.tk_env import tk_unavailable
    try:
        r = tk.Tk()
    except tk.TclError as exc:
        if not tk_unavailable(exc):
            raise
        pytest.skip(f"Tcl/Tk 初始化资源不可用：{exc}")
    r.withdraw()
    yield r
    r.destroy()


def test_tk_panel_selects_gongjing(tk_root):
    from tools.test_smt_panel_units import make_panel
    panel = make_panel(tk_root)
    try:
        assert "共进 / Gongjing" in panel.supplier_combo.cget("values")
        panel.supplier.set("共进 / Gongjing")
        panel.load_builtin()
        assert panel.doc is not None
        assert "共进" in panel.doc["meta"]["factory"]
        assert panel.fields
    finally:
        panel.destroy()


def test_qt_supplier_combo_registered():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from src.ui.qt_workbench import QtWorkbench
    window = QtWorkbench()
    try:
        entries = {window.smt_supplier.itemText(i): window.smt_supplier.itemData(i)
                   for i in range(window.smt_supplier.count())}
        assert entries.get("共进 / Gongjing") == "gongjing"
    finally:
        window.close()
        app.processEvents()