# EQ PCB DFM 0.0.4：739报告、更多对象检查、SMT开启

## 用户任务与实际能力

附件：`C:\Users\SZV01201\Downloads\739odbjob-V1.0_1_DFM_Report.xlsm`，本轮开始时读取其6个汇总问题、22个Issue页及图片数量；后续原路径不再存在，未恢复/改写客户文件。完整读取日志留在`output/release_004/reference_read.txt`。本轮不声称重新完成739客户板原生CAD/物理生产签核。

| 用户问题 | 旧PCB入口 | 0.0.4 |
|---|---|---|
| SMD焊盘上有孔 | 有逐Pin铜盘/孔相交候选；未知工艺不硬判 | 增加明确逐Pin `via_in_pad_policy: review/forbidden/filled_capped_only`，按孔跨度和逐孔证据；实际孔/铜盘图及方案链接 |
| 器件间距过近 | 有真实本体/盘边及原SMT参数规则 | 保留真实对象、同面及当前限值，SMT现可实际运行，不按PLACE_BOUND/原点认证本体 |
| 审核所有测试点尺寸 | PCB有显式测试点尺寸、SMT有接触直径，完整审计不集中 | `test_pad_size`对每个明确测试点保留pass/fail/missing审计；铜与开窗交集的质心内接圆为保守接触直径，不用bbox猜0.8mm |
| 元件缺少丝印位号 | SMT后端有，但GUI禁用；普通Gerber无完整文字语义 | 同面完整文字清单＋贴装/DNP身份核对；BRD原生完整文字可供检查，不把Gerber描画自动OCR成文字。无完整证据时缺数据 |
| B面白油与元件/底部走线冲突 | 二维码区与走线部分规则，不等于任意白油块 | 明确`process:white_oil`工艺区域，同面本体、真实走线分别测距/相交，保存两组图形证据，不混另一面 |
| 散热盘Via不做塞孔 | 已有`required_open/required_filled_capped/forbidden`；不同器件策略不同 | 保留逐器件开孔/填孔盖铜策略，不统一禁止/塞孔；未知孔工艺复核，空洞率必须X-ray，设计Via不能保证气泡比例 |

附件汇总提0.8mm测试点，但只能是当前客户/探针要求，不设所有PCB通用默认值。附件Info最小孔径为0且纵横比异常，不取为真实制造参数；汇总与部分链接Issue编号/内容不一致，原报告也须工程复核。

## 新增更多问题

- `assembly_pad_dimensions`：真实位号Pin铜盘按批准方向投影宽长，与明确min/max比较，不能从MPN推算封装尺寸。
- `assembly_paste_on_via`：当前批准禁印锡策略下，同跨度Via孔与实际锡膏相交；不自行把热盘分窗当短路。
- `assembly_test_access`：真实同面本体遮挡明确测试铜盘，治具/测试方向仍需复核。
- 保留已有阻焊漏开/扩窗、丝印压盘、焊膏间距、实体前趾后跟、Pin数量/缺盘、Panel Mark和测试点净距等；缺资料不计通过。

## SMT不是只开菜单

`src/application/smt_current_source.py`统一调度：

1. 单来源BRD有当前哈希绑定原生对象时使用既有`compute_smt_snapshot`/SMT对象规则。
2. ODB/Gerber/IPC或多来源集使用当前实际制造坐标主人提供的装配证据与所选SMT产线能力；不冒充BRD/VPL全集。
3. 从PCB装配对象实际发现记录传给SMT时保留`finding_id/source_id/coordinate_frame_id`，图片仍使用其原始主人。禁止将BRD轮廓叠到独立ODB坐标。
4. 仅SMT执行仍使用底层当前来源解析/量测，但UI只发布SMT结果；不能把PCB成功当作SMT成功。
5. SMT失败保留PCB结果及显式错误；联合报告用同一run_id，不因一侧未完成而自动通过。
6. PCB+SMT报告对同一finding ID及坐标主人已表示的证据不重复计数；不同来源/规则/状态不按相同XY删除。

默认仍为“仅PCB”，用户可切换“PCB＋SMT”或“仅SMT”。规则或对象不完整时结论仍为需复核，不是全板SMT认证。

## 报告：具体截图与工艺解决方案

- 默认Pin报告保留位号/Pin、限值、坐标、来源；问题名称链接`问题证据`中的真实同源局部图。
- 元件缺位号、白油块等本就没有Pin的问题，单独在`装配对象问题`显示明确对象，不编造Pin，也不丢到不可见空白处。
- 原因/处理栏链接`工艺解决方案`，一类只写一次：风险机理、工程改进方向、关闭条件；不是声称客户设计已修好，不使用没有许可的专有图片作改图。
- `测试点尺寸审核`列出明确对象的正常/失败/未审核记录；完整性未确认时不说“所有测试点已通过”。
- 保留上一轮Pin优先、减少同Pin重复、资料提示迁移、ODB层别名修复及禁止板框冒充缺陷图。

## 输入方式

PCB分析后从资料菜单导出PCBA模板，按当前来源`geometry_sha256`、毫米坐标和工程确认填写，再导入“工艺/对象配置”。新增`white_oil_regions/silkscreen_inventory/paste_via_policy/test_pads.min_contact_mm/pads.via_in_pad_policy`。

BRD高级SMT可在配置填写`smt_evidence_path`及`smt_assembly_rules_path`；相对路径按配置目录解析并捕获哈希。BRD绑定对象不可套用独立ODB；制造资料使用其自身`pcba_requirements`。

## 不覆盖用户工作与打包

本轮开始已有删除：`evan.ico/evan.png/THIRD_PARTY_NOTICES.txt/requirements-dev.txt`。没有恢复这些文件：spec跳过删除的旧图标，用现有EQ图标；缺根许可说明时，在独立管理员构建暂存生成已安装依赖许可全文/归属，不放私钥入交付。源码UI也能显示同一归属文本。

目标`delivery/EQ_PCB_DFM_0.0.4.exe`，旧0.0.3保持；BUILD_ID `20261211-EQ-PCB-DFM-0.0.4-SMT739`。沿用现有Qt-only单文件与60天内嵌授权方式。是否最终复制、日期、大小、哈希与全量结果以`output/release_004/delivery.json`为准，构建成功不等于验收完成。

## 验证

专项`tools/test_release_004_smt739.py`覆盖当前来源SMT实际运行、GUI两个SMT模式调度、BRD绑定拒用、6类及新增规则、完整文字/面别/DNP、测试点全审计、真实图片及超链接。冻结`--check-pcba-reference`增加739及SMT/联合报告自检；Qt综合自检实际点击执行两种SMT模式。

当前专项及关联172项通过；另一次包含SMT工作流/原生几何/Qt综合验收的225项通过。最终全量统计不累加这些重叠测试。

### 最终验证口径

- 后续最终专项/BRD来源拒用/Pin/架构关联156项通过，静态F/E9通过。
- 第一候选已通过Qt自检72项（包含两个SMT模式实际执行）和396模块源码一致性；该候选在新增防伪原生身份标志/图示说明及显式BRD哈希检查前构建，不用于最终交付。
- 开发回归曾发现旧`test_smt_only_rejects_native_payload_from_other_board`仍拦截旧的原生提取路径。已改为在新调度链上注入跨板原生payload并断言拒绝，生产代码同时增加当前BRD哈希/导入哈希/原生哈希一致性显式检查；不是删掉安全测试。
- 旧regression/r2_regression为中止或开发过程证据。最终以`final_regression/`、`final_frozen/`、`final_qt_release/`为准，未完成时不得声称全量/交付已完成。
- 最终演示报告目录`output/release_004/final_examples/`，包含PCB/SMT/联合三种合成报告，问题截图链接和工艺建议链接分别验证；工艺示意是原创说明，不是客户PCB的改善后图。
- 三种合成报告各含21张图（20个真实合成几何问题图＋1张原创工艺原理图）、67个有效内部链接；测试点尺寸审核表正常生成，无可执行单元格公式。是否对应客户真实问题仍取决于当前同版输入与批准规则，不从附件旧记录推断新板缺陷。
- R2候选在并发修正来源检查时触发构建输入变化保护，拒绝签发，未复制delivery。最终候选采用`final_package`和独立管理员目录；不能用第一候选哈希或R2未授权文件冒充最终包。

## 最终候选身份

| 项目 | 值 |
|---|---|
| 文件 | `EQ_PCB_DFM_0.0.4.exe` |
| BUILD_ID | `20261211-EQ-PCB-DFM-0.0.4-SMT739` |
| 大小 | 78,059,068字节 |
| SHA-256 | `12267884a613b817c2921ea3c33035481f7262774a92277e9354061b7c50b453` |
| 授权日期 | 2026-12-11～2027-02-08（60天含首尾） |

最终管理员发行密钥/审计在`C:\Users\SZV01201\AppData\Local\Temp\opencode\EQ_PCB_DFM_0.0.4_admin_20261211_final`，不随EXE交付。临时目录可清理，管理员应按现有安全流程备份；Ed25519内嵌授权不等于Windows Authenticode签名。

最终候选已验证资源签名、关键规则/模板、当前构建输入及回归输入一致；没有恢复根目录被删文件。内置生成许可文本234662字节、旧evan.ico/evan.png不打入。

最终冻结验证：396个项目模块与Qt入口均与当前源码一致，无缺失/不一致；PCBA/739/SMT/链接报告29项、联合分析11项、内部设计规则15项及部署自检通过。完整证据`final_frozen/verification.json`。

最终Qt自检72项全部通过，包含真实界面执行PCB＋SMT及仅SMT、独立制造来源不冒充BRD、窗口生命周期及报告保存；实际业务窗口正常启动/关闭。有效授权启动，过期/未生效/错误EXE/签名篡改/缺失授权均按预期拒绝。证据`final_qt_release/verification.json`，对应最终SHA-256一致。

## 最终交付完成

- 程序：`D:\Evan\MPA-DFM\MPA-DFM\delivery\EQ_PCB_DFM_0.0.4.exe`，旧0.0.3未覆盖。
- 全量回归：164模块、2922项，**2914通过、0失败、0错误、8跳过**，回归前后源码一致。
- 8项跳过均为旧Tk/Tcl初始化资源不可用，逐条原因`output/release_004/final_regression/skipped_details.json`；不计作通过，Qt-only交付不打入Tk。
- 交付位置重新执行部署自检通过，最终SHA-256与冻结验收包一致：`12267884a613b817c2921ea3c33035481f7262774a92277e9354061b7c50b453`。
- 交付汇总`output/release_004/delivery.json`，启动证据`delivery_deployment.json`。用户可用Excel查看`739_CHECK_COVERAGE.xlsx`，操作说明`使用说明.txt`，三种最终合成报告位于`final_examples/`。
