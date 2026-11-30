# 当前代码逻辑与框架导航

> 后续实现更新：整体分析协调器已接入 `application/brd_pipeline.py`，下文“仍在UI的整体编排”描述为本轮结构整理时的历史基线；最新业务顺序、BOM审查与导出一致性合同见 [BRD_SEVEN_STAGE_PIPELINE.md](BRD_SEVEN_STAGE_PIPELINE.md)。

更新：2026-11-30；适用于 BOM 对 BRD 与制造检查补齐之后的源码。

本文区分**实际运行链路、本轮已整理内容、后续建议**。历史审计文档中的旧问题和统计不自动代表当前状态。本轮是源码结构整理，不改变制程阈值、不换 GUI、不重新构建 EXE。

## 1. 框架是什么

当前是 **Python/Tkinter 模块化桌面单体**，不是前后端服务，也没有独立数据库服务。

| 层 | 当前入口/目录 | 应负责 | 不应负责 |
|---|---|---|---|
| 启动组合根 | `mpa_dfm.py`、`evan_dfm.py`、`src/bootstrap.py` | multiprocessing 冻结启动、授权/完整性、依赖/运行配置、创建 UI | 计算制程规则 |
| 展示层 | `src/ui/` | 五区页面、收集普通值、提交任务、检查输入 revision、显示及显式定位 | 在 worker 读取 Tk 变量、自己判生产放行 |
| 应用层 | `src/application/` | 用例编排、来源版本、请求快照、选择数据分支、合并及报告服务 | 在匹配算法中打开 GUI |
| 领域层 | `src/domain/` | 规则、几何、匹配、证据状态、覆盖台账及结论 | 打开文件、加载 YAML、启动 CAD、调用 UI |
| 适配层 | `src/adapters/` | BRD/Gerber/NC/ODB++/BOM/STEP 解析、CAD 导出、规则加载及报告格式 | 擅自补全未知工艺或坐标对齐 |
| 基础设施 | `src/infrastructure/` | 哈希、归档、任务、取消、隔离进程、Windows Job、授权、暂存发布 | 选择客户板的业务阈值 |
| 兼容层 | 平铺 `src/*.py`、`src/services/`、部分 `src/design_inputs/` 与 `src/brd_analysis/` | 保留旧导入、旧 mock 路径及仍在用的实现 | 被误认为全部可删除的重复代码 |

```mermaid
flowchart TD
    Entry[mpa_dfm / evan_dfm] --> Boot[bootstrap: 授权、配置、依赖]
    Boot --> UI[ui: 数据源 / 检查 / 问题 / 版图 / 报告]
    UI --> App[application: 请求和工作流]
    UI --> Life[ui.tasks: Tk 回调与生命周期]
    App --> Domain[domain: 纯计算与判定]
    App --> Adapters[adapters: 读取、CAD、写入]
    App --> Infra[infrastructure: 快照、取消、发布]
    Adapters --> Domain
    Adapters --> Infra
    Life --> Infra
    Compat[旧路径兼容门面] -.转发.-> App
    Compat -.转发.-> Adapters
    Compat -.转发.-> Domain
```

以上不是说每个历史模块已严格迁完。`src/dfm_engine.py` 仍是“加载配置 + 调领域引擎”的兼容门面；`src/odb_dfm.py` 仍含对象检查编排；Gerber 适配器仍有业务扫描和结果转换。领域/UI 边界由 `tools/test_layered_architecture.py` 的 AST 测试约束。

## 2. 从哪里开始读代码

建议按这个顺序，而不是从最大文件逐行向下读：

1. `src/application/contracts.py`：`PCBAnalysisRequest`，请求包含哪些普通值。
2. `src/application/pcb_analysis.py`：BRD 导入验证和应用入口。
3. `src/application/pcb_workflow.py`：PCB 主流程、原生/外部数据分支、最终来源校验。
4. `src/application/manufacturing_workflow.py`：原生导出后 Gerber/NC/ODB++ 各自执行和缺口合并。
5. `src/application/source_bundle.py`：独立 Gerber/ODB++、附加对象和 BOM 合并。
6. `src/application/smt_bom.py` → `src/domain/brd_bom_rules.py`：当前 BRD 绑定与 BOM 纯匹配。
7. `src/domain/layout_checks.py` → `src/domain/manufacturing_inspections.py`：几何检查和新增制造检查阶段。
8. `src/domain/inspection_state.py` → `src/domain/verdict.py` → `src/application/common.py`：状态、结论、标准摘要。
9. `src/application/reports.py` → `src/adapters/workbench_report.py`：报告快照、格式与发布。
10. 最后回看 `src/ui/dfm_dialog.py`：上述服务如何由五区 UI 调用。

## 3. 主要业务链路

### 3.1 当前 BRD 的 PCB 检查

```text
用户读取 BRD
  → application.pcb_analysis.import_brd
      捕获 stat 签名 + SHA-256 → 解析有效性 → 再核对来源
  → UI 保存导入状态；输入变化使旧分析失效
  → 主线程捕获 PCBAnalysisRequest / BOM 路径 / SMT 快照
  → TaskRunner 提交后台工作
      extracta 原生提取 → 当轮 payload（含 source_brd_sha256）
      → pcb_workflow.run_pcb_analysis
          校验当前 BRD → enrich_design
          → 原生制造导出，或显式外部资料分支
          → 参数能力比较 + 几何/对象检查
          → 原生模式下仍独立检查显式附加 Gerber/ODB++
          → 末端复核 BRD、能力文件、补充资料与叠构来源
          → reconcile_inspections → finalize_verdict → attach_summary
      → 如有 BOM，再通过 source_bundle.attach_bom 合并并重建结论/摘要
  → UI 再核对 revision 和导入状态；过期结果丢弃
```

`PCBAnalysisRequest` 是 frozen dataclass，但内部字典仍可变：应用/调用边界仍需深拷贝，不能把 frozen 当成整个对象图不可变。读取成功、提取成功、检查结束和制造通过是四件事。

### 3.2 独立 Gerber / ODB++

```text
独立导入 → 输入结构/step 选择/来源快照
  → source_bundle.run_independent
      Gerber: application.gerber_analysis.run_gerber_analysis
      ODB++: src.odb_dfm.analyze_odb
  → attach_gerber_result / attach_objects
  → 可附加另一来源的独立制造几何
  → attach_bom（没有当前 BRD 原生清单时，不能核实 BOM 身份）
  → 复核来源/能力版本 → finalize_bundle
```

不同文件来源的 `source_id / coordinate_frame_id` 保留，不因“同时导入”就获得互相对齐的资格。独立制造文件无 BRD 配准时保留毫米位置，不生成 Allegro 跳转命令。

新增制造量测在 Gerber/NC 扫描链执行；独立 ODB++ 保持其外层对象/FID 与孔工艺范围，不能因为结果统一展示就声称执行了所有 Gerber 规则。

### 3.3 BOM 对当前 BRD

本轮拆分后：

```text
application.smt_bom.inspect_bom
  → capture_sources → adapters.bom_reader.read_bom(strict=True) → verify_sources

application.smt_bom.compare_bom(bom, design, data=None)
  → _brd_inventory：只接受当前可读 .brd + 原生清单同一 SHA-256
      明确来源路径如存在必须一致；components_complete 单独记录
      不回退 _components、不使用 data/ODB++/手工对象清单
  → domain.brd_bom_rules.compare_brd_bom
      位号分组 → 重复/属性冲突隔离
      → 封装/面别/料号/DNP 逐字段比较
      → BRD-only、BOM-only、料号/封装质量检查
      → 输出兼容结果字典（无文件 I/O）
  → verify_sources：匹配期间 BRD 变化则拒绝结果
```

- `compare_bom` 的公开参数和返回键不变；`data` 为兼容保留，但不参与器件身份核对。
- `brd_total` 是分组后的唯一位号数量，不是“完全核实数”；`matched` 只数完整一致的非 DNP 行，DNP 一致另计 `dnp`。
- `cad_total/cad_side/cad_records/duplicate_cad_refdes` 仅为旧机器接口兼容别名，不意味着接受通用 CAD 清单。
- 纯领域函数接收的是**应用层已校验的资料**，不自行证明来源。外部业务入口应使用应用层 `compare_bom`，不要跳过版本门槛。
- 旧 `src/domain/bom_rules.py:reconcile_bom` 服务于另一个兼容资料核对合同，字段归一化、完整性与 DNP 语义不同。本轮不直接替换/合并，以免旧核对结果悄悄改变。

### 3.4 制造检查：几何与生产实测分开

`layout_checks.scan_layout_checks` 继续先执行已有拓扑、铜密度、钻孔/孔环、补充对象、孔工艺检查；新增制造检查保持原调用点。

`scan_manufacturing_features` 现在只做固定顺序的编排：

| 阶段函数 | 范围 |
|---|---|
| `_scan_drill_features` | 机械/激光工具孔径证据、明确盲孔及不同网络/共同深度孔壁间距 |
| `_scan_test_pads` | 明确测试方式、面别、轮廓和最终铜的二线/四线测试焊盘 |
| `_scan_mask_and_silkscreen` | 独立阻焊开窗短边、独立丝印图形间隙 |
| `_scan_coverlay` | 明确覆盖膜身份的开窗、间距、对象露铜放大量 |
| `_scan_profile` | 明确单板轮廓尺寸、已对齐孔壁到成型边 |
| `_scan_document_measurements` | 有来源/范围/单位/确认的生产或拼板量测、缺规则解释 |

六个阶段共用 `src/domain/manufacturing_evidence.py:ManufacturingEvidence`：

- `record`：记录测量值、规则值、状态、来源、范围、坐标和完成性；有真实几何见证点时才调用 `emit` 生成定位问题。
- `absent`：记录缺规则、缺对象、未配准等原因。
- `checkpoint`：证据预算检查，不是基础设施取消令牌检查。
- `result`：保持原 `measurements/evidence` 字典出口。

轮廓近似的 ±0.004 mm 比较带只适用于几何；文档量测不继承该容差。缺规则时“有量测”不等于“已检查”。生产报告没有坐标时不造 `(0,0)`，也不生成跳转。

`MEASURED_RULES` 定义路径/单位/方向，`manufacturing_inspection_catalog.EXTRA_CAP_ITEMS` 定义部分覆盖台账名称/资料需求，供应商 YAML 提供数值。它们目前还不是一套完全统一的规则注册表，不能随意删除任意一份。

### 3.5 SMT 和整体分析

- SMT：`application.smt_analysis` → `smt_workflow` → 参数规则；可选 `smt_sources` 自动关联或哈希绑定对象 JSON → `smt_supplements` 的 ODB/STP 门控 → `prepare_objects` → 对象/装配规则 → BOM → 状态和标准摘要。
- `smt_sources` 可以利用 BOM 的明确属性生成装配分析资料，但不是 BOM 身份核对权威；`bom_analysis` 仍通过 BRD-only 核对入口生成。
- 整体分析目前仍由 `DFMDialog._run()` 后台闭包串起提取、PCB、BOM、SMT，`overall_analysis.compute_smt_snapshot` 负责 SMT 后半段，成功结果共享 `overall_run_id`。
- `combined_summary` 调用领域综合结论，不因一个模块成功就覆盖另一个模块的失败/缺口。SMT 异常时已有 PCB 结果可以保留，但不能整体放行。

### 3.6 报告与查看器

- 报告：`application.reports` 捕获结果快照 → 复核来源 → `adapters.workbench_report` 选择 XLSX/CSV/TXT/JSON 等格式 → 生成/排版 → 再复核 → 独占发布。报告层不重新定义 pass/fail。
- 查看器：`application.geometry_view.result_view` 按分析来源选底图和问题 → 领域显示模型 → UI 渲染。跨来源坐标不能叠成一个已配准模型。
- UI 显示过滤、分页和报告隐藏低优先级内容不改变底层分析结论。

## 4. 结果有哪些层次

| 结果字段 | 含义 | 不等于 |
|---|---|---|
| `items` | 参数/聚合检查项及缺数据占位 | 全部是硬判定 |
| `problem_locations` | 带来源身份的几何问题点 | 任意来源均可在 BRD 跳转 |
| `inspection_evidence` | 实际检查证据、范围和完整性 | 全板合格证 |
| `manufacturing_measurements` | 新增几何或显式生产量测 | 全板极值或真实报告认证 |
| `inspection_states` | 按检查键归并后的阶段和判定 | “部分检查”可提升为完整 |
| `capability_coverage.ledger` | 按能力路径记录的逐项覆盖台账 | 有占位行就已经检查 |
| `coverage` | 数据可用率等兼容统计 | 几何算法覆盖率 |
| `verdict_code / releasable` | 领域汇总的结论/放行门槛 | 任务完成标志 |
| `_analysis` | 跨业务统一摘要 | 可以独立忽略原失败的另一套结论 |

合并数据后应按现有链路执行：**检查状态归并 → 结论计算 → 统一摘要刷新**。`source_bundle.finalize_bundle` 封装该末端流程；PCB 服务也在自己的来源复核后执行。UI 和报告不另写一套推断。

## 5. 后台和安全边界

1. Tk 主线程读取控件值，worker 只接收普通值；完成回调再检查输入 revision。
2. `ui.tasks.TaskRunner` 处理回调/窗口生命周期，`infrastructure.tasks.TaskExecutor` 提供有界线程队列。
3. `cancellation` 管理取消/到期令牌；正式打包的后台重解析经 `isolated_call` 进入独立子进程，超时/取消可收尾。
4. `processes`、`windows_job` 只管理当前任务拥有的进程树，不能全局终止用户 CAD。
5. 源码普通单元调用通常直接运行解析函数，便于 mock；不能把这种测试说成打包进程隔离验收。
6. `publication` 在暂存和发布边界检查取消/到期，保护已有输出。关闭不代表删除此前所有中间产物。
7. 哈希证明内容版本一致，不证明客户资料或用户填写的生产报告真实。

## 6. 本轮改动、未动部分和下一步

**已改：**

- `application/smt_bom.py` 收窄为读 BOM、绑定 BRD、委托纯匹配、末端复核。
- 新增 `domain/brd_bom_rules.py`，承载原匹配算法和兼容结果键。
- 新增 `domain/manufacturing_evidence.py`，集中测量记录/容差/定位/预算逻辑。
- `domain/manufacturing_inspections.py` 将原 342 行主扫描函数拆成六阶段，公开编排入口为 18 行；阈值、阶段顺序、缺口和返回合同不变。
- 新增 `tools/test_logic_framework.py`，约束纯计算、输入不变、版本复核、阶段次序、无伪造坐标与预算。

**未改：**白色五区、执行入口、报告格式、规则/授权、CAD 设计、历史 EXE/ZIP；兼容门面不删除。本轮源码不自动注入既有 EXE，后续需要发布时必须另行构建和验收。

**建议后续依次整理，而非本轮已完成：**

1. 把 `DFMDialog._run()` 的整体业务闭包移到应用层协调器，UI 仅保留快照、进度和回调。
2. 分拆 Gerber 适配器的“解析 → 计算 → 结果挂接”，保持各阶段来源与能力版本合同。
3. 为自由字典增加逐步采用的结果/证据类型，统一多来源元数据合并；不直接破坏报告 JSON schema。
4. 明确旧 `bom_rules` 与 BRD-only `brd_bom_rules` 的不同调用者，再决定是否合并；禁止只看名字相似就共用。
5. 有专门回归保护后，再整理 `pcb_rules.analyze_design`、`pcb_report.build_dfm_workbook`、`smt_sources.build_smt_sources` 等长函数。

整理前只读清点：`src/` 307 个 Python 文件、53,914 行；属于维护导航统计，不是代码质量评分。备份及比较证据位于 `output/logic_framework_20261130_182504/`。

## 7. 如何验证与继续改代码

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest tools/test_logic_framework.py tools/test_brd_bom_coverage.py tools/test_layered_architecture.py -q
.\.venv\Scripts\python.exe -X utf8 -m pytest tools -q -rs
.\.venv\Scripts\python.exe -X utf8 -m ruff check src tools evan_dfm.py mpa_dfm.py --select E9,F63,F7,F82
```

- 修改前六个目标文件已备份到 `before.zip`；对照 30 个 BOM 场景及 10 个制造场景的完整结果结构和 emitted findings，均与原实现一致（`behavior_equivalence.json`），不是只比较通过数量。
- BOM 拆分专项 81 通过；制造阶段拆分专项 102 通过；新增结构合同/业务/架构组合 79 通过。全套回归另记实测结果，不能直接复用上一交付的 796 通过记录。
- 本轮完整回归：**804 通过、17 个子测试通过、0 失败，2 个 Tcl/Tk 环境初始化跳过**（`full_regression.xml`，413.81 秒）。两项跳过分别为异步归档识别与滚轮重绘队列检查，已独立复测 **2 通过、0 跳过**（`skipped_retest.xml`，3.82 秒）；不将其冒写成完整回归零跳过。
- 必须保留：BOM 当前 BRD 唯一依据、15 mil 中心距规则、未知不猜、缺规则不放行、来源坐标隔离、取消/到期发布保护、单 EXE 发布合同。
