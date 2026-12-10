# EQ PCB DFM 0.0.3：000482附件8类装配问题

## 附件学习及修改前覆盖

参考：`D:\Evan\总结知识\SMT\PCBA DFM\odbjob_S-860-000482_DFM_Report.xlsm`，8类问题、9张汇总图片。读取文字、表格及图片，未执行宏、未改原文件。附件Info为6层、Panel 250×193mm/24pcs，不是本程序对新板的默认事实。

| 用户问题 | 附件依据 | 修改前实际覆盖 | 0.0.3 PCB入口 |
|---|---|---|---|
| 二维码镭射框设计 | 6×6→8×8mm；框内禁Via/走线、平整，测试点距框6mm | SMT有尺寸/孔/走线/测试点规则；PCB只有T面盲孔白油区域部分检查 | 新增当前明确区域尺寸、孔跨度、真实走线、测试点边沿及平整度证据，缺清单不当无孔 |
| 散热元件接地盘焊接 | Q31/U58/U99；无Via或0.2mm塞孔，建议0.35mm开孔，空洞40% | SMT有热盘Via工艺/X-ray；PCB通用盘内孔候选不是该检查 | 新增真实接地盘/网络、逐孔孔径/跨度/开孔或填孔盖铜策略；空洞率需当前X-ray，不凭Via推断 |
| 器件间距太近 | 3对，依据设计准则 | PCB已有实际本体、盘边及PCBA参考本体间距 | 保留并补齐图形证据；每条用当前spacing_mm，不从本体原点猜 |
| 距板边过近 | D38，34.2mil<50mil | 参数建议与SMT传送边；PCB无专用明确本体边沿阈值入口 | 新增edge_min_mm，本体到实际板框/挖空，不只算外包矩形 |
| 测试点到器件盘边沿小 | 高度<5mm；异网>16mil、同网>8mil | SMT后端有同/异网；PCB测试点互距不等于此项 | 新增测试铜边或开窗边到SMD铜盘边，同/异网分阈值，规则限高时必须有器件高度 |
| Panel无Mark信息 | 每面3个不对称，中心到Panel边≥4mm | SMT有Panel Mark；PCB拼板流向不等于Fiducial | 新增完整Panel面别/清单/数量/边距/非对称；缺资料不硬判无Mark |
| 矩形引脚后跟过长 | L92，0.75mm；盘间距2.1→2.8mm | PCB 0.0.2已有heel_max，SMT也有 | 保留实体焊端、对应盘、toe_direction轴向和当前上限，并给铜盘/焊端证据 |
| 丝印到SMD盘间距 | 2处重叠；详细页0.39mil，汇总严重度与详细页不一致 | PCB已有丝印到开窗及压盘；不等于明确SMD铜盘定量净距 | 新增丝印到明确SMD铜盘净距，明确限值可fail；未配置时只报真实重叠候选 |

附件值均不是通用默认能力：8mm、0.35mm、40%、50mil、8/16mil、4mm、0.39mil必须来自当前产品/器件批准要求。原附件测试点页另有50/250mil高度描述，与汇总<5mm条款不完全一致，因此程序要求用户明确适用高度，而不是自动从旧报告选一个。

## 实现与使用

- 新增`src/domain/pcba_assembly.py`，由公共PCB扫描`src/domain/layout_checks.py`通过`pcba_reference`调用；Gerber、归一化ODB/IPC、BRD制造输出走相同入口。不是只加在禁用的SMT界面。
- 新增6个检查族，复用原`pcba_component_spacing`和`pcba_heel_max`共覆盖用户8项；每项都有真实量测或缺资料台账，不代表全板生产签核。
- 几何来源需同版、明确毫米/当前制造坐标及内容指纹`geometry_sha256`。多来源不将坐标绑定要求自动套用到其它来源。
- 菜单 **资料 → 导出PCBA问题检查模板（含装配8项）…**；当前来源分析后导出，填写真实要求，再由 **工艺 / 对象配置…** 导入并重新分析。
- 模板新增`laser_regions/thermal_pads/test_pads/traces/panel/silk_smd/complete`。默认清单为空、完整性false、未确认对齐，不携带附件旧板参数。
- ODB逐盘原始`.smd`布尔属性是明确身份，自动传递；与手工冲突时拒绝，不按矩形大小或料号猜SMD。
- 孔的`kind:via/plated/resin_filled/capped/process_source`可在逐孔`hole_attributes`中确认；未知跨度/孔型或清单不完整不硬判无孔。
- `thermal_pads.via_policy`区分`required_open/required_filled_capped/forbidden`；不能将所有热盘Via统一禁止，也不能将附件开孔政策套用所有器件。
- `void_ratio_max`及X-ray`value`用0..1，例如0.40。`40`会拒绝，防止百分比单位混淆；Via设计不能保证40%空洞率。
- 图形保存`evidence_geometry`，含框/热盘/器件本体/测试点/丝印等实际参与判定对象。沿用本轮报告修复：ODB图层别名、禁止仅板框冒充问题图、SMD盘内孔及中文资料完整性提示迁移。

## 验证及交付

- 新增测试`tools/test_pcba_assembly_003.py`，验证8项、同异网、铜边/开窗边、面别、孔跨度、开孔/填孔、真实孔径、X-ray、器件高度、板框挖空、Panel完整性、重复Mark ID、旧测试和模板。
- 冻结`--check-pcba-reference`增加8项及真实PCB公共扫描验收，合成数据明确标记SYNTHETIC，不能作为客户板已检查通过的证明。
- 证据目录`output/pcba_assembly_003/`；原附件只有报告，未执行对应客户全板原生CAD重分析。
- 交付目标：`delivery/EQ_PCB_DFM_0.0.3.exe`；保留旧0.0.2。沿用现有Qt-only单文件和60天内嵌授权构建方式，最终日期/哈希/测试数以`delivery.json`为准。
- 当前新增专项44项通过；关联架构/归一化/既有PCBA专项129项通过，另含真实Qt综合验收的88项关联回归通过。最终全量统计不以这些重叠专项数累加。

## 构建候选身份

| 项目 | 值 |
|---|---|
| BUILD_ID | `20261210-EQ-PCB-DFM-0.0.3-ASSEMBLY8` |
| 文件 | `EQ_PCB_DFM_0.0.3.exe` |
| 大小 | 77,975,856字节 |
| SHA-256 | `6f0ff7347b3d6eef4914dd0e9422cdfadf465c6ae38bc68fb57553038f28981a` |
| 内嵌授权 | 2026-12-10～2027-02-07（60天，含首尾） |

管理员DPAPI密钥/构建审计在`C:\Users\SZV01201\AppData\Local\Temp\opencode\EQ_PCB_DFM_0.0.3_admin_20261210`，不随包交付。临时目录可能被清理，发行管理员应依现有安全流程备份；内嵌Ed25519授权不是Windows Authenticode签名。

已验证资源签名、关键模板/规则与源码一致、未打入Tk/WebEngine、构建后源码未变。候选只有在最终回归、冻结检查、Qt/授权验收通过后才复制到delivery；以`output/pcba_assembly_003/delivery.json`中`delivered:true`作为交付完成记录。

- 冻结源码一致性：388个项目模块及Qt入口一致，无缺失、无不一致。
- 冻结`--check-pcba-reference`19项均通过，包含本次8类检查和真实PCB公共扫描；部署、联合分析11项、内部设计规则15项验收均通过。
- Qt冻结自检69项全部通过，实际业务窗口正常创建/关闭；有效授权启动，过期/未生效/错误EXE/签名篡改/缺失授权均按预期拒绝。证据`output/pcba_assembly_003/qt_release/verification.json`，该文件的SHA-256与冻结专项包一致。

## 最终交付完成

- 已交付：`D:\Evan\MPA-DFM\MPA-DFM\delivery\EQ_PCB_DFM_0.0.3.exe`。旧0.0.2文件及历史0.0.1目录保持原样。
- 全量回归：162模块、2860项，**2849通过、0失败、0错误、11跳过**，回归前后源码一致。
- 11项跳过均为旧Tk/Tcl初始化资源不可用，详情`output/pcba_assembly_003/regression/skipped_details.json`；不计作通过，Qt-only交付不打入Tk。
- delivery位置重新执行部署自检通过，哈希仍为`6f0ff7347b3d6eef4914dd0e9422cdfadf465c6ae38bc68fb57553038f28981a`，大小77,975,856字节。
- 完整交付记录：`output/pcba_assembly_003/delivery.json`；8类附件/代码对照：`REFERENCE_COVERAGE_COMPARISON.xlsx`；使用说明：同目录`使用说明.txt`。
