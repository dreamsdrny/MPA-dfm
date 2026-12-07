"""Independent Gerber/ODB++ and explicit BOM evidence, never guessed alignment."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp

from src.infrastructure.snapshots import capture_sources, verify_sources


def is_odb_source(path):
    """Classify by structural matrix member, not filename extension or basename."""
    import zipfile
    import tarfile
    path = Path(path)
    if path.suffix.lower()==".rar":
        from src.infrastructure.archives import InputContainer
        with InputContainer(path) as container:
            return any(n.lower().endswith(("matrix/matrix","matrix/matrix.gz","matrix/matrix.z")) for n in container.names)
    if path.is_dir():
        return any((path / name).is_file() or any(p.is_file() for p in path.glob("*/"+name)) for name in ("matrix/matrix","matrix/matrix.gz","matrix/matrix.Z"))
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            return any(n.replace("\\", "/").lower().endswith(("matrix/matrix", "matrix/matrix.gz","matrix/matrix.z")) for n in archive.namelist())
    try:
        with tarfile.open(path, "r:*") as archive:
            for count, member in enumerate(archive):
                if count > 100000:
                    raise ValueError("归档成员过多")
                if member.name.lower().endswith(("matrix/matrix", "matrix/matrix.gz","matrix/matrix.z")):
                    return True
    except tarfile.ReadError:
        pass
    return False


def import_odb(path, step=None):
    from src.design_inputs.odb import parse_odb
    sources = capture_sources([path])
    layout = parse_odb(path, step=step)
    if layout["status"] == "needs_step":
        raise ValueError("ODB++ 有多个 step，请明确选择：" + ", ".join(layout["steps"]))
    verify_sources(sources)
    return dict(source_path=sources[0]["path"], input_fingerprints=sources,
                selected_step=layout["selected_step"], errors=layout["warnings"],
                layers=[dict(name=r["name"], role=r["role"], objects=r["feature_count"])
                        for r in layout["films"]], copper_layer_count=layout["copper_layer_count"])


def attach_objects(result, objects, design_unit="mm"):
    """Keep BOTH sources' findings, coverage, previews and holes, without overlaying."""
    from src.odb_dfm import attach_odb_result
    previous = deepcopy(result)
    result = attach_odb_result(result, objects, design_unit)
    from src.application.source_identity import register_geometry
    old_id = next((row.get("source_id") for row in result.get("problem_locations", [])[len(previous.get("problem_locations", [])):]
                   if row.get("source_id")), None)
    identity = register_geometry(result, objects["input"]["path"], "odb", [])
    result["primary_odb_source_id"] = old_id or identity
    result["geometry_sources"][identity]["step"] = objects.get("selected_step")
    result["odb_preview"] = objects.get("preview", "")
    if previous.get("geometry_executed"):
        for key in ("geometry_coverage", "geometry_requirements", "gerber_errors", "gerber_layers",
                    "inspection_evidence", "geometry_scan_stats", "gerber_copper_layer_checks",
                    "gerber_mask_bridge_checks", "copper_density", "copper_balance"):
            result[key] = previous.get(key, []) + result.get(key, [])
        for key in ("gerber_folder", "gerber_preview"):
            if previous.get(key):
                result[key] = previous[key]
        result["geometry_elapsed_seconds"] = (previous.get("geometry_elapsed_seconds") or 0) + (result.get("geometry_elapsed_seconds") or 0)
    result["geometry_complete"] = False
    result["geometry_coverage_summary"] = {s: sum(r.get("status") == s for r in result.get("geometry_coverage", []))
                                            for s in ("measured", "partial", "missing", "incomplete")}
    return finalize_bundle(result)


def finalize_bundle(result):
    from src.domain.inspection_state import reconcile_inspections
    from src.verdict import finalize_verdict
    reconcile_inspections(result)
    finalize_verdict(result, geometry={"geometry_complete": False})
    issues = result.get("issues", [])
    result["issue_summary"] = {"高": sum(r.get("severity") == "高" for r in issues),
                               "中": sum(r.get("severity") == "中" for r in issues), "总计": len(issues)}
    from src.application.common import attach_summary
    return attach_summary("pcb", result, result.get("input_fingerprints", []))


def attach_bom(result, path, design=None, odb_path="", odb_step=None, *, bom=None):
    if not path:
        return result
    from src.application.smt_bom import inspect_bom, compare_bom
    design = deepcopy(design or {})
    if result.get("native_extraction") and result.get("input_brd"):
        design.update(_native_payload=result["native_extraction"], _input_brd=result["input_brd"],
                      _brd_sha256=result.get("input_brd_sha256"))
    bom = bom if bom is not None else inspect_bom(path)
    analysis = compare_bom(bom, design)
    result["bom_analysis"] = analysis
    result["bom_findings"] = analysis["findings"]
    for row in analysis["findings"]:
        result.setdefault("items", []).append(dict(category="BOM 资料核对", item=row["rule"], field="bom_consistency",
            source="BOM", status="fail" if row["status"] == "fail" else "warn_limit", design=None, capability=None,
            unit="", message=(row.get("refdes", "") + " · " + row["reason"]).strip(" ·"), note=row["source"],
            refdes=row.get("refdes", ""), x_mm=row.get("x_mm"), y_mm=row.get("y_mm"), side=row.get("side", "")))
        from src.dfm_rules import make_issue
        issue = make_issue(f"BOM-{len(result.get('issues', [])) + 1}", "BOM资料核对", row["rule"],
            "高" if row["status"] == "fail" else "中", row["reason"], count=1,
            note="位号：" + row.get("refdes", "") + "；来源：" + row["source"])
        issue.update(status=row["status"], refdes=row.get("refdes", ""), source_detail=row["source"])
        from src.domain.finding_identity import identity, tag_finding
        # Different BOM reasons must not collapse into a single misleading
        # first-description group; keep explicit membership even without XY.
        point=tag_finding(dict(row, item=row["rule"],field="bom_consistency",unit="",
            rule_id=identity("rule-",[row["rule"],row["reason"],row["status"]]),
            x_mm=row.get("x_mm"),y_mm=row.get("y_mm"),note=row["reason"],
            coordinate_system="brd",coordinate_frame_id="native-brd",coordinate_source=analysis.get("input_brd", ""),measured=None,required=None))
        if analysis.get("input_brd"):
            from src.application.source_identity import register_geometry
            register_geometry(result,analysis["input_brd"],"brd",[point])
        result.setdefault("problem_locations",[]).append(point)
        issue.update(rule_id=point["rule_id"],member_ids=[point["finding_id"]],picture=False,
            suggestion="核对所列位号、BOM物料用途、DNP和各来源完整性；分别查看BRD与ODB++核对结果，不凭缺提取判漏件")
        result.setdefault("issues", []).append(issue)
    result.setdefault("items", []).append(dict(category="BOM关联范围", item="BOM位号/物料/物理模型分层核对", field="bom_association_scope",
        source="BOM", status="info", design=analysis["refdes_matched"], capability=None, unit="count",
        message=f"Layout范围{analysis['placement_total']}个，位号关联{analysis['refdes_matched']}个，非贴装物料{analysis['nonplacement_total']}条；料号、装配状态及物理兼容性见逐项核对，不以缺少可选列判冲突"))
    result.setdefault("geometry_coverage", []).append(dict(rule="bom_brd_identity", status="partial" if analysis["brd_total"] else "missing",
        checked=analysis["refdes_matched"], note=f"BOM Layout范围 {analysis['placement_total']} / BRD {analysis['brd_total']}；仅核对当前.brd；位号关联无需Gerber",
        required_data="物料身份、装配状态和物理模型独立验证；BOM可不含封装/面别/坐标/DNP列"))
    result.setdefault("release_blockers", []).append("BOM核对不证明完整装配几何或制造放行")
    result.setdefault("input_fingerprints", []).extend(bom["input_fingerprints"])
    result["input_fingerprints"].extend(analysis["brd_input_fingerprints"])
    verify_sources(bom["input_fingerprints"])
    return finalize_bundle(result)


def run_independent(request, kind="gerber", odb_path="", odb_step=None, bom_path="", odb_sources=()):
    from src.application.gerber_analysis import run_gerber_analysis
    from src.odb_dfm import analyze_odb
    from src.dfm_engine import analyze_design, capability_fingerprint
    from src.application.common import attach_summary
    request = deepcopy(request)
    verify_sources(request.imported_sources)
    verify_sources(odb_sources)
    sources = capture_sources([request.source_path, odb_path, bom_path, request.geometry_data])
    rule_hash = capability_fingerprint(request.factory)
    if kind == "gerber":
        result = run_gerber_analysis(request)
    elif kind == "odb":
        if not request.imported_sources or request.imported_sources[0]["path"] != str(Path(request.source_path).resolve()):
            raise ValueError("请先成功导入当前 ODB++")
        if any(k.startswith("_brd") for k in request.design):
            raise ValueError("独立ODB++不能继承BRD快照")
        verify_sources(request.stackup_sources)
        result = analyze_design(deepcopy(request.design), request.board_type, request.capability_level, request.factory)
        # Use only explicit standalone geometry options; never accept a BRD-bound JSON.
        options = {}
        if request.geometry_data:
            import json
            from src.infrastructure.resources import read_bounded
            doc = json.loads(read_bounded(request.geometry_data, 16 * 1024 * 1024).decode("utf-8-sig"))
            if not isinstance(doc, dict) or doc.get("brd_sha256"):
                raise ValueError("独立ODB++不能使用BRD绑定几何配置")
            options = doc.get("geometry_options", doc)
            if not isinstance(options, dict):
                raise ValueError("geometry_options必须为对象")
        objects = analyze_odb(request.source_path, step=odb_step, geometry_options=options,
                              object_rules=options.get("object_rules"),
                              preview_path=Path(mkdtemp(prefix="mpa-odb-")) / "ODB_preview.html")
        if request.design.get("layer_count") and request.design["layer_count"] != objects["copper_layer_count"]:
            raise ValueError("输入铜层数与ODB++不一致，请核对资料")
        result = attach_objects(result, objects)
        result.update(input_odb=str(Path(request.source_path).resolve()), analysis_mode="odb_only",
                      analyzed_at=datetime.now().isoformat(timespec="seconds"), input_fingerprints=list(request.imported_sources))
        result["input_fingerprints"] += list(request.stackup_sources)
    else:
        raise ValueError("未知独立资料类型")
    if kind == "gerber" and odb_path:
        objects = analyze_odb(odb_path, step=odb_step,
                              preview_path=Path(mkdtemp(prefix="mpa-odb-")) / "ODB_preview.html")
        result = attach_objects(result, objects)
        result.update(input_odb=str(Path(odb_path).resolve()), analysis_mode="gerber_odb")
        result.setdefault("release_blockers", []).append("Gerber与ODB++分别检查；版本、原点/对象对应未经证明，不自动跨文件叠加")
    result = attach_bom(result, bom_path, request.design,
                        odb_path=request.source_path if kind == "odb" else odb_path, odb_step=odb_step)
    verify_sources(sources)
    verify_sources(request.imported_sources)
    verify_sources(request.stackup_sources)
    verify_sources(odb_sources)
    if capability_fingerprint(request.factory) != rule_hash:
        raise ValueError("分析期间PCB能力规则变化")
    result.setdefault("input_fingerprints", []).extend(sources)
    result["sources_used"] = dict(gerber=result.get("input_gerber", ""), odb=result.get("input_odb", ""), bom=bom_path)
    from src.application.parameter_snapshot import attach_parameter_snapshot
    from src.application.net_locate import attach_network_inventory
    attach_parameter_snapshot(result, request.design)
    attach_network_inventory(result)
    return attach_summary("pcb", finalize_bundle(result), result["input_fingerprints"])
