"""Engineering review guidance, not fabricated CAD corrections or certification."""
SOLUTIONS={
 'via_in_pad':('焊盘内孔 / 散热盘Via',
   '孔内吸锡可能使焊点缺锡；开孔、盖油、树脂填孔和盖铜不能互相混称。优先核对该器件批准的散热/排气策略。',
   '普通焊点可评估移孔到盘外、阻焊隔离或批准的填孔盖铜；特定热盘允许开孔排气时按器件/客户工艺执行，不能统一塞孔。',
   '确认实际孔跨度、孔径和逐孔工艺；钢网开口/回流曲线及空洞率需工艺试验、X-ray验证。'),
 'test':('测试点尺寸 / 可达性',
   '探针接触面需有足够实际开窗铜，不能以铜盘包围盒或中心距证明接触可靠。',
   '按批准探针/治具标准扩大有效接触区，检查同异网边距、高器件遮挡及测试方向。',
   '复测全部明确测试点；无文字/用途身份的圆盘不自动当测试点。'),
 'reference':('器件丝印位号',
   'BOM位号、CAD器件身份与同面丝印文字是不同证据，不能相互代替。',
   '在不压焊盘/不影响装配识别的前提下补充同面可读位号；空间豁免需保留客户批准。',
   '核对完整丝印文字清单与贴装/DNP清单；Gerber笔画不能自动证明文字不存在。'),
 'white':('白油区域与装配对象',
   '白油/镭雕工艺区需与同面器件及走线核对；不可根据白色矩形猜工艺用途。',
   '移动白油块或相关器件/走线，按客户安全距离留边；两面投影、油墨厚度和扫码条件独立评审。',
   '重新输出同版工艺区、实体轮廓和真实走线，检查全部区域。'),
 'spacing':('器件 / 引脚间距',
   '真实本体、PLACE_BOUND、铜盘边和焊膏边是不同口径；同网不意味着所有装配间距可忽略。',
   '按器件类别/高度及设备、返修要求调整排布或焊盘/钢网，不跨面比较，不把候选当短路证明。',
   '按原限值、实际边沿和明确位号/Pin复测。'),
 'mask':('阻焊 / 丝印与焊盘',
   '有意SMD阻焊定义盘与NSMD开窗策略不同；未确认策略时只能复核。',
   '核对开窗、阻焊桥及文字位置；移开丝印或调整批准的开窗口径，避免删除关键位号代替修复。',
   '检查铜层、阻焊、丝印是否同版同面；THT自身孔腔不冒充被盖铜盘。'),
 'pad':('引脚铜盘 / 焊膏与实体焊端',
   'MPN字符串、CAD原点和焊盘包络不能代替实体焊端及Datasheet推荐盘。',
   '按当前料号尺寸核对焊盘长宽、前趾后跟、pin1、钢网开口；不将热盘分窗误判为多引脚锡桥。',
   '保存位号/Pin、方向轴及当前批准图纸来源，重新量测。'),
}


def solution_for(row):
    field=str(row.get('field') or row.get('rule') or row.get('pin_problem') or row.get('label') or '').lower()
    if any(k in field for k in ('thermal','via','hole')):key='via_in_pad'
    elif 'test' in field:key='test'
    elif 'reference' in field:key='reference'
    elif any(k in field for k in ('white','laser')):key='white'
    elif 'mask' in field or 'silk' in field:key='mask'
    elif any(k in field for k in ('spacing','clearance','component_edge')):key='spacing'
    else:key='pad'
    return key,SOLUTIONS[key]
