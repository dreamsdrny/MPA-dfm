# R20 · 顶部导航与单一执行入口

默认界面保持白色 MPA 风格，不采用 DFM/Qiao 的左侧导航。主导航仅五区：**数据源 / 检查 / 问题 / 版图 / 报告**。

## 分区与去重

- 数据源：正式 BRD/Gerber 输入、板厂/工艺条件、查看资料用途与环境。参数与结果分开，不再把结果挤在数据源旁边。
- 检查：同一份 PCB/SMT 结论卡、真实阶段点阵；SMT条件与明细、规则来源、走线工具仅在检查区显示二级导航，不增加主导航。
- 问题：保留原始制程比对、不符合/待复核筛选、坐标、覆盖缺口和R19孔工艺实测，不删除原始记录。
- 版图：保留来源绑定、图层、问题定位、全屏与独立窗口。
- 报告：唯一内容/格式导出入口，不复制总体结论卡和PCB单独导出按钮。

顶部执行区仅有一个范围下拉（PCB+SMT / 仅PCB / 仅SMT）和一个执行按钮。F5也走相同入口。页面切换不会改变范围或数据源；未读取资料、缺BRD的SMT、配置未就绪或后台任务占用时禁用。PCB与SMT原有服务及方法保留，但其页内重复执行按钮不显示。独立Gerber整体执行仍明确SMT未执行，不放宽放行条件。

总览与检查共用一个页面对象、一个点阵和一份进度说明，不复制状态仪表；来源全路径不在检查区重复打印；报告不再重复总结。底栏仍保留异常/任务说明，不能为了简洁隐去错误。

## 实现

- `src/ui/top_workspace.py`：顶部五区、检查二级导航、统一执行区；隐藏内部Notebook页签以免产生第二排主导航。
- `src/ui/dfm_dialog.py`：默认top布局、统一范围分发与可用性、原数据源/结果独立页面。
- `src/ui/smt_panel.py`：嵌入模式隐藏单项执行按钮及重复可用性状态；旧调用接口不变。
- `src/ui/progress_matrix.py`：结束时同步实际阶段计数，避免快速partial任务停止动画后仍停留0点。部分覆盖仍是缺口，绝不等于通过。
- `src/application/rule_templates.py` + `src/ui/rule_templates_dialog.py`：装配规则、孔工艺规则、BOM属性三个空白模板随EXE内置；数据源页「模板…」按需另存，绝不自动套用或凭模板放行。
- `MPA_DFM.spec` 收集三个模板，`tools/build_release.py` 不再向交付目录复制散模板；旧接口与规则判定不变。
- R19传统并排代码与R18侧栏代码保留（显式开发偏好`ui_layout=classic/sidebar`），未重写算法与报告判定。
- 修改前源码备份：`output/r20_ui/before_r20_20261130_130245.zip`。

源码标识：`20261130-Top-Navigation-Single-Execution-R20`。已按正式发行流程打包为独立R20 EXE；R19交付原样保留，不包含本次顶部导航。

## 验证与演示

新增 `tools/test_top_workspace_r20.py` 九个UI回归与 `tools/test_rule_templates.py` 四个模板回归，覆盖五区唯一导航、所有页面只有一个可见执行按钮、范围而非页签路由、忙时防重入、独立Gerber不启用SMT、输入变化禁用、960×640/1440×900、换肤、真实合成Gerber服务链路、孔工艺记录保留、快速partial进度，以及模板按需另存、内容仍为空白、未知模板拒绝。

实际截图/动图：`output/r20_ui/final/index.html`、`navigation.gif`。捕获工具：`tools/capture_top_workspace_r20.py`。演示走正式合成Gerber+NC服务：树脂孔12.7mil中心距不符合、内层铜连接关系未知保留待复核，`releasable=false`；不是客户板验收。

模板内置版本的最终全套 **674 passed、2 skipped、17 subtests passed**，249.17秒（`output/r20_ui/pytest_bundled.xml`），无失败。两处跳过均为本机Tcl初始化资源缺文件：单一定时器用例随后通过，页签用例再次独立复测通过（`bundled_skips_retest.xml`、`bundled_tabs_retest.xml`），不计成全套通过。源码指纹（289项，含入口、spec与构建脚本）与打包源码一致；静态高影响检查、编译、diff空白检查通过。

## 打包结果

### 当前推荐：R20 Bundled（模板内置）

- 目录：`delivery/Evan_MPA_DFM_20261130_Top_Navigation_R20_Bundled/`
- EXE：`Evan_MPA_DFM.exe`，40,839,023 字节（约38.95 MiB）
- SHA-256：`3002036d8e6cdab1d44d5d20df076f6da60aade7df4537776f3939f18d1e40f3`
- 目录仅3个文件：`Evan_MPA_DFM.exe`、`license.json`、`release.json`；不再附带装配规则、孔工艺规则、BOM属性散模板
- ZIP：`delivery/Evan_MPA_DFM_20261130_Top_Navigation_R20_Bundled.zip`，40,466,259 字节，SHA-256 `9489d0e100f0472cc27f9ed8a3676f1cf82e13e0c658ccadbdd5d7b285220664`；根目录同名文件夹、3个文件、不含`.md`。解压后 `--check-deployment` 与 `--check-templates` 均通过
- 模板入口：数据源页「模板…」可分别另存三个内置空白模板；模板不会自动读取或套用，仍须显式导入/绑定，未知规则保持未判定
- 许可证：2026-11-30 至 2027-01-28（60天），Ed25519签名并与EXE哈希绑定
- 打包自检 `--check-top-ui`：五区唯一主导航、三档执行范围、每页仅一个可见执行控件、检查区复用唯一进度/结论页面、白色主题和top布局全部为真（`output/r20_ui/packaged_bundled/top_ui.json`）
- 模板自检 `--check-templates`：三个模板可另存、JSON/CSV可解析、程序目录无散模板（`output/r20_ui/packaged_bundled/templates.json`）
- R19孔工艺自检 `--check-hole-process`：12.7mil树脂孔中心距不符合、最小中心距15mil、直径补偿0.05mm、L2/L3内层距离、未知网络保留review、`releasable=false`
- 实际打包GUI截图白色像素比例0.971；部署授权、有效/过期/错误EXE/缺授权/篡改授权、真实主窗、走线、SMT、查看器和Gerber报告全部通过（`output/r20_ui/release_bundled/verification.json`）。打包验收工具：`tools/verify_r20.py`

### 前一次 R20（模板外置，保留）

`delivery/Evan_MPA_DFM_20261130_Top_Navigation_R20/` 保持原样，含6个文件，EXE SHA-256 `372f8ffa…`，ZIP SHA-256 `c2d07646…`；仅用于追溯，不作为当前推荐包。新旧R20及更早交付均未互相覆盖，历史EXE哈希与各自`release.json`一致；R19 ZIP仍为11:50生成的`565ea932…`。
