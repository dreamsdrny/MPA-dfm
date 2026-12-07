"""Source/frozen regression and optional read-only replay of BOM/CAF evidence.

Saved native data is hash-bound to the selected BRD. This replay is not a fresh
CAD extraction or a whole-board manufacturing approval. No customer input or
existing report is written by this diagnostic.
"""
from pathlib import Path


def check_bom_caf(*, bom_path="", native_snapshot="", output_dir=None):
    import json
    from copy import deepcopy
    from tempfile import TemporaryDirectory
    from src.application.version import BUILD_ID
    from src.domain.brd_bom_rules import compare_brd_bom
    from src.domain.bom_association import associate_material
    from src.dfm_engine import analyze_design, load_capability, capability_fingerprint
    from src.application.hole_wall_spacing import attach_native_hole_spacing
    from src.domain.inspection_state import reconcile_inspections
    from src.domain.verdict import finalize_verdict
    from src.adapters.review_report import build_review_workbook
    from src.excel_layout import format_workbook
    from src.infrastructure.snapshots import capture_sources, verify_sources
    from src.brd_input import content_sha256

    path = "material/caf_spacing"
    rows = [dict(refdes="LD1", part_number="不需要IPN", footprint="VCSEL_12_INDEPENDENT_2LIST"),
            dict(refdes="MH1", part_number="不需要IPN", footprint="MH-TC350_700PS10-8VIA")]
    compared = compare_brd_bom(dict(rows=rows, input_fingerprints=[dict(path="synthetic", sha256="synthetic")]),
        dict(components=rows), inventory_complete=True)
    base = analyze_design(dict(pth_to_pth_spacing=.2032))
    missing = next(r for r in base["items"] if r.get("capability_path") == path)
    checks = dict(no_placeholder_package_issues=not any("多封装" in r["rule"] for r in compared["findings"]),
        placeholder_not_identity=all(r["verification"]["material"] == "unverified" for r in compared["rows"]),
        placeholder_materials_separate=len(compared["association_graph"]["materials"]) == 2,
        true_conflict_preserved=bool(associate_material(dict(footprint="VCSEL_A"), dict(footprint="VCSEL_B"))["conflicts"]),
        caf_constraint_not_measurement=missing["design"] is None and missing["coverage_state"] == "缺数据")
    native = dict(source_brd="synthetic.brd", source_brd_sha256="synthetic",
        updates=dict(layers=["TOP", "BOTTOM"]), objects=dict(complete=dict(pads=True), holes=[
            dict(id="a", x_mm=0., y_mm=0., drill_mm=.3, net="A", plated=True, start_layer="TOP", end_layer="BOTTOM"),
            dict(id="b", x_mm=.663536, y_mm=0., drill_mm=.3, net="B", plated=True, start_layer="TOP", end_layer="BOTTOM"),
            dict(id="unknown", x_mm=3., y_mm=0., drill_mm=.3)]))
    attach_native_hole_spacing(base, native, {})
    reconcile_inspections(base)
    positive = next(r for r in base["items"] if r.get("capability_path") == path)
    checks.update(caf_geometry_instead_of_constraint=abs(positive["measured"]-.363536) < 1e-8,
        caf_partial_not_approval=positive["status"] == "info" and positive["coverage_state"] == "部分检查" and not base["releasable"])
    bad = analyze_design(dict(pth_to_pth_spacing=1.))
    native["objects"]["holes"][1]["x_mm"] = .5
    attach_native_hole_spacing(bad, native, {})
    negative = next(r for r in bad["items"] if r.get("capability_path") == path)
    checks["real_small_gap_retained"] = abs(negative["measured"]-.2) < 1e-8 and negative["status"] == "warn_limit"
    from src.domain.pcb_capability_evidence import capability_specs
    specs = capability_specs(load_capability())
    checks["no_rule_metadata_as_capabilities"] = path in specs and not any(p.startswith("inspection_rules/") for p in specs)
    result = dict(build_id=BUILD_ID, checks=checks, rule_sha256=capability_fingerprint(),
        scope="BOM身份/封装名复核与异网圆通孔CAF几何筛查；不证明器件库物理兼容、全板DRC或CAF可靠性认证")

    if bool(bom_path) != bool(native_snapshot):
        raise ValueError("真实复核需同时提供BOM和绑定当前BRD的原生快照")
    if bom_path:
        from src.application.smt_bom import inspect_bom, compare_bom
        from src.application.source_bundle import attach_bom
        sources = capture_sources([bom_path, native_snapshot])
        saved = json.loads(Path(native_snapshot).read_text(encoding="utf-8"))
        payload = saved.get("native_extraction") or saved
        sources += capture_sources([payload["source_brd"]])
        if content_sha256(payload["source_brd"]) != payload["source_brd_sha256"]:
            raise ValueError("原生快照与当前BRD哈希不一致")
        design = deepcopy(saved.get("analyzed_design") or {})
        design.update(_input_brd=payload["source_brd"], _brd_sha256=payload["source_brd_sha256"], _native_payload=payload)
        parsed = inspect_bom(bom_path)
        comparison = compare_bom(parsed, design)
        # Re-run the corrected rules, never reuse old warning/FAIL records.
        base = analyze_design(design, saved.get("board_type", "rigid"),
            saved.get("capability_level", "standard"), saved.get("factory", "hongban"))
        base.update(input_brd=payload["source_brd"], input_brd_sha256=payload["source_brd_sha256"], native_extraction=payload)
        attach_bom(base, bom_path, design, bom=parsed)
        attach_native_hole_spacing(base, payload, design)
        reconcile_inspections(base)
        finalize_verdict(base)
        caf = next((r for r in base["items"] if r.get("capability_path") == path), {})
        result["actual"] = dict(bom_total=comparison["total"], refdes_matched=comparison["refdes_matched"],
            package_name_findings=[r for r in comparison["findings"] if "多封装" in r["rule"]],
            explicit_conflicts=[r for r in comparison["findings"] if r["status"] == "fail"],
            caf=caf, caf_scan_coverage=base.get("native_caf_wall_scan", {}).get("coverage"),
            input_brd_sha256=payload["source_brd_sha256"],
            original_constraint_mm=design.get("pth_to_pth_spacing"),
            cached_native_replay=True, fresh_cad_extraction=False, releasable=False)
        checks["actual_no_package_name_failures"] = all(r["status"] != "fail" for r in result["actual"]["package_name_findings"])
        checks["actual_caf_not_constraint"] = caf.get("measurement_basis") == "round_hole_wall" or caf.get("design") is None
        verify_sources(sources)
        result.update(input_fingerprints=sources, source_unchanged=True)

    def report(folder):
        target = Path(folder) / "BOM_CAF_recheck.xlsx"
        if target.exists():
            raise FileExistsError("请使用新的复核报告目录，不覆盖历史报告")
        book = format_workbook(build_review_workbook("pcb", base, board_meta=dict(report_style="delivery_v3")))
        try:
            caf = next(r for r in base["items"] if r.get("capability_path") == path)
            sheet = book.create_sheet("CAF复核")
            sheet.append(["项目", "几何实测(mm)", "参考值(mm)", "状态", "来源", "范围与结论"])
            sheet.append([caf["item"], caf.get("measured"), caf.get("required"), caf["coverage_state"],
                caf.get("source_detail"), caf["message"]])
            sheet.column_dimensions["F"].width = 100
            book.save(target)
        finally:
            book.close()
        from openpyxl import load_workbook
        wb = load_workbook(target, read_only=True, data_only=True)
        try:
            text = "\n".join(str(v or "") for row in wb["CAF复核"].iter_rows(values_only=True) for v in row)
            checks["report_no_constraint_as_caf"] = "value=0.2032mm min" not in text
            checks["report_has_scoped_wall_measurement"] = "CAF几何参考" in text
        finally:
            wb.close()
        return str(target)

    if output_dir:
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        # Refuse an output inside or on top of the original inputs.
        for source in result.get("input_fingerprints", []):
            if Path(output_dir).resolve() == Path(source["path"]).resolve():
                raise ValueError("复核输出不能覆盖输入")
        result["recheck_report"] = report(output_dir)
    else:
        with TemporaryDirectory(prefix="eq-bom-caf-check-") as temp:
            report(temp)
    if bom_path:
        verify_sources(sources)
    result["valid"] = all(checks.values())
    return result
