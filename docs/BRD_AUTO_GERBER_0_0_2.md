# MPA-DFM.0.0.2 · 读取BRD后自动导出与比对

## 行为

- 原版本读取BRD只填入参数，点击执行才导出。本版在BRD结构/版本成功验证后，自动排入后台原生流程：extracta提取 → 新Gerber/NC Drill/NC Route/ODB++导出 → 按可用资料检查 → 显示比对结果。
- 默认启用，无需再点一次执行。默认顶部范围PCB+SMT时复用同轮资料继续SMT；仅PCB时只执行PCB。即使选择仅SMT，导入BRD的制造预处理仍执行PCB导出/比对，不把SMT按钮当作导入路由。
- 每次成功读取强制使用新一轮原生制造导出，不复用上一轮Gerber。已显式导入的补充资料保持独立来源的附加检查，不替代本轮原生Gerber。
- 导出/分析均在工作线程，Tk只接收结果。排队/运行期间执行入口禁用，防重入。读取失败、文件版本/输入变化、换板或关闭会取消过期排队任务；工作开始后仍走既有快照校验与旧结果拒绝。
- 数据源页新增自动处理状态与「本轮自动Gerber」目录/失败原因。输出在程序旁`output/PCB_Manufacturing/manufacturing-*/gerber/...`下；每轮独立目录，可在结果/报告查看图层、来源与问题。
- BRD导出在隔离副本上执行，校验源文件与产物指纹，不改客户BRD，不移动via。Flex缺铜层修复、BOM/ODB++协同、未知不放行、R19孔工艺、内置模板和内置签名授权保留。

## 必需环境与失败边界

真实BRD生成Gerber仍依赖本机可用的Cadence `artwork.exe`、有效许可、板内Artwork films/RS-274X定义；extracta/NC/ODB++分别依赖各自工具。程序会自动调用，不代表能在缺少工具或定义时凭空生成底片。

导出失败时保存阶段日志、显示原因和覆盖缺口，仍可比较可靠的部分资料，但不把NC-only/BRD参数结果称为完整Gerber检测成功，不升级全板放行。

测试/诊断构造器提供显式`auto_process_brd=False`以隔离仅导入/路由的旧测试，不是生产默认，也没有增加第二个可见执行按钮。产品默认`True`；新增专项使用默认自动流程，不手动调用执行。

## 代码与交付

- 新模块`src/ui/brd_auto_flow.py`；`dfm_dialog.py`成功读取回调排队，复用既有`_run`与应用服务；没有第二套制造判定算法。
- `src/ui/brd_auto_diagnostic.py`使用真实GUI/工作线程/解析/规则/报告，只有合成BRD读取和原生导出器模拟；从不对客户板伪造导出。
- 程序：`delivery/MPA-DFM.0.0.2_AutoGerber_20261130/MPA-DFM.0.0.2.exe`
- EXE：40,897,071字节；SHA-256 `f7fa304cae3785998ee85f6310509b9a182282b0dd8f74ac37a44725ab5ab8f9`
- ZIP：`delivery/MPA-DFM.0.0.2_AutoGerber_20261130.zip`，40,522,348字节；SHA-256 `69d45e952368ac33ad025112203596d06bce46f541537beb7a48e82c79242194`
- 交付仅一个EXE，授权/发行信息/模板均内置，2026-11-30至2027-01-28有效；离线期限依赖系统时间，未声称防恶意回拨。
- 构建标识：`20261130-MPA-DFM.0.0.2-BRD-Auto-Gerber-Compare`。旧`0.0.2.exe`和更早交付均不覆盖。

## 验证

- 新增9项GUI回归：Flex/Rigid自动原生导出与比对、后台线程、每次单次启动、导出失败保留缺口、输入变化取消、非法BRD拒绝、保留附加来源但强制新导出、整体范围、清空板路径取消，以及PCB+SMT整体流程真实服务复用一次导出和同轮run_id。
- 最终全套 **733 passed、1 skipped、17 subtests passed**，363.32秒，无失败（`output/brd_auto_0_0_2/pytest_final.xml`）。跳过为本机Tcl初始化缺文件，定时器独立复测通过；全套收集后新增的真实整体流程用例也独立通过，两项共2通过（`overall_and_timer.xml`），不冒称全套已覆盖新增用例。
- 初轮自动处理/旧工作台/Editor/架构组合72通过、1处Tcl环境跳过；后续自动/Flex/多资料组合43通过、1处Tcl初始化跳过，跳过的Flex自动用例独立复测通过（`flex_auto_retest.xml`）。产品源码在构建后未再改动。
- 实际EXE `--check-brd-auto`：Flex与Rigid均在成功读取后自动启动，未手动执行，分别生成4个合成Gerber、真实几何检查、输出报告，源未变、无GUI回调错误，仍`releasable=false`。证据`packaged/brd-auto.json`。原生导出器为明确合成模拟，不是客户板/Cadence许可验收。
- EXE有效/过期/未生效/错误程序/篡改/缺失授权、业务主窗、15种页面/尺寸、模板、R19孔工艺、多资料/BOM、走线、SMT、查看器、Gerber报告、Flex缺铜层专项均通过（`packaged/verification.json`）。
- ZIP解压到独立临时目录后只有指定名称EXE，无外置JSON；部署检查通过。
- 静态高影响检查、编译通过；301项构建源指纹在`source_hashes.json`。修改前备份及24个历史EXE/ZIP指纹在`output/brd_auto_0_0_2/`，历史产物未改变。
