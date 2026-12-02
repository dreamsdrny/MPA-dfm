# DFM报告：Valor结构参考与当前实现

## 1. 学习附件的范围

本轮只读检查用户提供的7份XLSM，全部具有Main、Issue summary、Info、IssueN结构，含7–29个内嵌媒体对象。汇总按类别，细节按器件/位置列From/To、层、量测、要求、XY、状态。检查脚本不执行宏，不修改附件，哈希核对证据放`output/valor_report_20261201/reference_inventory.json`。

借鉴的是“简明归并→图片→完整位置表”组织方式，不复制客户图片、公司阈值、专家建议，不把Excel已有反馈/已关闭状态冒充本软件确认结果，也不照搬无依据损失金额。

## 2. 三种布局

| Qt选择 | meta.report_layout | 输出 |
|---|---|---|
| 简洁评审（默认） | concise | Main、Issue summary、IPC端子核对（有数据时）、IssueN；默认只输出问题汇总、对应问题明细和 IPC 端子核对，Info 页已移除 |
| 详细评审 | detailed | 同结构；每个位置全板定位＋局部细节，有图片预算 |
| 工程审计 | engineering | 原PCB/SMT/综合完整能力、来源、预算和可选Sheet；仍按“报告内容”勾选决定问题/明细/IPC/BOM/坐标/清单，Info 页始终不写 |

应用API未传布局时保持engineering，防止旧调用方/脚本突然丢Sheet；Qt明确传concise默认。JSON/CSV是数据快照/矩形明细，不声称有内嵌图片；需要图选XLSX或HTML。

### 2.1 报告内容选择

导出对话框新增“报告内容”勾选，写入`board_meta.report_content`；默认值刻意保持精简：

| 选项 | 默认 | 作用 |
|---|---|---|
| Issue summary 汇总 | 开 | 输出问题分类汇总表 |
| 对应问题明细（Issue 页 / 定位图） | 开 | 输出IssueN、成员坐标、定位/细节图 |
| IPC 端子核对 | 开 | 仅当分析中存在IPC端子比较记录时输出 |
| 问题坐标（逐点） | 关 | 工程审计的“问题坐标”页 |
| 检查范围与缺口 | 关 | 缺资料/未判定提示专页 |
| 制造 BOM 核对 | 关 | 制造清单差异页及BOM问题页 |
| 器件坐标核对 | 关 | 导入坐标与制造坐标对照页 |
| PCB 资料清单 | 关 | 输入制造资料清单页 |
| 低优先级问题点（低 / Info） | 关 | 不勾选时`hide_low_priority=True`，隐藏低/Info问题，不改变原判定、严重度和可放行结论 |

Info工作表已从简洁、详细、工程和综合报告构建器移除。默认评审报告只含Main封面、Issue summary、IPC端子核对（有记录时）和IssueN；若关闭问题明细，Issue summary仍保留，但不再链接/生成IssueN。

内容选择是展示层：导出前仍对完整结果做来源校验；Main写入“报告内容”和“报告筛选”说明，明确哪些内容未输出。不能把未输出当作已通过。

未传`report_content`时按布局取默认：简洁/详细评审保持精简（同Qt默认），工程审计保持全量旧行为，防止脚本/旧调用方突然丢审计Sheet；显式`report_sheets`白名单仍照旧只保留所选Sheet。

两种评审版不靠删掉失败/低优先级美化结论。低优先级只在用户明确勾选“低优先级问题点”时输出；未勾选时Main写入筛选说明，原判定、严重度计数和可放行结论不变。缺资料提示默认不单独成页，可在“报告内容”勾选“检查范围与缺口”后查看；Main记录未输出提示数。用户选择详细只改变图片密度，不能改变器件、坐标、阈值或原结论。

## 3. 实现调用

```python
from src.application.reports import export_report
# result必须是本轮分析快照，不可手工伪造通过/实测。
export_report("pcb", "NEW_report.xlsx", pcb=result,
              board_meta={"report_layout": "concise", "board_name": "当前板名"})
# 同一输入的详细版：换新文件名，不覆盖已有报告。
export_report("pcb", "NEW_report_detailed.xlsx", pcb=result,
              board_meta={"report_layout": "detailed"})
```

`review_entries()`消费`group_issues`/`issue_locations`与`smt_entries`，保持原成员。`build_review_workbook()`用同一模型生成汇总和IssueN。表格显示器件号/引脚/关联器件/面层/XY/量测/要求/单位/来源；未知保持未获取，不根据位置猜最近零件。导入字符串强制literal，不执行Excel公式。

汇总长文本只展示摘要，完整文本分行放IssueN；器件过多时提示去明细，不把截断清单说成全量。完整原始机器可读快照仍可另选JSON显式导出。

## 4. 图为什么曾不全、现在如何取景

旧图固定320×220，默认2.5mm半径，对器件轮廓还有15mm上限；每组只一张，ODB/IPC来源没有对应图片路径时会缺图。

`IssuePictureContext.render(entry, mode, size)`新增600×360评审图：
- `detail`由问题点、明确关联器件/引脚轮廓和同层witness共同计算包围盒＋边距，没有旧半径上限。
- `overview`包含当前来源/层的全部可用几何与问题点，标记位置；无板框时说明仅已提供图形范围。
- 实际剪裁窗口与图片长宽比一致；保持Y轴和原点，不偷偷镜像底面。
- 引脚问题优先明确引脚轮廓，避免大型本体把局部焊盘缩到看不见。
- 两端见证跨层时不画成同平面连线；有几何但无可靠身份不画假器件号。
- 总览与细节分别说明来源；位置图是重新绘制真实轮廓，不是外部CAD屏幕截图，也不伪造“修正后建议图”。

深度制造结果的`report_geometry_sources[source_id]`保存最终层WKB及coordinate_frame_id；BRD深度合并携带它。图片只接受匹配的source/frame。不匹配直接缺图，禁止以另一来源铜箔补底。历史ODB/IPC快照缺此字段时可由注册路径与Step重读；来源由报告导出首尾校验保护。

## 5. 数量、预算与打印

图形渲染预算200张（双图约100位置）。预算耗尽时保留所有位置表，明确写“图片预算不足”，不默默删除位置。缩略图复用首张细节字节而非再次渲染。每张openpyxl Image独立BytesIO，避免保存时流被关闭。

评审Sheet `_review_layout=True`，`format_workbook()`不再根据长路径重新缩列/插行破坏图块。图片行有足够高度，分页横向fitToWidth=1/fitToHeight=0；IssueN为A3横向。工程布局仍保留旧格式合同。HTML按图片锚点在对应表格单元格放图和内嵌base64，不把所有图丢在表尾。

图册一行两张图，各跨六列；HTML尊重合并单元格并提供横向滚动，不把600px细节图压成窄列缩略图。汇总缩略图按220px显示，读取Excel锚点尺寸而不是PNG原生像素。浏览器核验全部图片加载、对应单元格和成员文字，但这不能替代目标机器Excel实际打印验收。

## 6. 测试清单

`tools/test_review_report.py`覆盖：简洁/详细位置不丢、数值0、超宽非中心器件不被剪裁、图片预算说明、公式literal、HTML图与位置锚点对应、IPC同源/异源拒绝及工程噪音减少；新增默认内容仅汇总/明细/IPC、Info不落盘、低优先级默认隐藏、勾选低优先级与BOM/坐标/资料清单、关闭明细后汇总仍可读、工程工作簿IPCC开关等用例。

显式无坐标的成员同样保留在表，不因无法截图被丢弃。参数明确失败仍保留在问题队列，只是没有图片；缺资料/未判定提示才移至缺口页，避免为精简报告隐藏真正不符合项。

`tools/test_issue_pictures.py`保留旧工程图片与保存读回；`test_workbench_report.py`检查单文件和综合报告；`test_report_sheets_rigid.py`保留原Sheet选择。不把合成图/附件结构检查当作真实CAD或生产验收。

## 7. 修改规则

新增报告字段先在domain/application建立有来源的值，再投影报告。缺字段写原因，不能为版面好看填默认0；不能从Valor报告取一个数就写入供应商规则。不得在导出过程中修改输入/规则/授权。所有目标路径独立，旧文件存在时报错而不是覆盖。

## 8. 本轮可查证据

- 7份附件的结构/宏存在性/原始哈希：`output/valor_report_20261201/reference_inventory.json`；最终哈希复核`reference_final_hashes.json`，全部未变化。
- 仅用于观察版式的参考图拼图：`reference_visual/`，不打包到软件、不复制到合成报告。
- 自有合成资料生成的XLSX/HTML：`release_examples/concise.*`、`release_examples/detailed.*`；不是客户板验收数据。
- 当前专项147通过，读回、坐标/位号、0、长文本、图册预算、无坐标成员、来源失效和取消均有测试，证据`targeted_delivery.xml`。
- 最终EXE中323个项目模块与源码编译一致，不含参考XLSM/宏；授权/GUI等8类验收、24项Qt检查、ZIP空目录解压与100%/200%缩放因子检查通过。
- 完整回归的最终结果和交付哈希统一记录在`output/valor_report_20261201/delivery.json`。不要用早期Preview/Verified中间构建代替最终`Verified_R2`。
- 最终发布源码全量回归：966通过、17子测试通过、0失败；1项旧Tk全屏Esc用例因Tcl/Tk初始化资源异常跳过，随后独立复测通过。全量在启动时收集，之后新增测试另由专项/独立测试覆盖，不重复合计数量。
- 一次并行GUI专项虽报告148通过但伴随Windows原生异常日志，不计为干净验收；相关2项独立复测通过，报告专测15通过。GUI测试应串行或隔离桌面会话，记录见`recheck_notes.json`。

实际Excel/WPS字体、物理打印分页、真实客户板图元密度和目标机原生CAD仍需工程验收；当前证据不宣称这些已完成。

## 9. PCB双路径资料报告

当前PCB测试程序除问题/图片页外，按输入生成“制造BOM核对”“器件坐标核对”“IPC端子核对”“PCB资料清单”。

- BRD模式仍使用原生哈希绑定BRD/BOM身份；导出`.art`、IPC356和器件坐标TXT读回参与检查，不修改客户BRD。
- 制造模式允许仅ODB++、ODB++＋BOM，无需BRD/CAD。BOM按所选step器件号、明确封装/料号/面别/DNP字段比较，称“制造器件核对”，不冒充BRD身份确认或SMT验收。
- 坐标页分别显示导入XY与制造原点XY和差值；未做平移/镜像，不把字段一致作为全板配准证明。不存在可靠位号时不生成虚构图片。
- IPC页按位号＋引脚比较网络名，一侧缺身份/网络则缺口；相同网络名不是物理连通证明。不同来源可在网络窗口切换，禁止按接近点给铜皮赋网。
- 多份制造几何独立检查并保留来源ID；版图来源下拉切换，量测不能在另一个frame定位。
- 本轮SMT执行禁用，综合报告后端代码保留但不是本轮已验证交付范围。

每次PCB执行保存独立`pcb-run-*/pcb_analysis.json`，原始产物和输入指纹继续验证；输出不能写进输入job目录。代码入口`application.pcb_materials.attach_materials()`，比较纯函数位于`domain/pcb_materials.py`。
