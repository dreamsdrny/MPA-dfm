"""Analyze every explicitly imported board source, then combine decisions only.

Rule execution, data availability and coordinates stay owned by each source.
No union of percentages or geometry can certify the whole product.
"""
from copy import deepcopy
from pathlib import Path

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.snapshots import verify_sources
from src.domain.finding_identity import identity
from src.domain.verdict import finalize_verdict

PORTABLE_OPTIONS=frozenset({"scan_limits","object_rules","design_rules","copper_balance","configuration_sources",
    "joint_analysis","joint_scan_limits","joint_contract_sources","silkscreen_method","solder_mask_color",
    "hole_process_rules","limits"})


def analyze_sources(imported, settings, bom_path="", progress=None):
    from src.application.qt_workbench import analyze_source
    from src.application.pcb_materials import _merge, _save_run
    from src.application.common import attach_summary
    from src.application.parameter_snapshot import attach_parameter_snapshot
    from src.adapters.pcb_configuration import capability_fingerprint, normalize_factory
    progress = progress or (lambda _: None)
    settings = deepcopy(settings)
    boards = [imported] + [r for r in settings.get("supplements", []) if r["kind"] in ("brd", "odb", "ipc2581", "gerber")]
    if len(boards)>9 or len({(r['kind'],r['source']) for r in boards})!=len(boards):
        raise ValueError("来源数量超过9个或存在重复来源，拒绝重复分析")
    auxiliary = [r for r in settings.get("supplements", []) if r["kind"] not in ("brd", "odb", "ipc2581", "gerber")]
    # Analyze the explicitly selected BRD first so its real layer table is
    # available as design reference, independent of file-selection order.
    boards.sort(key=lambda r: r["kind"] != "brd")
    all_sources = [s for record in boards + auxiliary for s in record["sources"]]
    all_sources += list(settings.get("bom_sources", [])) + list(settings.get("stackup_sources", []))
    all_sources += list(settings.get("options", {}).get("configuration_sources", []))
    verify_sources(all_sources)
    factory=normalize_factory(settings["factory"])
    rule_hash=capability_fingerprint(factory)
    result = None;models = [];ledger = [];inventories = [];failures = [];first_snapshot=None;material_rows=[];joint_results={}
    stackup_reference = None
    for number, record in enumerate(boards, 1):
        checkpoint()
        progress(f"资料集 {number}/{len(boards)}：{record['kind'].upper()} / {record['source']}；独立比较所选板厂能力")
        current = deepcopy(settings)
        current.pop("multi_source", None)
        current["_joint_child"] = True
        current["supplements"] = auxiliary
        current["step"] = record.get("data", {}).get("selected_step")
        if record["kind"] != "brd" and stackup_reference:
            current.setdefault("design", {})["_selected_brd_stackup_reference"] = deepcopy(stackup_reference)
        omitted_options=[]
        if number>1:
            # Only general settings are portable. XY/ID-bound pad/hole policies
            # from the primary must not be applied to another coordinate owner.
            portable=PORTABLE_OPTIONS
            omitted_options=[key for key in current.get("options",{}) if key not in portable]
            current["options"]={k:v for k,v in current.get("options",{}).items() if k in portable}
        source_key = identity("input-", [record["kind"], record["source"], current["step"], record["sources"]])
        try:
            payload = analyze_source(record, current, bom_path, progress=progress)
        except (ValueError, OSError, ArithmeticError) as exc:
            # One unavailable exporter/parser must not suppress other selected
            # sources. Cancellation (BaseException) and changed inputs escape.
            verify_sources(all_sources)
            note = f"{record['kind'].upper()} {record['source']}：检查未完成：{exc}"
            failures.append(note)
            ledger.append(dict(source_id=source_key, kind=record["kind"], path=record["source"], status="incomplete",
                               verdict="未完成", note=str(exc), selected_step=current["step"], input_fingerprints=record["sources"]))
            progress(note)
            continue
        extra = deepcopy(payload["result"])
        if record["kind"] == "brd":
            from src.application.brd_stackup_reference import reference_from_result
            reference = reference_from_result(extra)
            if reference and reference.get("status") != "conflict":
                stackup_reference = reference
        joint_results[record["source"]] = deepcopy(extra)
        if extra.get("factory")!=factory or extra.get("rule_sha256")!=rule_hash:
            raise ValueError("来源分析使用的板厂/能力规则与资料集请求不一致")
        if omitted_options:
            extra.setdefault("release_blockers",[]).append("主来源对象/坐标配置未套用到本独立来源："+"、".join(omitted_options)+"；需该来源单独确认")
            finalize_verdict(extra,geometry={"geometry_complete":False})
        for row in extra.get("layer_measurements",[]):
            row["coordinate_frame_id"]=(payload.get("model") or {}).get("coordinate_frame_id")
            row["input_source"]=record["source"]
            row["input_source_id"]=source_key
        extra["input_source"]=record["source"]
        extra["input_source_id"]=source_key
        _bind_unowned_findings(extra, source_key)
        extra.setdefault("input_fingerprints",[]).extend(deepcopy(extra.get("analysis_fingerprints",[])))
        for row in extra.get("items", []):
            row["input_source_id"] = source_key
            row["input_source"] = record["source"]
        material_rows.extend(dict(row,comparison_source=record["source"]) for row in extra.get("pcb_material_ledger",[]))
        ledger.append(dict(source_id=source_key, kind=record["kind"], path=record["source"], status="checked",
                           verdict=extra.get("verdict"), verdict_code=extra.get("verdict_code"),
                           coverage=deepcopy(extra.get("coverage", {})), capability_coverage=deepcopy(extra.get("capability_coverage", {})),
                           inspection_states=deepcopy(extra.get("inspection_states", [])),
                           verdict_reasons=deepcopy(extra.get("verdict_reasons", [])),
                           geometry_coverage=deepcopy(extra.get("geometry_coverage", [])),
                           bom_analysis=deepcopy(extra.get("bom_analysis") or extra.get("manufacturing_bom_analysis")),
                           selected_step=current["step"], input_fingerprints=record["sources"],
                           note="本来源已执行；见各项范围和缺口，不等于全板放行"))
        if result is None:
            result = extra
            first_snapshot=deepcopy(extra.get("parameter_snapshot"))
            # The aggregate ledger below owns source-local inspection state.
        else:
            if (result.get("factory"), result.get("rule_sha256")) != (extra.get("factory"), extra.get("rule_sha256")):
                raise ValueError("资料集各来源的板厂/能力规则版本不一致，拒绝合并")
            _merge(result, extra)
            for key in ("placement_comparison", "ipc_terminal_comparison", "placement_inventories"):
                result.setdefault(key, []).extend(deepcopy(extra.get(key, [])))
            result.setdefault("layer_measurements",[]).extend(deepcopy(extra.get("layer_measurements",[])))
        for model in payload.get("models") or ([dict(label=record["kind"].upper()+"："+Path(record["source"]).name,model=payload["model"])] if payload.get("model") else []):
            models.append(model)
        if extra.get("net_inventory"):
            inventories.extend(deepcopy(extra["net_inventory"].get("alternatives") or [extra["net_inventory"]]))
    if result is None:
        raise ValueError("所选来源均未完成分析：\n"+"\n".join(failures))
    result["source_analyses"] = ledger
    result["source_inspection_states"] = [dict(state, input_source_id=row["source_id"], input_source=row["path"])
                                           for row in ledger for state in row.get("inspection_states", [])]
    result["inspection_states"] = deepcopy(result["source_inspection_states"])
    result["pcb_material_ledger"] = [dict(kind=r["kind"],path=r["path"],status=r["status"],note=str(r.get("verdict"))+"；"+r["note"]) for r in ledger]+material_rows
    result.setdefault("input_fingerprints", []).extend(all_sources)
    result.setdefault("release_blockers", []).extend(failures)
    if len(boards) > 1:
        result["release_blockers"].append("多来源资料均按自身证据检查；外部BRD/Gerber/ODB++同版与坐标对应未经自动证明，未跨来源拼接几何或抵消缺口")
    result["geometry_complete"] = False
    result["analysis_mode"] = "pcb_materials"
    result["issue_summary"]={"总计":len(result.get("issues",[]))}
    result["source_bom_analyses"]=[dict(input_source_id=row["source_id"],input_source=row["path"],**row["bom_analysis"]) for row in ledger if row.get("bom_analysis")]
    manufacturing=[row for row in result["source_bom_analyses"] if row.get("inventory_kind")!="brd_components"]
    if manufacturing:
        result["manufacturing_bom_analysis"]=dict(rows=[dict(item,comparison_source=row["input_source"]) for row in manufacturing for item in row.get("rows",[])],
            inventory_kind="independent_source_inventories",brd_identity_verified=False,
            scope="各来源BOM核对记录完整保留，来源不混同；不证明同版或制造放行")
    if inventories:
        chosen = deepcopy(next((r for r in inventories if r.get("has_geometry")), inventories[0]))
        chosen["alternatives"] = inventories
        result["net_inventory"] = chosen
    # Percentages are source-local. Do not reconcile merged rule keys: doing so
    # could allow one file's scan to erase another file's missing scope.
    result["release_blockers"] = list(dict.fromkeys(result["release_blockers"]))
    finalize_verdict(result, geometry={"geometry_complete": False})
    result["supplier_assessment"] = dict(factory=result.get("factory"), factory_label=result.get("factory_label"),
        capability_level=result.get("capability_level"), rule_sha256=result.get("rule_sha256"),
        verdict=result["verdict"], releasable=result["releasable"], sources_checked=sum(r["status"]=="checked" for r in ledger),
        sources_total=len(boards), note="存在不符合→不通过；任一来源未完成/缺关键证据→需复核；不以平均可用率判定可生产")
    # The parameter form shows one owner only. Other observations remain in the
    # source ledger and must never become a fabricated cross-origin minimum.
    if first_snapshot is None:
        display={"analyzed_design":result.get("analyzed_design",{})}
        attach_parameter_snapshot(display,result.get("analyzed_design",{}))
        first_snapshot=display["parameter_snapshot"]
    result["parameter_snapshot"]=first_snapshot
    result["parameter_snapshot"]["scope_note"]="仅首个成功分析来源的显示值；其它来源见资料集/厂商能力，不跨来源取最小值"
    from src.application.pcb_joint_analysis import attach_joint_analysis
    payload = attach_joint_analysis(dict(result=result,model=models[0]["model"] if models else None,models=models),
        boards+auxiliary,settings,bom_path,results=joint_results,progress=progress)
    attach_summary("pcb", result, result["input_fingerprints"])
    verify_sources(all_sources)
    verify_sources(result["input_fingerprints"])
    if capability_fingerprint(factory)!=rule_hash:
        raise ValueError("资料集分析期间板厂能力规则发生变化，拒绝结果")
    if settings.get("output_dir"):
        _save_run(result, settings["output_dir"])
    return payload


def _bind_unowned_findings(result, source_key):
    """BOM/property findings also need a source owner in a mixed-source report."""
    replacements = {}
    for row in result.get("problem_locations", []):
        if not row.get("source_id"):
            row["source_id"] = source_key
            if row.get("finding_id"):
                old = row["finding_id"]
                row["original_finding_id"] = old
                row["finding_id"] = identity("finding-", [source_key, old])
                replacements[old] = row["finding_id"]
    for row in result.get("issues", []):
        if not row.get("source_id"):
            row["source_id"] = source_key
        if row.get("member_ids"):
            row["member_ids"] = [replacements.get(key, key) for key in row["member_ids"]]
