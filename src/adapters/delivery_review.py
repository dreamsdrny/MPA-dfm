"""0.0.2 reviewer layout: compact metadata, nine-column queue, actionable advice.

Reference workbooks supply layout only, never geometry, limits or conclusions.
"""
from datetime import datetime

from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from src.adapters.review_report import _append, _members, _sheet, _text, STATUS
from src.domain.report_content import describe_content


MAIN_FIELDS = ("报告", "模式", "板名", "生成时间", "结论", "报告内容", "问题类别",
               "已列位置/记录", "低优先级未输出类别", "资料提示类别", "图片口径", "范围限制",
               "简洁与详细", "PCB筛选")
SUMMARY_HEADERS = ("序号", "问题点", "问题图片", "问题描述", "专家建议", "数量", "优先级", "状态", "备注/客户评论")
SEVERITY_LABELS = {"critical": "危险", "high": "高", "medium": "中", "low": "低"}
SEVERITY_COLORS = {"危险": "FF0000", "高": "FF33CC", "中": "FFC391", "低": "92D050"}


def compact_cover(wb, pcb, smt, meta, entries, verdict, content, hidden_low, gaps):
    ws = _sheet(wb, "Main", ["项目", "内容"], [28, 112])
    ws._delivery_cover = True
    ws.sheet_view.showGridLines = False
    layout = meta.get("report_layout", "concise")
    values = ("EQ PCB-DFM 制造评审报告", "详细位置图册" if layout == "detailed" else "简洁评审",
              meta.get("board_name") or (pcb or smt or {}).get("analyzed_design", {}).get("board_name") or "未获取",
              datetime.now().isoformat(timespec="seconds"), verdict, describe_content(content), len(entries),
              sum(len(_members(e)) for e in entries), len(hidden_low), len(gaps),
              "真实同源几何重绘，不是CAD屏幕截图；总览定位＋局部细节；无可靠坐标不生成伪图。",
              "部分资料/局部量测不等于全板制造放行；结论未因报告筛选改变。来源哈希、原结论依据及未完成范围见“分析依据”。",
              "同类问题汇总一次；完全相同的记录折叠，原始快照不变；不同来源/限值/状态逐条保留。简洁每类代表位置双图，详细逐位置双图。",
              (pcb or {}).get("report_filter_note") or "仅显示所选内容与优先级；资料提示单独统计，未输出不代表已检查通过。")
    for label, value in zip(MAIN_FIELDS, values):
        _append(ws, [label, value])
        # Excel right-aligns General numerics to the wide column edge; explicit
        # left alignment keeps counts visible in fit-to-one-page print output.
        ws.cell(ws.max_row, 2).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    if content["issue_summary"]:
        ws["B8"].hyperlink = "#'Issue summary'!A1"
        ws["B8"].font = Font(name="Microsoft YaHei", size=11, color="0070C0", underline="single")
    ws["B13"].hyperlink = "#'分析依据'!A1"
    ws["B13"].font = Font(name="Microsoft YaHei", size=11, color="0070C0", underline="single")
    return ws


def summary_sheet(wb):
    ws = _sheet(wb, "Issue summary", list(SUMMARY_HEADERS), [6, 30, 30, 42, 42, 9, 10, 14, 27])
    ws._delivery_summary = True
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 80
    ws.freeze_panes = "C2"
    ws.row_dimensions[1].height = 32
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor="A6A6A6")
        cell.font = Font(name="Microsoft YaHei", bold=True, size=11, color="000000")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    return ws


def _short(text, limit=260):
    value = str(text or "未说明")
    return value if len(value) <= limit else value[:limit] + "…（完整内容见Issue明细）"


def advice(entry):
    """Specific review actions, using only the actual rule family and evidence."""
    members = _members(entry)
    fields = {str(m.get("field", "")) for m in members}
    label = str(entry.get("label", ""))
    if "BOM" in label:
        action = ("逐项核对BOM与所选ODB++制造step的位号、封装、料号、面别及DNP；先证明同版身份，不能混用BRD坐标。"
                  if "ODB" in label else
                  "按位号补齐BOM与BRD的封装、料号、面别及明确DNP；锡膏、裸板、图纸按非贴装用途确认，不直接判漏件或删除器件。")
        close = "取得同版BOM及对应来源清单；逐条确认差异、用途和DNP后重新核对，保留确认记录；缺字段不能直接关闭。"
    elif "gerber_copper_spacing" in fields:
        action = "在所列铜层定位间距候选，核对极性、连通性及近似误差；确认独立铜边界后，按当前板厂能力调整走线/铜皮间隔。Gerber无网络身份时不直接判异网短路。"
        close = "重新输出同版铜层并按同一能力限值复测；核对网络与近似误差，对不确定候选先工程确认，不自动放行。"
    elif "gerber_silk_width" in fields:
        action = "调整所列丝印线条/文字笔画至当前板厂最小线宽；同时保留位号可读性，并检查改宽后与开窗及板边的距离。"
        close = "重新输出对应面的丝印层，按原限值复测线宽及丝印到开窗距离；逐条确认，不仅检查代表图。"
    elif "gerber_silk_mask" in fields:
        action = "平移、裁剪或重排所列丝印，避免覆盖同面阻焊开窗/焊盘；按当前限值留足间距，不以删除关键位号代替修正。"
        close = "用同版丝印与阻焊层重新量测对应面开窗距离，确认位号可读、无焊接区域覆盖。"
    elif "native_pth_wall_spacing" in fields:
        action = "分开评审BRD约束设置与当前圆通孔实测；实测满足时不要求移动该孔对，优先核实约束是否应提升至板厂能力，预防后续布孔风险。"
        close = "确认适用孔径、孔跨度和板厂能力，更新约束后重新扫描；圆孔局部实测不替代成品公差、非圆孔或全板制造认证。"
    elif "design_smd_pad_hole" in fields:
        action = "定位明细中的位号、引脚与孔ID，核对同面铜盘和孔跨度。若孔位于需印刷锡膏的焊盘内，优先移孔，或取得逐孔填孔/盖铜等批准工艺；有孔本身不等于未塞孔或必然虚焊。"
        close = "用同版铜层和钻孔资料复测，确认孔确实到达该面，并结合填孔、盖铜及焊接工艺记录评审。金色铜盘、青色孔边及交叠区须与原始对象一致，不以板框截图代替证据。"
    elif "assembly_thermal_ground_pad" in fields:
        action = "按具体MOS/QFN等器件数据手册核对接地散热盘、Via孔径/跨度及开孔或填孔盖铜策略。不能通用禁止热盘内Via，也不能以增加孔或设计图代替X-ray空洞率证据。"
        close = "取得当前料号及焊接工艺批准要求，重新核查逐孔参数；空洞率按该器件真实X-ray记录与确认上限比较，缺证据不得自动关闭。"
    elif "assembly_laser_design" in fields:
        action = "按当前产品批准的二维码区域尺寸，分别核查框内孔、实际走线、测试点边沿净距和表面平整证据；6mm/8mm不得跨产品套用。"
        close = "更新同版镭雕区及制造资料重新量测；确认孔/走线清单完整，表面平整与扫码等级仍需实际工艺评审。"
    elif "assembly_panel_marks" in fields:
        action = "核对完整Panel每个装配面的Mark清单，按当前要求补足数量并非对称布置，核查Mark中心到真实Panel板边距离；不用单板Mark或圆盘代替。"
        close = "重新导出当前Panel与Mark坐标，确认每面完整清单、识别方向及工艺边要求后复测；无Mark资料不等于确认无Mark。"
    elif "assembly_test_pad_clearance" in fields:
        action = "按明细网络区分同网/异网，核对是测试点铜边还是开窗边到器件SMD盘边的净距；如规则限定器件高度，先确认高度，不能用中心距代替。"
        close = "调整测试点或邻近器件后，以同一面、同一网络身份和原适用限值复测，避免跨面或不明网络误判。"
    elif "assembly_silk_smd" in fields:
        action = "将同面丝印文字/图形移离明确SMD铜盘，按当前工艺确认的净距留边；丝印到阻焊开窗与到SMD铜盘是不同检查。"
        close = "重新输出同版丝印与铜层，复测全部涉及焊盘，不仅查看代表位置；保留关键位号可读性。"
    elif "assembly_component_edge" in fields:
        action = "将明确器件本体移离实际板边/挖空，或评审工艺边与搬运保护；以真实本体边沿测量，不按器件原点或焊盘包络判断。"
        close = "重新导出本体与板框，按当前器件批准间距复测，另行确认分板/传送治具及工艺边。"
    else:
        action = entry.get("suggestion") or "依据本页来源、实测与适用限值定位全部记录，确认设计意图后修订设计；缺资料时先补齐资料，不推断默认值。"
        close = "用更新后的同版资料、原适用规则复测全部记录，并核对覆盖范围与阻塞；未经工程确认不标记已解决。"
    return action, close


def detail_text(ws, label, text, limit=None):
    """Two-column label avoids the old 8-character-wide stacked labels."""
    from src.excel_layout import wrapped_lines
    value = str(text or "未说明")
    if limit and len(value) > limit:
        value = value[:limit] + "\n…完整原因逐条保留在本页SUMMARY表。"
    width = sum(ws.column_dimensions[get_column_letter(col)].width for col in range(3, 13)) * .82
    chunks = [];chunk = ""
    for char in value:
        if chunk and wrapped_lines(chunk + char, width) > 7:
            chunks.append(chunk);chunk = ""
        chunk += char
    chunks.append(chunk)
    for index, chunk in enumerate(chunks):
        _append(ws, [label if index == 0 else label + "（续）", "", chunk])
        row = ws.max_row
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=12)
        ws.row_dimensions[row].height = max(42, wrapped_lines(chunk, width) * 18 + 16)


def summary_description(entry):
    """The queue count describes the whole category, not its first layer only."""
    from src.adapters.issue_pictures import finite
    members = _members(entry)
    if "BOM" in str(entry.get("label")) or len(members) <= 1:
        return entry.get("description") or "未说明"
    measured = [finite(m.get("measured", m.get("actual"))) for m in members]
    measured = [v for v in measured if v is not None]
    units = {str(m.get("unit") or "") for m in members}
    text = f"{entry.get('label')}：本类共{len(members)}条原始位置/记录，全部位置见Issue明细。"
    if measured and len(units) == 1:
        text += f"\n本类已取得实测范围：{min(measured):.6g}–{max(measured):.6g} {next(iter(units))}。"
    return text + "\n不同原状态与适用限值逐条保留；未将首组数量当作全类数量。"


def summary_row(ws, number, entry, description, suggestion, details):
    members = _members(entry)
    severity = SEVERITY_LABELS.get(entry.get("severity"), entry.get("severity") or "待确认")
    # Workflow state stays open; the original analysis state is not overwritten.
    state = "打开 / " + STATUS.get(entry.get("status"), str(entry.get("status") or "待评审"))
    _append(ws, [number, entry.get("label"), "无可靠坐标/同源轮廓，不生成伪图；具体内容见Issue明细" if details else "图片见已取得来源；问题明细未选择输出",
                 _short(description), _short(suggestion), len(members), severity, state, ""])
    row = number + 1
    ws.row_dimensions[row].height = 144
    border = Border(left=Side(style="thin", color="BFBFBF"), right=Side(style="thin", color="BFBFBF"),
                    top=Side(style="thin", color="BFBFBF"), bottom=Side(style="thin", color="BFBFBF"))
    for cell in ws[row]:
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
        cell.border = border
        cell.alignment = Alignment(horizontal="center" if cell.column in (1, 6, 7, 8) else "left", vertical="center", wrap_text=True)
    ws.cell(row, 7).fill = PatternFill("solid", fgColor=SEVERITY_COLORS.get(severity, "D9D9D9"))
    ws.cell(row, 4).comment = Comment(str(_text(description)), "EQ")
    ws.cell(row, 5).comment = Comment(str(_text(suggestion)), "EQ")
    ws.cell(row, 6).comment = Comment(f"数量口径：{len(members)}条位置/记录；仅折叠完全相同的重复载荷，不合并不同来源、限值或状态；不改变结论。类别范围：{entry.get('scope')}。", "EQ")
    ws.cell(row, 8).comment = Comment(f"打开是评审流程状态；原分析状态：{entry.get('status')}。不表示所有成员均不符合，逐条原状态见Issue页。", "EQ")
    ws.cell(row, 9).comment = Comment("供客户填写意见；留空表示未反馈，不自动关闭问题。", "EQ")
    if details:
        cell = ws.cell(row, 2)
        cell.hyperlink = f"#'Issue{number}'!A1"
        cell.font = Font(name="Microsoft YaHei", size=11, color="0070C0", underline="single")
    ws.auto_filter.ref = f"A1:I{row}"


def representative_text(entry, member, index):
    def show(*keys):
        for key in keys:
            if member.get(key) is not None and member.get(key) != "":
                value = member[key]
                return f"{value:.6f}" if isinstance(value, float) else str(value)
        return "未获取"
    return (f"位置{index}；位号：{show('refdes')}；关联对象：{show('other_refdes', 'other_object_id')}；"
            f"层/面：{show('hole_span', 'layer', 'side')}；X/Y(mm)：{show('x_mm')} / {show('y_mm')}\n"
            f"实测/原值：{show('measured', 'actual')}；适用限值：{show('applied_limit', 'required', 'capability', 'requirement')}；单位：{show('unit')}；"
            f"本条原状态：{show('status')}（{STATUS.get(member.get('status'), '见原始记录')}）；类别状态：{entry.get('status')}。\n"
            f"原因：{member.get('reason') or member.get('note') or entry.get('description') or '未说明'}\n"
            "数值、状态按原始记录展示；类别结论不代替本条实测结论。")
