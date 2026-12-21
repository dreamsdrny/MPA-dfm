"""Delivery-first report: clear cover, one BOM family per page, gallery first.

This is presentation only. Every original member/reason/status is retained and
different limits or coordinate owners never share a geometry page.
"""
from collections import Counter
from copy import deepcopy
from datetime import datetime

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment,Border,Font,PatternFill,Side
from openpyxl.worksheet.pagebreak import Break

from src.adapters.review_report import (_sheet,_append,_record,_image,_readable_text,
    _members,_refs,_render,review_entries,STATUS,MAX_REVIEW_IMAGES)
from src.adapters.issue_pictures import IssuePictureContext,finite
from src.domain.combined_verdict import combined_verdict
from src.domain.finding_identity import value_key
from src.domain.pcb_issues import SEVERITY_ORDER
from src.domain.report_content import DEFAULT_CONTENT,normalize_content,describe_content
from src.domain.report_priority import is_low_priority,keep_keys,report_keep_key
from src.infrastructure.cancellation import checkpoint
from src.domain.joint_labels import is_report_notice

BLUE="173F80";PURPLE="9464D9";PALE="EEF3FC"


def consolidate_entries(entries):
    output=[];families={}
    for original in entries:
        entry=deepcopy(original)
        if "BOM" not in str(entry.get("label","")):
            output.append(entry);continue
        label="".join(str(entry.get("label","")).split())
        key=(entry.get("scope"),label,entry.get("source_id"),entry.get("coordinate_frame_id"),
             value_key(entry.get("required",entry.get("capability"))),entry.get("unit"),
             entry.get("source_detail") or entry.get("source"))
        rows=[]
        for member in _members(entry):
            rows.append(dict(member,reason=member.get("reason") or member.get("note") or entry.get("description",""),
                status=member.get("status") or entry.get("status"),rule=member.get("rule") or entry.get("label"),
                source=member.get("source") or entry.get("source_detail") or entry.get("source","")))
        if key not in families:
            entry["members"]=[];entry["_family_reasons"]=[];entry["_original_statuses"]=[]
            families[key]=entry;output.append(entry)
        group=families[key];group["members"].extend(rows)
        group["_family_reasons"].extend(str(r.get("reason") or "未说明") for r in rows)
        group["_original_statuses"].append(entry.get("status"))
        if entry.get("status")=="fail":group["status"]="fail"
        rank=lambda value:SEVERITY_ORDER.get(value,{"critical":0,"high":1,"medium":2,"low":3}.get(value,9))
        if rank(entry.get("severity"))<rank(group.get("severity")):group["severity"]=entry["severity"]
    for entry in families.values():
        reasons=Counter(entry.pop("_family_reasons"));entry.pop("_original_statuses",None)
        entry["description"]="\n".join(f"• {reason}（{count}条记录）" for reason,count in reasons.items())
        entry["record_count"]=len(entry["members"])
        refs={str(r.get("refdes")) for r in entry["members"] if r.get("refdes")}
        entry["count"]=len(refs) or len(entry["members"])
        entry["picture"]=False
    return output


def _link(ws,row,col,text,target):
    cell=ws.cell(row,col,text);cell.data_type="s";cell.hyperlink=target
    cell.font=Font(name="Microsoft YaHei",size=11,bold=True,color="FFFFFF")
    cell.fill=PatternFill("solid",fgColor=PURPLE)
    cell.alignment=Alignment(horizontal="center",vertical="center",wrap_text=True)
    cell.border=Border(bottom=Side(style="medium",color=BLUE))


def _banner(ws,text,end=12):
    ws.merge_cells(start_row=1,start_column=1,end_row=1,end_column=end)
    c=ws.cell(1,1,text);c.font=Font(name="Microsoft YaHei",size=23,bold=True,color="FFFFFF")
    c.fill=PatternFill("solid",fgColor=BLUE);c.alignment=Alignment(vertical="center")
    ws.row_dimensions[1].height=52


def _analysis_text(ws,label,text,limit=2400):
    value=str(text or "未说明")
    if len(value)>limit:
        _readable_text(ws,label,value[:limit]+"\n…完整原因逐条保留在本页SUMMARY表，不在首屏重复铺满。")
    else:_readable_text(ws,label,value)


def _category_description(entry):
    text=str(entry.get("description") or "未说明")
    if "BOM" not in str(entry.get("label","")) and len(_members(entry))>1:
        text += f"\n本类汇总共{len(_members(entry))}条原始位置记录（跨层/子组汇总，原描述可能仅代表首组）；全部坐标、数值与状态见SUMMARY。"
    return text


def _cover(wb,pcb,smt,meta,entries,verdict,context):
    ws=_sheet(wb,"Main",[""]*12,[12]*12);_banner(ws,"EQ  |  DFM 制造评审报告")
    ws._delivery_cover=True
    ws._report_header_row=2
    content=normalize_content(meta.get("report_content"),default=DEFAULT_CONTENT)
    ws.merge_cells("A2:C2")
    if content["issue_summary"]:_link(ws,2,1,"打开 Issue summary", "#'Issue summary'!A1")
    else:ws.cell(2,1,"Issue summary 未选择输出")
    ws.merge_cells("J2:L2");ws.cell(2,10,datetime.now().strftime("%Y-%m-%d %H:%M"))
    result=pcb or smt or {};design=result.get("analyzed_design",{})
    facts=[("产品 / 单板",meta.get("board_name") or design.get("board_name") or "未获取"),
           ("结论",verdict),("问题类别",len(entries)),
           ("位号 / 位置记录",sum(len(_members(e)) for e in entries)),
           ("输入资料",result.get("input_brd") or result.get("input_odb") or result.get("input_gerber") or "见快照索引"),
           ("BOM",(result.get("bom_analysis") or result.get("manufacturing_bom_analysis") or {}).get("path","未导入")),
           ("检查口径","实际同源几何重绘；缺坐标不猜测；不是制造签核，不生成虚构改善后设计"),
           ("报告内容",describe_content(normalize_content(meta.get("report_content"),default=DEFAULT_CONTENT)))]
    for row,(label,value) in enumerate(facts,4):
        ws.merge_cells(start_row=row,start_column=1,end_row=row,end_column=2)
        ws.merge_cells(start_row=row,start_column=3,end_row=row,end_column=12)
        ws.cell(row,1,label);ws.cell(row,3,str(value));ws.row_dimensions[row].height=38
        ws.cell(row,1).fill=PatternFill("solid",fgColor=PALE);ws.cell(row,1).font=Font(bold=True,color=BLUE)
    preview=next(({**e,**m} for e in entries for m in _members(e)
        if e.get("picture") is not False and finite(m.get("x_mm")) is not None and finite(m.get("y_mm")) is not None),None)
    nav_row=13
    if preview:
        stream,note=_render(context,preview,"overview",(1200,720))
        if stream:
            ws.merge_cells("A13:L13");ws.cell(13,1,"Layout 总览 · 仅当前同源已取得图形，不叠加其他来源")
            ws.merge_cells("A14:L14");_image(ws,14,1,stream,600,300)
            ws.merge_cells("A15:L15");ws.cell(15,1,"红框为代表问题位置；各类放大图及来源见Issue页。")
            nav_row=17
    ws.merge_cells(start_row=nav_row,start_column=1,end_row=nav_row,end_column=12)
    ws.cell(nav_row,1,"问题导航  |  点击类别直达 Layout 图片、解析与全部明细")
    ws.cell(nav_row,1).fill=PatternFill("solid",fgColor=BLUE);ws.cell(nav_row,1).font=Font(bold=True,color="FFFFFF",size=13)
    for i,entry in enumerate(entries,1):
        row=nav_row+i;ws.merge_cells(start_row=row,start_column=1,end_row=row,end_column=9)
        text=f"Issue{i}  ·  {entry.get('scope')} · {entry.get('label')}"
        if content["issue_details"]:_link(ws,row,1,text,f"#'Issue{i}'!A1")
        else:ws.cell(row,1,text+"（未选明细）")
        ws.merge_cells(start_row=row,start_column=10,end_row=row,end_column=12)
        ws.cell(row,10,f"{entry.get('count') or len(_members(entry))} 项 / {STATUS.get(entry.get('status'),entry.get('status','复核'))}")
        ws.row_dimensions[row].height=32
    if not entries:
        ws.merge_cells(start_row=nav_row+1,start_column=1,end_row=nav_row+1,end_column=12)
        ws.cell(nav_row+1,1,"没有输出已选范围的问题；不代表未检查范围通过")
    ws.sheet_view.showGridLines=False
    return ws


def build_delivery_workbook(kind,pcb=None,smt=None,board_meta=None):
    meta=board_meta or {};pcb=deepcopy(pcb);smt=deepcopy(smt)
    revised=meta.get("report_style")=="delivery_v3"
    from src.adapters.delivery_review import (advice,compact_cover,detail_text,representative_text,summary_description,summary_row,summary_sheet)
    content=normalize_content(meta.get("report_content"),default=DEFAULT_CONTENT)
    entries=review_entries(pcb,smt);keep=keep_keys(meta.get("report_keep_low_priority"))
    hidden_low=[e for e in entries if not content["low_priority"] and is_low_priority(e) and report_keep_key(e) not in keep]
    gaps=[e for e in entries if is_report_notice(e)]
    entries=[e for e in entries if content["low_priority"] or not is_low_priority(e) or report_keep_key(e) in keep]
    entries=consolidate_entries([e for e in entries if not is_report_notice(e)])
    wb=Workbook();wb.remove(wb.active);context=IssuePictureContext(pcb,smt)
    verdict=combined_verdict(pcb,smt) if kind=="dfm" else (pcb or smt or {}).get("verdict","未完成")
    if revised:compact_cover(wb,pcb,smt,meta,entries,verdict,content,hidden_low,gaps)
    else:_cover(wb,pcb,smt,meta,entries,verdict,context)
    summary=None
    if content["issue_summary"]:
        summary=summary_sheet(wb) if revised else _sheet(wb,"Issue summary",["序号","问题类别 / 点击跳转","Layout 局部图","问题解析 / 建议","位号数 / 记录数","严重度 / 状态","全部位号","层 / 面","跳转"],
            [8,32,40,64,14,20,32,20,18])
        summary._report_header_row=1;summary.sheet_view.showGridLines=False
    image_count=0;solution_links=[]
    for number,entry in enumerate(entries,1):
        checkpoint();members=_members(entry);name=f"Issue{number}"
        reasons=_category_description(entry)
        suggestion,closing=advice(entry)
        if summary is not None and revised:
            summary_row(summary,number,entry,summary_description(entry),suggestion,content["issue_details"])
            solution_links.append((summary,number+1,5,entry))
        if summary is not None and not revised:
            short=reasons if len(reasons)<=300 else reasons[:300]+"…（全部原因见Issue明细）"
            _append(summary,[number,f"{entry.get('scope')} · {entry.get('label')}","",short+"\n建议："+str(entry.get("suggestion") or "核对来源与设计意图"),
                f"{entry.get('count') or len(members)} / {len(members)}",str(entry.get("severity") or "复核")+" / "+STATUS.get(entry.get("status"),str(entry.get("status") or "复核")),
                _refs(entry)[:160]+("…（全部见明细）" if len(_refs(entry))>160 else ""),entry.get("layer"),"打开 Layout / 明细" if content["issue_details"] else "未选明细"])
            if content["issue_details"]:
                for col in (2,9):_link(summary,number+1,col,summary.cell(number+1,col).value,f"#'{name}'!A1")
        if not content["issue_details"]:
            if revised and summary is not None:
                member=next((m for m in members if finite(m.get("x_mm")) is not None and finite(m.get("y_mm")) is not None),members[0])
                if image_count<MAX_REVIEW_IMAGES:
                    local,note=_render(context,{**entry,**member,"scope":entry["scope"]},"detail",(1200,720))
                    if local:
                        summary.cell(number+1,3,"");_image(summary,number+1,3,local,200,120);image_count+=1
                    else:summary.cell(number+1,3,"图片未获取："+note)
                else:summary.cell(number+1,3,"图片预算不足；完整描述与建议保留在单元格批注")
            continue
        detail=_sheet(wb,name,[""]*12,[8,18,12,18,12,20,13,13,16,16,12,65])
        detail.sheet_view.showGridLines=False;_banner(detail,f"EQ  |  Issue{number}  ·  {entry.get('label')}")
        detail.merge_cells("A2:D2")
        if summary is not None:_link(detail,2,1,"◀ 返回 Issue summary",f"#'Issue summary'!B{number+1}")
        else:_link(detail,2,1,"◀ 返回首页","#'Main'!A1")
        detail.merge_cells("I2:L2");_link(detail,2,9,"首页 / 报告项目" if revised else "首页 / 产品与问题导航","#'Main'!A1")
        text_writer=detail_text if revised else _readable_text
        if revised:detail_text(detail,"问题解析",reasons,limit=2400)
        else:_analysis_text(detail,"问题解析",reasons)
        text_writer(detail,"工程建议",suggestion if revised else entry.get("suggestion") or "核对制造来源和设计意图，不自动修改客户设计")
        if revised and entry.get("suggestion"):
            detail.cell(detail.max_row,3).comment=Comment(str(entry["suggestion"]),"EQ原建议")
        if revised:detail_text(detail,"改进方向与复核",closing+"\n建议尚未执行，不代表已经修复；不生成虚构改善后PCB图片。")
        text_writer(detail,"状态 / 范围",f"{entry.get('severity','复核')} / {STATUS.get(entry.get('status'),entry.get('status'))}；{len(members)}条原始记录；不同原因/状态完整列在下表，不用合并抵消不符合")
        if entry.get("summary_family"):
            text_writer(detail,"层面 / 位置备注", "涉及层/面："+" / ".join(entry.get("family_layers", []))
                +f"；共{len(members)}条原始位置记录。每条X/Y及来源见下表；不同来源坐标分别保留，不混合绘图。")
        gallery=list(enumerate(members,1)) if meta.get("report_layout")=="detailed" else [next(((i,m) for i,m in enumerate(members,1) if finite(m.get("x_mm")) is not None and finite(m.get("y_mm")) is not None),(1,members[0]))]
        for gallery_index,(index,member) in enumerate(gallery,1):
            checkpoint()
            e={**entry,**member,"scope":entry["scope"],"caption":f"位置 {index} / {len(members)}"}
            if revised:detail_text(detail,"具体内容",representative_text(entry,member,index),limit=2400)
            _append(detail,[f"位置{index}","","Layout · 同源总览","","","","Layout · 放大细节 / 尺寸"])
            header=detail.max_row
            detail.merge_cells(start_row=header,start_column=3,end_row=header,end_column=6)
            detail.merge_cells(start_row=header,start_column=7,end_row=header,end_column=12)
            if image_count+2>MAX_REVIEW_IMAGES:
                if revised and summary is not None and gallery_index==1:summary.cell(number+1,3,"图片预算不足；全部原始记录仍保留在Issue明细")
                text_writer(detail,"图片状态","图片预算不足；全部位置记录仍完整保留");break
            overview,onote=_render(context,e,"overview",(1200,720));local,lnote=_render(context,e,"detail",(1200,720))
            # Render 1200px, display 600px: a 2x raster remains clear at zoom/print.
            if overview or local:
                _append(detail,[""]);row=detail.max_row
                if overview:_image(detail,row,1,overview,600,360);image_count+=1
                if local:_image(detail,row,7,local,600,360);image_count+=1
                detail.merge_cells(start_row=row,start_column=1,end_row=row,end_column=6)
                detail.merge_cells(start_row=row,start_column=7,end_row=row,end_column=12)
            text_writer(detail,"图片依据",onote+"\n"+lnote)
            if summary is not None and gallery_index==1:
                if local:
                    summary.cell(number+1,3,"");_image(summary,number+1,3,local,200 if revised else 260,120 if revised else 156)
                else:summary.cell(number+1,3,"未获取可验证局部图：无坐标/对应轮廓；详见Issue页")
            if gallery_index>1:detail.row_breaks.append(Break(id=header-1))
        _append(detail,["SUMMARY · 全部原始问题记录（保持实际数值、来源、原因和状态）"])
        headers=["序号","器件号","引脚","关联器件","关联引脚","层 / 面","X mm","Y mm","实测","要求","单位","依据 / 原因 / 原状态"]
        _append(detail,headers);table_header=detail.max_row;detail._report_header_row=table_header
        for c in detail[table_header]:c.fill=PatternFill("solid",fgColor=BLUE);c.font=Font(bold=True,color="FFFFFF")
        for i,member in enumerate(members,1):
            evidence="\n".join((f"{k}: " if revised else "")+str(member[k]) for k in ("rule","reason","note","status","source","comparison_source","source_id","coordinate_frame_id") if member.get(k))
            if not member.get("reason") and member.get("description"):
                evidence+="\n"+str(member["description"])
            first_row=detail.max_row+1
            _record(detail,[i,member.get("refdes"),member.get("pin"),member.get("other_refdes"),member.get("other_pin"),
                member.get("hole_span") or member.get("layer") or member.get("side"),finite(member.get("x_mm")),finite(member.get("y_mm")),
                member.get("measured",member.get("actual")),member.get("applied_limit",member.get("required",member.get("capability",member.get("requirement")))),member.get("unit"),
                 evidence])
            if revised:
                ids="\n".join(f"{k}: {member[k]}" for k in ("finding_id","rule_id","limit_id","source_id","coordinate_frame_id","object_id","other_object_id","net","other_net") if member.get(k))
                if ids:detail.cell(first_row,12).comment=Comment(ids,"EQ")
        detail.auto_filter.ref=f"A{table_header}:L{detail.max_row}";detail.freeze_panes="A3"
        _append(detail,[""]);detail.merge_cells(start_row=detail.max_row,start_column=1,end_row=detail.max_row,end_column=4)
        _link(detail,detail.max_row,1,"◀ 返回 Issue summary",f"#'Issue summary'!B{number+1}" if summary is not None else "#'Main'!A1")
    # Optional engineering tables remain independent of Issue grouping.
    if content["manufacturing_bom"]:
        from src.adapters.bom_association_report import append_bom_associations
        append_bom_associations(wb,pcb,smt)
    for title,rows,headers,keys,flag in (
        ("制造BOM核对",(pcb or {}).get("manufacturing_bom_analysis",{}).get("rows",[]),["位号","状态","面别","封装","料号","差异/范围"],("refdes","status","side","footprint","part_number","issues"),"manufacturing_bom"),
        ("IPC端子核对",(pcb or {}).get("ipc_terminal_comparison",[]),["位号","引脚","导入网络","制造网络","状态","说明"],("refdes","pin","supplied_net","manufacturing_net","status","note"),"ipc_terminal"),
        ("器件坐标核对",(pcb or {}).get("placement_comparison",[]),["位号","状态","X mm","Y mm","说明"],("refdes","status","x_mm","y_mm","issues"),"placement"),
        ("PCB资料清单",(pcb or {}).get("pcb_material_ledger",[]),["类型","文件","状态","说明"],("kind","path","status","note"),"material_ledger")):
        if content[flag] and rows:
            if revised and title=="制造BOM核对" and (pcb or {}).get("source_analyses"):
                headers=headers+["核对来源"];keys=keys+("comparison_source",)
            ws=_sheet(wb,title,headers,[24]*(len(headers)-1)+[90])
            for r in rows:_record(ws,[r.get(k) for k in keys])
    if content["scope_gaps"]:
        ws=_sheet(wb,"检查范围与缺口",["范围","依据 / 未完成原因"],[18,130])
        for entry in gaps:_record(ws,[entry.get("scope"),str(entry.get("label"))+"："+str(entry.get("description"))])
        for scope,result in (("PCB",pcb),("SMT",smt)):
            for note in (result or {}).get("release_blockers",[])+ (result or {}).get("verdict_reasons",[]):_record(ws,[scope,note])
    # Keep the home readable. Full hashes/barriers have a linked audit appendix,
    # never an old Info sheet or a thousand-row first page.
    if not revised:
        cover=wb["Main"]
        _append(cover,[""]);row=cover.max_row
        cover.merge_cells(start_row=row,start_column=1,end_row=row,end_column=6)
        _link(cover,row,1,"来源哈希 / 分析依据 / 未完成范围","#'分析依据'!A1")
    audit=_sheet(wb,"分析依据",["范围 / 项目","来源 / 说明"],[24,130])
    from src.adapters.stackup_reference_report import append_stackup_reference
    append_stackup_reference(wb, pcb)
    for scope,result in (("PCB",pcb),("SMT",smt)):
        if revised:
            for source in (result or {}).get("source_analyses",[]):
                coverage=source.get("coverage",{})
                _record(audit,[source.get("kind","").upper()+"独立来源",str(source.get("path"))+"\nStep："+str(source.get("selected_step") or "不适用")
                    +"；执行："+str(source.get("status"))+"；结论："+str(source.get("verdict"))
                    +(f"\n关键输入已取得 {coverage.get('checked',0)}/{coverage.get('total',0)}；缺："+"、".join(coverage.get("missing_items",[])) if coverage else "")
                    +"\n"+str(source.get("note",""))])
                for reason in source.get("verdict_reasons",[]):_record(audit,[source.get("kind","").upper()+"来源结论依据",str(source.get("path"))+"\n"+str(reason)])
            assessment=(result or {}).get("supplier_assessment")
            if assessment:_record(audit,["PCB厂商综合评估",str(assessment.get("factory_label"))+" / "+str(assessment.get("capability_level"))+"\n"+str(assessment.get("verdict"))+"\n"+assessment["note"]])
        notes=(result or {}).get("verdict_reasons",[])+((result or {}).get("release_blockers",[]) if revised else [])
        for note in notes:_record(audit,[scope+"结论依据 / 未完成范围",note])
        sources=(result or {}).get("input_fingerprints",[])+((result or {}).get("linked_source_fingerprints",[]) if revised else [])
        for source in sources:_record(audit,[scope+"快照",str(source.get("path",""))+"\nSHA-256 "+str(source.get("sha256","未获取"))])
    for e in gaps:
        if revised or e.get("report_notice"):
            _record(audit,[str(e.get("scope"))+"资料提示",str(e.get("label"))+"："+str(e.get("description"))])
    if revised:
        if summary is not None and not entries:
            _append(summary,[0,"当前筛选无问题类别","","未输出不代表未检查范围通过；资料缺口见分析依据。","补齐资料、核对筛选范围后重新分析。",0,"未判定","待评审",""])
    from src.adapters.review_report import _text
    if meta.get('solution_guides'):
        from src.adapters.solution_report import append_solution_guides,append_test_measurements
        append_solution_guides(wb,solution_links);append_test_measurements(wb,pcb,smt)
    for ws in wb:
        for cells in ws:
            for cell in cells:
                if isinstance(cell.value,str):cell.value=_text(cell.value);cell.data_type="s"
    wb.active=0
    return wb
