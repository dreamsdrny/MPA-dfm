"""Pin-first DFM workbook: one row per explicit pin finding, no IssueN noise."""
from collections import Counter
from openpyxl import Workbook
from openpyxl.comments import Comment

from src.domain.pin_findings import pin_findings, finite
from src.domain.combined_verdict import combined_verdict
from src.infrastructure.cancellation import checkpoint


HEADERS=("序号","位号","Pin","具体问题","关联引脚 / 孔","面 / 层","实测值","要求值","单位",
         "X mm","Y mm","逐Pin状态","局部图 / 证据链接","具体依据 / 如何处理","来源")


def build_pin_workbook(kind,pcb=None,smt=None,board_meta=None):
    from src.adapters.review_report import review_entries,_sheet,_append,_record,_image,_render
    from src.adapters.issue_pictures import IssuePictureContext
    from src.domain.report_content import DEFAULT_CONTENT,normalize_content
    data=pin_findings(review_entries(pcb,smt),(pcb or {}).get("geometry_sources"));meta=board_meta or {}
    content=normalize_content(meta.get("report_content"),default=DEFAULT_CONTENT)
    wb=Workbook();wb.remove(wb.active)
    cover=_sheet(wb,"Main",["项目","内容"],[30,115])
    verdict=combined_verdict(pcb,smt) if kind=="dfm" else (pcb or smt or {}).get("verdict","未完成")
    for key,value in (("报告","Pin引脚具体问题报告"),("板名",meta.get("board_name") or (pcb or smt or {}).get("analyzed_design",{}).get("board_name","未获取")),
        ("原分析结论",verdict),("已判不符合Pin记录",len(data["confirmed"])),("待工程复核Pin记录",len(data["candidates"])),
        ("折叠重复记录",data["folded_records"]),("非Pin / 资料提示记录",len(data["other"])),
        ("同Pin同问题合并位置",data["grouped_observations"]),
        ("报告口径","必须有明确位号和Pin，不按最近坐标猜身份；主表与复核候选分开。未列入主表不等于通过，原分析结论/原始快照不变。"),
        ("图片口径","仅同源局部实测图；不为资料提示重复生成全板框，不生成虚构改善图。")):_append(cover,[key,value])
    context=IssuePictureContext(pcb,smt);pictures=0;witness_rows=[];solution_links=[]
    for title,rows in (("Pin问题清单",data["confirmed"]),("Pin待复核",data["candidates"])):
        ws=_sheet(wb,title,list(HEADERS),[7,15,12,30,23,19,14,16,10,14,14,20,42,80,65])
        ws.freeze_panes="D2"
        for i,row in enumerate(rows,1):
            checkpoint()
            measured=row.get("measured")
            if row.get("observation_count",1)>1 and row.get("measured_range"):
                lo,hi=row["measured_range"];measured=f"{lo:.6g} ~ {hi:.6g}（{row['observation_count']}处）"
            line=ws.max_row+1
            _record(ws,[i,row.get("refdes"),row.get("pin"),row["pin_problem"],row["other_pin_identity"],row.get("layer") or row.get("side"),
                measured,row.get("required"),row.get("unit"),row.get("x_mm"),row.get("y_mm"),
                row["pin_verdict"]+" / "+str(row["original_status"]),"",row["reason"]+"\n处理："+row["suggestion"],row.get("source")])
            # _record can split long evidence into continuation rows. Anchors
            # and comments must belong to the first record row, not its last.
            ws.cell(line,12).comment=Comment(row["presentation_reason"],"EQ")
            ws.cell(line,1).comment=Comment("原记录ID："+str(row["original_ids"])+"\n重复折叠："+str(row["duplicate_count"])+
                "\n来源ID："+str(row.get("source_id"))+"\n坐标系："+str(row.get("coordinate_frame_id"))+"\n限值ID："+str(row.get("limit_id")),"EQ")
            if row.get("picture") is False or not finite(row.get("x_mm")) or not finite(row.get("y_mm")):
                ws.cell(line,13,"无可靠同源图形/坐标，不生成伪图")
            elif meta.get('solution_guides'):
                ws.cell(line,13,'点击问题名称查看同源截图 / 具体证据')
            elif content["issue_details"] and pictures<40:
                stream,note=_render(context,dict(row,scope=row.get("scope") or "PCB"),"detail",(1000,600))
                if stream:
                    _image(ws,line,13,stream,250,150);pictures+=1
                    ws.cell(line,13).comment=Comment(note,"EQ")
                else:ws.cell(line,13,note)
            else:ws.cell(line,13,"图片未选择输出" if not content["issue_details"] else "图片预算已满，Pin/坐标与完整依据保留")
            for observation in row.get("observations",[row]):
                witness_rows.append((title,line,row,observation))
            solution_links.append((ws,line,4,row))
        ws.auto_filter.ref=ws.dimensions
        if not rows:_append(ws,["无记录","当前未取得此类明确Pin记录；不表示全板已通过，其它范围见分析依据"])
    if any(row.get("observation_count",1)>1 for _,_,row,_ in witness_rows):
        witness=_sheet(wb,"Pin位置证据",["问题记录","位号","Pin","问题","X mm","Y mm","实测","要求","单位","原状态","对象 / 孔","原始依据","来源"],
            [17,15,12,30,14,14,16,16,10,18,32,85,60])
        linked=set()
        for title,line,group,row in witness_rows:
            target_row=witness.max_row+1
            _record(witness,[group["pin_record_id"],row.get("refdes"),row.get("pin"),group["pin_problem"],row.get("x_mm"),row.get("y_mm"),
                row.get("measured"),row.get("required"),row.get("unit"),row["original_status"],str(row.get("object_id"))+" / "+str(row.get("other_object_id")),row["reason"],row.get("source")])
            witness.cell(target_row,1).hyperlink=f"#'{title}'!B{line}"
            if (title,line) not in linked:
                wb[title].cell(line,4).hyperlink=f"#'Pin位置证据'!A{target_row}"
                linked.add((title,line))
    audit=_sheet(wb,"分析依据",["类别","项目 / 原状态","具体情况 / 保留原因"],[24,40,115])
    _append(audit,["非Pin检查","不占Pin问题清单","下表仅按问题与状态汇总，不丢弃原结论；工程审计/JSON仍保留全部原始记录。"])
    notices=Counter((r["report_category"],str(r["original_status"])) for r in data["other"])
    for (category,state),count in notices.items():
        examples=list(dict.fromkeys(r["finding_label"] for r in data["other"] if r["report_category"]==category and str(r["original_status"])==state))
        _record(audit,["非Pin/资料提示",category+" / "+state,f"{count}条；示例："+"、".join(examples[:4])+"。未关联明确Pin，不当作引脚缺陷；完整记录可选检查范围明细或原始JSON。"])
    if content["scope_gaps"] and data["other"]:
        raw=_sheet(wb,"非Pin检查明细",["检查","原状态","位号","Pin","实测","要求","来源","具体依据"],[35,18,15,12,17,17,60,90])
        for row in data["other"]:
            _record(raw,[row["finding_label"],row["original_status"],row.get("refdes"),row.get("pin"),row.get("measured"),row.get("required"),row.get("source"),row["reason"]])
    for scope,result in (("PCB",pcb),("SMT",smt)):
        if not result:continue
        for note in dict.fromkeys(result.get("verdict_reasons",[])+result.get("release_blockers",[])):_record(audit,[scope,"原结论依据",note])
        seen=set()
        for source in result.get("input_fingerprints",[]):
            key=(source.get("path"),source.get("sha256"))
            if key not in seen:_record(audit,[scope,"输入快照",str(key[0])+"\nSHA-256 "+str(key[1])]);seen.add(key)
    _append(cover,["图片数",pictures])
    from src.adapters.solution_report import append_solution_guides,append_test_measurements,append_problem_evidence
    if meta.get('solution_guides'):
        identified=[r for r in data['other'] if r.get('original_status') in ('fail','warn_limit','review') and
            (r.get('field','').startswith(('assembly_','pcba_')) or r.get('field') in ('reference_designator','test_under_body')) and
            r.get('refdes') and finite(r.get('x_mm')) and finite(r.get('y_mm'))]
        if identified:
            nonpin=_sheet(wb,'装配对象问题',['序号','位号 / 对象','问题','原状态','X mm','Y mm','实测','要求','单位','具体依据 / 工艺方案'],[7,25,38,18,16,16,16,16,12,100])
            seen=set()
            for row in identified:
                key=(row.get('field'),row.get('refdes'),row.get('other_refdes'),row.get('other_object_id'),row.get('x_mm'),row.get('y_mm'),row.get('source_id'),row.get('original_status'))
                if key in seen:continue
                seen.add(key);line=nonpin.max_row+1
                _record(nonpin,[len(seen),row.get('refdes'),row.get('finding_label'),row.get('original_status'),row.get('x_mm'),row.get('y_mm'),row.get('measured'),row.get('required'),row.get('unit'),row.get('reason')])
                solution_links.append((nonpin,line,3,row))
        if solution_links:
            append_problem_evidence(wb,solution_links,context)
            guides=[(sheet,line,14 if sheet.title.startswith('Pin') else 10,row) for sheet,line,_,row in solution_links]
            append_solution_guides(wb,guides)
    if meta.get('solution_guides'):append_test_measurements(wb,pcb,smt)
    for title in [s.title for s in wb if s.title!="Main"]:
        _append(cover,[title,"点击打开"]);cover.cell(cover.max_row,2).hyperlink=f"#'{title}'!A1"
    from src.adapters.pcb_report import _sanitize_workbook
    _sanitize_workbook(wb)
    wb.active=0
    return wb
