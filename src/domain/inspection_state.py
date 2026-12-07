"""One authoritative lifecycle per rule/scope; evidence is not full-board approval."""
from collections import defaultdict

LABELS = {"unavailable": "未获取", "available": "已取得数据", "checked": "已检查", "partial": "部分检查"}
VERDICTS = {"fail": "不符合", "review": "需复核", "within_scope": "满足当前检查范围"}
ALIASES = {
    "solder_mask_bridge": "solder_mask_bridge", "layer_solder_mask_bridge": "solder_mask_bridge",
    "gerber_mask_bridge": "solder_mask_bridge", "gerber_mask_web": "solder_mask_bridge", "gerber_mask_bridge_scan": "solder_mask_bridge",
    "min_line_width": "line_width", "layer_min_line_width": "line_width", "gerber_trace_width": "line_width", "gerber_copper_width": "line_width", "gerber_copper_neck": "line_width",
    "min_spacing": "line_spacing", "layer_min_spacing": "line_spacing", "gerber_copper_spacing": "line_spacing", "gerber_copper_slot": "line_spacing",
    "silkscreen_width": "silkscreen_width", "gerber_silk_width": "silkscreen_width",
    "silkscreen_to_mask": "silkscreen_to_mask", "gerber_silk_mask": "silkscreen_to_mask",
    "silkscreen_to_outline": "silkscreen_to_outline", "gerber_silk_edge": "silkscreen_to_outline",
    "npth_to_edge": "npth_to_edge", "pad_to_mask_clearance": "pad_to_mask_clearance", "layer_pad_to_mask_clearance": "pad_to_mask_clearance",
    "gerber_npth_edge": "npth_to_edge", "gerber_pad_mask_clearance": "pad_to_mask_clearance",
    "gerber_pad_mask_covered": "pad_to_mask_clearance",
    "gerber_drill_diameter_max": "max_mech_drill",
    "gerber_npth_copper": "npth_to_copper",
    "gerber_pth_spacing": "pth_to_pth_spacing",
    "test_pad_diameter": "test_pad_2wire",
}


def check_key(field):
    return ALIASES.get(field, field)


def reconcile_inspections(result):
    """Reconcile data gaps with real scans; never erase failures or unrelated gaps."""
    from src.domain.capability_inspection import merge_geometry_coverage
    merge_geometry_coverage(result)
    items = [row for row in result.setdefault("items", []) if row.get("source") != "统一检查状态"]
    groups = defaultdict(list)
    for item in items:
        if item.get("field") == "gerber_copper_scan":
            continue  # Per-layer execution summary, not another independent rule.
        key = item.get("check_key") or check_key(item.get("field", "")) or item.get("item", "")
        if key:
            item["check_key"] = key
            groups[key].append(item)
    evidence = defaultdict(list)
    for row in result.get("gerber_mask_bridge_checks", []):
        evidence["solder_mask_bridge"].append(dict(row, scope=row.get("layer", ""), inspected=bool(row.get("checked")), complete=False))
    if result.get("geometry_executed"):
        for side in ("mask_top", "mask_bottom"):
            if not any(row["scope"] == side for row in evidence["solder_mask_bridge"]):
                evidence["solder_mask_bridge"].append(dict(scope=side, inspected=False, complete=False))
    for row in result.get("gerber_copper_layer_checks", []):
        for key in ("line_width", "line_spacing"):
            evidence[key].append(dict(row, scope=row.get("layer", ""), inspected=bool(row.get("checked")), complete=False))
    expected_layers = len(result.get("stackup", []))
    if expected_layers:
        for key in ("line_width", "line_spacing"):
            if len(evidence[key]) < expected_layers:
                evidence[key].append(dict(scope="未取得的铜层", inspected=False, complete=False))
    for row in result.get("inspection_evidence", []):
        evidence[row["check_key"]].append(dict(row, scope=row.get("scope", ""), inspected=bool(row.get("inspected")), complete=bool(row.get("complete"))))
    coverage_rules = {"npth_to_edge": ("npth_to_edge",), "pad_to_mask_clearance": ("pad_to_mask_clearance",),
                      "different_net_hole_spacing": ("pth_to_pth_spacing",)}
    for row in result.get("geometry_coverage", []):
        for key in coverage_rules.get(row.get("rule"), ()):
            evidence[key].append(dict(row, scope=row.get("layer", ""), inspected=row.get("status") in ("partial", "measured"),
                                      complete=row.get("status") == "measured"))
    states, resolved_data = [], set()
    removed = set()
    for key in sorted(set(groups) | set(evidence)):
        entries, scans = groups[key], evidence[key]
        inspected = [row for row in scans if row["inspected"]]
        available = bool(inspected) or any(row.get("available") for row in scans) or any(row.get("design") is not None for row in entries)
        actual = [row for row in entries if row.get("status") in ("fail", "warn_limit", "pass")]
        failures = [row for row in entries if row.get("status") == "fail"]
        partial = bool(scans) and (not all(row["inspected"] and row["complete"] for row in scans))
        phase = "partial" if (inspected or actual) and partial else "checked" if inspected or actual else "available" if available else "unavailable"
        verdict = "fail" if failures else "review" if phase != "checked" or any(row.get("status") == "warn_limit" for row in entries) else "within_scope"
        state = dict(check_key=key, label=next((row.get("item") for row in entries if row.get("item")),
                                            next((r["label"] for r in scans if r.get("label")), key)),
                     phase=phase, phase_label=LABELS[phase], verdict=verdict, verdict_label=VERDICTS[verdict],
                      scopes=[dict(scope=scope, phase=phase) for scope, phase in dict.fromkeys(
                          (row.get("scope", ""), "checked" if row["inspected"] and row["complete"] else "partial" if row["inspected"] else "unavailable") for row in scans)],
                     full_board_complete=False, sources=sorted({str(row.get("source") or row.get("source_detail") or "") for row in entries + scans} - {""}),
                      evidence_count=len(actual), failure_count=len(failures))
        state["required_data"] = "；".join(dict.fromkeys(str(r.get("required_data")) for r in scans if r.get("required_data")))
        if not state["required_data"] and phase == "unavailable":
            state["required_data"] = next((str(r.get("message")) for r in entries if r.get("message")), "缺当前来源的实际测量/适用规则")
        if phase == "partial" and not state["required_data"]:
            state["required_data"] = "；".join(dict.fromkeys(str(r["note"]) for r in scans if r.get("note"))) or "仅已列对象/图形范围；仍需完整对象语义与未扫描范围复核"
        state["measured_values"] = [dict(scope=r.get("scope", ""), measured=r["measured"], source=r.get("source", ""))
                                    for r in scans if r.get("measured") is not None]
        if key in ("line_width", "line_spacing", "solder_mask_bridge") and not state["required_data"]:
            state["required_data"] = {"line_width":"逐层铜厚与最终铜；已扫描描画/窄颈候选，不是完整骨架最小线宽证明",
                "line_spacing":"逐层最终铜及网络；独立铜块/窄槽候选不能代替完整网络DRC",
                "solder_mask_bridge":"同面阻焊、明确铜厚档位与焊盘语义；板厂文件无该档位时不得自造阈值"}[key]
        states.append(state)
        if inspected:
            for row in entries:
                # Legacy missing-value placeholders are replaced, not actual decisions.
                if row.get("design") is None and row.get("status") == "info" and not row.get("field", "").startswith("gerber_"):
                    removed.add(id(row))
            if all(row["inspected"] for row in scans):
                resolved_data.add(key)
    result["items"] = [row for row in items if id(row) not in removed]
    for state in states:
        if any(row["inspected"] for row in evidence[state["check_key"]]):
            result["items"].append(dict(category="检查状态", item=state["label"], check_key=state["check_key"],
                field="inspection_" + state["check_key"], design=None, capability=None, unit="", status="info",
                source="统一检查状态", message=f"{state['phase_label']} · {state['verdict_label']}；范围："
                + " / ".join(s['scope'] + ':' + LABELS[s['phase']] for s in state['scopes']) + "；部分扫描不等于全板通过"))
    states_by_key = {state["check_key"]: state for state in states}
    for row in result["items"]:
        state = states_by_key.get(row.get("check_key") or check_key(row.get("field", "")))
        if state:
            row["inspection_phase"] = state["phase"]
            row["inspection_verdict"] = state["verdict"]
    result["inspection_states"] = states
    cap = result.get("capability_coverage", {})
    if cap and not cap.get("error"):
        # Rebuild counts from capability-path ledger, never increment counters on
        # repeated reconciliation or promote a partial scan to a complete check.
        for entry in cap.get("ledger", []):
            if entry.get("check_key", "").startswith("capability:"):
                # Typed compound/reference/document checks own their lifecycle.
                # A warning or a single scalar is not a complete compound PASS.
                continue
            state = states_by_key.get(check_key(entry.get("check_key", "")))
            if not state:
                continue
            phase = state["phase"]
            entry.update(phase=phase, inspection_verdict=state["verdict"])
            if phase == "checked":
                entry.update(state="已判定" if entry.get("origin") == "coverage" else "已由检查判定",
                             verdict="fail" if state["verdict"] == "fail" else
                             "warn_limit" if state["verdict"] == "review" else "pass")
            else:
                entry["state"] = {"partial": "部分检查", "available": "已取得数据"}.get(phase, "缺数据")
                entry["verdict"] = "fail" if state["verdict"] == "fail" else "review"
                if not entry.get("need"):
                    entry["need"] = "补充完整检查范围与测量证据；局部检查不等于全板通过"
            if state.get("required_data"):
                entry["need"] = state["required_data"]
            entry["measurements"] = state.get("measured_values", [])
        ledger = cap.get("ledger")
        if ledger is not None:
            cap.update(covered=sum(e["state"] == "已由检查判定" for e in ledger),
                       judged=sum(e["state"] == "已判定" for e in ledger),
                       missing=sum(e["state"] not in ("已判定", "已由检查判定", "未接入") for e in ledger),
                       unmapped=sum(e["state"] == "未接入" for e in ledger),
                       partial=sum(e["state"] == "部分检查" for e in ledger))
        cap["judged_total"] = cap.get("covered", 0) + cap.get("judged", 0)
        by_path = {e["path"]: e for e in ledger or []}
        for item in result["items"] + result.get("issues", []):
            paths = item.get("capability_paths") or [item.get("capability_path")]
            entries = [by_path[p] for p in paths if p in by_path]
            if entries:
                item["coverage_state"] = next((e["state"] for e in entries if e["state"] not in
                    ("已判定", "已由检查判定")), entries[0]["state"])
        for row in result["items"]:
            if row.get("item") == "能力项覆盖清单":
                row["message"] = (f"能力库共 {cap.get('total', 0)} 项；已判定 {cap['judged_total']} 项"
                                  f"（本轮检查 {cap.get('covered', 0)} + 自动覆盖 {cap.get('judged', 0)}），"
                                  f"缺数据 {cap.get('missing', 0)} 项，未接入 {cap.get('unmapped', 0)} 项；"
                                  "逐项状态见报告「能力库覆盖」页，未判定不等于通过")
    # Data availability is distinct from inspection completeness.
    coverage = result.get("coverage") or {}
    from src.domain.pcb_rules import COVERAGE_ITEMS, FLEX_COVERAGE_ITEMS
    label_keys = {label: check_key(field) for label, field in COVERAGE_ITEMS + FLEX_COVERAGE_ITEMS}
    missing = coverage.get("missing_items", [])
    newly_available = [label for label in missing if label_keys.get(label) in resolved_data]
    coverage["missing_items"] = [label for label in missing if label not in newly_available]
    coverage["checked_items"] = list(dict.fromkeys(coverage.get("checked_items", []) + newly_available))
    if coverage.get("total"):
        coverage.update(checked=len(coverage["checked_items"]), ratio=round(len(coverage["checked_items"]) / coverage["total"], 2))
        coverage["level"] = "高" if coverage["ratio"] >= .75 else "中" if coverage["ratio"] >= .5 else "低"
        coverage["note"] = "统计数据可用性，不代表几何完整性；检查状态以 inspection_states 为准"
        result["coverage"] = coverage
    blockers = []
    for text in result.get("release_blockers", []):
        if "外层阻焊桥缺测量或铜厚对应能力" in text and "solder_mask_bridge" in resolved_data:
            continue
        if text.startswith("关键输入缺失："):
            if coverage.get("missing_items"):
                blockers.append("关键输入缺失：" + "、".join(coverage["missing_items"]))
            continue
        if text.startswith(("参数覆盖率 ","数据可用率 ")) and coverage.get("total"):
            continue
        if text.startswith("YAML 能力项缺数据 "):
            if cap.get("missing") or cap.get("unmapped"):
                blockers.append(f"YAML 能力项未获取 {cap.get('missing', 0)} 项，未接入 {cap.get('unmapped', 0)} 项，需确认适用性")
            continue
        blockers.append(text)
    if coverage.get("total") and coverage.get("ratio",0)<.6:
        blockers.append(f"数据可用率 {coverage.get('ratio', 0):.0%}（{coverage.get('checked',0)}/{coverage['total']}项关键输入）低于 60%，仍需补充；不代表算法覆盖率")
    # Never lose a partial-scope barrier even if all inputs were obtained.
    if any(state["phase"] == "partial" for state in states):
        blockers.append("检查项存在部分检查范围，满足局部范围不代表全板通过")
    result["release_blockers"] = list(dict.fromkeys(blockers))
    result["errors"] = [row.get("message", "") for row in result["items"] if row.get("status") == "fail"]
    result["warnings"] = [row.get("message", "") for row in result["items"] if row.get("status") == "warn_limit"]
    return result
