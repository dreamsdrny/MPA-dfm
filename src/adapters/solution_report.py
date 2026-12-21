"""One engineering guide per topic; each problem links its own real crop."""
from src.domain.dfm_solutions import solution_for


def append_solution_guides(book,links):
    from src.adapters.review_report import _sheet,_record
    from openpyxl.drawing.image import Image as ExcelImage
    ws=_sheet(book,'工艺解决方案',['主题','风险机理','工程改进方向','关闭条件 / 需核对资料'],[30,80,100,90])
    rows={}
    for sheet,row,column,record in links:
        key,values=solution_for(record)
        if key not in rows:
            rows[key]=ws.max_row+1
            _record(ws,list(values))
            if key=='via_in_pad':
                import io
                from PIL import Image,ImageDraw,ImageFont
                image=Image.new('RGB',(1000,360),'white');draw=ImageDraw.Draw(image)
                try:font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',22)
                except OSError:font=ImageFont.load_default(size=22)
                draw.text((20,12),'ENGINEERING CONCEPT ONLY - NOT CUSTOMER PCB / NOT AN EXECUTED FIX',fill='black',font=font)
                for x,title,filled in ((35,'OPEN VIA: solder drainage risk',False),(530,'FILLED + CAPPED: verify process',True)):
                    draw.text((x,60),title,fill='black',font=font)
                    draw.rectangle((x,160,x+390,290),fill='#567d4c',outline='black',width=2)
                    draw.rectangle((x,150,x+390,160),fill='#d79529')
                    draw.rectangle((x+150,155,x+205,295),fill='#bdbdbd' if filled else 'white',outline='black',width=2)
                    if filled:draw.rectangle((x+140,147,x+215,157),fill='#d79529',outline='black')
                    draw.line((x+80,132,x+145,132,x+175,175),fill='#b32929',width=4)
                    draw.text((x+15,310),'Per-part open/fill policy; X-ray verifies voids.',fill='black',font=font)
                stream=io.BytesIO();image.save(stream,format='PNG');stream.seek(0)
                ws.append(['工艺原理示意（原创，非客户改图）','左：开孔吸锡风险；右：批准填孔盖铜结构示意。特定热盘要求开孔时按当前器件工艺，不把右图作为通用要求。'])
                ws.append(['']);anchor=ws.max_row
                picture=ExcelImage(stream);picture.width=750;picture.height=270;ws.add_image(picture,'A'+str(anchor));ws.row_dimensions[anchor].height=225
        cell=sheet.cell(row,column)
        cell.hyperlink=f"#'工艺解决方案'!A{rows[key]}"
    if not links:_record(ws,['无已输出问题','当前无问题链接不表示全板通过','依原结论和检查范围复核','资料不足不自动放行'])
    ws.append(['说明','本页是工程评审建议，不是已修改后的客户CAD图、不是对某一IPC等级的合格认证。'])
    return book


def append_test_measurements(book,pcb=None,smt=None):
    from src.adapters.review_report import _sheet,_record
    data=[m for row in (pcb or {}).get('geometry_coverage',[]) if row.get('rule')=='assembly_test_pad_size' for m in row.get('measurements',[])]
    if not data:data=(smt or {}).get('test_pad_measurements',[])
    if not data:return book
    ws=_sheet(book,'测试点尺寸审核',['位号 / ID','Pin','面','接触直径mm','要求mm','状态','测量口径'],[23,12,15,20,20,18,100])
    for row in data:_record(ws,[row.get('refdes'),row.get('pin'),row.get('side'),row.get('measured'),row.get('required'),row.get('status'),row.get('note')])
    return book


def append_problem_evidence(book,links,context):
    """A single linked evidence gallery, not hundreds of repetitive Issue sheets."""
    from src.adapters.review_report import _sheet,_append,_record,_image,_render
    ws=_sheet(book,'问题证据',['问题 / 位号Pin','具体描述','X mm','Y mm','图形 / 来源'],[40,80,16,16,80])
    seen={};images=0
    for source,line,column,row in links:
        key=row.get('pin_record_id') or row.get('finding_id') or (row.get('field'),row.get('refdes'),row.get('pin'),row.get('x_mm'),row.get('y_mm'),row.get('source_id'))
        if key not in seen:
            target=ws.max_row+1;seen[key]=target
            label=row.get('pin_problem') or row.get('label') or row.get('item') or row.get('field')
            _record(ws,[str(label)+' / '+str(row.get('refdes') or '')+'.'+str(row.get('pin') or ''),row.get('note') or row.get('reason') or row.get('description'),row.get('x_mm'),row.get('y_mm'),'真实同源问题图；建议未执行，不画虚构改善后PCB'])
            _append(ws,['局部问题截图','','','',''])
            if images<40:
                stream,note=_render(context,dict(row,scope=row.get('scope') or 'PCB'),'detail',(1200,720))
                if stream:_image(ws,ws.max_row,1,stream,600,360);images+=1
                else:ws.cell(ws.max_row,2,note)
                _record(ws,['图形依据',note])
            else:_record(ws,['图片预算不足','完整位号/Pin/数值/坐标保留，不作通过'])
            _append(ws,['返回问题清单']);ws.cell(ws.max_row,1).hyperlink=f"#'{source.title}'!B{line}"
        source.cell(line,column).hyperlink=f"#'问题证据'!A{seen[key]}"
    if not links:_append(ws,['无明确问题记录','未取得问题记录不等于全板通过'])
    return book
