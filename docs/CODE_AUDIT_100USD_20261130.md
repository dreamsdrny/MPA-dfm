# 全局代码审计与100美元预算建议（2026-11-30）

## 口径、范围与限制

按「约100美元预算内优先做哪些修改」理解需求，不是收款/正式报价，也不是要凑100条问题。此次只审计，**未修改产品源码、规则、授权或EXE，也未重新打包**。新增内容仅为本报告与`output/code_audit_100usd/`审计证据。

- 项目根目录：`D:/Evan/MPA-DFM/MPA-DFM`；审计当前未提交源码（BRD自动导出0.0.2版本）。
- 全局语法/危险调用扫描：297个`src`模块、106个工具脚本、5个根入口，共408个Python文件；约67,474行。**不是声称逐行人工验证全部代码**。
- 深入阅读：授权/内置发行信息、压缩包/BOM/Gerber输入、自动BRD任务、制造编排、对象/孔工艺规则、来源快照、GUI回调及报告发布。
- AST语法检查无错误；Ruff高影响检查`E9,F63,F7,F82`通过；`pip check`通过。
- Bandit/pip-audit当前未安装；未进行联网CVE数据库审计，因此不能声称依赖不存在已知漏洞。`requirements.txt`未锁定精确版本与包哈希。
- 使用隔离临时目录的合成数据复现，不读取/改写客户板；授权试验仅使用新生成测试密钥/合成可执行字节，不改正式授权和系统日期。
- 可复现实验：`output/code_audit_100usd/reproduce_findings.py`；结果：`reproductions.json`。脚本是**证明当前缺陷存在**，不是修复后应长期保留的通过条件。
- 全套回归 **734 passed、1 skipped、17 subtests passed**，395.00秒，无失败（`output/code_audit_100usd/pytest_audit.xml`）。跳过为本机Tcl初始化，定时器独立复测1通过（`timer_retest.xml`）。安全/授权/架构/多源/Flex专项92通过。原有测试通过不否定以下新增反例。
- 与最新发行快照的301项产品源码/构建指纹逐项一致，确认此次未修改产品。当前Python依赖的已安装版本另存`environment.json`；该记录不是联网漏洞扫描结论。

## 第一批：影响判定与证据可信度（优先修）

### F01 高 · 阻焊被当铜层参与成型线避铜【已复现】

位置：`src/adapters/gerber_analysis.py:227-230`、`src/domain/hole_manufacturing.py:251-262`。

`read_film`对所有角色执行`layer_number(role.removeprefix("copper_"))`，而`layer_number("mask_top")`返回1。孔工艺模块仅以`copper_index`非空筛铜，导致顶面阻焊开窗被当成铜计算成型避铜。

反例：仅`mask.gts`（role=`mask_top`），返回`copper_index=1`，给出`profile_copper / mask_top / fail`。这是错误量测/误报，不是实际铜违规。

建议：只对`copper_*`角色赋铜层号；孔工艺入口再校验role、层号和图形来源；新增顶底阻焊/锡膏/丝印排除与真铜仍检出的测试。**不能仅隐藏mask_top问题行**。

### F02 高 · 内层过孔误使用底面阻焊【已复现】

位置：`src/domain/pcb_objects.py:217-238`（同类双分支假设亦见`:191`）。

`"top" if role == "copper_top" else "bottom"`把所有非顶面角色，包括`copper_L2`，都映射到底面。补充过孔入口可传入内层对象。

反例：只有L2过孔和底面mask，在显式`via_to_mask_mm=.1`下产生`object_via_mask_spacing / mask_bottom / fail`。没有证据证明该内层盘应与底面开窗比较。

建议：显式区分顶/底/内层；阻焊/锡膏规则只接受对应外层对象；内层跳过不适用的表面规则并保留范围说明，继续独立内层孔铜距。测试至少涵盖L1/L2/Ln、盲埋孔跨度与未知面别。

### F03 高 · BOM的“已匹配”可掩盖未知属性、DNP冲突和重复CAD位号【三种反例均复现】

位置：`src/application/smt_bom.py:25-30,45-55`；BOM/CAD展示为`src/ui/source_bundle_controls.py:44-57`。

1. CAD只有`refdes=R1`，没有料号/封装/面别，BOM字段齐全，代码仍给`matched=1,findings=[]`。
2. BOM明确贴装、CAD明确DNP，代码不比较CAD的DNP，仍给`matched`。
3. CAD含`R1`和`r1`且属性互相冲突，字典后者覆盖前者，重复位号和早先冲突被吞掉。

这些反例不代表整体已能放行（覆盖门槛仍阻止），但“BOM核对完成”与局部明细不可靠。

建议：将“位号存在”和“属性已验证”分开；逐字段输出confirmed/missing/conflict；只在双方均有证据时比较DNP；CAD按`refdes→records`检测重复后拒绝或待复核，不能静默覆盖。报告同时保留BOM面别与CAD面别，不以CAD面别替代原输入。

### F04 中高 · BOM附加后标准摘要仍是旧结论【已复现】

位置：`src/application/source_bundle.py:66-74,77-121`、`src/ui/dfm_dialog.py:2006-2014`。

`attach_bom/finalize_bundle`更新`verdict_code/items`但不重建已存在的`_analysis`。反例：附加冲突后顶层`fail`，`_analysis.verdict`仍是`review`，统计仍为旧行数。后续JSON/API/统一摘要消费者可能拿到相互矛盾的版本。

建议：所有附加源和合并完成后统一调用`attach_summary`一次，所有来源指纹也一起更新；测试GUI摘要、JSON、XLSX/CSV的结论/数量一致。

### F05 高 · 原生Gerber与附加Gerber的问题标记串图【已复现】

位置：`src/application/pcb_workflow.py:80-86`、`src/application/geometry_view.py:119-145`。

原生+外部Gerber合并了`problem_locations`；查看器仅隔离ODB与非ODB，没有区分两套Gerber。反例：读取原生图层时，原生`NATIVE`与另一目录的`EXTERNAL`两个坐标都被绘制。它们可能不同原点/版本，错误定位会误导工程修改。

建议：每个finding带稳定`source_id/coordinate_frame_id`；查看器显式选择本轮来源，只绘该来源坐标；未经确认不跨源叠加。缺source时宁可不定位。不要仅靠路径字符串前缀做最终身份合同。

### F06 中高 · 附加Gerber存在替换/重复统计风险【部分已复现】

位置：`src/application/pcb_workflow.py:80-86,228-236`与`src/pcb_geometry_data.py:65-86`。

- 底层`_analyze_external`在同时传`gerber_dir`和`auto_gerber=True`时会强制导出并分析新目录，不分析选择的外部目录；该行为已独立复现。当前原生附加分支显式改为`auto_gerber=False`，因此**不是声称当前每次原生导入都会漏用外部资料**。
- 当前附加分支追加整个外部结果的`items/issues`，其中包含再次执行的BRD参数判定，可能重复累计同一板级问题；只选择若干元数据合并，来源、图层、能力统计不总一致，需真实双源样例进一步核对。

建议：把“仅分析外部制造几何”和“基于BRD全套比较”拆开；显式来源类型互斥校验；禁止附加制造源重复加板级参数问题，统一来源统计和溯源。

## 第二批：安全、数据保护与稳定性

### F07 中高 · 模板另存可覆盖/删除同目录已有文件【已复现】

位置：`src/application/rule_templates.py:26-36`。

固定临时名`.目标名.tmp`，直接写入并在finally删除。反例：目录原有`.saved.json.tmp`，另存`saved.json`后原文件被覆盖并删除。可写共享目录还存在符号链接/竞态风险，需要单独验证攻击条件。

建议：用独占随机临时文件（NamedTemporaryFile/mkstemp）、记录本操作创建的文件，仅清理自己的临时文件，明确最终目标覆盖确认；禁止碰未创建的同名临时文件。

### F08 中高 · BOM输入缺大小/行列/解压预算【代码确认，未运行破坏性大文件测试】

位置：`src/adapters/bom_reader.py:271-298`。

`read_only=True`后仍把所有工作表所有单元格全部转成内存矩阵；CSV无上限`read()`。压缩XLSX或异常维度可造成内存耗尽/长时间阻塞。Gerber几何复杂度也未被读取阶段的候选扫描预算完整约束（`src/adapters/gerber_analysis.py:175-213`）。

建议：先验压缩包成员/总展开大小，限制工作表/行/列/单元格与字符串长度；表头探测后流式处理数据；解析/GEOS重任务放隔离子进程，设超时和内存限制。不要仅增加worker线程数。

### F09 中 · GUI主线程仍做重I/O和全量BOM表格插入【代码确认】

位置：`src/ui/dfm_dialog.py:539-540,1965-1967`、`src/application/source_bundle.py:10-28`、`src/ui/source_bundle_controls.py:44-57`、`src/ui/smt_panel.py:369-373`。

归档类型探测遍历ZIP/TAR、执行前BOM全文件哈希、读取SMT对象签名、BOM全量插入树均可发生在Tk回调。只把分析放后台不足以保证大板导入不“未响应”。

建议：归档探测/哈希/对象JSON读取移到有界worker，回调只应用验证快照；BOM按100/200行分页或批量after插入；保留修订号校验。

### F10 中 · 到期关闭GUI不等于取消后台工作【关闭后worker继续已复现】

位置：`src/ui/source_bundle_controls.py:119-132`、`src/ui/dfm_dialog.py:_finish_close`、`src/ui/tasks.py:91-108`、`src/infrastructure/tasks.py:27-45`。

到期直接销毁窗口，TaskRunner仅清pending；已运行线程不取消。隔离测试中GUI销毁后任务仍继续。可能继续占用CAD进程/写出文件，关闭时任务持有Tk闭包也有生命周期风险。退出进程、线程和子进程的具体联动需打包端进一步验证。

建议：共享取消令牌，阶段间检查；保存前再次校验到期/取消；原生导出用Windows Job Object管理本次子进程树；安全收尾后关闭，不能杀死用户其他CAD进程。

### F11 中 · 内置授权跳过吊销清单【已复现】；时钟回拨为既有限制

位置：`src/infrastructure/authorization.py:27-45`、`src/infrastructure/runtime_license.py:5-10`。

内置分支在读取`revocations.json`前返回；使用新测试密钥签署的有效吊销清单含当前license_id，内置授权仍通过。此为管理控制缺口，不是签名被攻破。若产品定义不支持内置版离线吊销，应明确撤去相应承诺。

建议：所有授权模式共用吊销验证；若坚持完全单文件又需动态吊销，采用可选可信在线授权。当前期限取本机date，回拨无法靠现有逻辑可靠识别；离线last-seen只提高绕过成本，不能替代可信时间。100美元预算内不建议承诺完整防破解。

### F12 中 · 压缩包路径不符合Windows完整安全规则【名字校验缺口已复现，未声称已任意写文件】

位置：`src/infrastructure/archives.py:14-18,36-44`、`src/adapters/gerber_input.py:18-26`。

已拒绝`..`/绝对路径和归档链接，但仍接受`file:stream`、`CON`、尾点文件名，以及大小写/尾空格归一后冲突。Windows可能别名、设备名或ADS，具体写盘影响依赖文件系统/权限，需隔离Windows测试。

建议：逐段拒绝冒号、设备名、尾点/空格，按Windows归一键检测冲突；确认目标resolve在stage根内，检查reparse points。不能把现有`..`保护说成没有。

### F13 中 · Artwork超时只等待直接进程，其他导出日志无内存预算【代码确认，待真实工具验证】

位置：`src/adapters/gerber_export.py:48-49`、`src/adapters/manufacturing_export.py:60-74`。

Artwork使用`subprocess.run(timeout=...)`，与另一导出器显式taskkill进程树策略不一致；若厂商拉起子进程可能超时后残留。capture_output/communicate把日志全部放内存，异常大量输出可能拖垮程序。

建议：统一导出器生命周期，进程树/超时/取消一套实现；日志流式写入独立文件并设置上限/轮转，错误框只展示末尾摘要。

### F14 中 · 默认整体范围的SMT参数错误可阻止自动PCB/Gerber开始【已复现】

位置：`src/ui/brd_auto_flow.py:39-40`、`src/ui/dfm_dialog.py:1980-1984`。

导入后默认PCB+SMT，`capture_analysis`若因SMT人工输入/能力条件无效抛错，在创建PCB导出任务前返回。隔离测试模拟无效SMT条件，extracta/Artwork都没启动。与“读取BRD就自动导出Gerber”的期望冲突。

建议：拆成PCB必要预处理和可失败的SMT阶段；SMT捕获失败记录为该阶段失败，PCB导出/比对继续；界面不能一直停在“自动处理中”。

### F15 中低 · ODB通用入口识别矩阵格式不完整【已复现】

位置：`src/application/source_bundle.py:15-26`、`src/infrastructure/archives.py:117-121`。

ODB读取器支持`matrix.Z`，通用归档探测只识别matrix/matrix.gz；合法压缩矩阵会误入Gerber导入。归档目录深度/大小写策略也不完全一致。

建议：用同一个InputContainer结构识别函数，明确支持matrix、.gz、.Z和多step；探测放后台，解析器与路由共用测试。

### F16 中低 · 可重复构建、真实验收与可写输出目录不足【工程风险】

位置：`requirements.txt:1-9`、`MPA_DFM.spec:20-22`、`src/infrastructure/paths.py:17-19`。

依赖仅范围约束，没有构建锁文件/哈希/SBOM；程序旁输出目录在Program Files/只读共享目录下可能不可写。较新自动BRD链路测试明确模拟原生导出，不是实际Flex客户板/Cadence全流程验收。

建议：锁版本和包哈希、生成SBOM/发行证据；默认用户可写输出目录并允许指定；至少两份授权Rigid/Flex脱敏实板验收。此项不应伪装成已发现某个依赖CVE。

## 约100美元：建议只做第一批5项

以下是**工作范围的建议预算分配**，不是实际收费/市场报价，完成成本需承接方评估；若不够应缩范围，不能省掉证据和回归。

| 范围 | 建议预算 | 必须交付的验收 |
|---|---:|---|
| F01 角色/铜层判定修复 | $20 | 阻焊/锡膏/丝印不进入避铜；真实铜仍检出 |
| F02 内外层表面规则隔离 | $15 | L2不与底mask比较；顶底外层规则仍有效 |
| F03 BOM未知/DNP/重复身份 | $30 | 缺字段保留review；DNP冲突可见；重复CAD不静默覆盖 |
| F04 合并后唯一摘要 | $10 | 顶层、`_analysis`与报告结论/来源/数量一致 |
| F05 多Gerber来源隔离 | $25 | 本轮图仅绘该源坐标，不跨原点串图 |
| **合计** | **$100** | **每项带失败反例、修复后测试及一次全套回归；修改后才重新签发/打包** |

第二批优先F07（临时文件数据丢失）与F08（输入预算），其次F14与F06；100美元不应同时承诺大规模重构、完整授权防破解、全DFM认证和跨版本实板验收。

## 已有保护与没有证实的事项

- 未在主分析链路发现可直接据此确认的`eval/exec`、pickle反序列化或`shell=True`命令执行。YAML使用自定义SafeLoader并拒绝重复键，不能因出现`yaml.load`就报任意执行漏洞。
- 已有签名/源指纹、原生导出隔离副本、报告独占发布/回滚、CSV公式保护、部分XLSX字面量处理、归档链接/父目录拒绝、扫描候选预算。应继续保留，不建议“全部重写”。
- 没有证明恶意文件可以导致完整板级放行；多个反例明确仍`releasable=false`。本审计指出的是错误局部判定、错误匹配/定位、数据保护、可用性和授权管理缺口。
- 本次没有修改产品代码或重新发布EXE；若执行修复，需要重新测试、重新生成与EXE绑定的内置授权，不能仅改名旧程序当新版本。
