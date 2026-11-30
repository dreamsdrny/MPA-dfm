# MPA-DFM.0.0.1 · 多资料检查与单文件授权

## 数据源与判定

- 数据源页增加 ODB++、BOM 路径与显式导入按钮，BOM支持CSV/XLSX/XLSM/TSV/TXT；仍用原始BOM解析器，主副料不猜面别/DNP。
- BRD为设计主资料。已导入Gerber与ODB++分别执行各自几何/对象检查，BOM与BRD位号/属性核对，并独立核对ODB++身份；不让ODB++覆盖BRD身份。不自动按文件名寻找/采用附近客户文件。
- 仅Gerber、仅ODB++都可独立分析其支持的项目，不依赖BRD/Cadence。Gerber缺器件/网络身份时BOM只能数据质量/待复核，不能假装完成CAD匹配。
- 仅BRD时仍尝试后台extracta与原生制造资料导出；缺导出器时可返回明确的部分BRD参数结果，`geometry_executed=false`，制造几何缺口和不能全板放行不会消失。服务旧默认严格模式仍保留，本GUI显式开启部分资料模式。
- 同时导入Gerber/ODB++不自动证明同版/同原点。分别检查、保留来源，不把一份文件的孔/盘拿到另一份文件量距；未验证不生成Allegro跳转命令。查看器按来源筛选问题标记，不把另一来源的坐标叠上来。
- 整体PCB+SMT仍走一份快照。PCB检查全部显式来源；SMT最终制造层明确优先选ODB++（存在时），不混合未对齐的Gerber/ODB++几何，配准未知继续待复核。没有BRD时PCB可以执行，完整BRD绑定SMT流程仍明确未执行；ODB/BOM身份与对象初筛不等于全套SMT认证。
- 问题页新增「BOM / CAD 核对」明细。BOM冲突同时进入原制程比对与问题清单；PCB报告新增BOM与CAD核对、BOM核对问题工作表，CSV/TXT保留核对记录。缺数据/部分覆盖不判通过，R19的15mil树脂孔中心距、补偿、内层铜距与盲埋孔政策不变。
- 加入第一份BRD时保留已显式导入的补充资料；切换已加载BRD时清空旧板数据。导入/分析期间输入变化会丢弃旧快照；导出前重新验证所有来源指纹。

## 内置授权与发行信息

交付仅 `MPA-DFM.0.0.1.exe`，不再附带`license.json`、`release.json`或模板。

为避免「EXE包含自己的哈希」循环，签发流程先生成完整PyInstaller程序，再对授权区前的全部EXE字节做SHA-256，签署包含此前缀摘要、长度、授权信封与发行信息的Ed25519信封，附在EXE末尾。程序固定公钥与签名配置均继续验证；启动校验前缀摘要、授权签名、程序绑定和日期。缺失、篡改、错误程序、未生效、过期均拒绝，内置模式不接受外部license替换。

授权有效：**2026-11-30 至 2027-01-28**（含到期日，共60个日历日）；2027-01-29起拒绝启动。业务主窗运行期间定期核对日期，执行与导出入口也核对，到期提示并关闭。离线依赖本机日期，不能承诺防止系统时钟回退、管理员修改/补丁或虚拟机快照等攻击；若需可靠防回拨需可信时间服务/硬件，未声称已实现。

签发私钥仅在独立管理员目录，未进入EXE。发行审计副本留在管理员目录，完整EXE/ZIP摘要留在验证目录。旧外置授权发行方式作为构建可选模式保留，历史交付不修改。

## 当前交付（推荐）

- 目录：`delivery/MPA-DFM.0.0.1_SingleFile_Final_20261130/`
- 文件：`MPA-DFM.0.0.1.exe`，**40,881,701字节**
- EXE SHA-256：`ccd26fd03a89361cc8d88b129de56dc4eac134c475bf4bdb1d120e210c19e465`
- ZIP：`delivery/MPA-DFM.0.0.1_SingleFile_Final_20261130.zip`，**40,506,797字节**，仅含一个EXE条目
- ZIP SHA-256：`5d45109cb59af6d01de34da2a8db156e7d4ac26f1da368f1c8aa615e3bdc42f4`
- 构建标识：`20261130-MPA-DFM.0.0.1-Multi-Source-Embedded-License`
- 中间构建目录不作为推荐交付；本次最终目录与以往交付不互相覆盖。

## 验证与限制

- 新增`test_source_bundle.py`、`test_source_bundle_ui.py`、`test_embedded_release.py`；覆盖真实ODB/Gerber/BOM解析与报告、BRD多来源、不误叠坐标、来源变化拒绝、BRD部分输入不放行、GUI主窗到期与内置授权完整性。
- 最后多来源/服务/UI组合29项通过；此前层次/服务/授权等71项通过。四项最新GUI/到期/来源筛选/定时器专项通过；最终交付专项36项全部通过（`delivery_contracts.xml`）。
- 最终源码全套 **702 passed、1 skipped、17 subtests passed**，323.57秒，无失败（`output/multi_source_embedded/pytest_release_snapshot.xml`）。跳过为本机Tcl初始化缺文件，单一定时器独立复测通过（`final_timer_retest.xml`），不计为全套通过。297项源文件指纹与构建快照一致。
- 当前EXE内置授权验收：有效、过期、未生效、错误EXE、篡改、缺失；真实主窗、15种页面/尺寸组合、模板、R19孔工艺、多来源GUI、走线、SMT、查看器与Gerber报告全部通过。证据为`delivery_verification/verification.json`。
- 已将ZIP解压到独立临时目录，确认只有一个EXE，无外置JSON，部署检查通过。
- 实际界面：`screens/sources_all.png`、`screens/bom_results.png`、`screens/source_bundle.gif`；当前打包GUI：`delivery_verification/singlefile_gui.png`。
- 截图/验收均使用合成资料，不是客户板制造验收。部分解析、未知规则、缺CAD/工艺/配准均保留缺口，不承诺完整DFM/跨层DRC或全板放行。
- 本次变更前源码备份、16个历史EXE/ZIP指纹基线在`output/multi_source_embedded/`；旧交付指纹保持不变。改动范围为导入/编排、显示、授权与报告；无自动移动via或修改客户设计。
