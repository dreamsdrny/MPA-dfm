"""Typed capability comparisons and source-bound document reviews.

Workbook declarations are not measurements. Reference limits and unconfirmed
supplier capabilities cannot become hard manufacturing approval.
"""
from copy import deepcopy
import math

LENGTH = {"mm": 1., "um": .001, "mil": .0254}
METADATA = {"unit", "note", "label", "definition", "comparison"}


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _numeric(value, unit):
    if not _finite(value):
        raise ValueError("能力量测必须为有限数，不能是布尔/字符串")
    if unit in ("count", "pcs") and (value < 0 or int(value) != value):
        raise ValueError("数量必须为非负整数")
    if unit == "percent" and not 0 <= value <= 100:
        raise ValueError("百分比必须在0至100之间")
    if unit not in ("C", "") and value < 0:
        raise ValueError("尺寸/比例/物理量不能为负数")
    return float(value)


def _value(raw, expected):
    if not isinstance(raw, dict) or "value" not in raw or raw.get("unit", "") != expected:
        if isinstance(raw, dict) and raw.get("unit") in LENGTH and expected in LENGTH:
            value=raw.get("value")
            if isinstance(value,(list,tuple)):
                return [_numeric(v,raw["unit"])*LENGTH[raw["unit"]]/LENGTH[expected] for v in value]
            return _numeric(value, raw["unit"]) * LENGTH[raw["unit"]] / LENGTH[expected]
        raise ValueError(f"量测必须明确value及单位{expected!r}")
    return raw["value"]


def _measurement_order(value, limit, unit=""):
    """Compare measurements allowing at most four binary rounding steps.

    This is not a physical/CAM tolerance. In particular an open endpoint cannot
    pass merely because unit conversion rounded an equal value upwards. Counts
    remain exact; applicability selectors deliberately do not use this helper.
    """
    if value == limit:
        return 0
    if unit not in ("count", "pcs") and abs(value-limit) <= 4*max(math.ulp(value), math.ulp(limit)):
        return 0
    return -1 if value < limit else 1


def _in_range(value, bounds, lower_exclusive=False, upper_exclusive=False, *, measurement_unit=None):
    lo, hi = bounds
    if measurement_unit is not None:
        lower = _measurement_order(value, lo, measurement_unit) if lo is not None else None
        upper = _measurement_order(value, hi, measurement_unit) if hi is not None else None
        return ((lower is None or (lower > 0 if lower_exclusive else lower >= 0)) and
                (upper is None or (upper < 0 if upper_exclusive else upper <= 0)))
    return ((lo is None or (value > lo if lower_exclusive else value >= lo)) and
            (hi is None or (value < hi if upper_exclusive else value <= hi)))


def _applies(conditions, context, spec):
    for name, target in conditions.items():
        if name not in context:
            return None
        value = context[name]
        if isinstance(target, list):
            if not _finite(value):
                raise ValueError("条件字段必须为有限数："+name)
            if not _in_range(value, target, spec.get("lower_exclusive", False), spec.get("upper_exclusive", False)):
                return False
        elif value != target:
            return False
    return True


def _compare(actual, spec):
    op, target, unit = spec["op"], spec["limit"], spec["unit"]
    if op == "enum":
        return actual in target and not isinstance(actual, bool)
    if op.endswith("pair"):
        if not isinstance(actual, (list, tuple)) or len(actual) != 2:
            raise ValueError("尺寸需要两个有限数值，不能用单轴代替")
        values = [_numeric(v, unit) for v in actual]
        return all(_measurement_order(a,b,unit) <= 0 if op == "max_pair" else _measurement_order(a,b,unit) >= 0
                   for a,b in zip(sorted(values), sorted(target)))
    actual = _numeric(actual, unit)
    if op == "range":
        return _in_range(actual, target, measurement_unit=unit)
    if op == "min": return _measurement_order(actual,target,unit) >= 0
    if op == "gt": return _measurement_order(actual,target,unit) > 0
    if op == "max": return _measurement_order(actual,target,unit) <= 0
    if op == "exact": return _measurement_order(actual,target,unit) == 0
    raise ValueError("未知能力比较操作："+op)


def legacy_rules(capability):
    """Expose every legacy YAML node, including lists, ranges and enums.

Complex production contracts not defined by the old schema require an explicit
document review. They are never silently dropped or compared as millimetres.
"""
    from src.domain.manufacturing_inspections import MEASURED_RULES
    from src.domain.pcb_coverage import CAP_ITEMS
    out = {}

    def walk(node, path):
        if isinstance(node, dict) and not any(k in node for k in ("value", "width_mil", "height_mil")):
            # Flat numeric tuples such as finishes, hole tolerances and plug
            # conditions belong to one compound inspection, not zero leaves.
            if any(isinstance(v, dict) for k,v in node.items() if k not in METADATA):
                for key,value in node.items():
                    if key not in METADATA: walk(value,path+[key])
                return
        p="/".join(path)
        if not p: return
        cat,label,_field,direction,need=CAP_ITEMS.get(p,(path[0],path[-1],None,None,"明确该项工艺合同与检测/设计证据"))
        cs=[]
        if p in MEASURED_RULES and isinstance(node,dict):
            _,_,unit,op=MEASURED_RULES[p]
            value=node.get("value")
            unit=node.get("unit",unit) if unit=="capability_unit" else unit
            if unit=="mm" and _finite(value) and node.get("unit") in LENGTH:
                value=value*LENGTH[node["unit"]]
            if (op.endswith("pair") and isinstance(value,list) and len(value)==2 and all(_finite(v) for v in value)
                    or not op.endswith("pair") and _finite(value)):
                cs=[dict(field="value",op=op,limit=value,unit=unit)]
            if p=="plating/blind_via_fill_aspect": cs=[]  # old schema lacks definition/direction
        elif isinstance(node,dict) and direction and _finite(node.get("value")):
            cs=[dict(field="value",op="min" if direction=="ge" else "max",limit=node["value"],unit=node.get("unit", ""))]
        # Automatically handle metal ranges, dimensional tuples and enum lists.
        if not cs and isinstance(node,dict) and path[0]=="surface_finish":
            cs=[dict(field=k,op="range",limit=v,unit="um") for k,v in node.items()
                if k.endswith("_um") and isinstance(v,list) and len(v)==2 and all(x is None or _finite(x) for x in v)]
        if not cs and isinstance(node,list) and node and all(isinstance(v,str) for v in node):
            cs=[dict(field="value",op="enum",limit=node,unit="")]
        explicit=_legacy_compound_criteria(p,node)
        if explicit is not None: cs=explicit
        out[p]=dict(label=label,category=cat,source_value=deepcopy(node),reference_only=False,
            mode="numeric" if cs else "evidence",criteria=cs,design_fields={},note="旧版能力项；复合工艺需显式范围/报告核查",
            required_data=need)

    for key,node in capability.items():
        if key!="inspection_rules": walk(node,[key])
    return out


def _legacy_compound_criteria(path, node):
    """Only schema-defined comparisons; never infer from a translated label."""
    def c(field,op,limit,unit="",**attrs):
        return dict(field=field,op=op,limit=limit,unit=unit,**attrs)
    def bounds(row,prefix):
        return [row.get(prefix+"_min_um",0),row.get(prefix+"_max_um")]
    if isinstance(node,list) and node and all(isinstance(r,dict) for r in node):
        specs=[]
        for row in node:
            if path=="trace/min_line_spacing_by_copper":
                for key,target in (("line","line_um"),("space","space_um")):
                    specs.append(c(key,"min",row[target],"um",when={"copper_um":bounds(row,"copper")},lower_exclusive=True))
            elif path=="trace/line_width_tolerance":
                specs.append(c("deviation","max",row.get("tol_um",row.get("tol_pct")),"um" if "tol_um" in row else "percent",
                    when={"width_um":bounds(row,"width")},upper_exclusive=True))
            elif path=="trace/smt_pad_position_tol":
                # A null limit is "not provided", never a zero/loose tolerance.
                if _finite(row.get("tol_um")):
                    specs.append(c("deviation","max",row["tol_um"],"um",when={"pad_um":bounds(row,"pad"),
                        "copper_um":bounds(row,"copper"),"pad_shape":row["pad_shape"]},lower_exclusive=True))
            elif path=="drill/laser_dielectric_limit":
                # Legacy Sihui stores an explicit [min,max] range; newer surveys
                # may store only an upper bound. Never invent a missing endpoint.
                if isinstance(row.get("dielectric_range_um"),(list,tuple)) and len(row["dielectric_range_um"])==2 \
                        and all(_finite(v) for v in row["dielectric_range_um"]):
                    when={"hole_um":[row["hole_um"],row["hole_um"]]} if _finite(row.get("hole_um")) else {}
                    specs.append(c("dielectric","range",list(row["dielectric_range_um"]),"um",when=when))
                elif _finite(row.get("dielectric_max_um")):
                    when={"hole_um":[row["hole_um"],row["hole_um"]]} if _finite(row.get("hole_um")) else {}
                    specs.append(c("dielectric","max",row["dielectric_max_um"],"um",when=when))
            elif path=="drill/hole_position_tol":
                target=row.get("tol_mil",row.get("tol_mm"))
                unit="mil" if "tol_mil" in row else "mm"
                specs.append(c("deviation","max",target,unit,when={"pitch_um":bounds(row,"pitch")} if any(k.startswith("pitch_") for k in row) else {},lower_exclusive=True))
            elif path=="solder_mask/ink_thickness_by_copper":
                specs.append(c("value","range",[row["min_um"],row["max_um"]],"um",when={"copper_oz":[row["copper_oz"],row["copper_oz"]]}))
            elif path=="solder_mask/min_bridge_by_copper":
                specs.append(c("value","min",row["value"],row["unit"],when={"copper_oz":[row["copper_oz"],row["copper_oz"]]}))
        return specs or None
    if not isinstance(node,dict): return None
    scalar_ops={"trace/hole_to_hole_spacing/pth_to_blind":"min","trace/hole_to_hole_spacing/blind_to_blind":"min",
        "trace/aoi_min_detect":"min","drill/min_laser_blind":"min","solder_mask/opening_tolerance":"max",
        "routing/min_hole_to_edge":"min"}
    if path in scalar_ops and _finite(node.get("value")):
        return [c("value",scalar_ops[path],node["value"],node["unit"])]
    if path=="routing/min_board_size" and isinstance(node.get("value"),list):
        return [c("size","min_pair",node["value"],node["unit"])]
    if path=="trace/trace_to_board_edge":
        return [c(k,"min",node[k],node["unit"]) for k in ("inner","outer") if _finite(node.get(k))]
    if path in ("plug_hole/soldermask_plug_min","plug_hole/resin_plug_min"):
        cs=[c("thickness","min",node["board_thickness_mm"],"mm"),c("diameter","min",node["hole_mm"],"mm")]
        return cs if all(_finite(s["limit"]) for s in cs) else []
    if path in ("drill/pth_drill_tol","drill/npth_drill_tol"):
        return [c(k,"max",v,"mil" if k.endswith("_mil") else "mm") for k,v in node.items() if (k.endswith("_mil") or k.endswith("_mm")) and _finite(v)]
    if path=="silkscreen/min_char_size":
        return [c(k,"min",v,"mil") for k,v in node.items() if k in ("width_mil","height_mil") and _finite(v)]
    if path=="test/min_pad_4wire" and isinstance(node.get("value"),list):
        return [c("size","min_pair",node["value"],node["unit"])]
    if path=="lamination/board_thickness" and "min_mm" in node and "max_mm" in node:
        return [c("value","range",[node["min_mm"],node["max_mm"]],"mm")]
    if path=="coverlay/max_glue_copper_ratio":
        if _finite(node.get("thick_copper_value")):
            return [c("value","max",node["value"],"ratio",when={"copper_um":[0,55]}),
                c("value","max",node["thick_copper_value"],"ratio",when={"copper_um":[55,None]},lower_exclusive=True)]
        if _finite(node.get("value")):
            return [c("value","max",node["value"],"ratio")]
    if path in ("stiffener/pi_alignment_tol","stiffener/fr4_alignment_tol"):
        return [c("value","max",node[k],node["unit"],when={"method":k}) for k in ("machine","manual")]
    if path=="stiffener/steel_to_outline":
        return [c("value","min",node[k],node["unit"],when={"shape":k}) for k in ("normal","trapezoid")]
    return None


def rules_for(capability):
    return capability.get("inspection_rules") or legacy_rules(capability)


def validate_inputs(rows, rules):
    if not isinstance(rows,list) or len(rows)>10000:
        raise ValueError("capability_inputs必须为不超过10000条的数组")
    indexed={}
    for row in rows:
        if not isinstance(row,dict) or row.get("capability_path") not in rules:
            raise ValueError("capability_inputs需要有效capability_path")
        path=row["capability_path"]
        if path in indexed: raise ValueError("同一能力路径重复，样本应在独立分析中按范围核查："+path)
        if row.get("confirmed") is not True or any(not isinstance(row.get(k),str) or not row[k].strip() for k in ("source","scope")):
            raise ValueError("能力输入必须confirmed:true及真实source/scope")
        if not isinstance(row.get("values",{}),dict) or not isinstance(row.get("context",{}),dict):
            raise ValueError("能力values/context必须为对象")
        if "applicable" in row and type(row["applicable"]) is not bool:
            raise ValueError("applicable必须为布尔")
        if "supplier_confirmed" in row and type(row["supplier_confirmed"]) is not bool:
            raise ValueError("supplier_confirmed必须为布尔")
        if row.get("supplier_confirmed") is True and (not isinstance(row.get("approval_source"),str) or not row["approval_source"].strip()):
            raise ValueError("板厂能力确认需approval_source")
        rule=rules[path]
        fields={s["field"] for s in rule.get("criteria",[])}
        if rule.get("mode")=="numeric" and set(row.get("values",{}))-fields:
            raise ValueError("能力values含未定义字段："+path)
        indexed[path]=row
    return indexed


def evaluate_capabilities(capability, design=None, inputs=None):
    design=design or {}
    rules=rules_for(capability)
    indexed=validate_inputs([] if inputs is None else inputs,rules)
    result=[]
    for path,rule in rules.items():
        evidence=indexed.get(path)
        values=deepcopy((evidence or {}).get("values",{}))
        context=deepcopy((evidence or {}).get("context",{}))
        for spec in rule.get("criteria",[]):
            raw=values.get(spec["field"])
            if raw is not None:
                if _applies(spec.get("when",{}),context,spec) is False:
                    continue  # another branch can use a different unit for this field
                actual=_value(raw,spec["unit"])
                # Validate even an unselected branch: invalid data must not hide
                # behind a missing color/copper condition.
                if spec["op"]!="enum":
                    if spec["op"].endswith("pair"):
                        if not isinstance(actual,(list,tuple)) or len(actual)!=2:raise ValueError("尺寸需要两个有限数值")
                        for v in actual:_numeric(v,spec["unit"])
                    else:_numeric(actual,spec["unit"])
        for key,field in rule.get("context_fields",{}).items():
            if key not in context and field in design and design[field] is not None:
                context[key]=design[field]
        # Only explicitly mapped design quantities may feed a rule; no guessed
        # physical tolerances, certification, or panel geometry from board size.
        for key,field in rule.get("design_fields",{}).items():
            if path == "material/caf_spacing":
                # SpacingCSet THRUVIA_TO_THRUVIA_SPACING is a constraint,
                # never a measured different-net hole-wall distance. Even an
                # older supplier mapping must not promote it to CAF evidence.
                continue
            if path == "trace/hole_to_hole_spacing/pth_to_pth":
                # The BRD SpacingCSet value is a design guardrail, not a
                # measured wall distance. It is already reported once by the
                # design-rule item; mapping it here duplicates the same
                # constraint as a second "hole wall" issue.
                continue
            if design.get("stackup") and field in ("min_line_width", "min_spacing", "min_annular_ring", "min_annular_ring_laser"):
                continue  # board minima have no layer identity; not all use outer copper
            if key not in values and field in design and design[field] is not None:
                spec=next((s for s in rule["criteria"] if s["field"]==key),{})
                from src.domain.design_numbers import design_unit
                values[key]=dict(value=design[field],unit=design_unit(field, spec.get("unit", "")))
        status="info";state="缺数据";details=[];complete=False;observed={}
        if evidence and evidence.get("applicable") is False:
            if not isinstance(evidence.get("reason"),str) or not evidence["reason"].strip():
                raise ValueError("不适用声明必须提供reason")
            state="不适用待复核";details=["显式不适用："+evidence["reason"]+"；不等于通过"]
        elif rule.get("mode")=="evidence":
            assessment=(evidence or {}).get("assessment")
            if assessment is not None:
                if not isinstance(assessment,dict) or type(assessment.get("conforms")) is not bool or any(
                    not isinstance(assessment.get(k),str) or not assessment[k].strip() for k in ("acceptance_criteria","report_id")):
                    raise ValueError("证据复核需conforms布尔、acceptance_criteria和report_id，不允许只填满足")
                status="warn_limit";state="证据待复核"
                details=["已记录人工报告结论及标准；软件不验证证书真伪/仿真正确性，不自动通过",str(assessment)]
                if assessment["conforms"] is False:
                    details.append("人工证据声明不符合")
        else:
            outcomes=[];missing=[];applicable=[]
            selector=rule.get("selector")
            selected=True
            if selector:
                for k,bounds in selector.items():
                    if k in ("lower_exclusive","upper_exclusive","pad_upper_exclusive"):continue
                    condition={k:bounds}
                    spec=dict(lower_exclusive=selector.get("lower_exclusive",False),
                        upper_exclusive=selector.get("pad_upper_exclusive",False) if k=="pad_um" else selector.get("upper_exclusive",False))
                    if k=="pad_um": spec["lower_exclusive"]=False
                    decision=_applies(condition,context,spec)
                    if decision is not True: selected=False;missing.append("条件"+k)
            if selected:
                for spec in rule.get("criteria",[]):
                    match=_applies(spec.get("when",{}),context,spec)
                    if match is None: missing.append("条件："+",".join(spec["when"]));continue
                    if match is False: continue
                    applicable.append(spec)
                    key=spec["field"]
                    if key not in values: missing.append(key+"/"+spec["unit"]);continue
                    value=_value(values[key],spec["unit"])
                    outcomes.append(_compare(value,spec));observed[key]=value
                    details.append(f"{key}={value}{spec['unit']} {spec['op']} {spec['limit']}")
            complete=bool(applicable) and len(outcomes)==len(applicable) and not missing
            confirmed=not rule.get("reference_only") or bool(evidence and evidence.get("supplier_confirmed") is True and evidence.get("approval_source"))
            if outcomes and not all(outcomes):
                status="fail" if confirmed else "warn_limit";state="已判定" if complete and confirmed else "部分检查" if not complete else "参考值待确认"
            elif complete:
                if confirmed:
                    status="pass";state="已判定"
                elif path == "material/layer_count":
                    # Layer count is confirmed independently by the BRD
                    # stack-up. Its 2-32 range is only a reference envelope, so
                    # a value inside it is information, not a high-priority
                    # "candidate" issue.
                    status="info";state="参考值待确认"
                else:
                    status="warn_limit";state="参考值待确认"
            elif outcomes:
                state="部分检查"
            if missing: details.append("缺："+"、".join(dict.fromkeys(missing)))
            if not applicable: details.append("缺匹配档位/适用条件；不外推其他档位")
        if rule.get("reference_only"):
            details.append("Excel新增/补充参考项，未经板厂能力确认不作制造放行")
        if path == "material/caf_spacing" and not evidence:
            details.append("CAF孔壁间距需异网孔对的明确孔径/网络/层跨度与实测来源；BRD间距约束不是孔壁实测，也不证明CAF可靠性")
        if path == "trace/hole_to_hole_spacing/pth_to_pth":
            details.append("本能力项不把BRD约束值冒充孔壁实测；约束设置由设计规则项单独核对，实际孔壁以同源孔几何为准")
        row=dict(category=rule.get("category", "能力核查"),item=rule["label"],field="capability:"+path,check_key="capability:"+path,
            capability_path=path,design=str(observed) if observed else None,capability=str(rule.get("source_value")),unit="",
            status=status,coverage_state=state,source="能力输入文件" if evidence else "设计参数" if values else "能力库",
            source_detail=(evidence or {}).get("source",""),scope=(evidence or {}).get("scope",""),
            message="；".join(details) or "未检查："+rule.get("required_data","需测量/证据"),note=rule.get("note",""),
            source_sheet=rule.get("source_sheet",""),source_row=rule.get("source_row"),
            reference_only=rule.get("reference_only",False),full_board_complete=False)
        row["measurements"] = deepcopy(observed)
        result.append(row)
    return result


def capability_ledger(capability, items):
    rows=[]
    for path,rule in rules_for(capability).items():
        matches=[r for r in items if r.get("check_key")=="capability:"+path]
        row=_governing_row(matches) if matches else {}
        rows.append(dict(path=path,category=rule.get("category",""),item=rule["label"],
            capability=str(rule.get("source_value")),state=row.get("coverage_state","缺数据"),
            design=row.get("design"),verdict=row.get("status","info"),need=rule.get("required_data",""),
            origin="coverage",phase="checked" if row.get("coverage_state")=="已判定" else "unavailable",
            check_key="capability:"+path,source=row.get("source_detail") or row.get("source","能力库")))
    judged=sum(r["state"]=="已判定" for r in rows)
    return dict(total=len(rows),covered=0,judged=judged,judged_total=judged,missing=len(rows)-judged,unmapped=0,ledger=rows)


def attach_capability_inputs(result, capability, inputs):
    """Replace only this module's placeholders; never erase geometry findings."""
    rows=evaluate_capabilities(capability, {}, inputs)
    supplied={r["capability_path"] for r in inputs}
    merge_input_rows(result,[r for r in rows if r["capability_path"] in supplied])
    if capability.get("inspection_rules"):
        result["capability_coverage"]=capability_ledger(capability,result["items"])
    from src.domain.verdict import finalize_verdict
    finalize_verdict(result)
    return result


def merge_input_rows(result, rows):
    """Replace placeholders/same evidence only; independent geometry owns its risk."""
    def replaceable(old, new):
        if not str(old.get("check_key", "")).startswith("capability:") or old.get("capability_path") != new["capability_path"]:
            return False
        if old.get("measurement_basis") or old.get("source_id"):
            return False
        placeholder = old.get("design") is None and not old.get("measurements") and old.get("status") == "info"
        return placeholder or (old.get("source"), old.get("source_detail"), old.get("scope")) == (
            new.get("source"), new.get("source_detail"), new.get("scope"))
    removed=[]
    for row in rows:
        old_rows=result.setdefault("items", [])
        removed.extend(old for old in old_rows if replaceable(old, row))
        result["items"]=[old for old in old_rows if not replaceable(old, row)]+[deepcopy(row)]
    if rows:
        from src.domain.pcb_issues import _items_to_issues
        result["issues"]=[issue for issue in result.get("issues",[]) if not any(
            not issue.get("member_ids") and not issue.get("measurement_basis") and
            issue.get("capability_path")==old.get("capability_path") and
            (issue.get("source"),issue.get("source_detail", ""),issue.get("scope", "")) ==
            (old.get("source"),old.get("source_detail", ""),old.get("scope", "")) for old in removed)]
        # Hole-to-hole spacing is already owned by the design-rule item. Keep
        # the capability row for the ledger, but do not create a second issue
        # from the same BRD constraint.
        issue_rows = [r for r in rows
                      if str(r.get("capability_path", "")) != "trace/hole_to_hole_spacing/pth_to_pth"]
        result["issues"].extend(_items_to_issues(issue_rows))
        result["issues"] = [issue for issue in result["issues"]
                            if not (str(issue.get("capability_path", "")) == "trace/hole_to_hole_spacing/pth_to_pth"
                                    and issue.get("field") != "pth_to_pth_spacing")]
    result["errors"]=[r.get("message","") for r in result["items"] if r.get("status")=="fail"]
    result["warnings"]=[r.get("message","") for r in result["items"] if r.get("status")=="warn_limit"]
    ledger=result.get("capability_coverage",{}).get("ledger",[])
    for row in rows:
        row=_governing_row([r for r in result["items"] if r.get("capability_path")==row["capability_path"]])
        entry=next((e for e in ledger if e["path"]==row["capability_path"]),None)
        if entry is not None:
            entry.update(state=row["coverage_state"],design=row["design"],verdict=row["status"],
                check_key=row["check_key"],source=row["source_detail"],origin="coverage")
    return result


def _governing_row(rows):
    """A compliant sample cannot close an independent failing/partial scope."""
    rank={"fail":0,"warn_limit":1,"review":1,"info":2,"pass":3}
    return min(rows, key=lambda r:(rank.get(r.get("status"),2),
        r.get("coverage_state") == "已判定"))


def merge_geometry_coverage(result):
    """Expose actual geometry execution beside typed survey items as partial.

    Geometry cannot establish certificates or as-built tolerances. In particular
    a clean scalar scan cannot complete a compound/copper-table capability.
    """
    from src.domain.inspection_state import check_key
    mapping={"drill/min_mech_drill":"min_mech_drill","drill/max_mech_drill":"max_mech_drill",
        "drill/min_laser_via":"min_laser_via","drill/min_laser_blind":"min_laser_blind",
        "drill/annular_ring_mech":"min_annular_ring","drill/annular_ring_laser":"min_annular_ring_laser",
        "drill/npth_to_edge":"npth_to_edge","trace/trace_to_board_edge":"copper_to_edge_outer",
        "trace/hole_to_hole_spacing/pth_to_pth":"pth_to_pth_spacing",
        "trace/hole_to_hole_spacing/pth_to_blind":"pth_to_blind_spacing",
        "trace/hole_to_hole_spacing/blind_to_blind":"blind_to_blind_spacing",
        "solder_mask/min_opening":"solder_mask_opening","solder_mask/min_bridge_by_copper":"solder_mask_bridge",
        "silkscreen/min_line_width":"silkscreen_width","silkscreen/min_clearance":"silkscreen_clearance",
        "silkscreen/min_to_solder_mask":"silkscreen_to_mask","silkscreen/min_to_outline":"silkscreen_to_outline",
        "test/min_pad_2wire":"test_pad_2wire","routing/min_board_size":"min_board_size"}
    evidence={}
    for row in result.get("inspection_evidence",[]):
        if row.get("inspected"):evidence.setdefault(check_key(row["check_key"]),[]).append(row)
    for row in result.get("gerber_mask_bridge_checks",[]):
        if row.get("checked"):evidence.setdefault("solder_mask_bridge",[]).append(row)
    for row in result.get("items",[]):
        path=row.get("capability_path")
        if not str(row.get("check_key","")).startswith("capability:") or row.get("coverage_state")!="缺数据":continue
        scans=evidence.get(mapping.get(path),[])
        if not scans:continue
        row.update(coverage_state="部分检查",message="已有制造几何/实测证据，但仅覆盖所列范围；复合项、生产公差和工艺条件仍需核对",source="制造几何部分检查")
        for entry in result.get("capability_coverage",{}).get("ledger",[]):
            if entry["path"]==path:entry.update(state="部分检查",phase="partial",verdict="review",need=row["message"])


def guard_reference_measurements(capability, records, inputs=()):
    """An added/reference limit is not a confirmed supplier hard rejection."""
    confirmed={r["capability_path"] for r in inputs if r.get("supplier_confirmed") is True and r.get("approval_source")}
    rules=capability.get("inspection_rules",{})
    for row in records:
        path=row.get("capability_path")
        if path in rules and rules[path].get("reference_only") and path not in confirmed:
            row["reference_only"]=True
            row["note"]=row.get("note", "")+"；原表新增/补充参考项，尚未板厂确认，不能作为硬拒绝/制造放行依据"
            if row.get("status") in ("fail","pass"):
                row["status"]="warn_limit"
