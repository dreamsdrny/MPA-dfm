"""与图形界面（GUI）无关的报告 ：支持 PCB、SMT 或两者合并的 DFM 工作簿。
“快照字典”（Snapshot dictionaries）作为未来 WPF/PySide 前端与后端之间的边界。
报告生成过程分阶段进行；若发生错误，绝不会留下未写完整的 XLSX 文件。
"""
import json
from copy import deepcopy
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfileobj as _copy_report_bytes

from openpyxl.styles import Alignment, Font, PatternFill

from src.dfm_report import build_dfm_workbook, generate_dfm_text
from src.smt_engine import STATUSES, append_smt_sheets, export_smt_report
from src.pcb_locations import LOCATION_HEADERS, location_values
from src.excel_layout import format_workbook
from src.csv_safety import SafeCSVWriter


from src.domain.combined_verdict import _pcb_verdict_code, combined_verdict  # noqa: F401 legacy exports


REPORT_LABELS = {"dfm": "DFM综合报告", "pcb": "PCB报告", "smt": "SMT报告"}
REPORT_FORMATS = {".xlsx": "Excel 工作簿", ".html": "HTML 网页报告", ".csv": "CSV 表格 (UTF-8)",
                  ".txt": "文本报告", ".json": "JSON 分析快照"}


def default_report_name(brd_path, kind, ext=".xlsx"):
    """报告文件名自动跟随 BRD 文件名: <板名>_<报告类型>.<扩展名>。

    返回 (默认文件名, 默认目录)；未导入 BRD 时退回通用名。
    保存对话框仍允许用户改名/换目录，覆盖确认由对话框负责。
    """
    label = REPORT_LABELS[kind]
    if brd_path:
        source = Path(brd_path)
        return f"{source.stem}_{label}{ext}", str(source.parent)
    return f"{label}{ext}", ""


def _table(ws, columns, rows):
    ws.append(columns)
    for row in rows:
        ws.append(row)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="24486A")
    for column in ws.columns:
        ws.column_dimensions[column[0].column_letter].width = 26
    for row in ws:
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if isinstance(cell.value, str):
                cell.data_type = "s"


def build_combined_workbook(pcb, smt, board_meta=None, *, exclude_sheets=None):
    if not pcb or not smt:
        raise ValueError("DFM 综合报告需要本次 PCB 和 SMT 两份分析结果")
    for field in ("input_brd",):
        if pcb.get(field) and smt.get(field) and os.path.normcase(os.path.abspath(pcb[field])) != os.path.normcase(os.path.abspath(smt[field])):
            raise ValueError("PCB 与 SMT 结果来自不同 BRD，不能合并")
    board_meta = board_meta or {}
    wb = build_dfm_workbook(pcb, board_meta, pictures=False, exclude_sheets=exclude_sheets)
    pcb_groups = wb._report_issue_groups
    old_names = {ws.title: "PCB_" + ws.title for ws in wb}
    for ws in wb:
        ws.title = old_names[ws.title]
        for row in ws:
            for cell in row:
                if cell.hyperlink and cell.hyperlink.target:
                    for old, new in old_names.items():
                        if cell.hyperlink.target == f"#'{old}'!A1":
                            cell.hyperlink.target = f"#'{new}'!A1"
                            break
    append_smt_sheets(wb, smt, prefix="SMT_", pictures=False)
    # Preserve legacy detail-sheet links while keeping one global image owner.
    for name in ("PCB_Issue summary", "SMT_Issue summary"):
        if name in wb.sheetnames: wb.remove(wb[name])
    overview = wb.create_sheet("DFM总览", 0)
    _table(overview, ["项目", "内容"], [
        ["报告", "PCB + SMT 综合 DFM 报告"],
        ["板名", board_meta.get("board_name", "")],
        ["BRD来源", board_meta.get("brd_path", "")],
        ["生成时间", datetime.now().isoformat(timespec="seconds")],
        ["PCB分析时间", pcb.get("analyzed_at", "")],
        ["SMT分析时间", smt.get("analyzed_at", "")],
        ["综合结论", combined_verdict(pcb, smt)],
        ["PCB厂", pcb.get("factory_label", "")],
        ["PCB等级", pcb.get("capability_label", "")],
        ["PCB规则文件", pcb.get("rule_source", "")],
        ["PCB规则版本", pcb.get("rule_revision", "")],
        ["PCB规则SHA-256", pcb.get("rule_sha256", "")],
        ["PCB结论", pcb.get("verdict", "")],
        ["PCB判定依据", "；".join(pcb.get("verdict_reasons") or []) or "无不符合项/缺数据"],
        ["PCB输入覆盖率", pcb.get("coverage", {}).get("ratio", 0)],
        ["Gerber目录", pcb.get("gerber_folder", "")],
        ["几何补充资料", pcb.get("geometry_data_source", "")],
        ["SMT厂", smt["meta"]["factory"]],
        ["SMT产线/工艺", smt["profile_label"]],
        ["SMT配置版本", smt["meta"]["revision"]],
        ["SMT配置文件", smt["config_path"]],
        ["SMT结论", smt["verdict"]],
        ["SMT判定覆盖率", smt["coverage"]],
        ["结论口径", "综合结果基于当前输入快照；不以通过项平均抵消失败或缺失数据。"],
        ["工艺管控口径", smt["conclusion_note"]],
    ])
    overview.column_dimensions["B"].width = 100
    if pcb.get("report_filter_note") or smt.get("report_filter_note"):
        overview.append(["报告筛选说明", pcb.get("report_filter_note", "") + "；" + smt.get("report_filter_note", "")])
    rows = []
    for it in pcb_groups:
        rows.append(["PCB", it.get("code"), it.get("rule"), it.get("severity"),
                     it.get("status"), it.get("measured"), it.get("required"), it.get("unit"),
                     it.get("description"), it.get("suggestion"), it.get("note")])
    for it in smt["items"]:
        if it["status"] not in ("pass", "not_applicable"):
            rows.append(["SMT", it["id"], it["label"], it["severity"], STATUSES[it["status"]],
                         it["actual"], it["requirement"], it["unit"], it["reason"],
                         it["advice"], it["source"] or "未提供"])
    for finding in smt.get("bom_findings", []):
        rows.append(["SMT/BOM", "", finding["rule"], finding["severity"], STATUSES[finding["status"]],
                     finding.get("refdes"), "精确位号/封装/面别/DNP", "", finding["reason"], "核对BOM与当前BRD器件", finding["source"]])
    for finding in smt.get("assembly_findings",[]):
        rows.append(["SMT/装配",finding.get("id"),finding["label"],finding["severity"],STATUSES[finding["status"]],
            finding.get("actual"),finding.get("requirement"),finding.get("unit"),finding["reason"],finding.get("advice"),finding["source"]])
    _table(wb.create_sheet("DFM待办汇总", 1),
            ["范围", "编号", "项目", "优先级", "状态", "输入值", "要求", "单位",
             "说明", "改善建议", "来源/备注"], rows)
    from src.adapters.issue_pictures import add_issue_summary, pcb_entries, smt_entries
    from src.domain.report_content import normalize_content
    content=normalize_content(board_meta.get("report_content"))
    entries = pcb_entries(pcb, pcb_groups)
    for index, entry in enumerate(entries, 1):
        detail = f"PCB_Issue{index}"
        if detail in wb.sheetnames:
            entry["detail_sheet"] = detail
    if content["issue_summary"]:
        add_issue_summary(wb, entries + smt_entries(smt), pcb, smt)
        for index, entry in enumerate(entries, 1):
            if entry.get("detail_sheet"):
                page = wb[entry["detail_sheet"]]
                page.cell(7,3, "代表图片见全局 Issue summary；每组只保留一张图")
                page.cell(7,3).hyperlink = f"#'Issue summary'!D{index+1}"
            elif "PCB_能力库覆盖" in wb.sheetnames:
                # 没有独立明细页的提示型问题，回到能力库覆盖查看状态与所需资料。
                wb["Issue summary"].cell(index + 1, 3).hyperlink = "#'PCB_能力库覆盖'!A1"
    # PCB_逐项能力 已由 build_dfm_workbook 生成；这里不再重复创建，
    # 否则 openpyxl 会追加 PCB_逐项能力1 的同名空壳页，也绕过用户的 Sheet 选择。
    # All imported strings are literal data, also in the reused PCB worksheets.
    for ws in wb:
        for row in ws:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
    wb.active = 0
    return wb


def _verify_report_sources(pcb, smt):
    if smt and smt.get("linked_source_fingerprints"):
        from src.infrastructure.snapshots import verify_sources
        verify_sources(smt["linked_source_fingerprints"])
    if pcb and pcb.get("manufacturing_export"):
        from src.manufacturing_export import verify_export_manifest
        verify_export_manifest(pcb["manufacturing_export"])
    if pcb:
        from src.services.pcb_analysis import verify_analysis_sources
        verify_analysis_sources(pcb)
    if smt:
        from src.smt_engine import verify_profile_sources
        verify_profile_sources(smt)
        if smt.get("object_evidence_path"):
            from src.smt_geometry import verify_evidence_fingerprints
            verify_evidence_fingerprints(smt.get("evidence_fingerprints"))
    if pcb and pcb.get("odb_object_result"):
        from src.design_inputs.coordination import source_fingerprint
        from src.pcb_geometry_data import file_sha256
        objects = pcb["odb_object_result"]
        if source_fingerprint(objects["input"]["path"]) != objects["input"]:
            raise ValueError("ODB++ 原始资料已变化，请重新分析，不导出过期对象结果")
        if file_sha256(objects["rule_file"]) != objects["rule_sha256"]:
            raise ValueError("对象规则 YAML 已变化，请重新分析")
    if smt and smt.get("input_brd_sha256"):
        from src.brd_input import content_sha256
        if content_sha256(smt["input_brd"]) != smt["input_brd_sha256"]:
            raise ValueError("SMT 对应的 BRD 已变化，请重新分析")


def export_report(kind, path, pcb=None, smt=None, board_meta=None):
    if kind not in ("dfm", "pcb", "smt"):
        raise ValueError(f"未知报告类型: {kind}")
    if kind in ("dfm", "pcb") and not pcb:
        raise ValueError("请先完成 PCB 分析")
    if kind in ("dfm", "smt") and not smt:
        raise ValueError("请先完成 SMT 分析")
    # A standalone report must neither validate nor label the unselected result.
    # Both snapshots can be present when the user selects only SMT/PCB in Qt.
    if kind=="pcb":smt=None
    if kind=="smt":pcb=None
    _verify_report_sources(pcb, smt)
    target = Path(path).resolve()
    ext = target.suffix.lower()
    if ext not in REPORT_FORMATS:
        raise ValueError("请选择支持的报告格式：" + "、".join(REPORT_FORMATS))
    if kind == "dfm":
        _validate_brd(pcb, smt)
        if (pcb.get("overall_run_id") or smt.get("overall_run_id")) and pcb.get("overall_run_id") != smt.get("overall_run_id"):
            raise ValueError("PCB 与 SMT 不属于同一轮整体分析，请重新执行整体分析后合并报告")
        pcb_hash = pcb.get("input_brd_sha256")
        smt_hash = smt.get("input_brd_sha256")
        if pcb_hash and smt_hash and pcb_hash != smt_hash:
            raise ValueError("PCB 与 SMT 结果来自不同版本的 BRD，不能合并")
    board_meta = board_meta or {}
    report_layout=board_meta.get("report_layout","engineering")
    if report_layout not in ("pin","concise","detailed","engineering"):raise ValueError("未知报告布局")
    # CSV/JSON/TXT are complete data snapshots: the content selection (including
    # hiding low-priority findings) is a presentation option for Excel/HTML only.
    # Filtering before the format branch silently contradicted that contract.
    from src.domain.report_sheets import excluded_sheets
    excluded = excluded_sheets(board_meta.get("report_sheets")) if kind in ("pcb", "dfm") else None
    # One selection produces one file, never implicit TXT/JSON sidecars.
    destinations = [target]
    protected = {Path(value).resolve() for value in (board_meta.get("brd_path"),
                 (pcb or {}).get("input_brd"), (smt or {}).get("input_brd")) if value}
    protected.update(Path(source["path"]).resolve() for source in (smt or {}).get("profile_sources", [])
                      if source.get("path"))
    protected.update(Path(source["path"]).resolve() for source in (smt or {}).get("linked_source_fingerprints", [])
                     if source.get("path"))
    protected.update(Path(source["path"]).resolve() for source in
                     ((smt or {}).get("evidence_fingerprints") or {}).get("files", [])
                     if source.get("path"))
    protected.update(Path(source["path"]).resolve() for source in (pcb or {}).get("input_fingerprints", [])
                     if source.get("path") and not source.get("missing"))
    protected.update(Path(source["path"]).resolve() for source in (pcb or {}).get("analysis_fingerprints", [])
                     if source.get("path"))
    if any(dest in protected or any(source.is_dir() and dest.is_relative_to(source) for source in protected)
           for dest in destinations):
        raise ValueError("报告输出不能覆盖源 BRD 或制造/补充资料，请选择独立目录")
    conflicts = [str(dest) for dest in destinations if dest.exists()]
    if conflicts:
        raise FileExistsError("报告或附属文件已存在，未覆盖；请选新文件名或空目录：" + "、".join(conflicts))
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".dfm-report-", dir=target.parent) as tmp:
        payload = dict(report_type=REPORT_LABELS[kind], board=board_meta,
                       verdict=combined_verdict(pcb, smt) if kind == "dfm" else (pcb or smt).get("verdict"),
                       pcb=pcb if kind != "smt" else None, smt=smt if kind != "pcb" else None)
        staged = Path(tmp) / ("report" + ext)
        if ext == ".csv":
            _write_csv(staged, kind, pcb, smt, board_meta)
        elif ext == ".json":
            staged.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        else:
            workbook = Path(tmp) / "report.xlsx"
            report_pcb, report_smt = pcb, smt
            # delivery_v3 owns filtering and its hidden/gap counters. Filtering
            # here first would erase the evidence needed by the slim Main.
            delivery_review=(board_meta.get("report_style")=="delivery_v3" and report_layout in ("concise","detailed")) or report_layout=="pin"
            if ext in (".xlsx", ".html") and board_meta.get("hide_low_priority") and not delivery_review:
                report_pcb, report_smt = filter_report_priority(
                    pcb, smt, board_meta.get("report_keep_low_priority"))
            if report_layout in ("pin","concise","detailed"):
                from src.adapters.review_report import build_review_workbook
                book=build_review_workbook(kind,report_pcb,report_smt,board_meta)
                from src.adapters.pcb_joint_report import append_joint_sheets
                if report_layout!="pin":append_joint_sheets(book, report_pcb)
                try:format_workbook(book).save(workbook)
                finally:book.close()
            elif kind == "smt":
                export_smt_report(report_smt, workbook)
                from openpyxl import load_workbook
                loaded = load_workbook(workbook)
                format_workbook(loaded).save(workbook)
                loaded.close()
            elif kind == "pcb":
                from src.adapters.pcb_joint_report import append_joint_sheets
                format_workbook(append_joint_sheets(build_dfm_workbook(report_pcb, board_meta, exclude_sheets=excluded),report_pcb)).save(workbook)
            else:
                format_workbook(build_combined_workbook(report_pcb, report_smt, board_meta, exclude_sheets=excluded)).save(workbook)
            if ext == ".xlsx":
                staged = workbook
            elif ext == ".txt":
                _write_text_report(kind, staged, tmp, pcb, smt, board_meta, workbook)
            else:
                _write_document_from_workbook(workbook, staged, ext)
        conflicts = [str(dest) for dest in destinations if dest.exists()]
        if conflicts:
            raise FileExistsError("报告或附属文件已存在，未覆盖；请选新文件名或空目录：" + "、".join(conflicts))
        _verify_report_sources(pcb, smt)
        # Use exclusive creation rather than check-then-os.replace: another
        # process can create a target after the conflict check. Keep inode
        # identity for rollback so an unrelated replacement is never removed.
        from src.infrastructure.publication import publish_files
        outputs = publish_files([(staged.with_suffix(ext), target)], copier=_copy_report_bytes)
    return outputs


def _write_text_report(kind, path, folder, pcb, smt, board_meta, workbook):
    """TXT 只输出一份文本；PCB/DFM 保留既有叙述，SMT 由工作表完整导出。"""
    if kind == "pcb":
        generate_dfm_text(pcb, str(path), board_meta)
        return
    if kind == "smt":
        _write_document_from_workbook(workbook, path, ".txt")
        return
    pcb_text = Path(folder) / "pcb.txt"
    generate_dfm_text(pcb, str(pcb_text), board_meta)
    text = ["DFM 综合报告（PCB + SMT）", f"综合结论：{combined_verdict(pcb, smt)}",
            "\n=== PCB 制造能力分析 ===", pcb_text.read_text(encoding="utf-8"),
            "\n=== SMT 工艺能力分析 ===",
            f"厂商：{smt['meta']['factory']} / {smt['profile_label']}",
            f"版本：{smt['meta']['revision']} / {smt['config_path']}",
            f"结论：{smt['verdict']}；覆盖率：{smt['coverage']:.0%}", smt["conclusion_note"]]
    for it in smt["items"]:
        text.append(f"[{STATUSES[it['status']]}] {it['id']} {it['label']}："
                    f"{it['actual']} {it['unit']} / 能力 {it['requirement']}；"
                    f"来源：{it['source'] or '未提供'}；{it['reason']}；建议：{it['advice']}")
    for it in smt.get("object_findings", []):
        text.append(f"[对象 {STATUSES.get(it.get('status'), it.get('status'))}] {it.get('id', '')} "
                    f"{it.get('refdes', '')}/{it.get('other_refdes', '')} {it.get('side', '')} "
                    f"X={it.get('x_mm', '')} Y={it.get('y_mm', '')} "
                    f"实测={it.get('actual', '')} 阈值={it.get('applied_limit', it.get('requirement', ''))}；"
                    f"{it.get('reason', '')}；来源：{it.get('source', '')}")
    for it in smt.get("bom_findings", []):
        text.append(f"[BOM {STATUSES.get(it.get('status'), it.get('status'))}] {it.get('refdes','')} {it.get('rule','')}：{it.get('reason','')}；来源：{it.get('source','')}")
    for it in smt.get("assembly_findings", []):
        text.append(f"[装配 {STATUSES.get(it.get('status'))}] {it.get('label')} {it.get('refdes','')} X={it.get('x_mm')} Y={it.get('y_mm')}：{it['reason']}；来源：{it['source']}")
    path.write_text("\n".join(text), encoding="utf-8")


def _write_document_from_workbook(workbook_path, path, ext):
    """Complete worksheet values; HTML images embedded so there are no sidecar folders."""
    import base64
    from html import escape
    from openpyxl import load_workbook
    wb = load_workbook(workbook_path)
    parts = ["<!doctype html><html lang='zh'><meta charset='utf-8'><title>EVAN DFM 分析报告</title>"
             "<style>body{font:14px Arial,sans-serif;margin:32px;color:#243449}table{border-collapse:collapse;width:100%;margin-bottom:28px}"
             "td,th{border:1px solid #dbe3ed;padding:8px;white-space:pre-wrap;vertical-align:top}th{background:#17334d;color:white}"
             "h1,h2{color:#17334d}img{max-width:100%;height:auto;display:block}.sheet{overflow-x:auto;margin-bottom:28px}"
             "table{table-layout:auto}th{min-width:65px}td{min-width:65px}td.picture{min-width:540px}td.thumbnail{min-width:220px}"
             "</style><h1>EVAN · DFM 分析报告</h1>"] if ext == ".html" else []
    try:
        for sheet_index,ws in enumerate(wb):
            if ext == ".html":
                parts.append(f"<h2 id='sheet-{sheet_index}'>" + escape(ws.title) + "</h2><div class='sheet'><table>")
                images={}
                for image in ws._images:
                    anchor=image.anchor._from
                    images.setdefault((anchor.row+1,anchor.col+1),[]).append(image)
                for index, row in enumerate(ws.iter_rows(),1):
                    tag = "th" if index == 1 else "td"
                    cells=[]
                    for cell in row:
                        from openpyxl.cell.cell import MergedCell
                        if isinstance(cell,MergedCell):continue
                        merged=next((r for r in ws.merged_cells.ranges if r.min_row==cell.row and r.min_col==cell.column),None)
                        spans=(f" colspan='{merged.max_col-merged.min_col+1}' rowspan='{merged.max_row-merged.min_row+1}'" if merged else "")
                        value=escape(str(cell.value) if cell.value is not None else "")
                        if cell.hyperlink and cell.hyperlink.target:
                            import re
                            target=re.fullmatch(r"#'([^']+)'![A-Z]+\d+",cell.hyperlink.target)
                            if target and target[1] in wb.sheetnames:value=f"<a href='#sheet-{wb.sheetnames.index(target[1])}'>{value}</a>"
                        anchored=images.get((cell.row,cell.column),[])
                        image_width=0
                        for image in anchored:
                            data=base64.b64encode(image._data()).decode("ascii")
                            image_width=getattr(getattr(image.anchor,"ext",None),"cx",image.width*9525)/9525
                            value+=f"<img alt='{escape(ws.title)} R{cell.row}C{cell.column}' style='width:{image_width:g}px;max-width:100%' src='data:image/{image.format};base64,{data}'>"
                        cells.append(f"<{tag}{spans}"+((" class='thumbnail'" if image_width<400 else " class='picture'") if anchored else "")+f">{value}</{tag}>")
                    parts.append("<tr>"+"".join(cells)+"</tr>")
                parts.append("</table></div>")
            else:
                parts.append("\n=== " + ws.title + " ===")
                parts.extend("\t".join(str(v) if v is not None else "" for v in row) for row in ws.values)
        if ext == ".html": parts.append("</html>")
        path.write_text("\n".join(parts), encoding="utf-8")
    finally:
        wb.close()


def filter_report_priority(pcb, smt, keep=None):
    """Presentation filter only: verdict, coverage and underlying counts remain unchanged.

    ``keep`` carries the individually selected low-priority finding keys (see
    :mod:`src.domain.report_priority`); those findings stay in the report even
    when the bulk low-priority switch is off.  Coordinates follow their kept
    issue through ``member_ids`` so the detail pages never show a location whose
    issue was hidden (or hide a location whose issue was explicitly kept).
    """
    from src.domain.finding_identity import tag_finding
    from src.domain.pcb_issues import group_issues
    from src.domain.report_priority import is_low_priority, keep_keys, report_keep_key
    keep = keep_keys(keep)
    pcb, smt = deepcopy(pcb), deepcopy(smt)
    if pcb:
        issues = pcb.get("issues", [])
        retained, hidden, kept_low = [], [], []
        for issue in issues:
            if is_low_priority(issue):
                if report_keep_key(issue) in keep:
                    retained.append(issue)
                    kept_low.append(issue)
                else:
                    hidden.append(issue)
            else:
                retained.append(issue)
        kept_ids = {finding for group in group_issues(kept_low, pcb.get("problem_locations", []))
                    for finding in group.get("member_ids") or []}
        hidden_rules = {i.get("rule") for i in hidden}
        retained_rules = {i.get("rule") for i in retained if not is_low_priority(i)}
        locations = []
        for row in pcb.get("problem_locations", []):
            if is_low_priority(row):
                if tag_finding(dict(row))["finding_id"] in kept_ids:
                    locations.append(row)
                continue
            if row.get("item") not in hidden_rules or row.get("item") in retained_rules:
                locations.append(row)
        pcb["issues"] = retained
        pcb["problem_locations"] = locations
        pcb["items"] = [i for i in pcb.get("items", []) if i.get("status") != "info" and
                        not is_low_priority(i) and (i.get("item") not in hidden_rules or i.get("item") in retained_rules)]
        note = f"报告隐藏低优先级 {len(hidden)} 条问题"
        if kept_low:
            note += f"；单独保留 {len(kept_low)} 条"
        pcb["report_filter_note"] = note + "；原始分析结论/错误计数不变"
        summary = dict(pcb.get("issue_summary", {}))
        summary["低"] = len(kept_low)
        summary["总计"] = len(retained)
        pcb["issue_summary"] = summary
    if smt:
        smt["items"] = [i for i in smt.get("items", []) if
                        not is_low_priority(i) or report_keep_key(i) in keep]
        smt["report_filter_note"] = ("已隐藏低优先级项目并保留所选项目；结论/覆盖率仍引用完整分析"
                                     if keep else "已隐藏低优先级项目；结论/覆盖率仍引用完整分析")
    return pcb, smt


def _validate_brd(pcb, smt):
    if pcb.get("input_brd") and smt.get("input_brd") and os.path.normcase(
            os.path.abspath(pcb["input_brd"])) != os.path.normcase(os.path.abspath(smt["input_brd"])):
        raise ValueError("PCB 与 SMT 结果来自不同 BRD，不能合并")


def _write_csv(path, kind, pcb, smt, board_meta):
    """One rectangular UTF-8-BOM table, including every check and every problem point."""
    headers = ["记录类型", "范围", "板名", "BRD来源", "厂商", "等级/产线", "分析时间"] + LOCATION_HEADERS
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = SafeCSVWriter(handle)
        writer.writerow(headers)

        def write(record_type, scope, result, row):
            meta = [record_type, scope, board_meta.get("board_name", ""), result.get("input_brd", ""),
                    result.get("factory_label", "") if scope == "PCB" else result.get("meta", {}).get("factory", ""),
                    result.get("capability_label", "") if scope == "PCB" else result.get("profile_label", ""),
                    result.get("analyzed_at", "")]
            writer.writerow(meta + location_values(row))

        if kind in ("pcb", "dfm"):
            write("分析结论", "PCB", pcb, dict(status=pcb.get("verdict", ""),
                  note=f"覆盖率 {pcb.get('coverage', {}).get('ratio', 0):.0%}；可放行 {bool(pcb.get('releasable'))}；"
                       f"判定依据：{'；'.join(pcb.get('verdict_reasons') or []) or '无不符合项/缺数据'}"))
            write("PCB规则", "PCB", pcb, dict(source=pcb.get("rule_source", ""),
                  note=f"版本：{pcb.get('rule_revision', '未提供')}；SHA-256：{pcb.get('rule_sha256', '')}"))
            if pcb.get("manufacturing_export"):
                for stage_kind, stage in pcb["manufacturing_export"]["stages"].items():
                    write("原生导出与校验", "PCB", pcb, dict(item=stage_kind, status=stage["status"],
                          source=pcb["manufacturing_export"]["manifest_path"],
                          note=f"产物 {len(stage['files'])}；源SHA256 {stage['source_brd_sha256']}；"
                               + (stage.get("error") or stage.get("note", ""))))
            for item in pcb.get("items", []):
                write("能力比对", "PCB", pcb, dict(item=item.get("item"), field=item.get("field"),
                      status=item.get("status"), measured=item.get("design"), capability=item.get("capability"),
                      unit=item.get("unit"), source=item.get("source"),
                      note=item.get("message", "") + (f"；证据出处：{item['source_detail']}"
                                                      if item.get("source_detail") else "")))
            for row in pcb.get("problem_locations", []):
                write("问题坐标", "PCB", pcb, row)
            for name,rows in (("制造BOM核对",pcb.get("manufacturing_bom_analysis",{}).get("rows",[])),("器件坐标核对",pcb.get("placement_comparison",[])),("IPC端子核对",pcb.get("ipc_terminal_comparison",[]))):
                for row in rows:write(name,"PCB",pcb,dict(row,item=name,note="；".join(row.get("issues",[])+row.get("verification_notes",[])) or row.get("note","")))
            for row in pcb.get("hole_measurements", []):
                write("孔工艺实测", "PCB", pcb, dict(row, note=row.get("note", "")+"；规则来源："+row.get("rule_source", "")))
            for row in pcb.get("manufacturing_measurements", []):
                write("制造检查实测", "PCB", pcb, dict(row, item=row.get("item"), note=row.get("note", "")+"；规则路径："+row.get("capability_path", "")))
            for row in pcb.get("workflow_stages", []):
                write("BRD七阶段流程", "PCB", pcb, dict(item=row["label"], field=row["key"], status=row["status"], note=row["note"]))
            for row in pcb.get("export_consistency", {}).get("checks", []):
                write("同源导出一致性", "PCB", pcb, dict(row, item=row["check_key"], layer=row["scope"]))
            for row in pcb.get("bom_findings", []):
                write("BOM核对问题", "PCB", pcb, dict(item=row.get("rule"), status=row.get("status"),
                    source=row.get("source"), refdes=row.get("refdes"), note=row.get("reason", "")))
            for row in (pcb.get("bom_analysis") or {}).get("rows", []):
                write("BOM/BRD器件身份", "PCB", pcb, dict(row,item=row.get("refdes"), status=row.get("status"),
                    note="分类："+row.get("object_role", "component")+"；"+(row.get("note") or "；".join(row.get("issues", [])+row.get("verification_notes",[]))),
                    source=(pcb.get("bom_analysis") or {}).get("path", "")))
            for row in (pcb.get("bom_analysis") or {}).get("quantity_checks", []):
                write("BOM数量与展开位号", "PCB", pcb, dict(item=row["refdes_text"], status=row["status"],
                    measured=row["expanded_count"], capability=row["declared"], unit="count", note="BOM原始行："+str(row["source_row"])))
            for row in pcb.get("component_coordinates", []):
                write("器件坐标", "PCB", pcb, row)
            write("坐标说明", "PCB", pcb, dict(note=pcb.get("coordinate_note", "未提供对象级坐标来源")))
            if pcb.get("report_filter_note"):
                write("报告筛选", "PCB", pcb, dict(note=pcb["report_filter_note"]))
            for error in pcb.get("gerber_errors", []):
                write("Gerber缺失/解析", "PCB", pcb, dict(note=error))
            for row in pcb.get("geometry_coverage", []):
                write("几何覆盖与缺数据", "PCB", pcb, dict(item=row.get("rule"), layer=row.get("layer"),
                      status=row.get("status"), source=pcb.get("geometry_data_source", ""),
                      note=row.get("note", "") + "；需补充：" + row.get("required_data", "")))
            # CSV/TXT 也要能回答“哪些能力项没判”，不再只给一个总数
            for row in (pcb.get("capability_coverage") or {}).get("ledger") or []:
                write("能力库覆盖", "PCB", pcb, dict(item=row.get("item"), field=row.get("path"),
                      status=row.get("state"), measured=row.get("design"), capability=row.get("capability"),
                      source=row.get("source"),
                      note=("需要 " + row["need"]) if row.get("need") else "本轮检查已取得证据"))
        if kind in ("smt", "dfm"):
            write("分析结论", "SMT", smt, dict(status=smt.get("verdict", ""),
                  note=smt.get("conclusion_note", "")))
            if smt.get("report_filter_note"):
                write("报告筛选", "SMT", smt, dict(note=smt["report_filter_note"]))
            for item in smt.get("items", []):
                write("能力比对", "SMT", smt, dict(item=item.get("label"), field=item.get("field", item.get("id")),
                      status=STATUSES.get(item.get("status"), item.get("status")), measured=item.get("actual"),
                      capability=item.get("requirement"), unit=item.get("unit"), source=item.get("source"),
                       note=(item.get("reason", "") + "；" + item.get("advice", ""))))
            for item in smt.get("object_findings", []):
                write("对象问题", "SMT", smt, dict(item=item.get("label"), field=item.get("field", item.get("id")),
                      status=STATUSES.get(item.get("status"), item.get("status")), measured=item.get("actual"),
                      capability=item.get("applied_limit", item.get("requirement")), unit=item.get("unit"),
                      x_mm=item.get("x_mm"), y_mm=item.get("y_mm"), layer=item.get("side"),
                      refdes=item.get("refdes"), source=item.get("source"),
                       note=item.get("reason", "") + "；相邻位号：" + item.get("other_refdes", "")))
            for item in smt.get("bom_findings", []):
                write("BOM核对", "SMT", smt, dict(item=item.get("label"), status=item.get("status"),
                    refdes=item.get("refdes"), layer=item.get("side"), x_mm=item.get("x_mm"), y_mm=item.get("y_mm"),
                    source=item.get("source"), note=item.get("reason", "")))
            for item in smt.get("assembly_findings",[]):
                write("装配补充问题","SMT",smt,dict(item=item["label"],field=item["field"],status=item["status"],
                    measured=item.get("actual"),capability=item.get("requirement"),unit=item.get("unit"),
                    refdes=item.get("refdes"),layer=item.get("side"),x_mm=item.get("x_mm"),y_mm=item.get("y_mm"),source=item["source"],note=item["reason"]))
            for row in smt.get("assembly_coverage",[]):
                write("装配覆盖与缺口","SMT",smt,dict(item=row.get("label"),field=row.get("check_key"),status=row.get("verdict"),
                    measured=row.get("checked"),note=f"阶段 {row.get('phase')}；缺失 {row.get('missing')}；需补充 {row.get('required_data')}",source=row.get("source")))
            for row in smt.get("manual_requirements",[]):
                write("工艺条件待评审","SMT",smt,dict(item=row.get("item") or row.get("process"),field=row.get("id"),status="待评审",
                    capability=row.get("supplier_value"),
                    source=row.get("source_cells",{}).get("supplier_value") or row.get("source_sheet",""),
                    note="；".join(f"{name}={row[name]}" for name in
                                   ("category","process","definition","equipment","inspection","design_guidance","reference")
                                   if row.get(name) not in (None,"")) or "原文未填写"))
            for sheet in smt.get("source_workbook",{}).get("sheets",[]):
                for cell in sheet["cells"]:
                    write("采集表原文","SMT",smt,dict(item=cell["coordinate"],measured=cell["value"],
                        source=f"{sheet['name']}!{cell['coordinate']}",note=cell.get("comment","")))
