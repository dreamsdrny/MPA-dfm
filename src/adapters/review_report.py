"""Reviewer-first DFM workbook: compact groups, complete members and dual views.

No geometry/threshold is inferred from the reference Valor workbooks. Rendering
uses only the analyzed source owner; lack of a picture remains an explicit gap.
"""
from copy import deepcopy
from datetime import datetime
import io

from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment,Font,PatternFill
from openpyxl.worksheet.pagebreak import Break

from src.adapters.issue_pictures import IssuePictureContext,pcb_entries,smt_entries,finite
from src.domain.pcb_issues import group_issues,issue_locations
from src.domain.combined_verdict import combined_verdict
from src.domain.report_content import DEFAULT_CONTENT,describe_content,normalize_content
from src.domain.report_priority import is_low_priority,keep_keys,report_keep_key
from src.infrastructure.cancellation import checkpoint


MAX_REVIEW_IMAGES=200
STATUS={"fail":"不符合","warn_limit":"候选需复核","review":"需复核","info":"缺资料 / 未判定",
        "missing":"缺资料","partial":"部分范围","pass":"满足当前范围","打开":"待评审"}


def _text(value):
    """Literal cell data; never evaluate imported Excel formulas or controls."""
    from src.adapters.pcb_report import _clean_value
    if value is None:return "未获取"
    if isinstance(value,(dict,list,tuple)):return _clean_value(str(value))
    return _clean_value(value)


def _sheet(wb,name,headers,widths):
    ws=wb.create_sheet(name);ws.append(headers)
    ws._review_layout=True;ws._preserve_records=True;ws._report_header_row=1
    ws.freeze_panes="A2"
    for index,width in enumerate(widths,1):ws.column_dimensions[ws.cell(1,index).column_letter].width=width
    for cell in ws[1]:cell.font=Font(bold=True,color="FFFFFF");cell.fill=PatternFill("solid",fgColor="24486A")
    return ws


def _append(ws,values):
    ws.append([_text(v) for v in values])
    for cell in ws[ws.max_row]:
        if isinstance(cell.value,str):cell.data_type="s"
        cell.alignment=Alignment(vertical="top",wrap_text=True)
        cell.font=Font(name="Microsoft YaHei",size=11)


def _record(ws,values):
    """Bound wrapped evidence rows below Excel's 409pt height ceiling."""
    from src.excel_layout import wrapped_lines
    from openpyxl.utils import get_column_letter
    parts=[]
    for index,value in enumerate(values,1):
        chunks=[];chunk=""
        width=ws.column_dimensions[get_column_letter(index)].width
        for char in str(value) if isinstance(value,str) else "":
            if chunk and wrapped_lines(chunk+char,max(4,width*.82))>17:
                chunks.append(chunk);chunk=""
            chunk+=char
        parts.append(chunks+[chunk] if isinstance(value,str) else [value])
    for offset in range(max(map(len,parts),default=1)):
        row=[chunks[offset] if offset<len(chunks) else None for chunks in parts]
        if offset:row[0]="依据（续）"
        _append(ws,row)


def review_entries(pcb=None,smt=None):
    """Keep every source member; grouping never merges different rule limits."""
    entries=[]
    if pcb:
        groups=group_issues(pcb.get("issues",[]),pcb.get("problem_locations",[]))
        for group,entry in zip(groups,pcb_entries(pcb,groups)):
            entry["members"]=deepcopy(issue_locations(group,pcb.get("problem_locations",[]),with_coordinates=False))
            from src.domain.joint_labels import explain_joint_entry
            explain_joint_entry(entry)
            entries.append(entry)
    if smt:
        report_smt=deepcopy(smt)
        if pcb:
            # One current-source finding may be consumed by PCB and SMT. It is
            # still one physical evidence record, not two report defects. Only
            # exact IDs + owner/frame match; never collapse by XY/refdes alone.
            represented={(r.get('finding_id'),r.get('source_id'),r.get('coordinate_frame_id')) for r in pcb.get('problem_locations',[]) if r.get('finding_id')}
            report_smt['assembly_findings']=[r for r in smt.get('assembly_findings',[]) if not (
                r.get('picture_owner')=='pcb_source' and (r.get('finding_id'),r.get('source_id'),r.get('coordinate_frame_id')) in represented)]
        entries.extend(smt_entries(report_smt))
    # Unrepresented SMT supplementary findings must not disappear from review.
    if smt:
        for finding in smt.get("supplement_findings",[]):
            if finding.get("status") not in ("pass","not_applicable"):
                entries.append(dict(finding,scope="SMT",label=finding.get("label") or finding.get("rule","补充检查"),
                    description=finding.get("reason",""),suggestion=finding.get("advice",""),members=[deepcopy(finding)]))
        represented={r.get("field") or r.get("rule") or r.get("id") for e in entries if e.get("scope")=="SMT"
                     for r in e.get("members",[])}
        for finding in smt.get("object_findings",[])+smt.get("bom_findings",[])+smt.get("assembly_findings",[])+smt.get("supplement_findings",[]):
            key=finding.get("field") or finding.get("rule") or finding.get("id")
            if key:represented.add(key)
        entries=[e for e in entries if not (e.get("scope")=="SMT" and not e.get("members") and e.get("field") and e.get("field") in represented)]
    from src.adapters.report_families import consolidate_report_families
    return consolidate_report_families(entries)


def _members(entry):
    return entry.get("members") or [entry]


def _refs(entry):
    return " / ".join(dict.fromkeys(str(row[key]) for row in _members(entry) for key in
        ("refdes","other_refdes") if row.get(key))) or "未获取（不按最近器件猜测）"


def _image(ws,row,column,stream,width,height):
    # Copy bytes: one openpyxl Image may only consume its stream once on save.
    picture=ExcelImage(io.BytesIO(stream.getvalue()));picture.width=width;picture.height=height
    ws.add_image(picture,f"{ws.cell(row,column).column_letter}{row}")
    ws._issue_picture_rows=getattr(ws,"_issue_picture_rows",[])+[(picture,row,column)]
    # Excel's printer rounds cell heights independently of drawing anchors.
    # Leave a print-safe gutter so the first evidence line cannot meet an image.
    ws.row_dimensions[row].height=max(ws.row_dimensions[row].height or 24,height*.75+42)


def _readable_text(ws,label,text):
    """Avoid Excel's 409pt row ceiling without dropping long descriptions."""
    value=str(text if text is not None else "未获取")
    for i in range(0,max(1,len(value)),420):
        _append(ws,[label if i==0 else label+"（续）",value[i:i+420]])
        ws.merge_cells(start_row=ws.max_row,start_column=2,end_row=ws.max_row,end_column=12)
        ws.row_dimensions[ws.max_row].height=64


def _render(context,entry,mode,size=(600,360)):
    if entry.get("picture") is False:return None,"无对象坐标/实测轮廓，不生成图片"
    try:return context.render(entry,mode=mode,size=size)
    except (OSError,ValueError,TypeError,ArithmeticError) as exc:return None,"图片未生成："+str(exc)


def build_review_workbook(kind,pcb=None,smt=None,board_meta=None):
    """简洁/详细 share identical findings; only gallery density differs."""
    if kind not in ("pcb","smt","dfm"):raise ValueError("未知评审报告类型")
    if kind in ("pcb","dfm") and not pcb:raise ValueError("缺少PCB分析结果")
    if kind in ("smt","dfm") and not smt:raise ValueError("缺少SMT分析结果")
    if (board_meta or {}).get("report_layout")=="pin":
        from src.adapters.pin_report import build_pin_workbook
        return build_pin_workbook(kind,pcb,smt,board_meta)
    if (board_meta or {}).get("report_style") in ("delivery_v2","delivery_v3"):
        from src.adapters.delivery_report import build_delivery_workbook
        return build_delivery_workbook(kind,pcb,smt,board_meta)
    meta=board_meta or {};layout=meta.get("report_layout","concise")
    if layout not in ("concise","detailed"):raise ValueError("评审报告模式需为concise或detailed")
    # Review layouts are slim unless the caller explicitly asks for more.
    content=normalize_content(meta.get("report_content"),default=DEFAULT_CONTENT)
    pcb=deepcopy(pcb) if kind in ("pcb","dfm") else None
    smt=deepcopy(smt) if kind in ("smt","dfm") else None
    wb=Workbook();wb.remove(wb.active)
    cover=_sheet(wb,"Main",["项目","内容"],[25,115])
    verdict=combined_verdict(pcb,smt) if kind=="dfm" else (pcb or smt or {}).get("verdict","未完成")
    entries=review_entries(pcb,smt)
    keep=keep_keys(meta.get("report_keep_low_priority"))
    from src.domain.joint_labels import is_report_notice
    # Data/observation notices are not low-priority defects. Keep them in the
    # analysis-basis sheet even when the user hides low-priority findings;
    # otherwise an IPC observation or a missing-metadata gap silently vanishes.
    hidden_low=[];kept_low=[]
    if not content["low_priority"]:
        hidden_low=[entry for entry in entries if is_low_priority(entry)
                    and not is_report_notice(entry) and report_keep_key(entry) not in keep]
        kept_low=[entry for entry in entries if is_low_priority(entry)
                  and not is_report_notice(entry) and report_keep_key(entry) in keep]
        entries=[entry for entry in entries if not is_low_priority(entry)
                 or is_report_notice(entry) or report_keep_key(entry) in keep]
    gaps=[];actionable=[]
    for entry in entries:
        # Keep parameter/missing-data notices out of the picture-heavy queue,
        # but never hide them or change the underlying release decision.
        if is_report_notice(entry):
            gaps.append(entry)
        else:actionable.append(entry)
    for key,value in [("报告","MPA-DFM 制造评审报告"),("模式","简洁评审" if layout=="concise" else "详细位置图册"),
                      ("板名",meta.get("board_name") or (pcb or {}).get("analyzed_design",{}).get("board_name")),
                      ("生成时间",datetime.now().isoformat(timespec="seconds")),("结论",verdict),
                      ("报告内容",describe_content(content)+(f"；低优先级单独保留{len(kept_low)}类" if kept_low else "")),
                      ("问题类别",len(actionable)),("已列位置/记录",sum(len(_members(e)) for e in actionable)),
                      ("低优先级未输出类别",len(hidden_low)),("资料提示类别",len(gaps)),("图片口径","真实同源几何重绘，不是CAD屏幕截图；总览定位＋局部细节，不生成虚构改善后设计"),
                      ("范围限制","部分资料/局部量测不等于全板制造放行；无位号、坐标或图片均明确保留未获取"),
                      ("简洁与详细","两种模式均保留全部器件号及坐标；简洁每类一处双图，详细每位置双图；超预算保留全部明细并说明")]:
        _append(cover,[key,value])
    if kept_low:
        _append(cover,["低优先级单独输出类别",len(kept_low)])
    for scope,result in (("PCB",pcb),("SMT",smt)):
        if not result:continue
        if result.get("report_filter_note"):
            _append(cover,[scope+"筛选",result["report_filter_note"]])
        for source in result.get("input_fingerprints",[])+result.get("linked_source_fingerprints",[]):
            _append(cover,[scope+"输入快照",str(source.get("path",""))+"\nSHA-256 "+str(source.get("sha256","未获取"))])
        for key in ("rule_source","rule_revision","analyzed_at","input_brd","config_path"):
            if result.get(key):_append(cover,[scope+"·"+key,result[key]])
    summary=None
    if content["issue_summary"]:
        summary=_sheet(wb,"Issue summary",["序号","范围 / 问题","代表位置图","问题描述 / 建议","数量","优先级 / 状态","器件号","面 / 层","明细"],
                       [8,27,34,56,9,18,32,18,16])
    else:
        _append(cover,["Issue summary","未输出（按报告内容选择）"])
    if content["scope_gaps"]:
        gap_sheet=_sheet(wb,"检查范围与缺口",["范围","项目","状态","说明 / 所需资料"],[12,35,20,100])
        for e in gaps:_append(gap_sheet,[e.get("scope"),e.get("label"),STATUS.get(e.get("status"),e.get("status")),e.get("description")])
        for scope,result in (("PCB",pcb),("SMT",smt)):
            if not result:continue
            for note in result.get("release_blockers",[])+result.get("verdict_reasons",[]):_append(gap_sheet,[scope,"结论依据","需复核",note])
            for row in result.get("geometry_coverage",[])+result.get("assembly_coverage",[]):
                _append(gap_sheet,[scope,row.get("rule") or row.get("check_key"),row.get("status") or row.get("phase"),row.get("note") or row.get("required_data")])
    elif gaps:
        _append(cover,["资料提示","未输出 %d 类；如需查看请勾选“检查范围与缺口”" % len(gaps)])
    # Important data/registration conditions are not physical defect galleries.
    # Always retain them even when optional gap sheets are not requested.
    notices=[e for e in gaps if e.get("report_notice") is True]
    if notices and not content["scope_gaps"]:
        audit=_sheet(wb,"分析依据",["资料完整性项目","中文解释 / 本次情况"],[30,110])
        for e in notices:_record(audit,[e.get("label"),e.get("description")])
    context=IssuePictureContext(pcb,smt);context_limit=MAX_REVIEW_IMAGES
    if content["manufacturing_bom"]:
        from src.adapters.bom_association_report import append_bom_associations
        append_bom_associations(wb,pcb,smt)
    for label,records,headers,keys,flag in (
        ("制造BOM核对",(pcb or {}).get("manufacturing_bom_analysis",{}).get("rows",[]),["位号","状态","面别","封装","料号","差异/范围"],("refdes","status","side","footprint","part_number","issues"),"manufacturing_bom"),
        ("器件坐标核对",(pcb or {}).get("placement_comparison",[]),["位号","状态","导入X mm","导入Y mm","制造X mm","制造Y mm","差异/范围"],("refdes","status","supplied_x_mm","supplied_y_mm","x_mm","y_mm","issues"),"placement"),
        ("IPC端子核对",(pcb or {}).get("ipc_terminal_comparison",[]),["位号","引脚","导入网表网络","制造网络","状态","说明"],("refdes","pin","supplied_net","manufacturing_net","status","note"),"ipc_terminal"),
        ("PCB资料清单",(pcb or {}).get("pcb_material_ledger",[]),["类型","文件","状态","说明"],("kind","path","status","note"),"material_ledger")):
        if records and content[flag]:
            page=_sheet(wb,label,headers,[24]*(len(headers)-1)+[90])
            for record in records:_append(page,[record.get(key) for key in keys])
    for source in (pcb or {}).get("placement_inventories",[]):
        _append(cover,["PCB坐标来源",source["source"]+"；"+source["scope"]])
    if (pcb or {}).get("manufacturing_bom_analysis"):
        bom=(pcb or {})["manufacturing_bom_analysis"]
        _append(cover,["BOM制造核对来源",str(bom.get("inventory_kind"))+"；"+str(bom.get("comparison_source",""))+"；"+str(bom.get("scope",""))])
    if not content["issue_details"]:
        _append(cover,["问题明细","未输出（按报告内容选择）"])
    image_count=0
    for number,entry in enumerate(actionable,1):
        checkpoint()
        name=f"Issue{number}";members=_members(entry)
        if summary is not None:
            _append(summary,[number,f"{entry.get('scope')} · {entry.get('label')} [{entry.get('code','')}]","",str(entry.get("description") or "")+"\n建议："+str(entry.get("suggestion") or "需工程确认"),
                             max(len(members),entry.get("count") or 0,entry.get("coordinate_count") or 0),str(entry.get("severity") or "待确认")+" / "+STATUS.get(entry.get("status"),str(entry.get("status") or "待评审")),
                             _refs(entry),entry.get("layer"),"查看全部位置" if content["issue_details"] else "未输出（可选）"])
            if len(str(summary.cell(number+1,4).value))>240:summary.cell(number+1,4,str(summary.cell(number+1,4).value)[:240]+"…（完整内容见明细）")
            if len(_refs(entry))>150:summary.cell(number+1,7,_refs(entry)[:150]+"…（全部位号见明细）")
            if content["issue_details"]:
                summary.cell(number+1,9).hyperlink=f"#'{name}'!A1"
        if not content["issue_details"]:
            continue
        detail=_sheet(wb,name,["序号","器件号","引脚","关联器件","关联引脚","层 / 面","X mm","Y mm","实测","要求","单位","依据 / 图片状态"],
                      [8,18,12,18,12,20,13,13,16,16,12,65])
        for index,member in enumerate(members,1):
            evidence="\n".join(str(member[k]) for k in ("source","reason","note","comparison_source") if member.get(k))
            if member.get("measurement_basis")=="round_hole_wall":
                evidence+=(f"\n孔 {member.get('object_id')} [{member.get('net')}] / {member.get('other_object_id')} [{member.get('other_net')}]"
                    f"\n图片：本页定位/孔壁净距尺寸图；孔径/中心坐标保留在完整快照")
            _record(detail,[index,member.get("refdes"),member.get("pin"),member.get("other_refdes"),member.get("other_pin"),
                member.get("hole_span") or member.get("layer") or member.get("side"),finite(member.get("x_mm")),finite(member.get("y_mm")),
                member.get("measured",member.get("actual")),member.get("applied_limit",member.get("required",member.get("capability",member.get("requirement")))),
                member.get("unit"),evidence])
        detail.auto_filter.ref=f"A1:L{detail.max_row}"
        if summary is not None:
            _append(detail,["返回汇总"]);detail.cell(detail.max_row,1).hyperlink=f"#'Issue summary'!I{number+1}"
        gallery=list(enumerate(members,1)) if layout=="detailed" else [next(((i,m) for i,m in enumerate(members,1)
                if finite(m.get("x_mm")) is not None and finite(m.get("y_mm")) is not None),(1,members[0]))]
        detail._review_gallery_start=detail.max_row+1
        for gallery_index,(index,member) in enumerate(gallery,1):
            checkpoint()
            e={**entry,**member};e["scope"]=entry["scope"]
            e["caption"]=f"位置 {index} / {len(members)}"
            _append(detail,[f"位置 {index} · {member.get('refdes') or '无明确位号'} / {member.get('other_refdes') or ''}","","全板定位图","","","","局部细节图"])
            header=detail.max_row;image_row=header+1
            detail.merge_cells(start_row=header,start_column=1,end_row=header,end_column=2)
            detail.merge_cells(start_row=header,start_column=3,end_row=header,end_column=6)
            detail.merge_cells(start_row=header,start_column=7,end_row=header,end_column=12)
            if image_count+2>context_limit:
                if gallery_index==1 and summary is not None:summary.cell(number+1,3,"图片预算不足，全部位置见明细")
                _append(detail,["图片预算不足；该位置完整坐标仍保留于上表"]);continue
            overview,onote=_render(context,e,"overview");local,lnote=_render(context,e,"detail")
            if overview:_image(detail,image_row,1,overview,600,360);image_count+=1
            if local:_image(detail,image_row,7,local,600,360);image_count+=1
            if not overview and not local:
                _readable_text(detail,"没有可验证位置图片",onote+"\n"+lnote)
            else:
                detail.cell(image_row,12,"")
                detail.merge_cells(start_row=image_row,start_column=1,end_row=image_row,end_column=6)
                detail.merge_cells(start_row=image_row,start_column=7,end_row=image_row,end_column=12)
                _readable_text(detail,"图片依据",onote+"\n"+lnote)
            if gallery_index==1 and local and summary is not None:
                _image(summary,number+1,3,local,220,132)
            elif gallery_index==1 and summary is not None:summary.cell(number+1,3,"图片未获取，原因见明细")
            _readable_text(detail,"问题描述",entry.get("description"))
            _readable_text(detail,"工程建议",entry.get("suggestion") or "需工程确认；不生成虚构改善图")
            # The first gallery belongs with its measurements, not on a mostly
            # empty second page. Only subsequent detailed galleries force breaks.
            if gallery_index>1:detail.row_breaks.append(Break(id=header-1))
        if layout=="concise" and len(members)>1:_append(detail,["简洁模式",f"本类其余 {len(members)-1} 个位置已完整列在表格；选择详细模式可生成逐位置双图"])
    hole_rows=(pcb or {}).get("hole_type_summary") or []
    if hole_rows:
        from src.domain.hole_types import hole_type_label
        page=_sheet(wb,"孔类型与信号连接",["对象","孔型","起始层","结束层","钻孔/刀具 mm","数量","网络","焊盘栈"],[10,10,10,10,14,9,30,30])
        _append(page,["说明","按BRD对象START_LAYER_NAME/END_LAYER_NAME分类；通孔=L1–LN，盲孔=一端到外层，埋孔=两端均在内层；网络来自对象NET_NAME，不按孔径猜孔型。未放置的VIA_LIST焊盘栈定义不计入本表。"])
        for row in hole_rows:
            start=row.get("start_layer");end=row.get("end_layer")
            _append(page,[{"via":"过孔","pin":"插件孔/引脚","hole":"孔"}.get(row.get("object_kind"),row.get("object_kind")),
                hole_type_label(row.get("hole_type")),
                f"L{start}" if isinstance(start,int) else "未获取",
                f"L{end}" if isinstance(end,int) else "未获取",
                finite(row.get("diameter_mm")),int(row.get("count") or 0),row.get("net") or "未获取",
                "、".join(row.get("padstacks") or [])])
    if summary is not None and not actionable:
        _append(summary,[0,"本报告未输出问题","",
                         ("按报告内容选择，低优先级（低 / Info）问题默认不输出；原始分析仍有 %d 类，如需查看请勾选该选项。"
                          % len(hidden_low)) if hidden_low else "当前分析没有已选优先级的问题。",
                         0,"筛选说明","",""])
    _append(cover,["图片输出",f"已生成定位 / 细节图 {image_count} / {MAX_REVIEW_IMAGES}；缩略图复用首张细节图，不计额外渲染"])
    for name in wb.sheetnames:
        if name!="Main":_append(cover,[name,"点击打开"]);cover.cell(cover.max_row,2).hyperlink=f"#'{name}'!A1"
    wb.active=0
    return wb
