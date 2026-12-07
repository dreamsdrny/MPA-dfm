"""Gongjing-specific conditional/tiered SMT judgments.

The generic engines (smt_rules / smt_objects / smt_extended) evaluate single-bound
rules.  This module adds the judgments that cannot be expressed as one bound:

* vacuum vs non-vacuum line minimum board size (初评 E2);
* chip / non-chip tiered process-edge and component-to-edge distances (F5 / 初评 E8);
* board-thickness-tiered warpage limits (初评 E11 / E16);
* depanel thickness window vs placement thickness window (初评 E125);
* large-board carrier review (初评 E3 / E4 / E98);
* stencil area-ratio / aspect-ratio caliber conflict (初评 E34 vs H34).

Missing data is a coverage gap, never a pass.  Fields already measured by the
generic object engine (e.g. chip_to_edge) are not re-reported here.
"""
from src.domain.smt_objects import _distance, _polygon
from src.domain.smt_rules import UNITS, number

GONGJING_FACTORIES = ("共进", "gongjing")
TOLERANCE = .004
MAX_FINDINGS = 5000

CHECKS = {
    "gj_vacuum_min_size": ("共进线体最小板尺寸（真空100×150/非真空50×50）", "已确认单板 X/Y 尺寸与生产线体归属"),
    "gj_process_edge_tier": ("共进步工艺边分档（芯片类≥5mm/其余≥3mm）", "已确认工艺边宽度与器件类别清单"),
    "gj_nonchip_to_edge_tier": ("共进非芯片元件到板边分档（≥3mm，F8口径≥5mm冲突）", "已确认器件轮廓/类别与闭合板框"),
    "gj_warpage_tier": ("共进翘曲度分档（板厚≥1.6mm≤0.5%，<1.6mm≤0.7%）", "已确认翘曲度实测值与板厚"),
    "gj_depanel_thickness": ("共进分板板厚窗口（0.8~3.2mm）", "已确认板厚与分板方式"),
    "gj_large_board_carrier": ("共进大板载具评审（>400×300需载具）", "已确认单板/拼板尺寸"),
    "gj_stencil_ratio_conflict": ("共进钢网面积比/宽厚比口径冲突", "供应商澄清E34与H34互换口径"),
}


def _fact(facts, field):
    row = facts.get(("design", field)) or {}
    value = row.get("value")
    if value is None:
        return None
    unit = row.get("unit")
    dimension="percent" if field=="board_warpage" else "length"
    if unit not in UNITS or UNITS[unit][0]!=dimension:
        raise ValueError(f"共进检查 {field}: 单位量纲无效 {unit}，需要{dimension}")
    if not str(row.get("source") or "").strip():raise ValueError("共进输入必须注明来源："+field)
    value=number(value,field)*UNITS[unit][1]
    if value<0 or dimension=="percent" and value>100:
        raise ValueError("共进输入需要非负物理量/0至100百分比："+field)
    return value


def _finding(key, field, label, status, reason, actual, requirement, unit, source, **attrs):
    return dict(id="GJ-" + key, field=field, rule=label, label=label, reason=reason, status=status,
                actual=actual, requirement=requirement, unit=unit,
                severity="high" if status == "fail" else "medium", source=source,
                advice="按共进采集表原文复核；分档/冲突口径需供应商与工程确认", **attrs)


def _coverage(key, phase, verdict, checked, missing, source, note=""):
    label, need = CHECKS[key]
    return dict(check_key=key, label=label, phase=phase, verdict=verdict, checked=checked, missing=missing,
                required_data=need + ("；" + note if note else ""), source=source, full_board_complete=False)


def scan_gongjing_checks(facts, prepared=None):
    """Return assembly-shaped findings/coverage/errors for the Gongjing profile."""
    findings, coverage, errors = [], [], []
    source = "共进能力库 config/suppliers/smt/smt_capability_gongjing.yaml"
    components = list((prepared or {}).get("components") or [])
    complete = (prepared or {}).get("complete", {}) or {}
    components_complete = complete.get("components") is True

    def emit(row):
        if len(findings) >= MAX_FINDINGS:
            if "共进专用检查问题超过报告预算，结果截断" not in errors:
                errors.append("共进专用检查问题超过报告预算，结果截断")
            return
        findings.append(row)

    # 1 线体最小板尺寸：两口径一致下限 50×50 → fail；真空线 100×150 分档 → review。
    x, y = _fact(facts, "board_size_x"), _fact(facts, "board_size_y")
    if x is None or y is None:
        coverage.append(_coverage("gj_vacuum_min_size", "unavailable", "review", 0, 1, source, "缺已确认单板尺寸"))
    else:
        short, long = sorted((x, y))
        if short < 50 - TOLERANCE or long < 50 - TOLERANCE:
            emit(_finding("vacuum_min_size", "board_min_size_x", CHECKS["gj_vacuum_min_size"][0], "fail",
                          "小于两口径一致的最小可生产尺寸50×50mm", min(x, y), ">= 50", "mm",
                          source + "（设计端F3；初评E2）"))
            coverage.append(_coverage("gj_vacuum_min_size", "checked", "fail", 1, 0, source))
        elif short < 100 - TOLERANCE or long < 150 - TOLERANCE:
            emit(_finding("vacuum_min_size", "board_min_size_x", CHECKS["gj_vacuum_min_size"][0], "review",
                          "非真空线体最小50×50mm可满足；真空线体最小100×150mm，需确认实际线体归属",
                          min(x, y), "真空线 >= 100×150", "mm", source + "（初评E2）"))
            coverage.append(_coverage("gj_vacuum_min_size", "checked", "review", 1, 0, source))
        else:
            coverage.append(_coverage("gj_vacuum_min_size", "checked", "within_scope", 1, 0, source))

    # 2 工艺边分档：芯片类≥5mm，其余≥3mm（以客户设计为准）。
    edge = _fact(facts, "process_edge_mm")
    has_chip = any(str(c.get("category", "")).startswith("chip") for c in components) if components_complete else None
    if edge is None:
        coverage.append(_coverage("gj_process_edge_tier", "unavailable", "review", 0, 1, source, "缺已确认工艺边宽度"))
    elif edge >= 5 - TOLERANCE:
        coverage.append(_coverage("gj_process_edge_tier", "checked", "within_scope", 1, 0, source,
                                  "≥5mm同时满足两档；以客户设计为准"))
    elif has_chip is None:
        emit(_finding("process_edge_tier", "process_edge_mm", CHECKS["gj_process_edge_tier"][0], "review",
                      "工艺边小于5mm且器件类别未知，不能确定适用≥5mm还是≥3mm档", edge,
                      "芯片类 >= 5；其余 >= 3", "mm", source + "（设计端F5；初评E5）"))
        coverage.append(_coverage("gj_process_edge_tier", "partial", "review", 1, 1, source))
    elif has_chip and edge < 5 - TOLERANCE:
        emit(_finding("process_edge_tier", "process_edge_mm", CHECKS["gj_process_edge_tier"][0], "fail",
                      "板上存在芯片类器件，工艺边须≥5mm", edge, ">= 5", "mm", source + "（设计端F5）"))
        coverage.append(_coverage("gj_process_edge_tier", "checked", "fail", 1, 0, source))
    elif not has_chip and edge < 3 - TOLERANCE:
        emit(_finding("process_edge_tier", "process_edge_mm", CHECKS["gj_process_edge_tier"][0], "fail",
                      "无芯片类器件时工艺边仍须≥3mm", edge, ">= 3", "mm", source + "（设计端F5）"))
        coverage.append(_coverage("gj_process_edge_tier", "checked", "fail", 1, 0, source))
    else:
        emit(_finding("process_edge_tier", "process_edge_mm", CHECKS["gj_process_edge_tier"][0], "review",
                      "无芯片类器件，≥3mm档满足但＜5mm；原文以客户设计为准，需工程确认", edge,
                      "其余 >= 3（客户设计优先）", "mm", source + "（设计端F5）"))
        coverage.append(_coverage("gj_process_edge_tier", "checked", "review", 1, 0, source))

    # 3 非芯片元件到板边分档（芯片由通用 chip_to_edge 规则测量，不重复）。
    outline_points = (prepared or {}).get("board_outline") or []
    outline = None
    if outline_points:
        try:
            outline = _polygon(outline_points, "board_outline")
        except ValueError as exc:
            errors.append(str(exc))
    if not components_complete or outline is None or not components:
        coverage.append(_coverage("gj_nonchip_to_edge_tier", "unavailable", "review", 0, 1, source,
                                  "缺已确认器件清单/类别或闭合板框"))
    else:
        checked = failed = reviewed = 0
        for comp in components:
            category = str(comp.get("category", ""))
            if category.startswith("chip"):
                continue
            shape = comp.get("shape")
            if shape is None and comp.get("outline"):
                try:
                    shape = _polygon(comp["outline"], str(comp.get("refdes", "")) + " outline")
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
            if shape is None:
                continue
            checked += 1
            dist = _distance(shape, outline.boundary) if outline.covers(shape) else 0.0
            attrs = dict(refdes=comp.get("refdes"), side=comp.get("side"),
                         x_mm=round(shape.representative_point().x, 6), y_mm=round(shape.representative_point().y, 6))
            if dist < 3 - TOLERANCE:
                failed += 1
                emit(_finding("nonchip_to_edge_tier", "component_to_edge", CHECKS["gj_nonchip_to_edge_tier"][0],
                              "fail", "非芯片元件到板边小于两口径一致下限3mm", dist, ">= 3", "mm",
                              source + "（初评E8）", **attrs))
            elif dist < 5 - TOLERANCE:
                reviewed += 1
                emit(_finding("nonchip_to_edge_tier", "component_to_edge", CHECKS["gj_nonchip_to_edge_tier"][0],
                              "review", "满足初评E8非芯片≥3mm档，但设计端F8口径为≥5mm，冲突需确认", dist,
                              "E8 >= 3；F8 >= 5", "mm", source + "（设计端F8；初评E8）", **attrs))
        if checked == 0:
            coverage.append(_coverage("gj_nonchip_to_edge_tier", "unavailable", "review", 0, 1, source,
                                      "无可测非芯片器件轮廓"))
        else:
            verdict = "fail" if failed else "review" if reviewed else "within_scope"
            coverage.append(_coverage("gj_nonchip_to_edge_tier", "checked", verdict, checked, 0, source,
                                      f"不符合{failed}处、口径冲突待复核{reviewed}处"))

    # 4 翘曲度按板厚分档。
    warpage, thickness = _fact(facts, "board_warpage"), _fact(facts, "board_thickness")
    if warpage is None or thickness is None:
        coverage.append(_coverage("gj_warpage_tier", "unavailable", "review", 0, 1, source, "缺翘曲度实测值或板厚"))
    else:
        limit = .5 if thickness >= 1.6 else .7
        if warpage > limit + 1e-9:
            emit(_finding("warpage_tier", "board_warpage", CHECKS["gj_warpage_tier"][0], "fail",
                          f"板厚{thickness:g}mm对应翘曲度上限{limit:g}%", warpage, f"<= {limit:g}", "percent",
                          source + "（初评E11/E16）"))
            coverage.append(_coverage("gj_warpage_tier", "checked", "fail", 1, 0, source))
        else:
            coverage.append(_coverage("gj_warpage_tier", "checked", "within_scope", 1, 0, source))

    # 5 分板板厚窗口与贴装板厚窗口不同。
    if thickness is None:
        coverage.append(_coverage("gj_depanel_thickness", "unavailable", "review", 0, 1, source, "缺已确认板厚"))
    elif thickness < .8 - TOLERANCE or thickness > 3.2 + TOLERANCE:
        emit(_finding("depanel_thickness", "depanel_board_thickness", CHECKS["gj_depanel_thickness"][0], "review",
                      "板厚在贴装窗口0.3~3mm内但超出分板窗口0.8~3.2mm，需确认分板方式", thickness,
                      "分板 0.8 ~ 3.2", "mm", source + "（初评E125）"))
        coverage.append(_coverage("gj_depanel_thickness", "checked", "review", 1, 0, source))
    else:
        coverage.append(_coverage("gj_depanel_thickness", "checked", "within_scope", 1, 0, source))

    # 6 大板载具评审（>400×300 需载具；超大/超长口径待确认）。
    sizes = [(a, b) for a, b in ((_fact(facts, "board_size_x"), _fact(facts, "board_size_y")),
                                 (_fact(facts, "panel_size_x"), _fact(facts, "panel_size_y")))
             if a is not None and b is not None]
    if not sizes:
        coverage.append(_coverage("gj_large_board_carrier", "unavailable", "review", 0, 1, source, "缺已确认单板/拼板尺寸"))
    else:
        big = next(((a, b) for a, b in sizes if max(a, b) > 400 + TOLERANCE or min(a, b) > 300 + TOLERANCE), None)
        if big:
            emit(_finding("large_board_carrier", "panel_size_x", CHECKS["gj_large_board_carrier"][0], "review",
                          "尺寸超过400×300mm：需增加载具避免板弯不良；超大/超长板能力口径400×300需确认",
                          max(big), "载具评审 <= 400×300", "mm", source + "（初评E3/E4/E98）"))
            coverage.append(_coverage("gj_large_board_carrier", "checked", "review", len(sizes), 0, source))
        else:
            coverage.append(_coverage("gj_large_board_carrier", "checked", "within_scope", len(sizes), 0, source))

    # 7 钢网面积比/宽厚比口径互换冲突：始终待供应商澄清，不作定量判定。
    coverage.append(_coverage("gj_stencil_ratio_conflict", "unavailable", "review", 0, 1,
                              source + "（初评E34/H34）", "E34与H34数值互换，澄清前不能判定"))
    return dict(findings=findings, coverage=coverage, errors=errors)
