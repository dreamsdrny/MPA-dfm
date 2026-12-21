"""Joint analysis use case shared by mixed-source and BRD-only GUI routes."""
from pathlib import Path

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.snapshots import capture_sources, verify_sources


def read_joint_contract(path):
    from src.application.qt_settings import read_options
    from src.domain.pcb_registration import validate_contract
    options = read_options(path)
    document = options.get("joint_analysis", {k: v for k, v in options.items() if k != "configuration_sources"})
    return dict(contract=validate_contract(document), sources=options["configuration_sources"])


def joint_contract_template(records, bom_path=""):
    """Explicitly requested snapshot template; blank identity cannot certify data."""
    entries = []
    for record in records:
        original = record.get("selected_paths")
        path = record["source"]
        digest = capture_sources([path])[0]["sha256"]
        entries.append(dict(path=str(Path(path).resolve()), sha256=digest, board_id="", revision="", source="",
                            step=record.get("data", {}).get("selected_step"), layer_map={}, control_points=[]))
        if original:
            entries[-1]["source"] = "散装Gerber已选择文件暂存集合；请填写产品/版本确认依据"
    if bom_path:
        source = capture_sources([bom_path])[0]
        entries.append(dict(path=source["path"], sha256=source["sha256"], board_id="", revision="", source=""))
    return dict(schema_version=1, tolerance_mm=.004, sources=entries,
                connectivity=dict(source="", geometry_complete=False, barrels_complete=False, net_ties_complete=False))


def save_joint_template(path, records, bom_path=""):
    import json
    from tempfile import TemporaryDirectory
    from src.infrastructure.publication import publish_files
    for record in records:
        verify_sources(record["sources"])
    target = Path(path).resolve()
    inputs = [s for r in records for s in r["sources"]] + capture_sources([bom_path])
    for row in inputs:
        original = Path(row["path"])
        if target == original or original.is_dir() and target.is_relative_to(original):
            raise ValueError("联合合同模板不能写入输入资料目录或覆盖输入")
    document = joint_contract_template(records, bom_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".joint-contract-", dir=target.parent) as temp:
        staged = Path(temp)/target.name
        staged.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        verify_sources(inputs)
        publish_files([(staged, target)])
    return str(target)


def attach_joint_analysis(payload, records, settings, bom_path="", results=None, progress=None):
    from src.application.pcb_joint_inputs import collect_joint_inputs, bind_declarations
    from src.domain.layout_geometry import ScanLimits
    from src.adapters.pcb_configuration import capability_fingerprint, load_capability
    from src.domain.verdict import finalize_verdict
    from src.application.common import attach_summary
    progress = progress or (lambda _: None)
    result = payload["result"]
    digest = capability_fingerprint(settings["factory"])
    if result.get("rule_sha256") != digest:
        raise ValueError("联合分析板厂规则与来源结果不一致")
    options = settings.get("options", {})
    verify_sources(options.get("configuration_sources", []))
    evidence, fingerprints, errors = collect_joint_inputs(records, results or {records[0]["source"]: result}, bom_path, progress,
        options.get("native_odb_step"))
    document = options.get("joint_analysis") or dict(schema_version=1, sources=[])
    contract = bind_declarations(evidence, document)
    _verify_reference_contract(evidence)
    limits = ScanLimits(**options.get("joint_scan_limits", dict(max_candidates=2_000_000, max_findings=100_000)))
    progress("联合分析：版本/Step/坐标配准 → 对象映射 → 铜/IPC电气核对 → 厂商能力证据")
    # Pure GEOS work is process-owned, cancellable and bounded in frozen builds
    # as well as source runs. Never block a Qt worker forever in a boolean op.
    from src.infrastructure.isolated import isolated_call
    try:
        joint = isolated_call("src.domain.pcb_joint", "analyze_joint", (evidence, contract, limits), timeout=240)
    except (ValueError, ArithmeticError) as exc:
        verify_sources(fingerprints)
        joint = dict(schema_version=1, status="review", complete=False, checks=[], object_mappings=[], registrations=[],
            copper_comparisons=[], electrical=[], gaps=["联合几何/映射执行未完成："+str(exc)],
            sources=[{k:v for k,v in s.items() if k != "data"} for s in evidence],
            scope="联合检查未完成；此前各来源检查保留，禁止以缺少联合结果放行")
    joint["scan_limits"] = vars(limits)
    joint["readback_errors"] = errors
    if errors:
        joint["complete"] = False
        joint["status"] = "fail" if joint["status"] == "fail" else "review"
        joint["gaps"].extend(e["source"]+" / "+e["stage"]+"："+e["note"] for e in errors)
    joint["gaps"] = list(dict.fromkeys(joint["gaps"]))
    joint["sources"] = [{k:v for k,v in source.items() if k != "data"} for source in evidence]
    result["joint_analysis"] = joint
    for row in result.get("source_analyses", []):
        source = next((s for s in evidence if s["path"] == row["path"] and s["kind"] == row["kind"]), None)
        registration = next((r for r in joint.get("registrations", []) if source and r["source_id"] == source["id"]), None)
        if registration:
            row["joint_registration"] = registration["status"]
            row["joint_product_identity"] = registration["product_status"]
            row["note"] = "本来源独立检查＋联合核对；同版="+registration["product_status"]+"，配准="+registration["status"]+"；见联合证据页，原未完成范围保留"
    if any(r["status"] == "verified" and r.get("product_status") == "verified" and r["source_id"] != r["reference_id"] for r in joint.get("registrations", [])):
        result["release_blockers"] = [note for note in result.get("release_blockers", []) if not note.startswith("多来源资料均按自身证据检查；")]
        result.setdefault("release_blockers", []).append("多来源已验证部分身份/配准关系，详见联合台账；未验证来源和来源自身未完成检查仍保留，不能抵消缺口")
    from src.application.pcb_joint_capability import evaluate_verified_stackups
    from src.application.pcb_materials import _merge
    evaluations = evaluate_verified_stackups(evidence, joint, settings, progress)
    joint["verified_capability_runs"] = []
    for evaluation in evaluations:
        joint["verified_capability_runs"].append({k: v for k, v in evaluation.items() if k != "result"})
        if evaluation.get("result"):
            extra = evaluation["result"]
            extra["joint_evidence_donor_id"] = evaluation["donor_source_id"]
            for row in extra.get("items", []):
                row["joint_evidence_donor_id"] = evaluation["donor_source_id"]
                row["input_source_id"] = evaluation["source_id"]
                row["input_source"] = next(s["path"] for s in evidence if s["id"] == evaluation["source_id"])
            _merge(result, extra)
            result.setdefault("input_fingerprints", []).extend(extra.get("input_fingerprints", []))
        else:
            result.setdefault("release_blockers", []).append("联合板厂能力互补未完成："+evaluation["note"])
    result.setdefault("input_fingerprints", []).extend(fingerprints)
    result["input_fingerprints"].extend(options.get("configuration_sources", []))
    from src.domain.joint_labels import joint_label
    from src.domain.pcb_issues import make_issue
    for row in joint["checks"]:
        if row["status"] != "fail":
            continue
        display_rule = joint_label(row["rule"])
        result.setdefault("items", []).append(dict(category="联合资料/电气核对", item=display_rule, field=row["rule"],
            source="联合证据图", source_detail=" / ".join(row["source_ids"]), evidence_id=row["evidence_id"],
            status="fail", design=row["measured"], capability=row["required"],
            unit=row["unit"], message=row["note"], note=row["scope"]))
        issue = make_issue("JOINT-"+str(len(result.get("issues", []))+1), "联合资料/电气核对", display_rule,
                           "高", row["note"], count=1,
                           suggestion="按联合来源台账核对所有原始字段、版本与坐标证据；修正后对同版资料重新执行，不覆盖冲突值")
        issue.update(status="fail", picture=False, source_detail=" / ".join(row["source_ids"]),
                     field=row["rule"], report_notice=False,
                     evidence_id=row["evidence_id"], source_id="joint-analysis")
        result.setdefault("issues", []).append(issue)
    append_joint_review_notices(result, joint["checks"])
    _drop_duplicate_hole_wall_constraint(result)
    _dedupe_info_issues(result)
    for gap in joint["gaps"]:
        result.setdefault("release_blockers", []).append("联合分析："+gap)
    result["joint_capability_assessment"] = capability_ledger(result, joint,
        load_capability(settings["board_type"], settings["level"], settings["factory"]))
    _attach_layer_capability_evidence(result, settings)
    result.setdefault("geometry_coverage", []).append(dict(rule="joint_analysis", status="measured" if joint["complete"] else "partial",
        checked=len(joint["checks"]), note=joint["scope"], required_data="见联合版本配准、对象映射、电气和逐项厂商能力台账"))
    result["release_blockers"] = list(dict.fromkeys(result.get("release_blockers", [])))
    # Joint check completion is not full-board DRC or production test coverage.
    finalize_verdict(result, geometry={"geometry_complete": result.get("geometry_complete", False)})
    result.setdefault("supplier_assessment", {}).update(factory=result.get("factory"), factory_label=result.get("factory_label"),
        capability_level=result.get("capability_level"), rule_sha256=digest, verdict=result["verdict"], releasable=result["releasable"],
        joint_status=joint["status"], joint_checks=len(joint["checks"]),
        note="逐来源能力检查＋已验证同版/配准对象的联合核对；冲突不抵消，缺资料/生产实测不算通过")
    attach_summary("pcb", result, result["input_fingerprints"])
    verify_sources(fingerprints)
    verify_sources(options.get("configuration_sources", []))
    if capability_fingerprint(settings["factory"]) != digest:
        raise ValueError("联合分析期间板厂能力发生变化")
    checkpoint()
    return payload


def append_joint_review_notices(result, checks):
    """Aggregate review rows into one observation per joint rule.

    ``review`` means the evidence is missing or the projection/attribute is
    not independently verified. It is not a confirmed defect, so 971 holes
    must not become 971 report problems. These rows remain visible in the
    analysis-basis/gap section.
    """
    from src.domain.joint_labels import joint_label, JOINT_LABELS
    from src.domain.pcb_issues import make_issue
    groups = {}
    for row in checks:
        if row.get("status") != "review":
            continue
        group = groups.setdefault(row.get("rule", ""), dict(count=0, scopes=[], notes=[], source_ids=set(), evidence_ids=[]))
        group["count"] += 1
        scope = str(row.get("scope") or "").strip()
        if scope and scope not in group["scopes"]:
            group["scopes"].append(scope)
        note = str(row.get("note") or "").strip()
        if note and note not in group["notes"]:
            group["notes"].append(note)
        group["source_ids"].update(row.get("source_ids") or [])
        if row.get("evidence_id"):
            group["evidence_ids"].append(row["evidence_id"])
    for rule, group in groups.items():
        label, explanation = JOINT_LABELS.get(rule, (joint_label(rule), ""))
        count = group["count"]
        if rule == "joint_hole_process":
            examples = f"{count} 个孔"
        elif rule == "joint_pad_copper":
            pins = []
            for note in group["notes"]:
                token = note.split(":L", 1)[0].strip()
                if token and token not in pins:
                    pins.append(token)
            examples = "、".join(pins[:8]) or "、".join(group["scopes"][:8])
            if len(pins) > 8:
                examples += "…"
        else:
            examples = "、".join(group["scopes"][:8])
            if len(group["scopes"]) > 8:
                examples += "…"
        description = f"{count} 条记录"
        if examples:
            description += f"（{examples}）"
        description += "；属于资料缺口/观察项/未验证候选，不是确认缺陷，不按记录数量判为问题。"
        source_detail = " / ".join(sorted(group["source_ids"]))
        result.setdefault("items", []).append(dict(category="联合资料/电气核对", item=label, field=rule,
            source="联合证据图", source_detail=source_detail, status="info", design=None, capability=None,
            unit="", message=((explanation + " ") if explanation else "") + description,
            note="；".join(group["notes"])))
        issue = make_issue("JOINT-"+str(len(result.get("issues", []))+1), "联合资料/电气核对", label,
                           "低", description, count=count,
                           suggestion="补齐/确认联合来源的原始字段后再判定；当前只作观察或资料缺口，不按数量判缺陷")
        issue.update(status="info", picture=False, source_detail=source_detail,
                     field=rule, report_notice=True, source_id="joint-analysis",
                     evidence_id=",".join(group["evidence_ids"][:3]), scope=examples)
        result.setdefault("issues", []).append(issue)
    _dedupe_info_issues(result)
    return result


def _dedupe_info_issues(result):
    """One observation per field/limit; duplicate ledger rows are not new gaps."""
    seen = set()
    kept = []
    for issue in result.get("issues", []):
        if issue.get("status") not in ("info", "pass"):
            kept.append(issue)
            continue
        key = (issue.get("field"), issue.get("rule"), issue.get("status"), issue.get("severity"),
               str(issue.get("measured")), str(issue.get("required")), str(issue.get("description")))
        if key in seen:
            continue
        seen.add(key)
        kept.append(issue)
    result["issues"] = kept


def _drop_duplicate_hole_wall_constraint(result):
    """Keep the design-rule constraint issue; the capability ledger row is a notice."""
    if not any(issue.get("field") == "pth_to_pth_spacing" for issue in result.get("issues", [])):
        return
    result["issues"] = [issue for issue in result.get("issues", [])
                        if issue.get("field") == "pth_to_pth_spacing"
                        or str(issue.get("capability_path", "")) != "trace/hole_to_hole_spacing/pth_to_pth"]


def capability_ledger(result, joint, capability):
    """Exact engine paths only; a field name is not fabricated capability proof."""
    from src.domain.pcb_capability_evidence import capability_specs, matching_specs
    paths = capability_specs(capability)
    rows = []
    all_analyses = result.get("source_analyses", [])
    checks = result.get("items", [])
    for index, item in enumerate(checks):
        if item.get("category") == "联合资料/电气核对":
            continue
        valid_paths = matching_specs(item, paths)
        status = item.get("status", "info")
        rows.append(dict(evidence_id=identity_for_ledger(result, item, index), rule=item.get("field") or item.get("item"),
            label=item.get("item"), source=item.get("input_source") or item.get("source_detail") or item.get("source") or "来源字段未获取",
            source_id=item.get("input_source_id"), measured=item.get("design"), required=item.get("capability"), unit=item.get("unit"),
            donor_source_id=item.get("joint_evidence_donor_id"),
            status=status, complete=status in ("pass", "fail") and bool(valid_paths) and item.get("category") not in ("深度制造检查", "制造几何"),
            capability_paths=valid_paths, factory=result.get("factory"), rule_source=result.get("rule_source"),
            rule_revision=result.get("rule_revision"), rule_sha256=result.get("rule_sha256"),
            basis="约束/设计/几何/生产实测来源见原记录；不得互相冒充", note=item.get("message") or item.get("note"),
            missing="" if valid_paths else "未取得引擎到具体厂商能力路径的映射；不推测对应条款"))
    covered = {p for r in rows for p in r["capability_paths"]}
    for path, spec in paths.items():
        if path in covered:
            continue
        production = any(word in path for word in ("roughness", "uniformity", "registration", "fill_rate", "dimple", "ink_max_thickness", "ink_min_thickness"))
        rows.append(dict(evidence_id="capability:"+path, rule=path, label=path, source="厂商能力库", source_id=None,
            measured=None, required=spec, unit=spec.get("unit"), status="missing", complete=False, capability_paths=[path],
            factory=result.get("factory"), rule_source=result.get("rule_source"), rule_revision=result.get("rule_revision"),
            rule_sha256=result.get("rule_sha256"), basis="生产实测" if production else "设计/制造证据待取得或规则未接入",
            missing="需板厂检测报告及明确测量对象/单位/依据，不从设计文件推算合格" if production else "缺明确来源量测或具体能力规则映射",
            note="未检查不等于通过"))
    return dict(factory=result.get("factory"), rule_sha256=result.get("rule_sha256"), rows=rows,
                source_count=len(all_analyses) or 1, joint_status=joint["status"],
                scope="逐项保留实际输入、引擎限值、精确能力路径/缺口；不以联合映射完成度代替制造放行")


def identity_for_ledger(result, row, index):
    from src.domain.finding_identity import identity
    return identity("cap-evidence-", [result.get("rule_sha256"), row, index])


def _verify_reference_contract(evidence):
    from src.domain.pcb_joint import pins, IDENTITY
    from src.domain.pcb_registration import matrix
    reference = next((s for s in evidence if s["kind"] == "brd" and pins(s)), None)
    reference = reference or next((s for s in evidence if s["kind"] in ("odb", "ipc2581") and pins(s)), None)
    reference = reference or next((s for s in evidence if s["kind"] in ("brd", "odb", "ipc2581", "gerber")), None)
    transform = (reference or {}).get("declaration", {}).get("transform")
    if transform and any(abs(a-b) > 1e-9 for a,b in zip(matrix(transform), matrix(IDENTITY))):
        raise ValueError("联合合同参考来源必须保持自身坐标原点；其它来源变换/控制点映射到该参考")
    controls = (reference or {}).get("declaration", {}).get("control_points", [])
    if any(abs(r["x_mm"]-r["target_x_mm"]) > 1e-9 or abs(r["y_mm"]-r["target_y_mm"]) > 1e-9 for r in controls):
        raise ValueError("参考来源控制点必须为自身坐标；不能用控制点移动参考坐标系")


def _attach_layer_capability_evidence(result, settings):
    """Preserve actual per-layer copper bands and scan scope, including passes."""
    from src.adapters.pcb_configuration import load_capability
    from src.domain.pcb_rules import get_line_spacing_capability
    from src.domain.pcb_capability_evidence import capability_specs
    capability = load_capability(settings["board_type"], settings["level"], settings["factory"])
    specs = capability_specs(capability)
    table = capability.get("trace", {}).get("min_line_spacing_by_copper", [])
    def owners(analysis):
        # Aggregates contain copies of child measurements but only the primary's
        # design. Visit the actual owners before considering aggregate copies.
        for child in analysis.get("supplementary_analyses", []):
            yield from owners(child)
        if analysis.get("deep_manufacturing_result"):
            yield from owners(analysis["deep_manufacturing_result"])
        yield analysis
    analyses = owners(result)
    seen = set()
    for analysis in analyses:
        design = analysis.get("analyzed_design", {})
        from src.domain.stackup import copper_layers
        stackup = copper_layers(design,design.get("copper_um"))
        for measure in analysis.get("layer_measurements", []):
            if measure.get("input_source_id") and analysis.get("input_source_id") and measure["input_source_id"]!=analysis["input_source_id"]:
                continue  # this is a copied aggregate row, not this design owner
            key = (measure.get("source"), measure.get("layer"))
            if key in seen:
                continue
            seen.add(key)
            index = measure.get("copper_index")
            thickness = next((r.get("copper_um") for r in stackup if r.get("index") == index), None)
            width_um, spacing_um = get_line_spacing_capability(capability, thickness)
            band = None
            if width_um is not None:
                matches = [(r.get("copper_max_um", 1e9), r.get("copper_min_um", 0), i) for i, r in enumerate(table)
                           if r.get("copper_min_um", 0) <= thickness <= r.get("copper_max_um", 1e9)]
                if matches:
                    band = "trace/min_line_spacing_by_copper/"+str(sorted(matches)[0][2])
            for field, title in (("min_declared_width", "描画线宽"), ("min_boundary_width", "横截面线宽"),
                                 ("min_neck_width", "颈宽"), ("min_component_spacing", "独立铜间距")):
                value = measure.get(field) or {}
                actual = value.get("measured", value.get("width_mm"))
                required = spacing_um if field == "min_component_spacing" else width_um
                required = required/1000 if required is not None else None
                reference=analysis.get("stackup_reference_assessment",{}).get("reference_only") is True
                status = "missing" if actual is None or required is None else "review" if reference or actual < required+.004 else "pass"
                row = dict(label=str(measure.get("layer"))+" "+title, rule=field, source=measure.get("source"),
                    measured=actual, required=required, unit="mm", status=status, complete=False,
                    capability_paths=[band] if band in specs else [], copper_um=thickness,
                    factory=result.get("factory"), rule_source=result.get("rule_source"), rule_revision=result.get("rule_revision"),
                    rule_sha256=result.get("rule_sha256"), basis="明确来源最终铜局部量测；按逐层成品铜厚选档，非全板连续极值证明",
                    missing="需明确该层成品铜厚和对应能力档位" if required is None else "局部横截面/独立铜分量扫描不是完整连续拓扑DRC",
                    note=measure.get("scope"))
                row["evidence_id"] = identity_for_ledger(result, row, len(result["joint_capability_assessment"]["rows"]))
                result["joint_capability_assessment"]["rows"].append(row)
                if band in specs:
                    for pending in result["joint_capability_assessment"]["rows"]:
                        if pending.get("evidence_id") == "capability:"+band:
                            pending["note"] = "本档已有明确逐层量测子记录；完整性见每条范围，非全板通过"
                            pending["status"] = "partial"
