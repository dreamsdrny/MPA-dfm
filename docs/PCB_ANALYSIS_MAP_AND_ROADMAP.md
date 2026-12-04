# PCB分析链路梳理与下一阶段开发方向

日期：2026-12-03；基线：EQ PCB-DFM 0.0.3（本梳理记录0.0.2→0.0.3改造前发现的问题，作为实现依据保留）。

本轮先梳理和提出方案，不修改既有业务代码、客户资料或已交付EXE，不重新打包。对src下全部363个Python文件（62,487行）建立AST/导入/函数清单，并重点阅读当前Qt导入、PCB执行、规则比较、状态归并和报告链路。静态清单不等于逐行人工审计，也不等于全部算法验证。完整清单、源码哈希和两个合成复现见 `output/pcb_architecture_audit_20261203/`。

现有工作区已有大量修改，本次不还原、不覆盖它们。

## 1. 已确认的问题

### 1.1 混合多选被错误地当作Gerber文件集

`src/ui/qt_workbench.py:browse_source()`：

- 使用getOpenFileNames允许多选，但只要len(paths)>1就调用load_gerber_set(paths)。
- 只有单选才调用 `src/application/pcb_materials.py:detect_primary_kind()`。
- import_gerber_set逐个检查Gerber文件头，BRD、ODB++归档、BOM、IPC、坐标表均不能走这里；所以并非解析器都不支持，而是UI分流合同不支持混选。
- `load_source()` 会清空supplements、stackup、options，已存在主来源时清空BOM；重复使用主导入入口会替换/重置，而不是增量补充。
- `load_gerber_set()` 每次清空BOM和补充资料；散装NC Drill也不能通过其Gerber头检查。
- 当前补充入口可分别导入Gerber/ODB++/IPC-2581/IPC356/坐标，但要求用户先选类型、再单选，最多8个来源。

合成Qt复现：一次选择 synthetic.brd、manufacturing.tgz、materials.xlsx、placement.csv、test.ipc，全部传入load_gerber_set，load_source调用0次。未打开真实客户文件。

### 1.2 识别方式不统一

- BRD主识别先看.brd后缀，后续正式导入才验证结构。
- ZIP/TAR/TGZ/ODB一般通过matrix/matrix结构判断ODB++；有效RAR当前直接返回gerber，目的是避免UI线程解压，但这也使RAR内ODB++不能在此自动识别。
- XML检查IPC-2581标记，Gerber检查%FS/%ADD；不能凭扩展名区分所有.txt/.csv/.xml/.zip。
- BOM依赖表头，坐标依赖REFDES和明确XY单位，IPC356有UNITS CUST与记录结构；这些解析能力已经存在，但没有统一导入规划器。
- XLSM可能是BOM，也可能只是DFM参考报告，不能把所有Excel都当BOM。

### 1.3 数据可用率提示可过期

代码链：

1. `src/domain/pcb_rules.py:compute_coverage()` 按字段是否存在计算关键输入统计；硬板固定15项、软板增加3项。
2. analyze_design中小于0.6时生成“参数覆盖率…低于放行要求60%”。60%是当前代码内置策略，不是从本轮板厂YAML读出的标准。
3. `src/domain/inspection_state.py:reconcile_inspections()` 用后续扫描证据更新coverage，并将提示改写为“数据可用率…”。
4. 后续再归并时只识别“参数覆盖率 ”前缀，不识别已经改写的“数据可用率 ”。因此新统计更新后旧文字仍然留下。
5. `src/domain/verdict.py:finalize_verdict()` 从release_blockers生成verdict_reasons，报告照实写入旧提示；报告不是这个过期值的计算源。

本地905已保存快照：coverage.checked=9、total=15、ratio=0.60，但release_blockers和verdict_reasons仍有“数据可用率20%低于60%”。再次reconcile仍不能清除。用户提到22%的那份运行未取得，因此不把本地20%冒充用户22%的实测结果。

合成复现：4/18得到22%的提示，之后将同一结果的数据统计更新为18/18，再次归并后ratio=1.0，但旧22%提示仍存在。证明状态同步缺陷，不证明客户板应通过。

### 1.4 指标混合和来源粒度还需完善

- `coverage`是15/18项关键输入统计，包含组装/拼板资料，不能表示全部PCB算法覆盖。
- `capability_coverage`是按当前能力库路径展开的台账，与coverage不是同一分母；部分项需要生产实测文件，不能靠Gerber补齐。
- `inspection_states`表示已取得/已检查/部分检查/未获取，缺少适用性与完整来源维度的统一合同。
- reconcile_inspections主要按check_key归并，多来源合并后可能把不同来源的范围放在同一个规则状态下；必须防止A来源证据抵消B来源缺口。
- 既有参数回填parameter_snapshot可以显示局部量测，但不应把显示值反写成下一轮输入或全板极值。
- 本地905数据统计还缺器件间距、基准点、器件到板边、测试点、工艺边、Mark点；这六项不能仅因导入更多文件就默认齐全。

## 2. 点击“执行分析”实际经过哪些文件

### 2.1 公共入口

```text
mpa_dfm_qt.py
  → src/ui/qt_workbench.py
      browse_source / load_source / load_gerber_set：导入
      browse_bom / load_supplement：补充资料
      run_analysis：捕获当前输入快照，提交后台任务
  → src/ui/qt_tasks.py：后台执行、取消、拒收过期结果
  → src/application/qt_workbench.py:analyze_source
      ├─ BRD：原生提取、设计比较、制造导出和检查
      └─ Gerber / ODB++ / IPC-2581：独立制造资料检查
  → src/application/pcb_materials.py:attach_materials
      分别检查补充来源、BOM、坐标、IPC端子网络
  → src/application/source_bundle.py:finalize_bundle
  → src/domain/inspection_state.py + src/domain/verdict.py
  → src/application/parameter_snapshot.py：界面参数显示快照
  → src/ui/qt_workbench.py:accept_payload：显示结果
```

### 2.2 BRD路线

```text
src/application/qt_workbench.py:analyze_source
 → src/domain/pcb_inputs.py:brd_design_values（经application/pcb_inputs导出）
 → src/application/brd_pipeline.py:run_brd_pipeline
 → src/application/brd_extraction.py
 → src/adapters/extracta.py + extracta_objects.py（本轮原生对象）
 → src/application/pcb_analysis.py:run_pcb_analysis
 → src/application/pcb_workflow.py:run_pcb_analysis
     → src/dfm_engine.py:analyze_design
       → src/adapters/pcb_configuration.py：加载所选能力、校验指纹
       → src/domain/pcb_rules.py：参数与能力比较
       → src/domain/pcb_coverage.py：能力库台账
     → src/application/source_bundle.py:attach_bom（可选）
     → src/application/manufacturing_workflow.py:analyze_brd_manufacturing
       → src/adapters/manufacturing_export.py：Gerber/NC/ODB原生导出
       → src/adapters/gerber_analysis.py + src/odb_dfm.py：可用产物检查
       → src/application/export_consistency.py
         → src/domain/export_consistency.py：原生对象与导出资料对照
     → src/application/hole_wall_spacing.py
       → src/domain/hole_wall_spacing.py：异网圆通孔壁实测
     → 状态归并、唯一结论、参数快照、来源复验
 → 可用制造产物追加deep_manufacturing逐层/网络检查
 → attach_materials：显式补充资料分别检查
```

BRD导入的初步读取在 `src/application/board_inputs.py`、`src/adapters/brd_reader.py`；原生extracta提取不等于这个快速读取。Constraint Manager的最小线宽/间距是约束值，不是实测铜间距。

### 2.3 无BRD制造路线

```text
src/application/deep_manufacturing.py:import_deep_source
  ├─ Gerber → src/application/gerber_analysis.py → src/adapters/gerber_input.py
  ├─ ODB++  → src/adapters/odb_reader.py
  │            + src/design_inputs/odb_features.py / odb_connectivity.py
  └─ IPC2581→ src/adapters/ipc2581_reader.py

analyze_deep_source
  → analyze_design：明确设计参数与板厂能力比较
  → Gerber：run_gerber_analysis → adapters/gerber_analysis.py
  → ODB++：src/odb_dfm.py → src/domain/pcb_objects.py
  → ODB/IPC2581：adapters/normalized_manufacturing.py
  → src/domain/layout_checks.py：共同制造几何规则
  → src/domain/manufacturing_inspections.py：工艺/实测合同
  → src/domain/hole_manufacturing.py：孔工艺规则
  → src/domain/layer_measurements.py：逐层宽/颈/间距
  → src/domain/net_connectivity.py：物理铜与明确逻辑网表比较
  → 同一来源的几何/问题/范围和参数快照
```

`src/domain/layout_geometry.py`提供距离、布尔运算、邻域索引和扫描预算；预算耗尽只能标未完成。Qt交互默认每来源max_candidates=10000、max_findings=2000，多导文件不会自动变成完整扫描。

### 2.4 对照对象和标准

| 检查 | 数据从哪里来 | 真正比较的代码 | 对照标准/边界 |
|---|---|---|---|
| 参数能力 | BRD约束、原生提取、确认参数/叠构 | domain/pcb_rules.py | 所选板厂/板型/等级YAML；单位转换与方向比较 |
| 铜/阻焊/丝印/板边 | Gerber或归一化ODB/IPC几何 | adapters/gerber_analysis.py、domain/layout_checks.py | 板厂限值及明确工艺合同；局部候选不等于全局DRC |
| ODB对象 | FID器件/引脚/过孔与同源最终铜 | src/odb_dfm.py、domain/pcb_objects.py | 内部基线或显式覆盖规则；来源不同时不直接配准 |
| 钻孔/孔环 | NC工具孔、孔跨度/工艺、铜盘 | adapters/drill_reader.py、domain/hole_manufacturing.py | 机械/激光、镀覆、层段必须明确 |
| 圆通孔壁 | 原生逐孔XY/孔径/网络/层段 | domain/hole_wall_spacing.py | 中心距减两半径；与BRD约束设置分开 |
| BOM与BRD | bom_reader读取 + 当前BRD哈希绑定原生清单 | application/smt_bom.py、domain/brd_bom_rules.py | 位号、数量、封装、料号、面别、DNP；耗材/图纸不当漏件 |
| BOM与制造资料 | 所选ODB step/IPC或坐标清单 | application/pcb_materials.py、domain/pcb_materials.py | 独立来源比较，不冒充BRD身份；当前会选择首个可用制造清单，批量版需显式选择 |
| 坐标/IPC网表 | adapters/pcb_supplements.py | domain/pcb_materials.py | 精确位号/引脚；不能按最近XY猜网络 |
| 导出一致性 | 本轮Gerber/NC/ODB及原生对象 | application/export_consistency.py、domain/export_consistency.py | 本轮哈希、层数、可比几何/孔/器件；外部资料不冒充本轮导出 |
| 状态/结论 | 上述结果与缺口 | domain/inspection_state.py、domain/verdict.py | fail优先；缺资料/部分检查不能当pass |

能力库：`config/suppliers/pcb/pcb_capability_hongban.yaml` 与 `pcb_capability_sihui.yaml`；对象基线：`config/internal/pcb/pcb_object_rules.yaml`。内部设计基线：`config/internal/pcb/pcb_design_rules.yaml` 由 `domain/pcb_design_checks.py` 在几何补充检查中默认执行（选择任一板厂均运行），覆盖 9 类现场问题：器件间距、SMD 焊盘上孔、测试点尺寸、图形到板边、丝印压焊盘、关键焊盘保护胶带、T面镭雕白油块盲孔、0201 焊盘间距、拼版流板标识。内部基线为 `warn_limit` 建议，显式 `design_rules` 覆盖才 `fail`；器件本体/封装/胶带/白油块/拼版需显式声明，缺数据记录覆盖缺口而非通过。`pcb_design_rules.yaml` 还服务其他设计/checklist 路径，不能说 Qt 点击执行就已跑完其中全部规则。

### 2.5 报告不是检查引擎

`src/application/reports.py → src/adapters/workbench_report.py → review_report.py → delivery_report.py / delivery_review.py`。

“分析依据”写的是result.verdict_reasons/release_blockers及来源哈希，本身不重新计算22%。修复必须首先在业务状态层完成，不能只替换Excel文字。

根目录很多旧入口只是兼容别名（例如src/manufacturing_pipeline.py指向application/manufacturing_workflow.py），但src/dfm_engine.py、src/odb_dfm.py仍有实际逻辑。SMT名称的application/smt_bom.py也被PCB实际调用，不应按名字删除。当前Qt仅开放PCB，不等于所有SMT装配算法已经运行。

## 3. 下一阶段修改设计

### P0-A：先修复统计一致性

最小修复范围：domain/inspection_state.py及新增合成测试，必要时补充result指标合同与报告说明。

1. 可用率阻塞从当前结构化统计重建，迁移旧“参数覆盖率/数据可用率”文字，不依赖单一前缀更新。
2. 同一快照反复归并结果相同；可用率升/降后提示及时变化，不能残留旧百分比。
3. 显示分子/分母、适用项、已取得项、缺项、所需来源，而非单独百分比。
4. 把设计数据可用性、规则已执行/部分执行、能力库接入、生产实测资料四类分开呈现。
5. 短期不降低0.6门槛、不改变不符合项；后续若改为按适用必需项判断，要单独审批规则策略、标版本并回归。
6. 真实生产检测项（孔壁粗糙度、镀层均匀性等）标成需板厂证据，不承诺靠设计文件自动算出。

### P0-B：混合多选与资料台账

建议新增 `src/application/pcb_import_plan.py` 和输入识别适配器（拟议文件，尚未实现）；Qt仅展示计划并提交确认。

步骤：选择多个文件 → 后台有界识别 → 导入清单预览 → 确认主来源/补充角色/Step → 全部解析到临时结果 → 一次提交到工程。

| 格式/内容 | 分配角色 |
|---|---|
| 有效BRD | 原生设计候选主来源 |
| 含matrix/matrix的ODB容器 | 制造来源；多Step必须选择 |
| IPC-2581 XML结构 | 独立制造来源 |
| RS-274X/X2内容 | 同一套Gerber层集合；同角色重复必须提示版本冲突 |
| Excellon/NC Route | 钻孔/锣型补充；明确单位、镀覆/工艺/跨度，不把它当Gerber |
| 明确BOM表头的XLSX/XLSM/CSV/TSV | BOM候选；多个BOM需选择/分版本，不静默拼接 |
| REFDES+XY及单位或COMP_XY结构 | 坐标表；与BOM歧义时让用户确认 |
| IPC-D-356记录 | 电气测试网表补充，不作为几何主来源 |
| JSON | 根据schema区分叠构/工艺配置，必须明确确认，不自动采用任意JSON参数 |
| XLSM参考报告/PDF/图纸或未知内容 | 附件/未识别，明确当前不参与哪些自动检查 |

识别顺序为扩展名候选→魔数/结构/表头→真实解析校验；归档识别和大文件解析不能在UI线程执行。RAR也按内容识别，不因扩展名强制Gerber。所有阶段遵守现有解压/文件大小/资源预算，不执行宏。

主来源建议顺序BRD→ODB++→IPC-2581→Gerber仅作为预选：多个BRD、多制造版本、多BOM或Step不明确时必须确认。文件同目录/同名/同扩展名不证明同版，更不证明坐标对齐。

台账字段至少包含路径、类型、主/补充角色、哈希、板号/版本声明、Step、单位、面别/坐标系、解析状态、可提供证据、缺口。重复路径与完全相同内容提示去重；不能用“后导入覆盖前导入”。新增资料不清空已经确认的其它资料；切换主来源应明确确认并重新验证关联。失败/取消不能留下半个新工程或旧结果冒充当前结果。

### P1：提高有效数据取得率，而不是改百分比

- 对齐字段别名（例如test_pad_diameter/test_pad_2wire）和来源合同；分清约束值、几何量测、人工确认与生产实测。
- 资料来源齐全后优先用已有原生/制造证据，不强制用户安装导出器才允许外部ODB执行；外部ODB不能假装本轮BRD导出。
- 完善明确器件外形/板框后的器件间距与板边检查；坐标中心点不能冒充器件轮廓。
- 基准点、测试点、工艺边需对象属性/拼板图与工艺声明，不凭名称、圆形或器件前缀猜。
- 规则检查状态使用“来源+Step+坐标系+层/面+规则+限值”身份归并，杜绝跨来源抵消缺口。
- 分层运行、分批量测、完整预算状态与恢复执行，不能只把max_findings调大而隐藏截断。

## 4. 按200美元级有限预算的优先顺序

这里是功能取舍建议，不是收费报价、支付操作或承诺可以在该金额完成全部功能。

1. 先做P0-A：修复可用率过期提示，加分子分母和缺项；结果可信度优先。
2. 再做P0-B最小闭环：同一产品一套资料，混选BRD/ODB/Gerber/BOM/坐标/IPC，先预览确认、再提交；复用现有解析/核对引擎。
3. 只在以上稳定后做P1字段/对象提取。多产品自动拆分、生产检测自动推断、全格式支持、完整Valor级拓扑DRC不纳入小步交付。
4. 每步都用合成资料新增测试，再对用户明确选择的同版资料只读验证；业务代码稳定后再回归、只打包EXE。下一版本号等待确定，不在本轮擅自定版。

## 5. 验收清单

- 混选识别、同后缀异内容、BOM/坐标歧义、RAR内ODB、损坏归档、无单位、同层冲突、多Step、多BOM、重复导入、跨目录同名均有明确结果。
- 新增补充资料不抹除已有BOM/叠构，切换版本必须重新确认；后台失败/取消保留可追溯状态，不能继续使用旧分析结果。
- 22%→60%→100%→回落的可用率提示均正确，重复归并幂等；过期文本消失不等于未完成检查/实际fail消失。
- Gerber-only不强行把装配/生产实测缺项当算法失败，亦不把它们隐去成全板pass。
- 来源文件、规则和报告记录在分析前后核验哈希；客户资料不改、宏不执行；不自动跨坐标系拼接。
- 最终单EXE在独立目录验证导入、报告、版本、自检，真实客户制造结论与程序功能测试结果分开说明。
