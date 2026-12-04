"""内部 PCB 设计规则（9 类现场问题）回归：实测/合格/缺数据/显式覆盖/端到端。"""
import pytest
from shapely.geometry import GeometryCollection, Point, box

from src.adapters.design_configuration import design_rules
from src.domain.layout_geometry import ScanLimits, nearby_pairs, ScanBudgetExceeded
from src.domain.pcb_design_checks import scan_design_rule_checks, validate_design_rules
from src.dfm_engine import analyze_design
from src.gerber_analysis import analyze_gerbers, attach_gerber_result
from tools.test_pcb_geometry_checks import region, rectangle, setup_films


def film(role, shape):
    return dict(role=role, geometry=shape, path=role + ".gbr", brd_alignment=False)


def pad(ident, shape, **attrs):
    ref, pin = ident.split(".")
    return dict(id=ident, refdes=ref, pin=pin, geometry=shape, layer="copper_top",
                net="GND", smd=True, **attrs)


def hole(x, y, radius=.15, **attrs):
    drill = dict(path="holes.drl")
    record = dict(geometry=Point(x, y).buffer(radius), index=0, alignment_confirmed=True,
                  process="mechanical", plated=True, start_layer=1, end_layer=2)
    record.update(attrs)
    return drill, record


class Collector:
    def __init__(self, limits=None):
        self.checks, self.coverage, self.errors = [], [], []
        self.limits = limits or ScanLimits()

    def emit(self, film, point, item, field, measured, required, status, note, unit="mm", **attrs):
        self.checks.append(dict(item=item, field=field, measured=measured, capability=required,
                                status=status, unit=unit, x_mm=point.x, y_mm=point.y,
                                layer=film["role"], source=film["path"], note=note, **attrs))

    def pairs(self, shapes, distance, rule):
        scan = dict(rule=rule)
        try:
            yield from nearby_pairs(shapes, distance, self.limits, scan)
        except ScanBudgetExceeded as exc:
            self.errors.append(f"{rule}: {exc}")

    def run(self, available, hole_records=(), outline=None, options=None, pads=(),
            pad_complete=False, object_pad_spacing_active=True, bundle=None, layers=None, capability=None):
        outline = box(0, 0, 10, 10) if outline is None else outline
        layers = layers if layers is not None else [dict(index=1, outer=True), dict(index=2, outer=True)]
        scan_design_rule_checks(available, list(hole_records), outline, capability or {}, layers, options or {},
                                self.limits, self.emit, self.pairs, self.coverage, self.errors,
                                design_rule_bundle=bundle or design_rules(), pads=list(pads),
                                pad_complete=pad_complete, object_pad_spacing_active=object_pad_spacing_active)
        return self

    def fields(self, field):
        return [c for c in self.checks if c["field"] == field]

    def coverage_row(self, rule):
        return next(row for row in self.coverage if row["rule"] == rule)


def test_design_rule_bundle_validation_and_overrides():
    rules, path, explicit, sha, effective = design_rules()
    assert rules["component_pad_spacing_mm"] == .25 and rules["test_pad_diameter_mm"] == .8
    assert rules["pad_gap_0201_min_mm"] == .254 and rules["pad_gap_0201_max_mm"] == .45
    assert sha and effective and path.endswith("pcb_design_rules.yaml") and not explicit
    rules2, _, explicit2, _, effective2 = design_rules(dict(mask_to_edge_mm=.5))
    assert rules2["mask_to_edge_mm"] == .5 and explicit2 == {"mask_to_edge_mm"} and effective2 != effective
    with pytest.raises(ValueError, match="未知 design_rules"):
        design_rules(dict(no_such_key=1))
    with pytest.raises(ValueError, match="布尔"):
        design_rules(dict(silk_on_pad_forbidden=1))
    with pytest.raises(ValueError, match="非负有限"):
        design_rules(dict(mask_to_edge_mm=-1))
    with pytest.raises(ValueError, match="不得小于"):
        design_rules(dict(pad_gap_0201_max_mm=.1))
    with pytest.raises(ValueError, match="合同无效"):
        validate_design_rules([])


def test_silk_on_pad_intersection_and_clear():
    available = {"copper_top": film("copper_top", box(1, 1, 9, 9)),
                 "silkscreen_top": film("silkscreen_top", box(2, 2, 3, 3)),
                 "mask_top": film("mask_top", box(2.5, 2.5, 4, 4))}
    got = Collector().run(available)
    assert got.fields("design_silk_on_pad") and got.fields("design_silk_on_pad")[0]["status"] == "warn_limit"
    assert got.fields("design_silk_on_pad")[0]["rule_sha256"]
    available["silkscreen_top"] = film("silkscreen_top", box(5, 5, 6, 6))
    got = Collector().run(available)
    assert not got.fields("design_silk_on_pad")
    got = Collector().run({"copper_top": film("copper_top", box(1, 1, 9, 9))})
    assert got.coverage_row("design_silk_on_pad")["status"] == "missing"


def test_mask_paste_silk_edge_clearance_and_missing_outline():
    available = {"mask_top": film("mask_top", box(.05, .05, 1, 1)),
                 "paste_top": film("paste_top", box(.1, .1, .5, .5)),
                 "silkscreen_top": film("silkscreen_top", box(.15, 3, .5, 3.5))}
    got = Collector().run(available)
    for field in ("design_mask_edge", "design_paste_edge", "design_silk_edge"):
        assert got.fields(field), field
    available = {"mask_top": film("mask_top", box(2, 2, 3, 3))}
    got = Collector().run(available)
    assert not got.fields("design_mask_edge")
    got = Collector().run(available, outline=GeometryCollection())
    assert not got.fields("design_mask_edge")
    assert got.coverage_row("design_edge_clearance")["status"] == "missing"


def test_copper_edge_internal_baseline_only_without_supplier_limit():
    available = {"copper_top": film("copper_top", box(.1, .1, 9.9, 9.9))}
    got = Collector().run(available)
    assert got.fields("design_copper_edge")
    # 板厂硬限值存在时由 gerber_copper_edge 执行，内部基线不重复。
    capability = dict(trace=dict(trace_to_board_edge=dict(value=.3, unit="mm")))
    got = Collector().run(available, capability=capability)
    assert not got.fields("design_copper_edge")


def test_smd_pad_hole_requires_aligned_drill_and_smd_identity():
    pads = [pad("R1.1", box(1, 1, 2, 2))]
    available = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    got = Collector().run(available, hole_records=[hole(1.5, 1.5)], pads=pads, pad_complete=True)
    assert got.fields("design_smd_pad_hole") and got.fields("design_smd_pad_hole")[0]["refdes"] == "R1"
    got = Collector().run(available, hole_records=[hole(5, 5)], pads=pads, pad_complete=True)
    assert not got.fields("design_smd_pad_hole")
    got = Collector().run(available, pads=pads)
    assert got.coverage_row("design_smd_pad_hole")["status"] == "missing"
    drill, record = hole(1.5, 1.5)
    record["alignment_confirmed"] = False
    got = Collector().run(available, hole_records=[(drill, record)], pads=pads)
    assert not got.fields("design_smd_pad_hole")
    pads[0]["smd"] = False
    got = Collector().run(available, hole_records=[hole(1.5, 1.5)], pads=pads)
    assert not got.fields("design_smd_pad_hole")


def test_component_pad_spacing_delegates_to_object_rule():
    pads = [pad("R1.1", box(1, 1, 1.5, 1.5)), pad("R2.1", box(1.6, 1, 2.1, 1.5))]
    available = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    got = Collector().run(available, pads=pads, object_pad_spacing_active=True)
    assert not got.fields("design_component_pad_spacing")
    assert "object_pad_spacing" in got.coverage_row("design_component_pad_spacing")["note"]
    got = Collector().run(available, pads=pads, object_pad_spacing_active=False)
    assert got.fields("design_component_pad_spacing")


def test_component_body_spacing_needs_explicit_class_and_bounds():
    available = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    bounds = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True, complete=True, bounds=[
        dict(refdes="U1", side="top", **{"class": "ic"}, outline=rectangle(1, 1, 3, 3)),
        dict(refdes="U2", side="top", **{"class": "ic"}, outline=rectangle(3.5, 1, 5, 3))])
    got = Collector().run(available, options=dict(component_bounds=bounds))
    assert got.fields("design_component_body_spacing")
    bounds["bounds"][1]["outline"] = rectangle(6, 1, 8, 3)
    got = Collector().run(available, options=dict(component_bounds=bounds))
    assert not got.fields("design_component_body_spacing")
    got = Collector().run(available)
    assert got.coverage_row("design_component_body_spacing")["status"] == "missing"
    bounds["bounds"][1].pop("class")
    got = Collector().run(available, options=dict(component_bounds=bounds))
    assert not got.fields("design_component_body_spacing")
    assert got.coverage_row("design_component_body_spacing")["status"] == "missing"


def test_test_pad_diameter_and_spacing_internal_baseline():
    available = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    test_data = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True, pads=[
        dict(id="TP1", method="2wire", side="TOP", outline=rectangle(2, 2, 2.5, 2.5)),
        dict(id="TP2", method="2wire", side="TOP", outline=rectangle(2.8, 2, 3.6, 2.8))])
    got = Collector().run(available, options=dict(test_pad_geometry=test_data))
    assert got.fields("design_test_pad_diameter")
    assert got.fields("design_test_pad_spacing")
    test_data["pads"][0]["outline"] = rectangle(2, 2, 3, 3)
    test_data["pads"][1]["outline"] = rectangle(5, 2, 6, 3)
    got = Collector().run(available, options=dict(test_pad_geometry=test_data))
    assert not got.fields("design_test_pad_diameter") and not got.fields("design_test_pad_spacing")
    got = Collector().run(available)
    assert got.coverage_row("design_test_pad_size")["status"] == "missing"


def test_0201_gap_requires_explicit_package_attribution():
    available = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    pads = [pad("R1.1", box(1, 1, 1.5, 1.6)), pad("R1.2", box(2.1, 1, 2.6, 1.6))]
    got = Collector().run(available, pads=pads, options=dict(component_packages={"R1": "R0201"}))
    assert got.fields("design_0201_pad_gap") and got.fields("design_0201_pad_gap")[0]["comparison"] == "max"
    pads[1]["geometry"] = box(1.85, 1, 2.35, 1.6)  # gap .35 within IPC band
    got = Collector().run(available, pads=pads, options=dict(component_packages={"R1": "R0201"}))
    assert not got.fields("design_0201_pad_gap")
    pads[1]["geometry"] = box(1.6, 1, 2.1, 1.6)  # gap .1 too small
    got = Collector().run(available, pads=pads, options=dict(component_packages={"R1": "R0201"}))
    assert got.fields("design_0201_pad_gap") and got.fields("design_0201_pad_gap")[0]["comparison"] == "min"
    got = Collector().run(available, pads=pads)
    assert got.coverage_row("design_0201_pad_gap")["status"] == "missing"


def test_protective_tape_critical_pad_coverage():
    available = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    pads = [pad("J1.1", box(1, 1, 2, 2))]
    tape = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
                critical_pads=["J1.1"], regions=[dict(side="top", outline=rectangle(5, 5, 6, 6))])
    got = Collector().run(available, pads=pads, options=dict(protective_tape=tape))
    assert got.fields("design_protective_tape_missing")
    tape["regions"] = [dict(side="top", outline=rectangle(.5, .5, 2.5, 2.5))]
    got = Collector().run(available, pads=pads, options=dict(protective_tape=tape))
    assert not got.fields("design_protective_tape_missing")
    got = Collector().run(available, pads=pads)
    assert got.coverage_row("design_protective_tape")["status"] == "missing"
    tape["regions"] = []
    got = Collector().run(available, pads=pads, options=dict(protective_tape=tape))
    assert not got.fields("design_protective_tape_missing")
    assert got.coverage_row("design_protective_tape")["status"] == "missing"


def test_laser_mark_blind_via_only_top_blind_with_explicit_span():
    available = {"copper_top": film("copper_top", box(0, 0, 10, 10))}
    laser = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
                 regions=[dict(side="top", outline=rectangle(1, 1, 3, 3))])
    got = Collector().run(available, hole_records=[hole(2, 2, end_layer=1)], options=dict(laser_mark_regions=laser))
    assert got.fields("design_laser_mark_blind_via")
    got = Collector().run(available, hole_records=[hole(2, 2, end_layer=2)], options=dict(laser_mark_regions=laser))
    assert not got.fields("design_laser_mark_blind_via")  # 通孔不是盲孔
    got = Collector().run(available, hole_records=[hole(7, 7, end_layer=1)], options=dict(laser_mark_regions=laser))
    assert not got.fields("design_laser_mark_blind_via")
    got = Collector().run(available, hole_records=[hole(2, 2, end_layer=None)], options=dict(laser_mark_regions=laser))
    assert not got.fields("design_laser_mark_blind_via")
    assert got.coverage_row("design_laser_mark_blind_via")["status"] == "missing"
    got = Collector().run(available, hole_records=[hole(2, 2, end_layer=1)])
    assert got.coverage_row("design_laser_mark_blind_via")["status"] == "missing"


def test_panel_flow_mark_requires_explicit_panel_declaration():
    available = {"outline": film("outline", box(0, 0, 10, 10))}
    got = Collector().run(available, options=dict(panel_declaration=dict(is_panel=True, flow_marks=[])))
    assert got.fields("design_panel_flow_mark_missing")
    got = Collector().run(available, options=dict(panel_declaration=dict(is_panel=True, flow_marks=[dict(id="FM1")])))
    assert not got.fields("design_panel_flow_mark_missing")
    assert got.coverage_row("design_panel_flow_mark")["status"] == "measured"
    got = Collector().run(available, options=dict(panel_declaration=dict(is_panel=False, flow_marks=[])))
    assert not got.fields("design_panel_flow_mark_missing")
    got = Collector().run(available)
    assert got.coverage_row("design_panel_flow_mark")["status"] == "missing"


def test_explicit_override_turns_baseline_into_fail():
    available = {"mask_top": film("mask_top", box(.05, .05, 1, 1))}
    got = Collector().run(available)
    assert got.fields("design_mask_edge")[0]["status"] == "warn_limit"
    got = Collector().run(available, bundle=design_rules(dict(mask_to_edge_mm=.5)))
    assert got.fields("design_mask_edge")[0]["status"] == "fail"


def test_budget_exhaustion_is_incomplete_not_pass():
    from shapely.ops import unary_union
    available = {"mask_top": film("mask_top", unary_union([box(.05, .05, 1, 1), box(.05, 3, 1, 4)]))}
    got = Collector(limits=ScanLimits(max_candidates=1)).run(available)
    assert got.errors and got.coverage_row("design_rule_budget")["status"] == "incomplete"


def test_end_to_end_gerber_default_internal_rules_and_reports(tmp_path):
    setup_films(tmp_path)
    (tmp_path / "mask.gts").write_text(region(rectangle(.05, .05, 1, 1), "Soldermask,Top"))
    (tmp_path / "silk.gto").write_text(region(rectangle(.5, .5, 1.5, 1.5), "Legend,Top"))
    options = dict(panel_declaration=dict(is_panel=True, flow_marks=[]),
                   component_packages={"R1": "R0201"},
                   pad_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
                                     complete=True, pads=[
                       dict(id="R1.1", layer=1, net="GND", refdes="R1", pin="1", smd=True,
                            outline=rectangle(2, 2, 2.5, 2.6)),
                       dict(id="R1.2", layer=1, net="GND", refdes="R1", pin="2", smd=True,
                            outline=rectangle(3.1, 2, 3.6, 2.6))]))
    bundle = analyze_gerbers(tmp_path, layer_count=2, geometry_options=options)
    fields = {row["field"] for row in bundle["checks"]}
    assert {"design_mask_edge", "design_silk_on_pad", "design_0201_pad_gap",
            "design_panel_flow_mark_missing"} <= fields
    assert any(row["rule"] == "design_protective_tape" and row["status"] == "missing"
               for row in bundle["geometry_coverage"])
    assert any(row["rule"] == "design_laser_mark_blind_via" and row["status"] == "missing"
               for row in bundle["geometry_coverage"])
    result = attach_gerber_result(analyze_design({}), bundle)
    issue_fields = {issue.get("field") for issue in result["issues"]}
    assert "design_0201_pad_gap" in issue_fields
    assert any(issue.get("rule_source", "").endswith("pcb_design_rules.yaml") for issue in result["issues"])
    assert not result["releasable"]