"""Regression: six false-positive/duplicate report classes stay non-defects."""
from copy import deepcopy

from src.application.hole_wall_spacing import attach_native_hole_spacing
from src.application.pcb_joint_analysis import append_joint_review_notices
from src.dfm_engine import analyze_design, load_capability
from src.domain.capability_inspection import evaluate_capabilities, merge_input_rows
from src.domain.joint_labels import is_report_notice
from src.gerber_analysis import analyze_gerbers, attach_gerber_result


def region(points, function):
    lines = ["%FSLAX46Y46*%", "%MOMM*%", f"%TF.FileFunction,{function}*%", "G36*"]
    for i, (x, y) in enumerate([*points, points[0]]):
        lines.append(f"X{round(x*1e6)}Y{round(y*1e6)}D{'02' if i == 0 else '01'}*")
    return "\n".join([*lines, "G37*", "M02*", ""])


def rectangle(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def setup_films(folder):
    (folder/"board.gko").write_text("%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.01*%\nD10*\n"
        "X0Y0D02*\nX10000000Y0D01*\nX10000000Y10000000D01*\nX0Y10000000D01*\nX0Y0D01*\nM02*\n")
    for name, function in (("top.gtl", "Copper,L1,Top"), ("bottom.gbl", "Copper,L2,Bot")):
        (folder/name).write_text(region(rectangle(.2, .2, 9.8, 9.8), function))


def drill_metadata():
    return dict(plated=False, process="mechanical", start_layer=1, end_layer=2,
                alignment_confirmed=True)


def write_drill(folder, diameter, count):
    lines = ["M48", "METRIC", f"T01C{diameter}", "%", "T01"]
    for i in range(count):
        lines.append(f"X{5 + i * .5:.3f}Y5.000")
    lines.append("M30")
    (folder/"holes.drl").write_text("\n".join(lines) + "\n")


def native_pair():
    holes = [
        dict(id="a", x_mm=0., y_mm=0., drill_mm=.2032, net="A", plated=True,
             start_layer="TOP", end_layer="BOTTOM"),
        dict(id="b", x_mm=.6604, y_mm=0., drill_mm=.2032, net="B", plated=True,
             start_layer="TOP", end_layer="BOTTOM"),
    ]
    return dict(source_brd="synthetic.brd", source_brd_sha256="hash",
                updates=dict(layers=["TOP", "BOTTOM"]),
                objects=dict(holes=holes, complete=dict(pads=True)))


def test_layer_count_reference_value_is_info_not_high_warning():
    row = next(r for r in evaluate_capabilities(load_capability(), dict(layer_count=6))
               if r["capability_path"] == "material/layer_count")
    assert row["status"] == "info"
    assert row["coverage_state"] == "参考值待确认"
    assert row["measurements"] == {"value": 6}


def test_pth_constraint_is_one_review_item_not_a_physical_defect():
    result = analyze_design(dict(pth_to_pth_spacing=.254))
    item = next(r for r in result["items"] if r.get("field") == "pth_to_pth_spacing")
    issue = next(r for r in result["issues"] if r.get("field") == "pth_to_pth_spacing")
    assert item["status"] == "warn_limit"
    assert "约束设置" in item["item"]
    assert issue["severity"] == "中"
    assert issue["status"] == "review"
    # The capability ledger must not create a second hole-wall issue from the
    # same BRD constraint.
    cap = load_capability()
    rows = evaluate_capabilities(cap, dict(pth_to_pth_spacing=.254))
    merge_input_rows(result, [r for r in rows
                              if r["capability_path"] == "trace/hole_to_hole_spacing/pth_to_pth"])
    duplicates = [r for r in result["issues"]
                  if str(r.get("capability_path", "")) == "trace/hole_to_hole_spacing/pth_to_pth"]
    assert not duplicates


def test_pth_compliant_geometry_keeps_one_review_constraint_with_evidence():
    result = analyze_design(dict(pth_to_pth_spacing=.254))
    result.update(input_brd_sha256="hash", input_brd="synthetic.brd")
    attach_native_hole_spacing(result, native_pair(), {})
    issue = next(r for r in result["issues"] if r.get("field") == "pth_to_pth_spacing")
    assert issue["severity"] == "中" and issue["status"] == "review"
    assert "0.457200" in issue["description"]
    assert issue["member_ids"]
    assert not any(str(r.get("capability_path", "")) == "trace/hole_to_hole_spacing/pth_to_pth"
                   for r in result["issues"])


def test_joint_review_rows_aggregate_to_one_observation_per_rule():
    checks = []
    for i in range(971):
        checks.append(dict(rule="joint_hole_process", status="review", scope=str(i),
                           note="唯一孔映射后的明确属性核对", source_ids=["s1"], evidence_id=f"e{i}"))
    for pin in ("J1.32", "J1.28", "U39.11", "U39.12"):
        checks.append(dict(rule="joint_ipc_unconnected", status="review", scope=pin,
                           note="IPC明确不连接端子保留观察", source_ids=["s2"], evidence_id=pin))
    for pin in ("C243.1:L6", "J2.9:L1"):
        checks.append(dict(rule="joint_pad_copper", status="review", scope=pin,
                           note="extracta FULL_GEOMETRY投影仍需独立验证",
                           source_ids=["s1", "s3"], evidence_id=pin))
    result = dict(items=[], issues=[])
    append_joint_review_notices(result, checks)
    by_rule = {row["field"]: row for row in result["issues"]}
    assert set(by_rule) == {"joint_hole_process", "joint_ipc_unconnected", "joint_pad_copper"}
    assert all(row["status"] == "info" and row["severity"] == "低" for row in by_rule.values())
    assert by_rule["joint_hole_process"]["count"] == 971
    assert by_rule["joint_ipc_unconnected"]["count"] == 4
    assert by_rule["joint_pad_copper"]["count"] == 2
    assert all(is_report_notice(row) for row in by_rule.values())
    assert not any(row["status"] == "fail" for row in result["issues"])


def test_joint_review_notices_are_kept_in_analysis_basis():
    checks = [
        dict(rule="joint_ipc_unconnected", status="review", scope="J1.32",
             note="IPC明确不连接端子保留观察", source_ids=["s2"], evidence_id="J1.32"),
        dict(rule="joint_hole_process", status="review", scope="0",
             note="唯一孔映射后的明确属性核对", source_ids=["s1"], evidence_id="e0"),
        dict(rule="joint_pad_copper", status="review", scope="L6",
             note="C243.1:L6:extracta投影仍需独立验证", source_ids=["s1", "s3"], evidence_id="C243.1"),
    ]
    result = dict(verdict="需复核", items=[], issues=[], problem_locations=[])
    append_joint_review_notices(result, checks)
    from src.adapters.review_report import build_review_workbook
    book = build_review_workbook("pcb", result, board_meta={"report_layout": "concise"})
    try:
        assert "分析依据" in book.sheetnames
        summary = "\n".join(str(cell.value) for row in book["Issue summary"] for cell in row if cell.value)
        assert "IPC不连接端子" not in summary and "孔工艺属性资料缺口" not in summary
        text = "\n".join(str(cell.value) for row in book["分析依据"] for cell in row if cell.value)
        assert "IPC不连接端子" in text and "孔工艺属性资料缺口" in text and "C243.1" in text
    finally:
        book.close()


def test_report_renders_hole_type_and_signal_summary():
    result = dict(verdict="需复核", items=[], issues=[], hole_type_summary=[
        dict(object_kind="via", hole_type="through", start_layer=1, end_layer=6,
             diameter_mm=.2032, count=960, net="GND", padstacks=["VIA8-16"]),
        dict(object_kind="via", hole_type="buried", start_layer=2, end_layer=5,
             diameter_mm=.2, count=3, net="SIG", padstacks=["BBVIA"]),
    ])
    from src.adapters.review_report import build_review_workbook
    book = build_review_workbook("pcb", result, board_meta={"report_layout": "concise"})
    try:
        assert "孔类型与信号连接" in book.sheetnames
        page = book["孔类型与信号连接"]
        text = "\n".join(str(cell.value) for row in page for cell in row if cell.value)
        assert "通孔" in text and "埋孔" in text and "GND" in text and "SIG" in text
        assert "960" in text
    finally:
        book.close()


def test_gerber_only_does_not_require_excellon_by_default(tmp_path):
    setup_films(tmp_path)
    write_drill(tmp_path, ".2032", 2)
    bundle = analyze_gerbers(tmp_path, layer_count=2)
    assert not any(row["rule"] == "drill_geometry" and row["status"] == "missing"
                   for row in bundle["geometry_coverage"])
    assert not any("Excellon" in str(error) for error in bundle["errors"])
    assert not any(row.get("field") == "gerber_drill_diameter_min" for row in bundle["checks"])


def test_excellon_8mil_tool_passes_without_per_hole_warnings(tmp_path):
    setup_films(tmp_path)
    write_drill(tmp_path, ".2032", 6)
    bundle = analyze_gerbers(tmp_path, layer_count=2,
                             geometry_options=dict(drills={"holes.drl": drill_metadata()}))
    assert not any(row["field"] == "gerber_drill_diameter_min" for row in bundle["checks"])
    result = attach_gerber_result(analyze_design({}), bundle)
    assert not any(row.get("field") == "gerber_drill_diameter_min" for row in result["issues"])


def test_excellon_below_limit_is_one_tool_issue_not_six(tmp_path):
    setup_films(tmp_path)
    write_drill(tmp_path, ".19", 6)
    bundle = analyze_gerbers(tmp_path, layer_count=2,
                             geometry_options=dict(drills={"holes.drl": drill_metadata()}))
    checks = [row for row in bundle["checks"] if row["field"] == "gerber_drill_diameter_min"]
    assert len(checks) == 1 and checks[0]["hole_count"] == 6
    result = attach_gerber_result(analyze_design({}), bundle)
    issues = [row for row in result["issues"] if row.get("field") == "gerber_drill_diameter_min"]
    assert len(issues) == 1 and issues[0]["count"] == 1
    assert "1 组 / 6 孔" in issues[0]["description"]
