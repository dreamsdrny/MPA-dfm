"""Source/frozen acceptance: basic BRD stackup and single-row silk issue family.

Optional saved analysis replay reads inputs only. It validates current BRD hash,
rechecks the layer mapping and re-exports the silk family; it does not rerun CAD
or assert that cached measurements are a new whole-board manufacturing scan.
"""
from copy import deepcopy
from pathlib import Path


def check_stackup_summary(*, output_dir, analysis_snapshot="", gerber_path=""):
    import json
    import re
    from src.application.version import BUILD_ID
    from src.domain.stackup_reference import basic_stackup, map_reference
    from src.domain.finding_identity import tag_finding
    from src.adapters.review_report import review_entries, build_review_workbook
    from src.excel_layout import format_workbook
    from src.infrastructure.snapshots import capture_sources, verify_sources
    from src.application.brd_stackup_reference import reference_from_result

    folder = Path(output_dir).resolve(); folder.mkdir(parents=True, exist_ok=True)
    report = folder / "Stackup_Silk_recheck.xlsx"
    if report.exists():
        raise FileExistsError("使用新的复核目录，不覆盖历史报告")
    stack = [dict(index=i, name="TOP" if i == 1 else "BOTTOM" if i == 6 else f"L{i:02}_GND",
        copper_um=42.926 if i in (1, 6) else 35.0012, source="SYNTHETIC BRD design stack-up") for i in range(1, 7)]
    films = [dict(name=r["name"], role="copper_top" if r["index"] == 1 else "copper_bottom" if r["index"] == 6 else
        f"copper_L{r['index']}", copper_index=r["index"]) for r in stack]
    reference = dict(layer_count=6, stackup=stack)
    checks = dict(simple_brd_stackup=basic_stackup(reference)["status"] == "consistent",
        obvious_mismatch_retained=basic_stackup(dict(layer_count=8, stackup=stack))["status"] == "conflict",
        layer_mapping_without_xy=map_reference(reference, dict(films=films))["status"] == "reference",
        incomplete_layers_not_guessed=map_reference(reference, dict(films=films[:-1]))["status"] == "partial")
    points = [tag_finding(dict(field="gerber_silk_mask", item="Gerber 丝印到阻焊开窗", layer=side,
        required=limit, measured=.02, status=status, unit="mm", source=owner+".art", source_id=owner,
        coordinate_frame_id=owner, x_mm=float(i), y_mm=1., object_id=str(i)))
        for i, (owner, side, limit, status) in enumerate((("A", "silkscreen_top", .15, "fail"),
            ("B", "silkscreen_bottom", .1, "warn_limit"), ("B", "silkscreen_top", .15, "fail")))]
    issues = [dict(rule=p["item"], field=p["field"], required=p["required"], unit="mm", status=p["status"],
        severity="高", code=str(i), source_id=p["source_id"], coordinate_frame_id=p["coordinate_frame_id"],
        member_ids=[p["finding_id"]], layer=p["layer"], picture=False, description="Synthetic silk gap") for i, p in enumerate(points)]
    pcb = dict(verdict="需复核", items=[], issues=issues, problem_locations=points, input_brd="synthetic.brd",
        analyzed_design=reference, brd_stackup_assessment=basic_stackup(reference))
    before = deepcopy(pcb)
    entries = review_entries(pcb)
    checks.update(single_family_across_sources=len(entries) == 1,
        every_member_preserved=len(entries[0]["members"]) == 3,
        different_limits_preserved={m["required"] for m in entries[0]["members"]} == {.1, .15},
        coordinate_owners_preserved={m["coordinate_frame_id"] for m in entries[0]["members"]} == {"A", "B"},
        analysis_not_mutated=before == pcb)
    output = dict(build_id=BUILD_ID, checks=checks, scope="层数/层序基础检查与报告分类汇总；非复杂SI/压合分析，不证明制造放行")
    sources = []
    if bool(analysis_snapshot) != bool(gerber_path):
        raise ValueError("客户复核需同时提供已存分析快照与所选Gerber")
    if analysis_snapshot:
        sources = capture_sources([analysis_snapshot, gerber_path])
        saved = json.loads(Path(analysis_snapshot).read_text(encoding="utf-8"))
        reference = reference_from_result(saved)
        if not reference or reference.get("status") == "conflict":
            raise ValueError("未取得与当前BRD绑定的有效stack-up")
        sources += reference["sources"]
        from src.adapters.gerber_input import staged_gerbers
        from src.adapters.gerber_export import gerber_files
        from src.adapters.gerber_analysis import identify_layer
        films = []
        with staged_gerbers(gerber_path) as staged:
            for path in gerber_files(staged):
                with path.open(encoding="ascii", errors="replace") as handle:
                    header = handle.read(20000)
                role = identify_layer(path, header)
                if role.startswith("copper"):
                    number = re.search(r"%TF\.FileFunction,Copper,L(\d+),", header, re.I)
                    films.append(dict(name=path.name, role=role, copper_index=int(number[1]) if number else None))
        mapping = map_reference(reference, dict(films=films))
        wanted = {"gerber_silk_mask", "silkscreen_to_mask"}
        points = [deepcopy(p) for p in saved.get("problem_locations", []) if p.get("field") in wanted]
        issues = [deepcopy(p) for p in saved.get("issues", []) if p.get("field") in wanted]
        if not points or not issues:
            raise ValueError("客户快照缺丝印到开窗原始位置/问题，不伪造复核数据")
        pcb = {k: deepcopy(saved[k]) for k in ("geometry_sources", "report_geometry_sources", "native_extraction") if k in saved}
        pcb.update(verdict="需复核", items=[], issues=issues, problem_locations=points,
            input_brd=reference["source"], analyzed_design=dict(layer_count=reference["layer_count"], stackup=reference["stackup"]),
            brd_stackup_assessment=basic_stackup(dict(layer_count=reference["layer_count"], stackup=reference["stackup"])))
        entries = review_entries(pcb)
        members = [m for e in entries for m in e["members"]]
        checks.update(actual_layer_table=reference["layer_count"] == len(reference["stackup"]),
            actual_layer_mapping=mapping["status"] == "reference",
            actual_single_summary=len(entries) == 1,
            actual_all_records_preserved=len(members) == len(points) and
                {m.get("finding_id") for m in members} == {p.get("finding_id") for p in points})
        output["actual"] = dict(layer_count=reference["layer_count"], stackup=reference["stackup"], mapping=mapping,
            original_issue_groups=len(issues), summary_groups=len(entries), original_positions=len(points), detail_positions=len(members),
            layers=sorted({p.get("layer", "") for p in points}), sources=sorted({p.get("source_id", "") for p in points}),
            cached_measurement_replay=True, fresh_cad_extraction=False, releasable=False)
        verify_sources(sources)
    book = format_workbook(build_review_workbook("pcb", pcb, board_meta=dict(report_style="delivery_v3")))
    try:
        checks["summary_one_row"] = book["Issue summary"].max_row == 2 and "Issue2" not in book
        text = "\n".join(str(c.value or "") for row in book["Issue1"] for c in row)
        checks["detail_has_layers_and_positions"] = all(layer in text for layer in {p["layer"] for p in points})
        checks["brd_stackup_sheet"] = "BRD层数与Stack-up" in book
        book.save(report)
    finally:
        book.close()
    from openpyxl import load_workbook
    loaded = load_workbook(report, read_only=True)
    checks["xlsx_roundtrip"] = loaded["Issue summary"].max_row == 2 and "Issue1" in loaded
    loaded.close()
    verify_sources(sources)
    output.update(valid=all(checks.values()), recheck_report=str(report), source_unchanged=True, input_fingerprints=sources)
    return output
