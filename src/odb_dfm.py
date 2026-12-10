"""ODB++ outer-object DFM entry: native FID identities, real copper/mask/paste."""
from collections import Counter
from time import perf_counter

from shapely import from_wkb

from src.design_inputs.odb import parse_odb
from src.design_inputs.coordination import source_fingerprint
from src.layout_geometry import ScanLimits
from src.pcb_object_checks import scan_object_checks


def analyze_odb(path, step=None, object_rules=None, scan_limits=None, preview_path=None, geometry_options=None):
    from src.infrastructure.isolated import isolated_call
    return isolated_call(__name__, "_analyze_odb", (path, step, object_rules, scan_limits, preview_path, geometry_options), timeout=180)


def analyze_parsed_odb(path,layout,geometry_options=None):
    """Reuse the selected, source-verified layout; do not decode all layers twice."""
    from src.infrastructure.isolated import isolated_call
    options=geometry_options or {}
    return isolated_call(__name__,"_analyze_odb",(path,layout.get("selected_step"),options.get("object_rules"),
        options.get("scan_limits"),None,options,layout),timeout=180)


def _analyze_odb(path, step=None, object_rules=None, scan_limits=None, preview_path=None, geometry_options=None,parsed_layout=None):
    from src.domain.feature_ownership import surviving_features
    started = perf_counter()
    before = source_fingerprint(path)
    layout = parsed_layout if parsed_layout is not None else parse_odb(path, step=step)
    if layout["status"] == "needs_step":
        raise ValueError("ODB++ 有多个 step，请选择: " + ", ".join(layout["steps"]))
    films, pads, vias, errors = {}, [], [], []
    unknown_pads = 0
    count = layout["copper_layer_count"]
    native_holes = {}
    for row in layout["films"]:
        if row["role"] == "drill" and row["status"] == "parsed":
            for feature,shape in surviving_features(row):
                if feature.get("connection_id") and feature.get("geometry_wkb") and feature.get("polarity") == "P":
                    native_holes.setdefault(feature["connection_id"], []).append((row, dict(feature,geometry_wkb=shape.wkb_hex)))
    for row in layout["films"]:
        role = row["role"]
        if role == "copper":
            role = ("copper_top" if row["copper_index"] == 1 else "copper_bottom" if row["copper_index"] == count
                    else f"copper_L{row['copper_index']}")
        elif role in ("mask", "paste"):
            if row["side"] not in ("TOP", "BOTTOM"):
                errors.append(row["name"] + ": 面别未知，未参与对象检查")
                continue
            role += "_" + row["side"].lower()
        else:
            continue
        if row["status"] != "parsed":
            errors.append(row["name"] + ": 存在未解析图元，未使用部分底片做硬判定")
            continue
        if role in films:
            raise ValueError("ODB++ 多层映射到同一角色: " + role)
        film = dict(role=role, path=row["source"], geometry=from_wkb(row["geometry_wkb"]),
                    brd_alignment=False, copper_index=row.get("copper_index"))
        films[role] = film
        if not role.startswith("copper"):
            continue
        for feature,shape in surviving_features(row):
            if feature.get("primitive_kind") != "P" or feature.get("polarity") != "P" or not feature.get("geometry_wkb"):
                continue
            attrs = feature.get("attributes", {})
            obj = dict(id=feature.get("id") or f"{row['name']}:{feature['index']}",
                       geometry=shape, layer=role,
                       net=feature.get("net", ""), refdes=feature.get("refdes", ""),
                       pin=feature.get("pin", ""), source=row["source"],
                       smd=attrs.get(".smd") in (True, "1"), mask_policy="required")
            if feature.get("refdes") and str(attrs.get(".pad_usage", "0")) == "0":
                # FID connection + original pin kind establish ownership. A
                # nearby or same-net via is not proof this is the pin's barrel.
                if not obj["smd"]:
                    from shapely.ops import unary_union
                    own=[]
                    for drill,hole in native_holes.get(feature.get("connection_id"),[]):
                        kind=str(hole.get("attributes",{}).get(".drill", "")).lower()
                        index=row["copper_index"]
                        if (feature.get("kind")=="TOP" and kind=="plated" and drill.get("start_layer") is not None
                                and drill.get("end_layer") is not None and drill["start_layer"]<=index<=drill["end_layer"]):
                            own.append(from_wkb(hole["geometry_wkb"]))
                    if own:obj["own_plated_hole_geometry"]=unary_union(own)
                pads.append(obj)
            elif feature.get("kind") == "VIA" or str(attrs.get(".pad_usage")) == "1":
                holes = native_holes.get(feature.get("connection_id"), [])
                index = row["copper_index"]
                matching = [(drill, hole) for drill, hole in holes
                            if drill.get("start_layer") is not None and drill.get("end_layer") is not None and
                            drill["start_layer"] <= index <= drill["end_layer"]]
                if len(matching) == 1:
                    obj["hole_geometry"] = from_wkb(matching[0][1]["geometry_wkb"])
                vias.append(obj)
            elif str(attrs.get(".pad_usage", "")) == "0":
                unknown_pads += 1
    for role in ("copper_top", "copper_bottom", "mask_top", "mask_bottom"):
        if role not in films:
            errors.append(role + ": 缺可用对象制造底片，当前面未完整检查")
    # The final generic scope notice is always present; other input warnings
    # prevent claiming complete object coverage even if a subset can be measured.
    complete = not errors and not unknown_pads and layout.get("component_complete") is True and len(layout["warnings"]) == 1
    bundle = scan_object_checks(films, pads, vias, ScanLimits(**(scan_limits or {})), object_rules, complete)
    from src.adapters.hole_process_inputs import odb_process_inputs
    from src.domain.hole_manufacturing import scan_hole_manufacturing
    process_holes, process_films, outline, process_options = odb_process_inputs(path, layout, geometry_options)
    process = scan_hole_manufacturing(process_holes, process_films, count, process_options, outline,
                                      ScanLimits(**(scan_limits or {})))
    bundle["checks"].extend(process["checks"])
    bundle["coverage"].extend(process["coverage"])
    errors.extend(process["errors"])
    # Internal design rules run by default here too (same YAML/provenance contract).
    from src.adapters.design_configuration import design_rules
    from src.domain.pcb_design_checks import scan_design_rule_checks
    from src.domain.layout_geometry import nearby_pairs, ScanBudgetExceeded
    design_bundle = design_rules(process_options.get("design_rules"))
    design_limits = ScanLimits(**(scan_limits or {}))
    design_checks, design_coverage, design_errors, design_stats = [], [], [], []

    def design_emit(film, point, item, field, measured, required, status, note, unit="mm", **attrs):
        if len(design_checks) >= design_limits.max_findings:
            if "内部设计规则问题超过报告预算，结果截断" not in design_errors:
                design_errors.append("内部设计规则问题超过报告预算，结果截断")
            return
        design_checks.append(dict(item=item, field=field, measured=round(measured, 6), capability=required,
                                  status=status, severity="高" if status == "fail" else "中", unit=unit,
                                  x_mm=round(point.x, 6), y_mm=round(point.y, 6), layer=film["role"],
                                  source=film["path"], brd_alignment=film.get("brd_alignment", False), note=note, **attrs))

    def design_pairs(shapes, distance, rule):
        scan = dict(rule=rule)
        design_stats.append(scan)
        try:
            yield from nearby_pairs(shapes, distance, design_limits, scan)
        except ScanBudgetExceeded as exc:
            design_errors.append(f"{rule}: {exc}")

    design_holes = [(dict(path=h.get("source", "")), dict(h, index=h.get("id", ""))) for h in process_holes]
    design_layers = [dict(index=i, outer=i in (1, count)) for i in range(1, count + 1)]
    scan_design_rule_checks(films, design_holes, outline, {}, design_layers, process_options, design_limits,
                            design_emit, design_pairs, design_coverage, design_errors,
                            design_rule_bundle=design_bundle, pads=pads, pad_complete=complete,
                            object_pad_spacing_active=(bundle["effective_rules"].get("pad_to_pad_mm") is not None))
    if design_rules(process_options.get("design_rules")) != design_bundle:
        raise ValueError("内部设计规则在分析期间变化，请重新分析")
    remaining = max(0, design_limits.max_findings - len(bundle["checks"]))
    bundle["checks"].extend(design_checks[:remaining])
    if len(design_checks) > remaining:
        errors.append("内部设计规则问题超过报告预算，结果截断")
    bundle["coverage"].extend(design_coverage)
    bundle["scan_stats"].extend(design_stats)
    errors.extend(design_errors)
    errors.extend(bundle["errors"])
    bundle["coverage"].append(dict(rule="odb_pad_identity", status="partial" if unknown_pads else
                                  "measured" if pads else "missing", checked=len(pads), missing=unknown_pads,
                                  note="身份来自 EDA FID，不按最近坐标猜位号", required_data="完整 EDA TOP/FID/CMP 关联"))
    for rule, need in (("full_copper_width_spacing", "全部铜层/逐层铜厚及完整最小宽度算法"),
                       ("full_annular_ring", "全层功能盘/非功能盘及镀孔工艺/制造位置公差"),
                       ("cross_layer_net_drc", "完整跨层网络连接与网表比对及 net-tie 例外")):
        bundle["coverage"].append(dict(rule=rule, status="missing", note="本入口为外层对象检查，不执行该完整规则", required_data=need))
    if layout["warnings"]:
        bundle["coverage"].append(dict(rule="odb_input_subset", status="partial", note="ODB++ 导入存在提示/未覆盖内容",
                                       required_data="完整符号、跨层网络 DRC、工艺及 step-repeat"))
    for error in errors:
        bundle["coverage"].append(dict(rule="odb_input_error", status="incomplete", note=error,
                                       required_data="补齐并重新导出对应制造图层"))
    after = source_fingerprint(path)
    if before != after:
        raise ValueError("ODB++ 在分析期间变化，结果已丢弃")
    failed = sum(c["status"] == "fail" for c in bundle["checks"])
    preview = ""
    if preview_path:
        from src.gerber_analysis import write_preview
        preview = write_preview(dict(films=list(films.values()), checks=bundle["checks"], errors=errors), preview_path)
    from src.adapters.net_inventory import odb_inventory
    return dict(schema_version=1, input=before, selected_step=layout["selected_step"],
                net_inventory=odb_inventory(layout),
                hole_measurements=process["measurements"], hole_process_rules=process["rules"],
                checks=bundle["checks"], geometry_coverage=bundle["coverage"], errors=errors,
                warnings=layout["warnings"], object_counts=bundle["object_counts"],
                rule_file=bundle["rule_file"], scan_stats=bundle["scan_stats"],
                rule_sha256=bundle["rule_sha256"], effective_rules_sha256=bundle["effective_rules_sha256"],
                effective_rules=bundle["effective_rules"],
                parsed_layers=[dict(name=f["name"], role=f["role"], status=f["status"],
                                   objects=f["feature_count"], source=f["source"]) for f in layout["films"]],
                rule_counts=dict(Counter(c["field"] for c in bundle["checks"])),
                verdict_code="fail" if failed else "review", error_count=failed,
                warning_count=len(bundle["checks"])-failed, geometry_complete=False, releasable=False,
                verdict="不通过（存在明确对象违规）" if failed else "需复核（对象候选/制造覆盖不完整）",
                elapsed_seconds=round(perf_counter()-started, 3), copper_layer_count=count,
                preview=preview,
                scope="ODB++ 外层对象初筛；不替代完整 DFM、跨层开短路或板厂能力认证")


def attach_odb_result(pcb, bundle, design_unit=""):
    """Reuse existing PCB issue/coordinate/report pipeline; never guess BRD alignment."""
    from src.gerber_analysis import attach_gerber_result
    bridge = dict(checks=bundle["checks"], errors=bundle["errors"], source_label="ODB++",
                   net_inventory=bundle.get("net_inventory", {}),
                   observed_layer_count=bundle.get("copper_layer_count"),
                   hole_measurements=bundle.get("hole_measurements", []), hole_process_rules=bundle.get("hole_process_rules", {}),
                  parsed_layers=[dict(path=r["source"], role=r["role"], objects=r["objects"], warnings=[])
                                 for r in bundle["parsed_layers"]], folder=bundle["input"]["path"],
                  copper_um=pcb["copper_um"], mask_bridge_checks=[], copper_layer_checks=[],
                  geometry_coverage=bundle["geometry_coverage"], geometry_complete=False,
                  geometry_requirements=[dict(row) for row in bundle["geometry_coverage"]
                                         if row["status"] != "measured"],
                  geometry_data_source=bundle["input"]["path"], scan_stats=bundle["scan_stats"],
                  elapsed_seconds=bundle["elapsed_seconds"])
    result = attach_gerber_result(pcb, bridge, design_unit)
    result["odb_object_result"] = bundle
    result["geometry_input_source"] = "ODB++ 原生对象/FID"
    if bundle.get("preview"):
        result["gerber_preview"] = bundle["preview"]
    return result
