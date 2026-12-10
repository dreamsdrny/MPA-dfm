"""Frozen-build acceptance for reference checks; all inputs explicitly synthetic."""
from src.application.version import BUILD_ID


def check_pcba_reference():
    from copy import deepcopy
    from shapely.geometry import Point, box
    from src.domain.pcba_reference import scan_pcba_reference, geometry_digest, CHECKS
    from src.domain.layout_geometry import nearby_pairs, ScanLimits
    from src.adapters.report_families import consolidate_report_families
    films = {"copper_top": dict(role="copper_top", path="SYNTHETIC_ACCEPTANCE_TOP",
        geometry=box(0, 0, 2, 1), brd_alignment=False)}
    raw = dict(unit="mm", coordinate_system="gerber", alignment_confirmed=True,
        geometry_sha256=geometry_digest(films), source="SYNTHETIC_ACCEPTANCE_DATASHEET", pads=[
            dict(refdes="SH2", pin="1", side="TOP", confirmed=True, min_width_mm=2.5, width_direction=[1, 0],
                 heel_max_mm=.5, lead_outline=list(box(.75, 0, 1.75, 1).exterior.coords), toe_direction=[1, 0], role="shield"),
            dict(refdes="D15", pin="1", side="TOP", confirmed=True, smd=True,
                 expected_outline=list(box(5, 0, 7, 1).exterior.coords))])
    options = dict(pcba_requirements=raw, pad_geometry=dict(unit="mm", coordinate_system="gerber",
        alignment_confirmed=True, pads=[dict(refdes="SH2",pin="1",layer=1,outline=list(box(0,0,2,1).exterior.coords))]))
    findings, coverage, errors = [], [], []
    hole = dict(alignment_confirmed=True, plated=True, start_layer=1, end_layer=2, geometry=Point(1,.5).buffer(.1))
    def emit(film, point, label, field, actual, required, status, note, **attrs):
        findings.append(dict(field=field, measured=actual, required=required, status=status, source=film["path"],
                             x_mm=point.x, y_mm=point.y, **attrs))
    def pairs(shapes, distance, rule):
        yield from nearby_pairs(shapes,distance,ScanLimits())
    scan_pcba_reference(films, [(dict(path="SYNTHETIC_DRILL"),hole)], options,
        [dict(index=1),dict(index=2)],emit,pairs,coverage,errors)
    fields = {r["field"] for r in findings}
    groups = consolidate_report_families([dict(scope="PCB", label="Gasket焊盘宽度",field="pcba_gasket_pad_width",
        status="fail",severity="高",members=[findings[0],deepcopy(findings[0]),dict(findings[0],required=3)])])
    checks = dict(gasket="pcba_gasket_pad_width" in fields, heel="pcba_heel_max" in fields,
        missing_pad="pcba_missing_pad" in fields, shield_via="pcba_shield_via" in fields,
        nine_families={"pcba_"+k for k in CHECKS}.issubset({r["rule"] for r in coverage}),
        duplicate_fold=len(groups)==1 and len(groups[0]["members"])==2 and groups[0]["repeated_records"]==1,
        no_errors=not errors, not_full_pass=all(r["status"]!="pass" for r in coverage))
    from src.application.assembly_reference_fixture import evaluate_fixture, analyze_fixture
    from src.domain.pcba_assembly import CHECKS as ASSEMBLY_CHECKS
    assembly=evaluate_fixture()
    assembly_fields={r["field"] for r in assembly["checks"]}
    checks.update({"assembly_003_"+key:"assembly_"+key in assembly_fields for key in ASSEMBLY_CHECKS})
    checks["assembly_003_body_spacing"]="pcba_component_spacing" in assembly_fields
    checks["assembly_003_heel_max"]="pcba_heel_max" in assembly_fields
    checks["assembly_003_no_errors"]=not assembly["errors"]
    pipeline=analyze_fixture()
    pipeline_fields={r["field"] for r in pipeline["problem_locations"]}
    checks["assembly_003_pcb_pipeline"]={"assembly_"+k for k in ASSEMBLY_CHECKS}|{"pcba_heel_max","pcba_component_spacing"} <= pipeline_fields
    checks["assembly_003_pcb_not_released"]=pipeline["releasable"] is False
    return dict(valid=all(checks.values()),build_id=BUILD_ID,checks=checks,
                scope="SYNTHETIC ONLY: frozen PCBA reference checks/report grouping; not a customer-board or manufacturing certification")
