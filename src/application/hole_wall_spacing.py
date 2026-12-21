"""Bind a native wall scan to this BRD hash and attach traceable records."""
from src.domain.hole_wall_spacing import scan_hole_walls
from src.domain.layout_geometry import ScanLimits
from src.domain.pcb_issues import make_issue
from src.application.source_identity import register_geometry
from src.infrastructure.cancellation import checkpoint


def attach_native_hole_spacing(result, native, design, options=None):
    if not native or not native.get("objects"):
        return result
    if result.get("input_brd_sha256") and native.get("source_brd_sha256")!=result["input_brd_sha256"]:
        raise ValueError("孔壁测量原生来源与当前BRD哈希不一致")
    constraint = next((r for r in result.get("items", []) if r.get("field") == "pth_to_pth_spacing"), {})
    required = constraint.get("capability")
    if required is None:
        attach_native_caf_spacing(result, native, design, options)
        return result
    scan = scan_hole_walls(native["objects"].get("holes", []), native.get("updates", {}).get("layers") or design.get("layers") or [],
        required, complete=native["objects"].get("complete", {}).get("pads") is True,
        limits=ScanLimits(**(options or {}).get("scan_limits", {})),checkpoint=checkpoint)
    rows = scan["measurements"]
    source_id = register_geometry(result, native.get("source_brd", result.get("input_brd", "")), "brd", rows)
    result["geometry_sources"][source_id]["sha256"] = native.get("source_brd_sha256")
    result.setdefault("geometry_coverage", []).append(scan["coverage"])
    result["native_hole_wall_scan"] = scan
    if scan["coverage"]["status"] in ("missing","incomplete","partial"):
        result.setdefault("release_blockers",[]).append("原生孔壁间距："+scan["coverage"]["note"])
    result.setdefault("problem_locations", []).extend(rows)
    result.setdefault("observed_measurements",[]).extend(dict(r,field="pth_to_pth_spacing",basis="native_round_hole_wall") for r in rows)
    if rows and not scan["findings"] and scan["coverage"]["status"]!="incomplete":
        for issue in result.get("issues",[]):
            if issue.get("field")=="pth_to_pth_spacing":
                issue.update(member_ids=[r["finding_id"] for r in rows],picture=True,source_id=source_id,
                    coordinate_frame_id=source_id,layer=rows[0]["layer"],
                    rule="不同网络孔壁间距（BRD约束设置）", severity="中", status="review",
                    suggestion=f"所列圆通孔实测满足 ≥{required:g} mm；请评审BRD约束是否提升至板厂能力，防止后续布孔风险；不把约束不足当作当前孔对缺陷")
                issue["description"] += (f"；另经原生孔几何测量：最小异网通孔壁净距 {rows[0]['measured']:.6f} mm，"
                    f"要求 ≥{required:g} mm，未发现低于该限值的已扫描圆通孔；约束值与实测值不得混同")
    _merge_duplicate_constraint_issues(result)
    for i, row in enumerate(scan["findings"], 1):
        message = (f"孔 {row['object_id']} [{row['net']}] / {row['other_object_id']} [{row['other_net']}]；"
                   f"{row['layer']}；孔壁实测 {row['measured']:.6f} mm，要求 ≥{required:g} mm")
        result.setdefault("items", []).append(dict(row, category="钻孔几何实测", design=row["measured"], message=message))
        issue = make_issue(f"PTH-WALL-{i}", "钻孔几何实测", row["item"], "高", message,
            suggestion="增大所列异网孔对的孔壁净距或与板厂确认CAF专用能力；核对孔径公差，不直接修改客户设计",
            measured=row["measured"], required=required, unit="mm", layer=row["layer"], status=row["status"], note=row["note"])
        issue.update(field=row["field"], rule_id=row["rule_id"], limit_id=row["limit_id"],
            member_ids=[row["finding_id"]], source_id=source_id, coordinate_frame_id=source_id)
        result.setdefault("issues", []).append(issue)
    attach_native_caf_spacing(result, native, design, options)
    return result


def _merge_duplicate_constraint_issues(result):
    """One BRD constraint, one review item; never a second physical defect.

    Older snapshots and the capability ledger used to create a second issue
    from ``capability:trace/hole_to_hole_spacing/pth_to_pth``. That row is
    retained for the capability ledger but must not be counted as another
    hole-wall problem.
    """
    for issue in list(result.get("issues", [])):
        if issue.get("field") == "pth_to_pth_spacing":
            continue
        path = str(issue.get("capability_path") or issue.get("field") or "").removeprefix("capability:")
        if path == "trace/hole_to_hole_spacing/pth_to_pth":
            result["issues"].remove(issue)
    for item in result.get("items", []):
        path = str(item.get("capability_path") or "")
        if path == "trace/hole_to_hole_spacing/pth_to_pth" and item.get("status") in ("fail", "warn_limit", "review"):
            item.update(status="info", coverage_state="资料提示",
                message="BRD约束由设计规则项单独核对；本能力项不按约束值冒充孔壁实测，也不重复计为缺陷")


def attach_native_caf_spacing(result, native, design, options=None):
    """CAF geometric screening is source-bound, not a SpacingCSet comparison.

    A partial round-through-hole scan cannot approve blind holes, unknown nets,
    material selection or CAF humidity/bias reliability tests. A supplier's
    reference threshold also remains unconfirmed, even with real geometry.
    """
    from copy import deepcopy
    from src.dfm_engine import load_capability
    from src.domain.capability_inspection import merge_input_rows

    path = "material/caf_spacing"
    item = next((r for r in result.get("items", []) if r.get("capability_path") == path), None)
    if not item or not result.get("factory"):
        return
    capability = load_capability(result.get("board_type", "rigid"),
        result.get("capability_level", "standard"), result["factory"])
    rule = capability.get("inspection_rules", {}).get(path, {})
    spec = next((s for s in rule.get("criteria", []) if s.get("field") == "value"
        and s.get("unit") == "mm" and s.get("op") == "min"), None)
    if not spec:
        return
    required = spec["limit"]
    # Scan at this CAF limit, not the potentially different PTH production limit.
    scan = scan_hole_walls(native["objects"].get("holes", []),
        native.get("updates", {}).get("layers") or design.get("layers") or [], required,
        complete=native["objects"].get("complete", {}).get("pads") is True,
        limits=ScanLimits(**(options or {}).get("scan_limits", {})), checkpoint=checkpoint)
    result["native_caf_wall_scan"] = scan
    rows = scan["measurements"]
    if not rows:
        return  # keep the explicit missing-data item, never use a constraint
    measured = min(r["measured"] for r in rows)
    from src.domain.finding_identity import tag_finding
    points = []
    for actual in rows:
        point = {k: v for k, v in actual.items() if k not in ("finding_id", "rule_id", "limit_id")}
        point.update(item="CAF防护（圆通孔几何筛查）", field="capability:"+path,
            check_key="capability:"+path, capability_path=path,
            status="info" if point["measured"] >= required else "warn_limit" if rule.get("reference_only") else "fail")
        points.append(tag_finding(point))
    source_id = register_geometry(result, native.get("source_brd", result.get("input_brd", "")), "brd", points)
    result["geometry_sources"][source_id]["sha256"] = native.get("source_brd_sha256")
    result.setdefault("problem_locations", []).extend(points)
    result.setdefault("inspection_evidence", []).append(dict(check_key="capability:"+path,
        inspected=True, complete=False, measured=measured, source=native.get("source_brd", ""),
        scope=scan["coverage"]["note"], required_data="异网圆通孔几何筛查仅为部分范围，非CAF可靠性认证"))
    within = measured >= required
    reference = rule.get("reference_only", False)
    row = deepcopy(item)
    row.update(design=measured, measured=measured, capability=required, required=required, unit="mm",
        measurements=dict(value=measured), status="info" if within else "warn_limit" if reference else "fail",
        coverage_state="部分检查", source="BRD圆通孔孔壁几何实测",
        source_detail=native.get("source_brd", result.get("input_brd", "")),
        scope=scan["coverage"]["note"], measurement_basis="round_hole_wall",
        full_board_complete=False,
        message=f"已扫描异网圆通孔的最小孔壁净距 {measured:.6f} mm，CAF几何参考 ≥{required:g} mm；"
            + ("满足已扫描范围" if within else "低于参考值，需板厂评审" if reference else "已扫描孔对不足")
            + "；不使用BRD间距约束。仅圆通孔范围，盲埋/槽孔、未知网络和CAF材料/温湿度/偏压可靠性仍需核查"
            + ("；新增/补充参考项，未经板厂确认不作制造放行" if reference else ""))
    merge_input_rows(result, [row])
    for issue in result.get("issues", []):
        if issue.get("capability_path") == path:
            issue.update(member_ids=[p["finding_id"] for p in points], source_id=source_id,
                coordinate_frame_id=source_id, picture=True, measurement_basis="round_hole_wall")
