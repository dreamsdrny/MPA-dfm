# BRD 主导的七阶段检查流程

本版源码与新交付实现同一条 Rigid/Flex 流程。BOM 是可选输入，不导入不会阻止 BRD 和制造资料检查。

## 流程与代码位置

```text
① 已导入BRD + 可选BOM
② BRD有效性/导入签名/内容哈希 → 本轮设计快照
③ extracta 提取原生器件、叠构和可用对象
④ BRD参数/对象证据检查 + BOM/BRD器件核对
⑤ 同一BRD隔离副本自动导出 Gerber、NC Drill、NC Route、ODB++
⑥ 实际制造几何检查 + 同源导出一致性核对
⑦ 统一问题、范围、来源、结论和可导出的报告快照
```

- 协调器：`src/application/brd_pipeline.py:run_brd_pipeline`。UI 只捕获普通值和传递进度/提取结果队列，不再自己实现整套 PCB→BOM→SMT 编排。
- PCB 及阶段顺序：`src/application/pcb_workflow.py`。原生模式先生成设计/BOM检查结果，再传给 `manufacturing_workflow.py`，避免导出后才进行 BOM 核对。
- 提取：`src/adapters/extracta.py`。重复位号原对象保留，提取完整性降低；不静默取第一条。
- 导出：`src/adapters/manufacturing_export.py`。使用 Cadence/ODB++ Inside 原生工具及新的独立输出目录；各阶段记录同一 BRD 哈希，产物必须纳入当轮哈希清单。客户 BRD 不保存、不移动 via。
- 一致性：`src/application/export_consistency.py` 只读取本轮产物并前后验哈希；`src/domain/export_consistency.py` 执行纯比较。正式后台重解析/几何运行在受超时与取消保护的隔离子进程。

## BOM 核对合同

BOM 读取支持 CSV/TSV/TXT/XLSX/XLSM。主工作台使用审查模式，**保存错误证据而不是自动修正或因常见数据问题整表丢弃**。原 `read_bom(strict=True)` 等兼容接口保持原严格行为。

| 情形 | 行为 |
|---|---|
| BOM 有、完整 BRD 原生清单无普通器件 | 明确差异，需检查漏放或版本；不使用 ODB++ 补位 |
| BRD 有、BOM 无 | 双向列出；明确贴装普通器件且清单完整时报告不符，未知贴装/特殊对象待复核 |
| BOM/BRD 重复位号 | 报告重复，不计为已核实；保存原记录/原始行；明确主副替代料不当成重复装配 |
| 料号、封装、面别差异 | 可比值双方明确时比较；缺字段为 missing，不计为一致 |
| DNP | 只有双方明确布尔状态才可判一致/冲突；BRD未提取DNP时不默认贴装 |
| 数量 | 保留原始行、声明数量、展开位号数及状态；不符/负值/非整数/非数值明确报告 |
| 位号范围 | 仅同前缀、升序、明确的 `R1-R4` / `R1~4` 等有界展开；跨前缀/逆序拒绝，不猜测 |
| 未导入 BOM | 明确标记该核对跳过；不伪造匹配结果，不阻止设计与制造检查 |

特殊对象用明确属性分类，不以位号前缀或描述关键词猜测：

- `object_role=mechanical`：机构件；
- `object_role=fiducial` 或明确 `global_mark`：定位标记；
- 明确 `dnp=true`：不贴件；
- 其余为普通器件，但未知字段仍需复核。

特殊对象缺失或常规属性差异不自动升级为普通器件 Layout 硬错误；数量、重复数据问题仍单独报告。只有 BOM 自己声称特殊对象，不证明 BRD 中的对象存在或相符。

内置 BOM 空模板已增加 `quantity/object_role`。BRD 仍必须是当前哈希绑定的原生器件清单，旧阅读器截断列表、对象JSON、ODB++库存不得代替。

## 导出一致性：哪些已经检查，哪些仍有条件

1. **阶段来源/文件完整性**：四类导出阶段同一 BRD 哈希；成功产物必须存在、位于本轮输出目录、哈希未变化。
2. **铜层数**：BRD 明确层数与本轮 ODB++ 层数比较。
3. **器件身份**：原生 BRD 与本轮 ODB++ 的位号、面别、可取得料号，以及双方明确 DNP 比较。这是导出一致性，不是改成 BOM 对 ODB++。
4. **器件坐标/对应铜层**：仅在明确原点/旋转/镜像合同后执行；Gerber自身需要已验证 BRD 对齐，补充资料 `native_odb_alignment_confirmed:true` 才授权 ODB++ 空间核对，不能仅凭同一源哈希认为对齐。铜层做双向0.004mm近似包含比较，不作完整网络DRC。
5. **BRD/NC孔**：有实际 BRD 孔径/中心、同原点 NC 时对明确子集核对；槽孔、未知跨度、额外孔及清单完整性仍待复核，不从 padstack 名称猜尺寸。候选/输出预算耗尽仍不完整。
6. **多 step/未知符号**：需明确 `native_odb_step` 或修复导出资料；不默认选择拼板，不把部分解析当整板一致。

普通 BRD/Gerber 无法给出层间实际偏差、树脂塞孔实际深度、成品油墨厚度。相同 BRD 导出的 Gerber/ODB++ 一致也不证明设计意图正确。树脂填孔 via 到确认非树脂大孔仍为 **15 mil = 0.381mm 中心距**。

## 界面、结果与报告

- 保持白色“数据源、检查、问题、版图、报告”五区及单一可见执行入口。
- 如需首次BRD读取后自动执行时就包含BOM，可先导入BOM再读取BRD；也可在BRD读取后导入/更换BOM，再点击同一个执行按钮。更换BOM会使旧分析结果失效，不能沿用旧报告。
- 增加真实阶段进度及结果中的 `workflow_stages/design_snapshot/export_consistency/bom_optional`。
- XLSX 增加 `BRD七阶段流程`、`同源导出一致性`、`BOM数量与重复`；BOM行附分类。CSV/JSON及其他报告沿同一结果输出。
- “阶段执行完成”不等于“该阶段无问题”；失败项优先，部分检查和未知资料不能获得全板制造放行。
- 原生工具缺失或许可/Artwork定义不满足时，保留已完成检查，明确标导出缺口，不生成假 Gerber/ODB++。

## 验证与运行条件

- 新专项：`tools/test_brd_pipeline.py`。Rigid/Flex 各验证有BOM/无BOM；阶段顺序、数量、重复、特殊分类、文件变化、未配准拒绝空间比较及报告字段。
- 打包自检：`MPA-DFM.0.0.2.exe --check-brd-pipeline <程序目录外的结果.json>`。仍先验证内置签名授权；使用合成BRD哈希夹具与模拟导出生产者，实际解析和规则继续执行。**不冒称运行了真实Cadence或客户板验收。**
- 用户只需一个EXE，不要求外置授权/模板JSON。自动原生导出仍需本机安装可用 `extracta`、Artwork、`nctape`、`ncroute` 及 `brd2odb` 等工具和对应许可；EXE不能替代这些商业CAD工具。
- 当前没有新增真实客户 BRD/BOM/Gerber/ODB++ 验收数据；须在目标Cadence版本和同版客户资料上做最终业务验收。

## 本次开发验证记录

- 改动前源码、文档与模板备份：`output/brd_pipeline_20261130_192704/before.zip`；此前 BRD-BOM 交付 EXE/ZIP 的哈希基线已记录且复核未变化。
- 新流程/导出/进度专项：`build_gate.xml` 35 项通过；GUI、来源、BOM、取消及架构组合：`gui_business_gate.xml` 108 项通过、2 项本机 Tcl/Tk 初始化跳过，`gui_retest.xml` 两项均独立复测通过。
- `final_source_diagnostic.json` 验证 Rigid/Flex 各有BOM、无BOM共4条流程，四种导出生产者为模拟，实际解析/比较/报告执行；4份 XLSX 均回读确认七阶段及一致性记录，见 `report_readback.json`。
- CSV/TXT/JSON 另行导出回读，七阶段、同源导出核对、BOM数量记录和2个核实位号均保留，见 `cross_format/verification.json`。
- 实际Tk界面截图：`screens/index.html`，无回调异常；清楚标注合成验证，展示BOM核实、未导入BOM的跳过状态、七阶段及960×640尺寸。
- 真实Tk单入口按钮在有/无BOM两种输入下实际触发七阶段工作流（原生生产者仍明确模拟），无回调错误，见 `gui_pipeline_acceptance.json`；不是只把构造结果放到表格中截图。
- 中间全套 `full_initial.xml`：815 通过、1失败、1个Tcl/Tk环境跳过、17子测试通过。失败为旧测试固定八/十二个进度阶段，与新增阶段不一致；已按当前阶段表更新，并保持“未知阶段不能推进”的业务断言。后续专项复测通过，最终全套另记。
- Ruff高影响检查与新增模块F类检查、compileall、Windows CRLF口径diff检查、`pip check` 通过。源码/配置/模板447份内容指纹保存在 `source_hashes.json`。
- 后续完整回归 `final_regression.xml`：**826 通过、17 个子测试通过，0失败、0跳过**，372.97秒；最后另增的属性冲突不重选、空数量不匹配专项 `final_added.xml` 两项通过，包含这两项的交付源码全套另记，不把它们冒计进826。
- **交付源码最终全套** `delivery_regression.xml`：**827 通过、17 个子测试通过、0失败，1个本机Tcl/Tk初始化跳过**，375.11秒。跳过项为按问题来源路由定位，已在 `delivery_skipped_retest.xml` 独立复测 **1通过、0跳过**（2.67秒）。不将完整回归冒写为零跳过；本次EXE/ZIP内容无需因测试完成而重建。

## 本次新交付

- 程序：`delivery/MPA-DFM.0.0.2_BRD_Pipeline_20261130/MPA-DFM.0.0.2.exe`，40,989,533字节，SHA-256 `ce42ef990718c40aeba06b71777cf2f909a4bbacb2a224afb4a5ba73611a800b`。
- 压缩包：`delivery/MPA-DFM.0.0.2_BRD_Pipeline_20261130.zip`，40,613,469字节，SHA-256 `84d5116eabde2d82f4dc46fbb814a78b2e85d1105f94d05d21c1be4c9e75eb61`。ZIP内只有一个EXE，授权/规则/模板内置，无运行必需外置JSON。
- 构建标识：`20261130-MPA-DFM.0.0.2-BRD-Seven-Stage-Pipeline`。Ed25519内置发行/授权签名绑定EXE前缀内容；有效期2026-11-30至2027-01-28。不是Windows Authenticode证书签名，不承诺离线防系统时钟回拨。
- 可选合成BOM示例：`delivery/MPA-DFM.0.0.2_BRD_Pipeline_Examples_20261130.zip`，1,376字节，SHA-256 `75aea3bd245ebcfb2c4220de8c3be2d59118c644f630cf1737d897abf9f13ff5`。不含客户设计、有效Cadence BRD或可执行CAD工具，不是运行依赖。
- 已从交付ZIP解压至独立空目录，部署验证及七阶段四情形自检均通过，目录仍只有EXE：`output/brd_pipeline_20261130_192704/zip_acceptance/verification.json`。
- 新EXE完整验收 **20组均符合预期**：有效/过期/未生效/程序不匹配/篡改/缺授权；实际主窗、五区单入口和窗口尺寸、模板、孔工艺、多资料、走线、SMT、查看器、Gerber、Flex、自动BRD、审计专项、BRD-BOM及新七阶段。证据：`release_verified/verification.json`。签名拒绝测试为隔离副本，不改交付EXE。
