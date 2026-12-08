"""Source/frozen acceptance for the 9 internal PCB design-rule checks.

Synthetic fixtures only; never edits customer inputs. Proves the bundled YAML
loads with provenance, every rule detects its defect, missing data stays a
coverage gap, and the default Gerber pipeline runs the rules for any factory.
"""


def _region(points, function):
    lines = ["%FSLAX46Y46*%", "%MOMM*%", f"%TF.FileFunction,{function}*%", "G36*"]
    for i, (x, y) in enumerate([*points, points[0]]):
        lines.append(f"X{round(x*1e6)}Y{round(y*1e6)}D{'02' if i == 0 else '01'}*")
    return "\n".join([*lines, "G37*", "M02*", ""])


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def check_rule_value_validation():
    """GUI-neutral source/frozen probe; configuration I/O stays below the UI."""
    from src.adapters.design_configuration import design_rules
    rejected = []
    for value in (None, [], {}, "invalid", True, float("nan"), float("inf"), -1):
        try:
            design_rules(dict(mask_to_edge_mm=value))
        except ValueError as exc:
            rejected.append("mask_to_edge_mm" in str(exc))
        else:
            rejected.append(False)
    return dict(invalid_rule_values_have_field_errors=all(rejected),
                zero_rule_preserved=design_rules(dict(mask_to_edge_mm=0))[0]["mask_to_edge_mm"] == 0)


def check_design_rules():
    from pathlib import Path
    from tempfile import mkdtemp
    from shapely.geometry import Point, box
    from src.application.version import BUILD_ID
    from src.adapters.design_configuration import design_rules
    from src.domain.layout_geometry import ScanLimits, nearby_pairs, ScanBudgetExceeded
    from src.domain.pcb_design_checks import scan_design_rule_checks

    bundle = design_rules()
    rules, rule_file, explicit, rule_sha256, effective_sha256 = bundle
    limits = ScanLimits()

    def film(role, shape):
        return dict(role=role, geometry=shape, path=role + ".gbr", brd_alignment=False)

    def pad(ident, shape, **attrs):
        ref, pin = ident.split(".")
        return dict(id=ident, refdes=ref, pin=pin, geometry=shape, layer="copper_top",
                    net="GND", smd=True, **attrs)

    def run(available, hole_records=(), options=None, pads=(), outline=None, override=None,
            object_pad_spacing_active=True):
        checks, coverage, errors = [], [], []

        def emit(f, point, item, field, measured, required, status, note, unit="mm", **attrs):
            checks.append(dict(field=field, status=status, measured=measured, capability=required, **attrs))

        def pairs(shapes, distance, rule):
            scan = dict(rule=rule)
            try:
                yield from nearby_pairs(shapes, distance, limits, scan)
            except ScanBudgetExceeded as exc:
                errors.append(str(exc))

        scan_design_rule_checks(available, list(hole_records), outline if outline is not None else box(0, 0, 10, 10),
                                {}, [dict(index=1, outer=True), dict(index=2, outer=True)], options or {}, limits,
                                emit, pairs, coverage, errors, design_rule_bundle=design_rules(override),
                                pads=list(pads), pad_complete=True,
                                object_pad_spacing_active=object_pad_spacing_active)
        return checks, coverage, errors

    def has(checks, field):
        return any(c["field"] == field for c in checks)

    def hole(x, y, end_layer=2):
        return (dict(path="holes.drl"), dict(geometry=Point(x, y).buffer(.15), index=0,
                alignment_confirmed=True, process="mechanical", plated=True, start_layer=1, end_layer=end_layer))

    copper = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    # 1 器件间距（本体）
    bounds = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True, complete=True, bounds=[
        dict(refdes="U1", side="top", **{"class": "ic"}, outline=_rect(1, 1, 3, 3)),
        dict(refdes="U2", side="top", **{"class": "ic"}, outline=_rect(3.5, 1, 5, 3))])
    body_checks, _, _ = run(copper, options=dict(component_bounds=bounds))
    # 2 SMD 焊盘上孔
    smd_checks, _, _ = run(copper, hole_records=[hole(1.5, 1.5)], pads=[pad("R1.1", box(1, 1, 2, 2))])
    # 3 测试点尺寸
    test_data = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True, pads=[
        dict(id="TP1", method="2wire", side="TOP", outline=_rect(2, 2, 2.5, 2.5))])
    test_checks, _, _ = run(copper, options=dict(test_pad_geometry=test_data))
    # 4 图形到板边
    edge_checks, edge_coverage, _ = run({"mask_top": film("mask_top", box(.05, .05, 1, 1))})
    # 5 丝印压焊盘
    silk_checks, _, _ = run({"copper_top": film("copper_top", box(1, 1, 9, 9)),
                             "silkscreen_top": film("silkscreen_top", box(2, 2, 3, 3)),
                             "mask_top": film("mask_top", box(2.5, 2.5, 4, 4))})
    # 6 关键焊盘保护胶带
    tape = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
                critical_pads=["J1.1"], regions=[dict(side="top", outline=_rect(5, 5, 6, 6))])
    tape_checks, _, _ = run(copper, pads=[pad("J1.1", box(1, 1, 2, 2))], options=dict(protective_tape=tape))
    # 7 T面镭雕白油块盲孔
    laser = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
                 regions=[dict(side="top", outline=_rect(1, 1, 3, 3))])
    laser_checks, _, _ = run(copper, hole_records=[hole(2, 2, end_layer=1)], options=dict(laser_mark_regions=laser))
    # 8 0201 焊盘间距
    gap_checks, _, _ = run(copper, pads=[pad("R1.1", box(1, 1, 1.5, 1.6)), pad("R1.2", box(2.1, 1, 2.6, 1.6))],
                           options=dict(component_packages={"R1": "R0201"}))
    # 9 拼版流板标识
    panel_checks, _, _ = run({"outline": film("outline", box(0, 0, 10, 10))},
                             options=dict(panel_declaration=dict(is_panel=True, flow_marks=[])))
    # 缺数据不等于通过
    _, missing_coverage, _ = run(copper)
    missing_ok = all(any(r["rule"] == rule and r["status"] == "missing" for r in missing_coverage)
                     for rule in ("design_protective_tape", "design_laser_mark_blind_via",
                                  "design_panel_flow_mark", "design_test_pad_size", "design_0201_pad_gap"))
    # 显式覆盖才硬判
    override_checks, _, _ = run({"mask_top": film("mask_top", box(.05, .05, 1, 1))}, override=dict(mask_to_edge_mm=.5))
    # 默认 Gerber 管线（任一板厂）端到端
    folder = Path(mkdtemp(prefix="eq-design-rules-"))
    (folder / "board.gko").write_text("%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.01*%\nD10*\n"
        "X0Y0D02*\nX10000000Y0D01*\nX10000000Y10000000D01*\nX0Y10000000D01*\nX0Y0D01*\nM02*\n", encoding="utf-8")
    (folder / "top.gtl").write_text(_region(_rect(.2, .2, 9.8, 9.8), "Copper,L1,Top"), encoding="utf-8")
    (folder / "bottom.gbl").write_text(_region(_rect(.2, .2, 9.8, 9.8), "Copper,L2,Bot"), encoding="utf-8")
    (folder / "mask.gts").write_text(_region(_rect(.05, .05, 1, 1), "Soldermask,Top"), encoding="utf-8")
    (folder / "silk.gto").write_text(_region(_rect(.5, .5, 1.5, 1.5), "Legend,Top"), encoding="utf-8")
    from src.gerber_analysis import analyze_gerbers
    options = dict(panel_declaration=dict(is_panel=True, flow_marks=[]), component_packages={"R1": "R0201"},
                   pad_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True, complete=True,
                                     pads=[dict(id="R1.1", layer=1, net="GND", refdes="R1", pin="1", smd=True,
                                                outline=_rect(2, 2, 2.5, 2.6)),
                                           dict(id="R1.2", layer=1, net="GND", refdes="R1", pin="2", smd=True,
                                                outline=_rect(3.1, 2, 3.6, 2.6))]))
    pipeline = analyze_gerbers(folder, layer_count=2, geometry_options=options)
    pipeline_fields = {row["field"] for row in pipeline["checks"]}
    checks = dict(
        rule_bundle_loaded=bool(rule_sha256 and effective_sha256 and not explicit),
        component_body_spacing=has(body_checks, "design_component_body_spacing"),
        smd_pad_hole=has(smd_checks, "design_smd_pad_hole"),
        test_pad_size=has(test_checks, "design_test_pad_diameter"),
        edge_clearance=has(edge_checks, "design_mask_edge"),
        silk_on_pad=has(silk_checks, "design_silk_on_pad"),
        protective_tape=has(tape_checks, "design_protective_tape_missing"),
        laser_mark_blind_via=has(laser_checks, "design_laser_mark_blind_via"),
        pad_gap_0201=has(gap_checks, "design_0201_pad_gap"),
        panel_flow_mark=has(panel_checks, "design_panel_flow_mark_missing"),
        missing_data_not_pass=missing_ok,
        explicit_override_fail=any(c["field"] == "design_mask_edge" and c["status"] == "fail" for c in override_checks),
        baseline_is_review=any(c["field"] == "design_mask_edge" and c["status"] == "warn_limit" for c in edge_checks),
        default_pipeline_runs_rules={"design_mask_edge", "design_silk_on_pad", "design_0201_pad_gap",
                                     "design_panel_flow_mark_missing"} <= pipeline_fields,
        pipeline_provenance=any(row.get("rule_source", "").endswith("pcb_design_rules.yaml")
                                for row in pipeline["checks"]),
    )
    return dict(build_id=BUILD_ID, checks=checks, valid=all(checks.values()),
                rule_file=rule_file, rule_sha256=rule_sha256, effective_rules_sha256=effective_sha256,
                pipeline_fields=sorted(f for f in pipeline_fields if f.startswith("design_")),
                scope="内部设计规则9类问题的合成资料验收；缺数据记覆盖缺口，不证明真实板卡制造放行")
