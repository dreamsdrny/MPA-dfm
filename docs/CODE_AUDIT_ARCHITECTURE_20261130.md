# EVAN MPA-DFM：全代码检查与框架梳理（2026-11-30）

## 结论先行

当前工程已经是一个具备分层骨架的 **Python/Tkinter 模块化桌面单体**，不是只有 GUI 的脚本。但 R14～R16 连续增量使整体分析、查看器、报告、检查状态之间出现合同不一致。**建议先修正确性与状态一致性，再做模块拆分，而不是继续堆功能或直接换 GUI 框架。**

本次只检查、复现、生成审计资料：**没有修改产品源码、既有测试、配置、输入文件、历史交付，也没有重新打包。** 本文及 `output/audit_20261130/` 是新增的审计交付。

### 检查范围与证据

| 项目 | 本次结果 |
|---|---|
| 扫描范围 | 根目录 Python、`src/` 和 `tools/` 递归全部 Python；另检查配置、SKILL、批处理及 PyInstaller spec |
| Python 文件 | 368 个、61,880 行（包含测试和开发工具，不含 venv/build/delivery/output/客户资料） |
| 产品 `src/` | 275 个 Python 文件、49,515 行 |
| 语法/结构扫描 | 全部文件 AST 可解析，未发现语法错误 |
| 自动测试 | **604 passed，17 subtests passed**，172.19 秒，无失败/跳过 |
| 高影响静态检查 | `E9,F63,F7,F82` 通过 |
| 扩展 Ruff F 类检查 | 48 条：27 条未使用导入、6 条未使用局部变量、8 条惰性导出的静态未识别、5 条星号导出不确定、2 条重复字典键 |
| 依赖一致性 | `pip check` 通过；不是依赖漏洞扫描结论 |
| 配置 | 10 个 JSON/YAML 全部可解析；3 个 SMT 配置通过现有业务校验；TXD 2 产线、108 条原文记录 |
| 能力目录 | BRD 65 项，无目录加载错误；SMT 装配补充 51 类 |
| 历史交付 | 8 个有清单的交付 EXE 均与各自 `release.json` 中 SHA-256 一致 |
| 实际 CAD/实板 | **没有运行 Cadence、原生 SKILL、真实 ODB/STP 联合验收或新的 EXE 验收** |

“全代码检查”在这里指全量清点、语法/依赖扫描、静态规则、完整现有测试，以及高风险调用链人工阅读与定向复现；**不是逐行形式化证明或所有真实输入格式认证**。报告中的确定缺陷与架构建议分开描述。

证据目录：`output/audit_20261130/`

- `inventory.json`：文件行数、源码哈希、模块依赖、长函数、静态依赖环候选。
- `pytest.xml`：完整测试结果（JUnit 含 17 个子测试，因此 tests=621）。
- `ruff.json`：完整 F 类诊断，未自动修复。
- `config_validation.json`：配置解析/SMT 校验。
- `reproduce_findings.py` / `reproductions.json`：本轮最小复现及实际观察值。
- `scan_codebase.py`：可复跑的只读 AST 清点程序。

## 一、现在的框架

### 1.1 入口、分层与技术栈

```mermaid
flowchart TD
    Entry[mpa_dfm.py → evan_dfm.main] --> Boot[bootstrap.prepare_startup]
    Boot --> Auth[授权 / 固定公钥 / 配置签名 / EXE 哈希]
    Boot --> Runtime[运行配置 / 任务上限 / 日志 / 依赖]
    Boot --> UI[UI：Tkinter 工作台]
    UI --> App[Application：请求快照、工作流、来源复核]
    App --> Domain[Domain：规则、几何、覆盖、判定]
    App --> Adapters[Adapters：BRD/Gerber/ODB/BOM/STEP、CAD、报告]
    App --> Infra[Infrastructure：哈希、归档、线程、暂存发布]
    Adapters --> Domain
    Adapters --> Infra
    UI --> Life[UI TaskRunner → 有界 TaskExecutor]
    Legacy[平铺 src 模块 / services / design_inputs / brd_analysis 兼容出口] -.旧导入路径.-> App
    Legacy -.旧导入路径.-> Domain
    Legacy -.旧导入路径.-> Adapters
```

这是目标方向，实际代码仍存在通过兼容门面回绕和局部惰性导入。AST 工具发现的 11 组静态强连通分量包含函数内导入、兼容转发及 `from package import module`，**不能等同于 11 个运行时导入崩溃**。

| 技术 | 实际用途 |
|---|---|
| Python / Tkinter / ttk | 桌面界面、事件循环 |
| Gerbonara | Gerber 图元与孔径解析 |
| Shapely / GEOS / NumPy | 底片布尔、轮廓距离、STRtree 邻域与统计 |
| openpyxl | XLSX 输入与报告 |
| PyYAML | 内部基线、供应商能力配置（SafeLoader + 重复键拒绝） |
| Pillow | 问题图片、叠构图、查看器位图 |
| cryptography | Ed25519 授权、配置清单签名及加密基础能力 |
| extracta / Artwork / NC / brd2odb | 功能级可选原生工具，不是 Python 依赖 |
| PyInstaller | 单文件 EXE；正式路径 `tools/build_release.py` + `MPA_DFM.spec` |

### 1.2 目录实际职责和规模

| 目录 | 文件 / 行 | 实际职责 |
|---|---:|---|
| `src/ui/` | 29 / 9,648 | 总览、参数、结果、SMT、查看器、定位、线程回调与生命周期 |
| `src/application/` | 35 / 4,010 | 输入快照、PCB/SMT/BRD/Checklist/协同工作流、报告服务 |
| `src/domain/` | 44 / 11,597 | 规则/测量/覆盖/判定、BOM、几何内核 |
| `src/adapters/` | 51 / 16,302 | 实际格式解析、CAD 导出、读写与报告；部分大文件仍混有业务编排 |
| `src/infrastructure/` | 18 / 805 | 来源指纹、资源限制、有界线程、授权、日志、归档与独占发布 |
| `src/` 平铺模块 | 63 / 5,742 | 兼容出口与仍未迁移的器件/坐标/丝印等实现；不能整批删除 |
| `src/design_inputs/` | 15 / 1,177 | 多格式兼容与 ODB feature/connectivity 等仍在使用的解析实现 |
| `src/brd_analysis/` | 17 / 221 | BRD 目录、类型和旧路径兼容出口 |
| `src/services/` | 3 / 13 | 旧服务导入身份映射，不是第二套独立算法 |
| `tools/` | 88 / 11,661 | 自动测试、转换、发布、验收工具 |
| `config/` / `templates/` | 独立数据 | 内部设计规则与厂商能力分开；模板不是当前板证据 |
| `output/` / `delivery/` | 生成物 | 审计/回归/报告与带匹配许可证的历史交付，不作为源模块 |
| `store-brd/` / `store-bom/` / 其他客户目录 | 输入资料 | 不属于可自动清理的遗留代码 |

101 个产品短模块不超过 25 行，多数是兼容门面。未发现超过 20 行函数体的**完全相同 AST 副本**；这不排除语义重复，例如两种报告又各自生成问题汇总、两条 SMT UI/整体分析提交路径。

### 1.3 关键数据流

**BRD PCB：**

```text
导入 BRD
  → import_brd：解析有效性 + stat 签名 + SHA-256
  → GUI 捕获 PCBAnalysisRequest（普通值，深拷贝）
  → 后台 extracta（隔离副本；不启动 Editor）
  → pcb_workflow：enrich_design
  → 原生制造导出 或 外部 Gerber/ODB 分支
  → 参数能力 + 几何/对象检查 + problem_locations
  → reconcile_inspections → finalize_verdict
  → 输入/规则复核 → GUI revision 复核 → 显示
```

**独立 Gerber：**`import_gerber → staged_gerbers → GerberAnalysisRequest → run_gerber_analysis → 几何/能力/覆盖/结论`。不绑定 BRD、不生成 Allegro 坐标跳转命令；没有 BRD 的 SMT 不能假装已运行。

**整体分析：**目前主要在 `DFMDialog._run()` 的后台闭包内完成 `PCB → compute_smt_snapshot → 同一个 overall_run_id`。`application/overall_analysis.py` 仅做 SMT 后半程和综合文案，不是完整整体分析协调器。

**SMT：**`smt_analysis 服务 → smt_workflow → BOM / 自动关联或哈希绑定对象 JSON → ODB/STP 补充门控 → prepare_objects → 数值规则/对象规则/scan_assembly → 内部基线 → 状态汇总/来源快照`。

**报告：**`application.reports` 捕获快照/复核输入 → `adapters.workbench_report` 选择格式 → PCB/SMT/综合写入器 → `format_workbook` → 再次复核来源 → `publish_files` 独占发布。当前“原始 findings / 合并显示 / 覆盖状态”仍分散在多个转换函数。

**查看器：**总览 `_load_viewer` → `application.geometry_view` 只读解析 → `domain.geometry_view` 简化显示模型 → viewer 自建线程 → Pillow PNG → Tk 主线程替换 PhotoImage。该自建线程/队列目前不受 TaskExecutor 的资源上限约束。

**定位：**显式用户动作 → `cad_tools` / AllegroSession / SKILL → 原生窗口只读定位、高亮。不能把这条交互路径混入自动 BRD 数据提取。

## 二、确定发现的问题（尚未修复）

优先级：**P1=影响结果可信度/来源/坐标或持续性能，先修；P2=流程、界面和维护一致性；P3=清理与复现性。** 这些不是本轮自动修改清单。

### P1-01：统一摘要遗漏 SMT BOM/装配失败

- 位置：`src/domain/results.py:33-46`；对照 `src/domain/smt_rules.py:229-243`。
- 复现：数值 item 全通过，但 `assembly_findings` 有 fail；SMT 文案是「不符合所选能力」，`_analysis.verdict` 却是 `review`。
- 影响：同一结果两种权威口径不一致；**没有复现全板误放行**，因为统一摘要仍受 complete=false 限制，但不能把实际失败降为需复核。
- 建议：统一收集 numeric/object/BOM/assembly/supplement 的失败证据，然后由一个判定服务计算。不要让 UI、报告、统一摘要分别重推断。

### P1-02：能力库“有对应行”被计成“已判定”

- 位置：`src/domain/pcb_coverage.py:152-181`，`src/domain/inspection_state.py:93-115`。
- 复现：`design=None,status=info` 的“最小机械钻孔”占位行，就使一个能力项统计为 `covered=1`，台账写「已由检查判定」，need 为空。
- 局部扫描回填还会把部分证据直接标成「已由检查判定」，没有把 partial/checked 分开展示。
- 建议：分开 `mapped / data_available / inspected_partial / inspected_complete / verdict`；覆盖总数按能力路径统计，不按显示名称或占位行存在性统计。局部检查不升级为完整判定。

### P1-03：报告链路丢失未判定状态

- 位置：`src/domain/pcb_issues.py:194-216`；后续 `group_issues:638-640`。
- 复现：真实 `analyze_design({})` 产生 40 条带“缺数据/未接入”的 item，但转换后的 issue **0 条带 coverage_state**；报告状态回退成「打开」，不是「未接入·未判定」。
- 原因：测试用例直接构造带 coverage_state 的 issue，绕过了真正丢字段的 item→issue 转换。
- 建议：固定 Issue DTO，显式保留 rule_id、field、coverage_state、inspection_phase、decision_scope 和来源，不用自由字典转换时挑部分字段。

### P1-04：不同要求值的问题组会串坐标

- 位置：`src/domain/pcb_issues.py:563-581,618-622`。
- 复现：同名“铜间距”、同层 TOP，要求分别 0.1/0.2mm；虽然保留两个组，但**两个链接页都拿到 0.1 和 0.2 两条坐标**，各自数量都变 2。
- 原因：分组键包含阈值，回捞坐标却只按原始 rule 文本+layer，不核对规则/阈值/来源 ID。
- 建议：扫描生成 finding_id、rule_id、limit_id；组保存成员 ID，报告只读成员，不再按文本搜索位置。保留完整精度阈值与比较方向，不把未知值或接近数值擅自合并。

### P1-05：ODB 空间采用门控与既定承诺不一致

- 位置：`src/application/smt_supplements.py:75-84,122-129,151-169`。
- 复现：料号和明确 DNP 都未取得（identity missing=2），无可比板框，仍能得到 `spatial_gate_passed=true` 并解锁 `copper_top`。
- 原因：`metadata_missing` 与部分 `geometry_missing` 没进入 `valid` 条件；有引脚/FID 一致子集时也未对 BRD 原生清单完整性作同等强制验证。
- 影响：结果仍会列 review 缺口，并非整体放行；但制造层已经参与空间判定，弱于此前描述的身份/版本门槛。
- 建议：把“仅显示”“允许局部计算”“允许作为最终制造层”分成明确策略与证据需求。按当前既定规则收紧前两类身份缺口；若允许局部证据计算，应显式记录范围，不宣称完整空间门控通过。

### P1-06：查看器可以把旧问题标在新资料上

- 位置：`src/application/geometry_view.py:102-115`；`src/ui/dfm_dialog.py:998-1045,1200-1209`。
- 复现：分析快照指向底片 A；修改底片后 `result_view` 仍可读取新版本并带上旧问题坐标，不验证分析时指纹。
- 总览 viewer 缓存独立于分析结果失效/换板，并优先用缓存打开；可能仍显示此前导入图形。
- 建议：分析查看器绑定 analysis_id + 来源 SHA-256；打开前复核快照。独立查看器可保留旧缓存，但必须清楚标“独立历史快照/非当前分析”，不能当本轮问题底图。

### P1-07：滚轮后低清重绘循环与无界队列，卡顿未彻底解决

- 位置：`src/ui/geometry_viewer.py:36-37,128-151,229-265,299-306`。
- 复现：一次滚轮后停 1 秒，`_interactive` 仍 true，约新增 **11 次请求**；画布 484×534，仍渲染 200×178 的低清图。
- 原因：滚轮没有“停止后恢复高清”的定时器；低清 size 与画布 size 不同又触发补帧，形成循环。`queue.Queue()` 不限长度，逐个处理旧帧；丢弃展示不等于没做旧帧计算。
- 另有风险：请求没带独立模型快照，worker 访问可变 `self.model`；set_model/图层修改可与渲染重叠。
- 建议：latest-only 单槽请求、单一 worker；模型快照/版本随请求发送；交互结束一次性高清；revision 在交互发生时就失效，不能等 debounce 后才增长。

### P1-08：查看器多层开口把下层铜擦成背景

- 位置：`src/adapters/geometry_raster.py:62-100`。
- 复现：下层整面铜、上层带孔圆环；环中心像素是背景 `[16,24,32]`，下层铜被遮掉。
- 原因：所有层画进同一 overlay，孔用不透明背景填充，不能透出下层。
- 建议：每层独立透明掩模处理外环/孔，再按可控 alpha 合成；层开口不是全栈擦除。大型图形按对象边界/空间索引裁剪；当前使用 layer.bounds 判断每个 polygon，不能真正避免全层遍历。

### P1-09：显示几何预算可绕过，深度放大使用已丢失的细节

- 位置：`src/domain/geometry_view.py:24-40,74-90`。
- 复现：点预算 4，一个 5 点环全部进入且 `truncated=false`。
- 固定“整板宽度/1600”的简化只在导入时做一次；随后深度放大不会从原几何恢复细节，步长抽样也不是几何误差受控简化。
- 建议：显示模型保留原始几何索引与分级细节；每个 ring 明确限预算，不足时如实标截断，不能破坏孔语义；不要把模糊/抽稀说成精确可量测。

### P2-01：总览导入与分析输入是两套状态

- 位置：`src/ui/dfm_dialog.py:984-1024`。
- 复现：总览导入 Gerber 后 viewer source=`new_files`，PCB 输入与配套 Gerber 字段仍为空。ODB 同样未同步到 PCB/SMT 输入；菜单却写“查看器 + SMT 协同”。
- 建议：一个项目输入模型，由“仅查看/参与分析”显式选择；确认前不自动影响判定，但也不能显示成已经导入分析。导入 ODB 时提供多 step 正式选择控件。

### P2-02：进度存在多个定时器链，失败阶段计数失真

- 位置：`src/ui/progress_matrix.py:47-75,83-93,126-142`。
- 复现：start + advance 三次产生 4 个 after 任务；finish 只取消 1 个，剩余 3 个。失败时 completed=全部阶段、target=1，却仍显示部分红点。
- 整体分析只发一次 `smt`，没有把 `compute_smt_snapshot` 的 SMT 内部 progress 接回总览；无此回调就不能声称所有点逐阶段反映实际执行。
- `bool(geometry_coverage)` 被当成“有缺口”，即使里面全是 measured 也会黄点；整体进度没把 SMT 所有缺口统一判断。
- 建议：单一 after；阶段事件用 start/finished/failed/skipped，不能根据到达后面的阶段就把前面全部算完成；执行进度与制造判定分别显示。

### P2-03：新增叠构页后固定页签索引没迁移

- 位置：`src/ui/dfm_results.py:162-171,278`；`src/ui/dfm_dialog.py:643,1453`。
- 当前 index1=叠构剖面，index2=问题坐标，index3=器件坐标；代码仍把 1 当问题坐标、2 当器件坐标。
- 影响：定位选错页；`show_components` 给问题坐标页改器件标题；Gerber 模式隐藏错页。
- 建议：保存 tab widget 或语义键，不使用魔法数字索引；测试真实导航行为而不是只确认页签数和文字。

### P2-04：合并报告没有复用同一问题分组，单图策略不完整

- 位置：`src/adapters/workbench_report.py:68-79,130-131`；`src/adapters/smt_report.py:133-134`。
- 综合 workbook 同时有 `PCB_Issue summary`、`SMT_Issue summary`、全局 `Issue summary`；PCB 专页已合并，全局却调用未分组的 pcb_entries，重复项与图片重新出现。
- 建议：统一 ReportModel，只建立一次问题组和图片对象；PCB/SMT/综合三种报告只选择范围，不再重新统计。

### P2-05：通用 Excel 排版覆盖新明细表约定

- 位置：`src/adapters/pcb_report.py:430-484`；`src/excel_layout.py:25-29,90`。
- 复现：明细页原冻结 A9（第8行坐标头），排版后变 A2。新表头没被旧检测规则识别；长文本插续行后固定“第 N 行代表图”文字也可能失效。
- Issue 链接页最多 3000 坐标，没有完整出现在对应页；剩余记录虽在全局问题坐标页，但不完全等同用户要求的“对应界面全部坐标”。
- 建议：报告页模板显式声明 header_row/freeze_panes/图片锚点；长组自动续页且保持同一问题 ID/跳转链。总览分开显示“原始记录数/分组数/有坐标数”。

### P2-06：测试通过的保证范围小于以往交付说明

- 位置：`tools/test_geometry_viewer.py:110-141`：pump 默认 until 返回 true，省略 until 时几乎不等待；“请求数≤4”的谓词在请求执行前就满足，没真正测拥堵；没测实际全屏恢复分辨率与长期内存。
- `tools/test_issue_grouping_coverage.py:41-57`：只断言不同阈值保留两组，没校验各自成员坐标；未判定 marker 测试绕过 item→issue。
- 旧实板报告复核脚本 `output/r16_check.py:29-32` 在重建 issue 时把全部 `required` 写成 `None`，所以此前“820 101→62、9张代表图”只能视为这个简化回读脚本的结果，**不能证明实际不同阈值得到正确分组，也不是本轮重新跑真实 820 生成的新验收报告**。
- `tools/tk_env.py:3-9` 的 `couldn't read file` 范围偏宽，可能把真实资源缺失混成 Tcl 环境跳过。
- `evan_dfm.py:201-218` / `tools/verify_release.py:179-186`：64×64 首帧、有 mm/px 文本就算查看器通过；没有实际 ODB 查看器/全屏/压力验收。
- 建议：新增本轮复现的回归断言，完整链路读回报告；真实 GUI 映射/最大化后测尺寸、定时器、帧数和队列上限。Cadence/SKILL 仍需目标机验收。

### P3：工程维护与构建复现性

1. `src/ui/dfm_dialog.py` 1906 行，含输入路由、整体分析闭包、查看器导入、进度、Editor 会话、导出；很难单独测流程。
2. `pcb_rules.analyze_design` 786 行，`pcb_report.build_dfm_workbook` 493 行，`smt_sources.build_smt_sources` 342 行；拆成阶段和单一规则处理器比继续追加 if 更稳。
3. 兼容门面大量存在 `sys.modules` 身份映射/星号导出/惰性导入，保留旧 mock 目标有价值，但需明确哪些是唯一实现；不能看到重复文件名就删除。
4. `Evan_DFM.spec:20`、`Evan_BRD.spec:23` 引用了已不存在的 `smt_capability_template.yaml`，没覆盖 TXD/现行授权构建合同，且仍 upx=true。正式 `MPA_DFM.spec` 不能和它们混用。
5. `tools/build_release.py:85` 按日期复用配置 staging，会残留曾经存在但后来移除的配置；建议每次构建全新 staging、source revision/hash 和锁定依赖版本写入 release。
6. 依赖只有版本区间、没有锁文件；今天 build id 仍是 20261127-R16，后续日期不要重复以老 build id 发布改动。
7. 历史文档仍描述旧 trace_filter、两程序方案、附文档交付及旧页签索引，应建立一份当前架构入口，把历史记录明确归档为“历史”，不删除。
8. Ruff 的 48 条主要是维护项，不应说成 48 个已确认功能崩溃。F822 多为 `__getattr__` 惰性兼容导出的静态未识别；F601 两处重复词条需消歧。

## 三、建议保留和调整的边界

### 已有较好的基础，优先保留

- 授权前启动检查、Ed25519 签名清单、公钥固定和 EXE 哈希绑定。
- 有界 TaskExecutor、Tk 主线程回调；请求捕获/深拷贝与输入 revision 失效机制。
- BRD/规则/制造资料分析前后哈希核对，以及报告发布前再次复核。
- 不采用 extractall 的只读归档容器，路径穿越/链接/数量/解压预算校验。
- 临时目录完整生成、独占写入、不覆盖既有输出、失败仅回滚自己创建文件。
- 缺数据/partial 不放行，以及本体模型不认证实体引脚的基本限制。

本轮静态检查未在 `skill/imp_highlight.il` 发现创建/删除铜图形或保存设计的命令；主要是读取 DB、临时显示/高亮和输出 CSV。**这不等于实际 Allegro 版本 API 兼容性或无副作用认证。**

### 推荐保持模块化单体，不急于微服务/换 GUI

```text
src/
  bootstrap.py
  application/
    project_service.py       唯一项目输入、来源版本、分析快照
    overall_workflow.py      完整 PCB→SMT 协调器（从 GUI 搬出）
    pcb_workflow.py          BRD/Gerber/原生制造策略
    smt_workflow.py          SMT 数值/对象/装配/补充资料
    viewer_service.py        独立查看 vs 分析快照查看
    report_service.py        唯一 ReportModel，格式只是输出策略
  domain/
    contracts/               Evidence / Finding / Coverage / RunEvent
    pcb/ smt/ geometry/      纯计算规则（分目录可后置）
    verdict.py               fail > review > pass 的单一聚合
    issue_grouping.py        只分组，不改原始 findings、不回捞文本
  adapters/
    readers/ cad/ renderers/ reports/
  infrastructure/
    snapshots.py tasks.py archives.py publication.py ...
  ui/
    workbench.py             主窗口仅组合页面、转发事件
    overview.py pcb_page.py smt_page.py
    viewer.py report_dialog.py
  compatibility/             可逐步集中，但保留原 src 旧路径出口
```

这是分期目标，不建议现在一次搬完目录。第一步先增加普通数据类型与测试，保留旧接口适配，随后逐块拆开。

### 核心合同应统一

| 合同 | 至少包含 |
|---|---|
| ProjectInput | board/source ID、文件角色、SHA-256、版本、用途（仅查看/参与分析）、对齐证据 |
| AnalysisRun | run_id、输入快照、规则快照、PCB/SMT 独立状态、开始/结束时间 |
| Finding | finding_id、rule_id、scope、阈值/比较方向/单位、对象ID、位号/引脚、XY、实际测量、来源 |
| Inspection | capability_path、data_available、checked_scope、complete、verdict、missing_requirements |
| IssueGroup | 稳定 group_id、原始 finding IDs、聚合规则、代表图 finding_id；不靠中文规则名 join |
| RunEvent | run_id、stage_id、started/completed/failed/skipped、真实进度；与制造通过判定分离 |
| RenderRequest | model_id/revision、viewport、size、可见层 IDs；latest-only、预算固定 |
| ReportModel | 唯一判定与覆盖、唯一组列表、完整成员、单张代表图、来源快照 |

## 四、建议实施顺序

1. **结果正确性**：统一失败聚合；修覆盖占位误判与状态丢失；组成员用 ID 关联，严格核对不同阈值坐标；ODB 合同门控对齐。
2. **来源与界面状态**：唯一项目输入模型；分析查看器来源验证；页签按 widget 引用；明确独立查看导入不等于分析导入。
3. **显示性能与进度**：latest-only 渲染、滚轮 settle、透明层合成、严格预算；单一定时器、正确阶段事件、全屏压力测试。
4. **报告一致性**：一份 ReportModel、一个分组/图片策略、分页完整坐标、Excel header/锚点显式元数据。
5. **渐进拆分**：先把整体分析和报告预处理从主窗口迁入应用服务，再拆 PCB/SMT 规则；兼容路径保留并测身份一致性。
6. **工程化发布**：依赖锁定、全新 staging、完整 build provenance、单一正式构建入口、真实板/目标机器验收，再签发新 EXE。

## 五、本轮边界与后续原则

- 本轮证据说明：**既有测试全部通过，但以上缺陷可以在当前代码复现。** 应先补针对真实问题的回归，再改代码。
- 没有重置未提交的 R15/R16 改动，没有清理 `.memsearch`、客户资料、旧交付或历史输出。
- 全部源码哈希与扫描开始时一致；本轮没有把审计意见混成产品修复。
- 未运行行/分支覆盖率工具，因此 604 项通过是测试数量，不能换算成“代码覆盖率 100%”。
- **导入成功、执行完成、进度填满、生成报告均不代表制造放行。** 部分检查/未知资料继续阻断完整放行；修覆盖显示时不能通过删除缺口来“提高通过率”。
