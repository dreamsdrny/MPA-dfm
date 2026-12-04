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
                    rule="不同网络孔壁间距（BRD约束设置）",
                    suggestion=f"所列圆通孔实测满足 ≥{required:g} mm；请评审BRD约束是否提升至板厂能力，防止后续布孔风险；不把约束不足当作当前孔对缺陷")
                issue["description"] += (f"；另经原生孔几何测量：最小异网通孔壁净距 {rows[0]['measured']:.6f} mm，"
                    f"要求 ≥{required:g} mm，未发现低于该限值的已扫描圆通孔；约束值与实测值不得混同")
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
    return result
