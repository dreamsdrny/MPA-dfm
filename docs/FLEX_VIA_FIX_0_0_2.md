# 0.0.2 · Flex 分析「过孔需要有效 id 和铜层 layer」修复

## 已确认原因

用户日志 `Evan_DFM_crash.log` 中2026-11-30 15:56:01、15:59:08、16:04:49三次报错路径一致：

`pcb-analysis → manufacturing_workflow.analyze_brd_manufacturing → NC-only scan_layout_checks → pcb_geometry.supplemental_checks`。

该路径在未取得可用Gerber分析结果、但NC Drill/Route已导出时，用空铜层集合继续钻孔检查。BRD后台提取已有合法过孔id和层号，旧代码却将「对应铜层图形不存在」和「id/层号格式错误」合成一个异常，终止整轮分析。这不是Flex制程能力不合格；Rigid在同样缺铜层条件下也能复现。为什么该客户Flex输入未取得Gerber，现有崩溃堆栈不能确定，仍需原生导出阶段日志/Artwork配置才能确认，不能声称本修复已解决厂商导出器配置。

修改前新增回归真实重现：10失败、5通过；包含Flex/Rigid和原生NC降级路径（`output/flex_fix_0_0_2/before_fix.xml`）。测试中模拟原生导出，实际执行几何算法与报告链路，不读取客户板。

## 修改

- `src/domain/pcb_geometry.py`：分开验证id、正整数layer和轮廓，再关联最终铜层。缺对应铜层时跳过该层对象量测，记录`via_copper_layer`覆盖缺口（数量、层号、部分id示例）和错误说明；有可用铜层的对象继续检查，不把缺铜层伪装成通过。
- 非法id、bool/字符串/非正整数层号、重复id/layer、缺失/非有限/无效轮廓继续拒绝，不能以忽略异常绕过资料校验。
- `src/application/manufacturing_workflow.py`：NC-only分支不继承前一批铜层的对齐许可，对BRD盘/过孔/孔对象取消铜图形对齐标志；NC工具孔径等独立检查继续，不在无铜底片时强行做跨文件量距。深拷贝的options不修改调用方输入。
- 不改变PCB板型、板厂规则、Flex覆盖膜政策、R19 15mil中心距/补偿/内层铜/盲埋孔规则。BOM/多资料、五区GUI、内置模板与签名授权继续保留。

## 新交付

- 程序：`delivery/MPA-DFM_0.0.2_FlexFix_20261130/0.0.2.exe`
- 大小：40,886,491字节
- SHA-256：`056add4a6c9de223eaf3f412e84bfd2721b230b7cf131ae1f8ceadfe5ad3ccae`
- ZIP：`delivery/MPA-DFM_0.0.2_FlexFix_20261130.zip`，40,511,426字节
- ZIP SHA-256：`dd916933492a5c1fa58ffdd1aaa95af9e881c51d2d7c50432d694e45242897f0`
- 交付仅一个EXE；授权、发行信息、模板仍内置。有效期2026-11-30至2027-01-28，保持原60天机制；离线日期依赖系统时间，不承诺恶意回拨抵抗。
- 构建标识：`20261130-MPA-DFM.0.0.2-Flex-Via-Missing-Copper-Fix`。
- 变更前备份：`output/flex_fix_0_0_2/before_*.zip`；历史EXE/ZIP指纹基线`historical_hashes.json`共22项。所有历史交付不覆盖、不删除。

## 验证

- 新增23项回归，覆盖Flex/Rigid、无铜、缺单层铜、有效对象仍检出明确违规、非法id/层号/轮廓、NC降级与导出报告。孔/制造链路专项 **57通过**（`final_contracts.xml`）；层次/R19/首轮修复组合73通过。
- 修复/R19/铜厚叠构/原有几何/PCB服务/多资料组合 **94通过、13子测试通过**，无跳过（`compatibility.xml`）。
- EXE新增 `--check-flex-vias`，先执行完整内置授权检查，再运行Flex/Rigid各两条合成路径。NC仅有钻孔、部分Gerber缺对应铜层均完成并保留missing，`releasable=false`（`packaged/flex-vias.json`）；不启动CAD、不读取客户设计。
- 实际EXE GUI服务验收：Flex/Rigid均从合成缺铜Gerber导入→分析→报告，布局稳定、来源未变、无回调错误，缺铜仍不能放行（`gui_acceptance/verification.json`）。
- EXE授权有效/过期/未生效/错误程序/篡改/缺失，真实主窗、五区尺寸组合、模板、R19孔工艺、多资料/BOM、走线、SMT、查看器、Gerber报告验收均通过（`packaged/verification.json`）。
- ZIP已解压到独立临时目录：只有`0.0.2.exe`，授权部署验证通过，无外置JSON。
- 静态高影响检查、编译、diff空白检查通过。298项构建源指纹存于`source_hashes.json`。
- 完整回归 **720 passed、6 skipped、17 subtests passed**，372.33秒，无失败（`output/flex_fix_0_0_2/pytest_final.xml`）。6处跳过均为本机Tcl/Tk初始化缺文件：compact GUI五项随后5通过、定时器独立1通过（`compact_retest.xml`、`timer_retest.xml`），跳过不计作全套通过。合成验收不代表客户Flex板全板制造放行。
