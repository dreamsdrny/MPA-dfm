# 报告图片与联合提示中文化修复

输入：`C:\Users\SZV01201\Downloads\S-860-000548_ODB  _Rev_A-DFM.xlsx`。

## 根因

1. 原问题使用`copper_L1/copper_bottom/mask_top`，缓存制造层使用`TOP/BOTTOM/SMT/SMB`，缓存还遗漏了`copper_index/side`。图片层匹配失败，旧逻辑却返回Profile板框，导致多个问题“只有板框”。
2. SMD盘内孔检查只输出坐标、位号，未传递pin、孔ID及参与判定的焊盘/孔轮廓。无法据此在图片中表达实际盘孔相交。
3. `product_identity/coordinate_registration/joint_native_object_scope/joint_electrical_scope/joint_parse_scope`是资料/覆盖条件，不是直接物理设计缺陷，却混在Issue页中且显示英文代码。

## 修复

- `src/adapters/report_geometry.py`：在同一来源、同一坐标系内，按原始层名、明确层号/面别或原始成员路径匹配层。保留大小写/路径分隔符兼容；不按板框尺寸、文件相似名或最近器件跨文件猜配准。
- `src/application/deep_manufacturing.py`：报告几何缓存保留层号、面别及钻孔跨度。旧快照可用同源原始路径回找，但不会返回仅有板框的“假问题图”。
- `src/adapters/issue_pictures.py`：无问题层或该位置只剩板框时，明确不生成图片；同面阻焊/锡膏可叠加对应铜层，开窗用边界而不是遮住铜。盘内孔图显示金色铜盘、青色孔边、暗红交叠区及位号/引脚；总览与局部分别缩放。
- `src/domain/pcb_design_checks.py`：SMD盘内孔保留参与判定的真实WKB轮廓、pin、孔ID和跨度；孔已知不触及该铜层时不报此面盘内孔，跨度未知仍保留复核。
- `src/domain/joint_labels.py`：集中中文名称及解释；引擎稳定键不改，原始JSON仍可审计。
- 资料提示在评审/交付报告中移入“分析依据”，不再占Issue页；可选“检查范围与缺口”仍可完整列出。确认fail/conflict不隐藏、不降级，不改变制造放行结论。

| 代码 | 中文含义 | 处理 |
|---|---|---|
| product_identity | 资料板号与版本一致性 | 未确认→资料提示；已确认版本冲突→仍保留不符合 |
| coordinate_registration | 多来源坐标对齐 | 未证明原点/旋转/镜像/单位一致，不能叠图 |
| joint_native_object_scope | BRD原生对象获取范围 | BRD自身引脚/焊盘未取全，不能由ODB自动冒充 |
| joint_electrical_scope | 联合开短路检查范围 | 缺已对齐网表/铜/孔证据，表示未完成，不是已发现短路 |
| joint_parse_scope | 制造资料解析范围 | 未支持/未解析对象导致的覆盖限制 |

## 实际附件验证

- ODB：`S-860-000548_ODB  _Rev_A.tgz`；SHA-256 `f71d6ae619d04b83c567225a817c8c199d529f0c84367cb89f1e50c3db32052f`，与原报告记录一致。
- U2.7：使用BOTTOM中该引脚的存活铜盘及`DRILL:571`真实孔重绘，不从坐标猜对象。
- 成型线避铜：原坐标X=74.847249、Y=161.259411，正确显示TOP铜及Profile板框，不再只有板框。
- 示例图片及验证位于`output/report_picture_review/`。
- 报告呈现修订副本：`S-860-000548_Rev_A_DFM_图片中文修正版_R2.xlsx`。保留原报告结论、全部记录及联合台账，不执行/宣称新一轮整板DFM，不修改原附件和ODB。

## 验证范围

新增测试`tools/test_report_picture_review.py`覆盖层号/面别别名、旧缓存路径、错误坐标系、禁止板框冒充、盘孔颜色/局部缩放、中文解释、资料提示迁移及fail冲突不被合并隐藏。

- 新增专项16项通过；关联报告/几何/联合分析/架构测试163项通过，后续关联136项通过。
- 修订工作簿已检查：原17类评审项变为12类问题＋5类资料提示；保留2131条问题明细＋5条提示＝原2136条记录。SMD盘内孔明细现有总览/局部2张图，12类汇总中11类有局部图；层数参数项不伪造图。
- 原报告结论仍为“不通过（存在不符合项）”，原分析依据及联合台账完整保留；工作簿链接有效、无可执行单元格公式。
- 像素验证确认真实U2.7局部图包含440851个铜色像素、648个孔边像素，避免把仅有板框视为修复成功；证据`actual_picture_checks.json`、`repaired_workbook_checks.json`。
- 最终全量回归通过：161模块、2816项，**2805通过、0失败、0错误、11跳过**，回归前后源码一致。11项跳过均为旧Tk/Tcl初始化资源不可用，逐条原因在`output/report_picture_review/regression/skipped_details.json`，不计为通过。

本轮只修改代码并提供报告呈现修订副本；未覆盖已交付的`delivery/EQ_PCB_DFM_0.0.2.exe`。使用旧EXE重新分析不会自动加载本轮源码修改，需要另行重新构建后才适用于可执行程序。
