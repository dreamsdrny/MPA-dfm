# R17：2026-11-30 六项审计问题修复

源码标识 `20261130-Audit-Consistency-Fixes-R17`。本轮修改代码与回归测试，**尚未重新打包 EXE**；R16 历史交付不包含本轮修复，不修改它的许可证或文件。

## 1. 结果与覆盖

- `pcb_coverage.coverage_rows` 不再根据字段/显示名称有对应行就计入已判定：只有真实有限值且 pass/fail/warn 的判定记录才计入。INFO / design=None 留为缺数据，保留所需资料。
- 能力项保留能力库 path、check_key、来源；`reconcile_inspections` 从逐路径 ledger 重建计数，不累加已覆盖计数。部分检查/已取得数据单独标识并继续计入缺口，重复 reconcile 幂等。
- item→issue 保留 `coverage_state / inspection_phase / decision_scope / field / 来源 / capability_path`，生成稳定 rule_id/issue_id，避免报告丢回“打开”。
- SMT 数值、对象、BOM、装配、补充 findings 的 fail 进入统一 `_analysis` 与综合文案；fail 不降级为 review，完整放行门槛不放宽。

## 2. 问题组与坐标成员

新增 `src/domain/finding_identity.py`：生成稳定 `rule_id / limit_id / finding_id`。阈值包含精确值（不再舍入六位）、单位、比较口径、规则版本；0 不当缺值，None 与 0 不混。

Gerber/ODB/NC attach 时先标记原始 finding，再由 issue 保存 `member_ids`。问题合并只合并成员 ID，并产生稳定 group_id；报告/图片根据成员 ID 取坐标，不按中文规则名重新猜。

旧快照兼容仅在缺成员 ID 时执行一次严格关联：名称或 rule_id、field、层、精确要求、单位、比较方向和明确来源必须一致，再固定成员 ID。未知元数据不擅自合并不同阈值。

回归包含同名同层 0.1/0.2 两组，各一条坐标，成员互斥；最终 Excel 的 Issue1/2 位号分别 R0/R1，不串页；真实扫描 attach 链路同样验证 ID 对应。

## 3. 查看器

- 请求/结果队列都为单槽 latest-only；新请求覆盖待处理旧请求，旧 revision 在计算前后丢弃，不再无界计算排队。
- 交互当刻递增 revision，而非等 debounce 后才失效；set_model 深拷贝、显隐写时复制，请求携带模型版本与视野、像素尺寸和显隐层 IDs。
- 滚轮后 180ms 自动 settle，补一次原画布分辨率帧；低清交互帧只做临时拉伸，不再因为尺寸不同触发低清补帧循环。回归验证停手后帧数稳定、实际画布尺寸恢复、Canvas 只有一张图项。
- 每层用独立透明掩模：外环涂色、孔清透明、再合成。上层孔显示下层铜，不擦成背景。按对象 bounds 剔除视野外多边形。
- 分析查看器在装载前后复核本轮输入指纹、原生导出清单和规则；旧来源变化直接拒绝。独立查看缓存打开前后台核对 SHA-256；分析输入变更时分析底图缓存失效。
- 全屏保存原窗口尺寸；Esc 先退出全屏，不立即销毁窗口。F11 切换。
- 仍为显示简化图，不用于制造量测；尚无大型客户板全屏帧率/目标机验收，不能宣称任何输入绝不卡顿。

## 4. 总览导入用途

Gerber / ODB++ 卡片新增“仅查看 / 参与本轮分析”和“应用所选用途”。默认仅查看，不悄悄改变规则输入。

参与分析必须先读取成功、来源校验通过：无 BRD 的 Gerber 进入独立 Gerber 正式导入；BRD 配套 Gerber 目前要求目录，并同步 SMT Gerber、撤销外部对齐确认。ODB 必须已有 BRD，采用时同步 PCB/SMT 路径与 step，`odb_confirmed=False`，仍执行原有门控。手工 Gerber/ODB 最终层冲突提示用户显式清除，不自动混用两版。

“仅查看”不会悄悄撤销此前已采用的分析输入，界面明确提示需在分析页清除。BRD 配套压缩包暂不自动持久展开：可仅查看或清空 BRD 后独立分析，不虚报已采用。

## 5. 进度、页签与布局

- 动画 start/advance/finish/reset 只保留一个 after 句柄；失败保存实际完成阶段数量，不把全部阶段写成 completed。跳过的可选阶段不因跳到后面自动算成完成；正常结束单独记录 skipped，进度填满不是制造通过。
- 整体 SMT 的 sources/rules/geometry/assembly 回调通过应用服务接回总览队列；单独 SMT 失败进入红色执行失败，不在过期结果上宣布完成。
- 缺口使用真实状态判断：geometry_coverage 全为 measured 不因列表非空变黄；SMT 的 missing/partial/errors 也参与。
- ResultPanel 保存 location_tab/component_tab 控件引用；定位、器件页改标题、Gerber 隐藏页都不再依赖旧数值索引。
- 新用途控件触发的 FlowBar Configure 重入问题改为延迟合并布局，避免 update_idletasks 内同步布局循环。测试验证真实窗口映射后布局收敛。

## 6. 报告

- PCB workbook 只建一次问题组，综合报告复用同一组与成员；综合报告只保留一个全局 `Issue summary` 图片归属，PCB/SMT 明细保留，链接指向实际 PCB_Issue 页。待办 PCB 部分也复用分组，不重新堆原始同类行。
- 每个问题组只截一张代表图，不在链接明细页重复贴图。原始发现不删除、判定/严重度计数不因展示合并改变。
- SMT 问题汇总也按规则/面别/采用阈值/单位分组，并链接到该组全部成员明细（位号、引脚、X/Y、来源）；综合报告的成员页不重复贴图。
- 移除 3000 行硬截断，Issue 页列出该组全部坐标/位号/引脚；测试使用 3105 条并保存后回读，末条 R3104 在对应页。
- 明细页显式 header_row=8、preserve_records，通用排版不拆坐标记录，最终冻结保持 A9，过滤范围与原始行一致。
- 初始点阵按实际映射尺寸重绘，避免窗口创建时 1×1 几何导致灰点不可见；新增 90 个灰点均位于框内的 GUI 断言。
- 代表图引用用真实超链接，不靠固定行号文字；通用排版插续行时更新内部目标链接。

## 测试

新增 `tools/test_audit_fixes_r17.py`，覆盖真正 item→issue→workbook、空值覆盖、partial 幂等、四类 SMT fail、阈值互斥坐标、扫描 ID、透明孔、多源变更拒绝、3105 行导出、全屏、滚轮停高清、队列上限、单一定时器、导航、显式输入用途、整体阶段透传与布局收敛。

现有测试同步从旧错误假设迁移：允许 ledger 部分检查、不再期待三份综合图片汇总、导航按页签引用断言；不把减少测试断言作为修复。

验证记录：`output/r17_validation/`。新增专项 **27 个用例**。最终全套 **629 passed、2 skipped、17 subtests passed**，303.23 秒（`pytest_final_all.xml`）；两处跳过是本机 Tcl 初始化资源缺文件，分别为单一定时器和总览导入用途，随后各自独立 **1 passed**（`tk_retest.xml`、`purpose_retest.xml`，不把跳过冒充通过）。查看器+全部新专项组合 **37 passed**（`viewer_final.xml`，无跳过）；修复组合 **61 passed**（`focused_complete.xml`）。新增慢渲染阻塞压力用例验证 30 个连续视野不会计算 29 个过期视野；只有阻塞中的原帧与最终视野可被计算。更早中断的运行保留日志，不计入通过。源码静态高影响规则检查通过，编译通过，diff 无空白错误（已有 LF/CRLF 提示）。

实际源码 GUI 截图与帧状态：`output/r17_validation/gui/`，合成 6 层 Gerber 停止滚轮后画布与 PhotoImage 同为 **782×689 px**、interactive=false、队列 maxsize=1。透明层示例、阈值隔离 XLSX、摘要与覆盖证据在 `output/r17_validation/evidence/`；简单合成场景 1600×1000 渲染约 0.042 秒，仅是本机该样例，不能当大板性能保证。

**未执行真实 CAD、真实 ODB++/STP 联合制造放行或新 EXE 验收。导入/执行/报告/进度成功不等于板级放行，partial 与缺资料继续阻断。**
