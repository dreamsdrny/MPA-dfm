# EQ PCB DFM 开发教程（按当前源码重写）

> 整理日期：2026-12-08。项目根目录为 `D:\Evan\MPA-DFM\MPA-DFM`，不是外层同名目录。
> 本教程描述当前代码的实际入口、数据流和开发方法；不沿用历史包的测试数量、哈希或授权日期。
> 本次已按方案 B（修复加工程整理）完成 `EQ_PCB_DFM_0.0.1.exe`，采用新的 0.0.1 内部身份、新发行者及 60 天内嵌授权。实际路径及测试限制见 [交付记录](DELIVERY_0.0.1_20261208.md)。
> 后续用户指定的两项 P1 / 三项 P2 已修复并重新交付，见 [Priority5 修复与交付](PRIORITY5_FIXES_20261208.md)：2757通过、0失败/错误、11项旧Tk环境跳过，69项Qt自检与8类发行验收通过。下述 R2 验收数量仅供历史追溯。

阅读顺序：本教程 → [本次审查与改进计划](DEVELOPMENT_REVIEW_20261208.md) → [src 目录速读地图](SRC_DIRECTORY_GUIDE.md) → [报告开发](REPORT_DEVELOPMENT.md)。旧教程及交付记录完整保存在 [历史存档](DEVELOPMENT_HISTORY_20261208.md)。

## 1. 先理解软件的边界

这是离线 PCB 制造可行性筛查和工程评审工具。当前 Qt 界面只允许执行“仅 PCB”；SMT 后端仍存在，但不能把它作为已开放并验证的桌面交付能力。

输入包含 BRD、Gerber/Excellon、ODB++、IPC-2581，以及可选 BOM、IPC-D-356、器件坐标、叠构和工艺配置。输出包含问题、量测、证据来源、检查缺口和 XLSX/HTML/CSV/JSON 报告。

必须保持以下不变量：

- `fail > review > pass`；任一明确失败不能被其他通过项抵消。
- 未获取、解析子集、候选、取消、超预算不能视为通过；`0` 不是缺失值。
- 设计约束、板厂能力和实际几何量测是三类数据，不得互相替代。
- 位号关联、字段一致、同版确认、坐标配准和物理铜连通是不同证据。
- 客户输入只读；BRD 原生工具在受控副本上提取和导出，不保存原板。
- 不同来源的坐标不直接混绘；联合检查只能使用已验证的身份和配准关系。
- 流程结束、GUI 自检或合成测试通过，都不是全板制造签核。

BRD 原生读取和制造导出依赖目标机已安装且已授权的 Cadence 工具；普通制造资料路径不要求安装 CAD。缺少 `brd2odb.exe` 时必须明确报告 ODB++ 未生成，不能用其他格式改名替代。

## 2. 环境和第一次验证

当前本机环境为 Windows x64、Python 3.12.13。运行依赖在 `requirements.txt`；开发依赖在 `requirements-dev.txt`，后者已包含前者。

从项目根目录执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 mpa_dfm_qt.py --help
.\.venv\Scripts\python.exe -X utf8 -m pytest tools/test_layered_architecture.py tools/test_ui_state_units.py -q -p no:cacheprovider
```

已有 `.venv` 时不要为了教程重新创建或覆盖。正式启动还需要有效授权及签名配置，安装依赖并不等于获得业务启动许可。

`tools/prepare_test_deployment.py --out <独立目录>` 只生成 TEST 发行者和测试配置；不复制完整应用，也不是直接启动正式源码的授权捷径。不得拿它覆盖工作区 `config/` 或生产发行者。

## 3. 入口和目录地图

| 位置 | 责任 | 修改提示 |
|---|---|---|
| `mpa_dfm.py` | 统一入口，普通启动转 Qt，保留历史诊断分支 | Qt 诊断以 `QT_DIAGNOSTICS` 白名单分流，支持等号参数 |
| `mpa_dfm_qt.py:main()` | Qt 参数、启动校验、诊断和业务窗 | 直接使用此入口验证新 Qt 诊断 |
| `main.py` | 兼容 CLI，转 `application.legacy_cli` | 不应在入口增加规则算法 |
| `evan_dfm.py` / `--legacy-tk` | 历史 Tk 兼容路径 | 与当前 Qt-only 交付区分 |
| `src/ui/qt_*.py` | Qt 窗口、状态、控制器、任务和显示 | 不读取和解析业务文件 |
| `src/application/` | 请求快照、流程编排、来源验证、报告用例 | 新业务流程优先放这里 |
| `src/domain/` | 纯规则、几何算法、结论和对象关联 | 不依赖 UI、文件 I/O 或适配器 |
| `src/adapters/` | 格式读取、CAD 工具、规则配置、报告写入 | 明确输入合同和解析限制 |
| `src/infrastructure/` | 哈希、隔离、取消、授权、安全发布 | 不承载具体 PCB 阈值 |
| `src/services/`、`src/dfm_*.py` 等 | 兼容导出及历史接口 | 先追踪真实实现，避免重复修改 |
| `config/internal/` | 内部设计基线、运行参数 | 内部建议不是板厂硬性能力 |
| `config/suppliers/` | 所选厂商、板型、等级能力 | 缺档位不默认套其他等级 |
| `templates/` | 明确工艺、叠构、对象合同 | 示例不是客户板的真实事实 |
| `tools/` | 测试、诊断、构建、验收 | 测试为 `test_*.py`，不在 `tests/` |
| `delivery/` / `output/` | EXE / 分析及验收证据 | 不把私钥或客户板打入交付 |

```text
Qt 窗口 / CLI
       ↓ 请求快照、进度与结果
Application（流程）
       ↓                 ↓
Domain（纯规则）      Adapters（文件/工具/报表）
                         ↓
                 Infrastructure（安全与生命周期）
```

`tools/test_layered_architecture.py` 检查这些边界。新建 Qt UI 模块沿用 `qt_` 前缀，因为 Qt-only 打包按此前缀收集 UI 子模块。

## 4. 启动流程：业务窗口之前先验收部署

```text
mpa_dfm_qt.main(argv)
  → 解析参数；--help 在创建 Qt 前退出
  → 创建 QApplication / 设置字体
  → bootstrap.prepare_startup(ui_backend="qt")
      → 日志
      → startup_guard.deployment_status：授权、发行者、完整性
      → 验证并读取 application.yaml
      → 检查 Qt 及解析依赖
      → 配置执行器
  → 诊断分支，或者创建 QtWorkbench
```

创建 `QApplication` 不等于创建业务窗口。授权失败不得创建 `QtWorkbench`；诊断模式同样不能绕过授权。Qt-only 构建不依赖 Tk、WebEngine 或 PySide6 QtPdf 模块。

## 5. 导入流程：选文件不是执行制造分析

真实文件选择走 `QtWorkbench.load_source_set()`：

```text
选择资料
  → controller.begin_import() / 导入代次
  → pcb_import_plan.plan_inputs()
      → 内容识别、指纹、去重、资料数量和 BRD/BOM 唯一性检查
      → 散装 Gerber/NC 按明确选择分组，不扫描相邻版本
  → 用户确认产品资料集
  → pcb_import_plan.import_plan()
      → import_source / import_supplement / inspect_bom
      → 多 Step 必须选择；已准备的记录暂存，不提前修改当前工程
  → controller.commit_batch()
  → 显示已导入，等待执行
```

`src/adapters/pcb_input_detection.py` 按内容/结构识别格式；`.brd` 后缀仅选择读取器，不证明 BRD 有效。最多一个 BRD、一个 BOM、九个主/补充来源；散装文件选择上限为 2000。不同 BRD 要显式替换，不能静默混入一个产品。

直接调用 `load_source(path, kind, step)` 是保留的明确格式入口；它会清空原资料集。BOM 专用入口允许明确替换，不与批量重复 BOM 静默合并。

主来源改变时，旧来源绑定的工艺、叠构、补充资料和结果必须失效。仅有 Gerber 无法恢复位号或器件本体；坐标 TXT 也不能凭空证明本体尺寸。

## 6. Qt 状态、异步任务和失效保护

- `qt_state.WorkbenchState`：当前来源、BOM、设置、结果、模型及代次。
- `qt_controller.WorkbenchController`：导入提交、重置、结果失效及接收。
- `qt_workbench.QtWorkbench`：对话框、控件、显示与任务回调。
- `qt_tasks.QtTasks`：后台线程、取消、授权到期、信号和回调错误记录。

两类代次不要混用：

| 字段 | 保护范围 |
|---|---|
| `import_generation` / 兼容属性 `source_generation` | 拒收旧导入事务 |
| `revision` | 输入变化后拒收旧分析结果 |

状态定义为 `EMPTY → IMPORTING → IMPORTED → ANALYZING → ANALYZED`。`finish_import(token)` 和 `finish_analysis(token)` 恢复未提交/失败/取消阶段，拒绝旧代次；结果失效按是否有主来源恢复 EMPTY/IMPORTED，进行中的导入仍保持 IMPORTING。批次取消确认、取消 Step、无新增项和后台失败都必须结束本轮事务。

窗口仍保留可写兼容属性，实际并非“所有状态只经控制器写入”。后续拆页应先补齐状态合同和测试，再逐步收紧写入口，不能直接删除旧属性。

`QtTasks` 给任务创建取消令牌，开启 `isolate_parsers=True`，以信号回主线程显示；不要在后台回调直接操作 QWidget。`TaskCancelled` 继承 `BaseException`，不能用普通文件错误处理吞掉取消。耗时解析和 GEOS 操作通过 `infrastructure.isolated` 取得进程级预算。

主工作台及网络窗口的 QtTasks 从 `StartupContext.config` 获取 `max_workers/max_pending`；无启动上下文的单元测试才使用默认4/16。Qt `max_pending` 是运行/排队且尚未投递结果的总任务数，达到上限拒绝提交，不静默扩大线程池。

## 7. 点击执行后的三条调用链

公共入口为 `application.qt_workbench.analyze_source()`，先做输入快照核验，再按资料类型编排。

### 7.1 BRD

```text
QtWorkbench.run_analysis()
  → deepcopy(来源、条件、BOM/叠构指纹、工艺配置)
  → qt_workbench._analyze_source()
      → brd_design_values / prepare_deferred_geometry
      → PCBAnalysisRequest
      → brd_pipeline.run_brd_pipeline()
          → BRD 签名/哈希、run_id、原生提取
          → 可选原生 IPC356 / IPC2581 / 器件毫米坐标导出
          → pcb_analysis → pcb_workflow：设计/BOM、制造导出、几何与一致性
      → 本轮 ODB 或 Gerber 的深度补充；失败不抹去已完成原生结果
      → 原生网络、IPC 台账、attach_materials 和最终来源复验
  → 联合分析 → 保存本轮快照 → UI 接收
```

来源绑定必须到当前 BRD 哈希，不只看文件名。原生导出失败保留阶段状态和缺口；不能退回“参数全通过”后宣称制造全通过。

本轮深度检查经 `attach_brd_deep_result()` 合入主结果，除了 items/positions 还必须保留 issues、member_ids、分析状态和坐标系，不能让开路候选只在坐标表出现却不进评审队列。已有原生/BOM问题保留，不重复导入独立制造扫描已有Issue。

### 7.2 独立制造资料

`deep_manufacturing.import_deep_source()` 读取明确格式，`analyze_deep_source(DeepRequest)` 协调规则、制造扫描、逐层量测和网络分析。

Gerber 需要保留正/负极性后的最终铜；`feature_ownership.surviving_features()` 避免被 clear 的旧网络复活。线宽/颈宽是算法范围内量测，不是连续骨架全板极值证明。独立铜分量间距也不等于完整异网 DRC。

网络连接必须基于明确的铜接触、镀孔跨度与逻辑端子；不能按相近 XY 给铜猜网络。IPC 解析使用受控 XML，ODB/归档读取有大小和资源限制；未支持语义保留 partial。

层号是设计中的绝对层号，不是本次有图形的层数。四层板仅有TOP/BOTTOM图形时，明确1→4镀孔仍能连接两端实际铜接触；缺失内层必须保留跨度覆盖gap，不据此宣称全网完整。未知镀覆或非法跨度仍不连接。

内部设计规则文件必须在分析开始捕获、扫描末端复验，并随归一化bundle和结果的 `input_fingerprints` 传播；扫描实际指纹须与应用入口快照一致。即使没有设计规则违规，规则变化后也必须拒绝旧结果定位/导出。Issue的 `status` 显式来自分析位置，不使用“打开”默认值替代warn_limit。

### 7.3 多来源及联合分析

`pcb_multi_source.analyze_sources()` 对每个明确导入来源分别执行，同一个板厂及规则哈希下保留各自台账。某个解析器或导出器失败时，其他来源可以继续，但失败来源的缺口不能消失。

`pcb_joint_analysis.attach_joint_analysis()` 再做身份/版本/Step、刚性配准、对象映射、铜/IPC 电气核对及能力证据。只有验证后的资料关系才允许相应叠构互补；并非把所有文件无条件叠图。不平均覆盖百分比、不用一个来源的成功擦掉另一个的缺失。

## 8. 开发规则时先明确输入和结果合同

典型返回结构是 `{"result": pcb_result, "model": view_model, "models": [...]}`，可带 `smt`。UI 使用模型显示，不拿简化显示几何重新量测。

| 结果字段 | 用途 |
|---|---|
| `analyzed_design` | 本轮设计事实；不是成品检测记录 |
| `items` / `issues` | 逐项比较 / 评审问题 |
| `problem_locations` | 位置、对象及 finding/member 关系 |
| `input_fingerprints` | 输入内容指纹；定位、报告前复验 |
| `geometry_sources` / `report_geometry_sources` | 来源坐标身份 / 报告所需同源完整几何 |
| `layer_measurements` / `connectivity` | 量测见证、网络台账、预算与范围 |
| `geometry_coverage` / `release_blockers` | 检查范围、未取得资料及放行阻塞 |
| `source_analyses` / `joint_analysis` | 独立来源结果 / 已验证关系的联合结果 |
| `parameter_snapshot` | 显示投影，不回写下一轮输入 |

新增检查的推荐顺序：

1. 写清字段、单位、来源、完整性及缺失处理；不先填看似合理的默认值。
2. 在 domain 实现纯函数或扫描器，返回状态、量测、阈值、见证及范围。
3. 在 adapter 读取真实资料，在 application 核验来源、规则、取消与预算。
4. 按 `finding_id`、`source_id`、`coordinate_frame_id` 绑定问题及报告位置。
5. UI 只展示；缺坐标保留表格成员，不猜最近器件。
6. 先补失败测试，再修实现，最后做关联回归。

例：内部 PCB 设计检查在 `domain/pcb_design_checks.py`，配置在 `adapters/design_configuration.py`。内部基线违规为建议复核，显式规则可产生 fail；不要把两者严重度混成一种。

测试至少覆盖：正常通过、明确失败、阈值附近、真实 0、None、bool、NaN/Infinity、错误类型、重复身份、异源坐标、输入中途变化、取消、预算、输出读回。规则数值转换统一为带字段名的 `ValueError`，保留真实 0 和数值字符串兼容；不能让 `float(None)` 等错误泄漏为不同的恢复合同。

## 9. 报告从哪里改

```text
QtWorkbench.export_report()
  → 在模态对话框前 deepcopy 当前结果
  → application.reports.export_report()
  → adapters.workbench_report.export_report()
      → 来源/规则/同轮性验证
      → 检查输入目录、已存在目标
      → 临时目录生成 XLSX/HTML/CSV/JSON
      → 再验来源 → publication.publish_files 独占创建
```

`src/adapters/review_report.py` 负责评审版，`pcb_report.py` 负责工程工作簿，`issue_pictures.py` 负责图片，`pcb_joint_report.py` 追加联合证据。详细版式见 [REPORT_DEVELOPMENT.md](REPORT_DEVELOPMENT.md)。

展示筛选不得改结论和底层严重度；CSV/JSON/TXT 保留完整快照，不跟随 Excel/HTML 的低优先级隐藏。图片预算只能限制渲染，不删除无图的位置行。报告不得覆盖输入、写入输入 job 目录或覆盖已有旧文件。

## 10. 测试分层与复测闭环

```powershell
# 生产代码静态与编译检查
.\.venv\Scripts\python.exe -X utf8 -m ruff check src mpa_dfm.py mpa_dfm_qt.py --select F,E9
.\.venv\Scripts\python.exe -X utf8 -m compileall -q src mpa_dfm.py mpa_dfm_qt.py main.py

# 单项修复后先跑对应模块（按实际修复选择）
.\.venv\Scripts\python.exe -X utf8 -m pytest tools/test_ui_state_units.py tools/test_pcb_batch_import.py tools/test_pcb_design_rule_checks.py -q -p no:cacheprovider

# 发布前全量：每个测试模块新进程、GUI 串行，输出目录必须未占用
.\.venv\Scripts\python.exe -X utf8 tools/run_isolated_regression.py --out output/RELEASE_NEW/regression
```

不要同时运行多个会操作 Windows 窗口/光标的 GUI 回归。项目历史存在 Qt/Tk 同进程原生资源冲突；采用进程隔离，不删除或静默排除测试。跳过、超时、访问冲突必须单独列出，不把“无 pytest failure”当验收通过。

源码中涉及 Windows spawn 的检查应从真实 `.py`、pytest 或 `python -c` 启动，不经管道送给 `python -`，也不为诊断关闭正式隔离。

闭环：**问题及证据 → 选择修法 → 最小修改和回归用例 → 专项测试 → 全量回归 → 失败返回问题清单**。未复现的问题标为风险，不能写成已证实故障。

## 11. 打包为 EQ_PCB_DFM_0.0.1.exe

以下为后续重新构建的命令模板，`NEW` 目录和私钥路径是占位符；本次实际包见交付记录。`--admin` 要使用独立、私有的管理员目录；不放进交付包，不输出私钥内容。授权天数须先确认。

```powershell
.\.venv\Scripts\python.exe -X utf8 tools/build_release.py `
  --out delivery/EQ_PCB_DFM_0.0.1_NEW `
  --admin "C:/PRIVATE/EQ_PCB_DFM_0.0.1_NEW" `
  --name EQ_PCB_DFM_0.0.1 --days 60 --embedded --qt-only

.\.venv\Scripts\python.exe -X utf8 tools/verify_qt_release.py `
  --exe delivery/EQ_PCB_DFM_0.0.1_NEW/EQ_PCB_DFM_0.0.1.exe `
  --admin "C:/PRIVATE/EQ_PCB_DFM_0.0.1_NEW" `
  --evidence output/RELEASE_NEW/frozen
```

`C:/PRIVATE/...` 是占位符。构建工具已有 DPAPI 保护的 Ed25519 发行流程，管理员目录无 key 时会生成新的发行者。它不是 Windows Authenticode 签名，不应描述为已获微软信任的签名程序。

`MPA_DFM.spec` 使用 Qt 入口、内置配置/模板/图标/许可，文件名由 `EVAN_BUILD_NAME` 决定。版本身份来自 `src/application/version.py:BUILD_ID`，不随 EXE 文件名自动变化。用户已同意更新为 `20261208-EQ-PCB-DFM-0.0.1-RELIABILITY`；原有 `20261208-EQ-PCB-DFM-0.0.5-STATE-UI` 记录在审查基线，不回退代码功能。

`tools/build_release.py` 在创建密钥/构建前验证授权天数及独立目录，清理继承的构建模式/时间戳变量，并记录源码、资源和依赖清单到管理员目录。构建前后内容变化则拒绝签发。生成配置使用唯一暂存目录，管理员目录不能与交付目录或源码配置目录互相包含。

构建必须使用新输出目录并保留旧 EXE。打包后至少验收：

- 有效授权可启动；过期、未生效、篡改、缺失、错误 EXE 绑定均拒绝。
- 独立目录中的 EXE 可显示窗口并通过 `--check-qt`，不加载 Tk。
- 本次修复对应诊断/回归验证到冻结包，而不是只验证源码。
- 内嵌发行 BUILD_ID、源码快照及 SHA-256 可追溯；交付目录不带私钥、客户资料。
- 真实客户板、目标机 CAD、多屏/DPI 等未验收范围明确列出。

最终只在验收通过后公布实际路径、大小、SHA-256、授权日期、测试结果及限制。打包成功不等于业务验收成功。

## 12. 本次已经验证与尚未验证

2026-12-08 初始源码审查结果：生产代码 F/E9 静态检查通过、编译通过、`pip check` 通过；九个核心测试模块合计 167 项通过。证据在 `output/development_audit_20261208/`。

这不是全量测试结论，也不是最终 EXE 结论。已按方案 B 修复状态、入口和参数校验，并清理 tools 静态告警、补充发布校验；逐轮测试及最终交付状态以 [审查与操作方案](DEVELOPMENT_REVIEW_20261208.md) 为准，不沿用初始探针的失败结论描述修复后的实现。

第一轮全量实际收集 2744 项：2732 通过、2 失败、10 跳过；这是**未通过**的一轮。新增 Qt 自检的规则配置探针已移到 `application.design_rules_diagnostic.check_rule_value_validation()`，修复 UI 越层依赖；旧 Tk 可见性失败独立复测通过，但仍有 Tcl 资源初始化不稳定，需最终重测。原候选包保留追溯，最终包从修正源码重建，不能只改验收结论。

第二轮完整回归收集 158 模块、2745 项：**2737 通过，0 失败/错误，8 跳过**；跳过均为旧 Tk 的 Tcl/Tk 初始化资源错误，不算通过。第一轮失败的两个模块均已通过，未放宽断言；源码未变化、无原生崩溃，测试快照与 R2 构建输入一致。EXE 授权/窗口综合验收结果仍以审查文档和最终 `delivery.json` 为准。

最终 R2 EXE 已通过 8 类授权/真实窗口/Qt 综合验收，59 项 Qt 自检全部通过；381 个冻结项目模块及入口匹配当前源码。设计规则15项、联合分析11项、边界14项及3017个厂商边界探针通过。最终汇总为 `output/development_audit_20261208/delivery.json`；真实客户板、原生 CAD 和生产 CAM 签核不在本次验证范围。
