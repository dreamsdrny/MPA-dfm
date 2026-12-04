# src 目录职责与快速阅读地图

> 面向“文件太多，不知道从哪里读”的源码阅读教程。根据当前源码整理于 2026-12-02。
> 你提到的 `daapters` 实际名称是 **`adapters`**。
> 本文解释各文件夹的职责；`adapters` 的逐文件说明见 [适配器教程入口](adapters/README.md)。

## 1. 先用一分钟理解整个项目

这个项目把 PCB 资料变成检查结果，再变成界面和报告。最重要的是分清四件事：

| 问题 | 主要负责目录 | 通俗理解 |
|---|---|---|
| 用户点了什么、要显示什么？ | `src/ui/` | 操作面板 |
| 先导入、再检查、最后保存，怎么串起来？ | `src/application/` | 流程调度员 |
| 量测值怎样比较、缺资料怎样判？ | `src/domain/` | 判定规则和计算公式 |
| BRD、Excel、ODB++ 怎样读，报告怎样写？ | `src/adapters/` | 对外格式和工具的转换器 |
| 如何限量、取消、验哈希、启动子进程、安全发布？ | `src/infrastructure/` | 公共运行保障 |

```text
用户 → ui → application ──→ domain：计算与判定
                     └──→ adapters：读文件、调 CAD、写报告
                          ↓
                  infrastructure：通用安全与运行机制
```

这是职责地图，不是“所有文件都只依赖下一层”的硬性线性图。实际项目保留了兼容入口和一些跨模块调用；例如适配器可调用领域算法，`adapters/analysis.py` 甚至只是旧路径别名。

## 2. 实际文件夹一览

以下为整理时直接位于各目录下的 `.py` 文件数，包含 `__init__.py`，不含缓存；后续增加文件时数量会变化。

| 文件夹 | 文件数 | 主要作用 | 阅读优先级 |
|---|---:|---|---|
| `src/adapters/` | 59 | 输入格式、Cadence 接口、配置读取、报告输出 | **本次重点** |
| `src/application/` | 61 | 用例编排、请求快照、来源验证、结果合并 | **先找流程入口** |
| `src/domain/` | 59 | 纯规则、几何量测、BOM 比对、统一结论 | 要研究“怎么算”再看 |
| `src/infrastructure/` | 26 | 授权、归档安全、任务、隔离、哈希、发布 | 排查运行与安全问题时看 |
| `src/ui/` | 52 | 当前 Qt 工作台，以及历史 Tk 界面/诊断 | 改界面时看 |
| `src/brd_analysis/` | 17 | BRD 能力注册与旧路径兼容 | 多能力分析时看 |
| `src/design_inputs/` | 15 | 资料输入公共接口、部分解析实现、资料库协同 | 导入/ODB 细节时看 |
| `src/services/` | 3 | 旧服务入口兼容 | 通常不作为起点 |
| `src/__pycache__/` 及各子目录缓存 | — | Python 自动生成的 `.pyc` | **不用读，也不用手工维护** |

### 2.1 `src/application/`：先后顺序由这里决定

**作用：**接收普通 Python 值或请求对象，捕获来源快照，调用适配器和规则，最后核验资料是否变化。

优先读这些，而不是把 61 个文件顺着读完：

| 文件/入口 | 读它能回答什么 |
|---|---|
| [`qt_workbench.py`](../src/application/qt_workbench.py) | 当前 Qt 主来源导入与执行怎样分流？ |
| [`brd_pipeline.py:run_brd_pipeline()`](../src/application/brd_pipeline.py) | BRD 提取、设计/BOM 检查、制造导出怎样串联？ |
| [`pcb_workflow.py`](../src/application/pcb_workflow.py) | PCB 分析如何综合多种证据？ |
| [`deep_manufacturing.py`](../src/application/deep_manufacturing.py) | ODB++、IPC-2581、Gerber 如何独立执行？ |
| [`pcb_materials.py`](../src/application/pcb_materials.py) | 补充坐标、IPC 网表及制造资料如何核对？ |
| [`reports.py`](../src/application/reports.py) | 用户请求导出报告时怎样保护输入和快照？ |

带 `fixture`、`diagnostic` 的模块主要支持合成数据验收/诊断，不要将其示例数值误认为默认生产输入。

### 2.2 `src/domain/`：数据给我，我负责计算

**作用：**只根据传入的对象、几何和规则计算，不自己打开 BRD/Excel，也不操作窗口。

| 文件组 | 作用 |
|---|---|
| `pcb_rules.py`、`pcb_issues.py`、`verdict.py` | 参数能力比较、问题模型、最终结论 |
| `layout_geometry.py`、`layout_checks.py` | 公共几何内核与规则扫描 |
| `layer_measurements.py`、`net_connectivity.py` | 逐层线宽/颈宽/间距与物理网络检查 |
| `feature_ownership.py` | 计算正片图元在后续 clear 后还剩下哪些铜 |
| `brd_bom_rules.py`、`manufacturing_rules.py`、`pcb_materials.py` | 当前 BRD 或制造资料的身份/字段比对 |
| `smt_*.py` | SMT 参数、对象、装配检查；代码存在不代表当前界面开放执行 |
| `report_content.py`、`report_priority.py`、`report_sheets.py` | 报告选择策略，不负责实际写 Excel |

边界由 [`tools/test_layered_architecture.py`](../tools/test_layered_architecture.py) 检查：Domain 不能向 UI/Application/Adapters/Infrastructure 反向依赖，也不能直接调用 `open()`。

### 2.3 `src/adapters/`：外部世界与内部数据的接头

**作用：**把文件/工具变成内部记录，把分析记录变成外部报告。

```text
外部 BRD / Gerber / ODB / IPC / BOM
        ↓ 输入适配器
内部 design / layout / rows / warnings
        ↓ Application + Domain
分析 result
        ↓ 输出适配器
XLSX / HTML / CSV / JSON / 图片
```

目前它是**平铺目录**：没有 `input/`、`cad/`、`report/` 等实际业务子文件夹。教程按这些功能“逻辑分组”，但不移动源码。详见 [分组教程](adapters/README.md) 和 [59 个文件索引](adapters/07_FILE_INDEX.md)。

### 2.4 `src/infrastructure/`：所有流程共用的保障

| 文件 | 作用 |
|---|---|
| `snapshots.py` | 捕获文件/目录内容指纹，之后验证是否被更改 |
| `archives.py`、`bounded_lzw.py` | 有界读取目录/归档与 `.Z`，防路径逃逸和解压超量 |
| `isolated.py`、`windows_job.py` | 解析/GEOS 子进程隔离和 Windows 进程资源约束 |
| `processes.py` | 管理本轮拥有的外部进程，不终止无关 CAD |
| `cancellation.py`、`tasks.py` | 取消、到期检查与有界后台任务 |
| `publication.py`、`staging.py` | 先暂存、核验，再独占发布；避免覆盖已有用户文件 |
| `authorization.py`、`licensing.py`、`integrity.py` | 启动授权及签名完整性验证 |

**区分：**`adapters/odb_reader.py` 负责“ODB 语义”；`infrastructure/archives.py` 负责“安全读取归档字节”。

### 2.5 `src/ui/`：显示和交互，不负责解析资料

当前重点是 `qt_workbench.py`、`qt_tasks.py`、`qt_viewer.py`、`qt_models.py`、`qt_tables.py`、`qt_stackup.py`。

- `qt_workbench.py`：五区工作台，提交请求、接收结果、拒收过期结果。
- `qt_tasks.py`：工作线程与 UI 线程之间用信号交接。
- `qt_viewer.py`：显示真实图形的视图；缩放/平移不能修改原始坐标。
- 非 `qt_` 文件中保留了不少 Tk 界面。改 Qt 功能时不要误改成只影响旧 Tk。

当前版本只开放 PCB 执行；SMT 的后台模块保留。详见 [项目总览](README.md)。

### 2.6 `src/brd_analysis/`：能力目录仍有用，很多实现已迁走

最值得读的是 [`catalog.py`](../src/brd_analysis/catalog.py)：

```text
drc / physical / electrical → src/domain/brd_*.py
manufacturing / reports / assembly / mcad / database → src/adapters/brd_*.py
```

`cat_*.py`、`context.py`、`runner.py`、`writers.py` 等多数是旧导入路径别名。真正的 Context 在 `application/brd_context.py`，执行器在 `application/brd_runner.py`。

**不要把整个目录都当“废弃代码”跳过**：`catalog.py` 仍是能力注册和选择入口；注册的适配器仍会在相应能力路径执行。

### 2.7 `src/design_inputs/`：既有兼容层，也有实际实现

可以分两类阅读：

| 类别 | 文件 | 阅读方式 |
|---|---|---|
| 旧路径转发 | `bom.py`、`gerber.py`、`gerber_package.py`、`odb.py`、`placement.py`、`archive.py` 等 | 顺着导入跳到真正实现 |
| 仍有实际逻辑 | `framework.py`、`odb_features.py`、`odb_connectivity.py`、`store.py` | 按任务阅读，不能整目录略过 |

特别是 ODB：`adapters/odb_reader.py` 负责 Job/Step/层的组织，`design_inputs/odb_features.py` 负责常见 feature 图元，`odb_connectivity.py` 负责 EDA/FID 的明确索引关联。

### 2.8 `src/services/`：保留旧服务名字

`pcb_analysis.py`、`smt_analysis.py` 主要是兼容别名，实际应用工作流在 `src/application/`。一般先找 Application，不从这里逐行读。

### 2.9 `src/` 根目录：不能简单说“全是兼容层”

有些是转发，有些仍有逻辑：

| 示例 | 性质 |
|---|---|
| `brd_design.py`、`gerber_analysis.py`、`dfm_report.py` | 指向新的适配器实现的兼容路径 |
| `dfm_engine.py` | 兼容 facade **并有实际封装逻辑**：读能力/规则指纹→调用 Domain→末端复验 |
| `bootstrap.py` | 实际启动组合入口：日志→授权→配置→依赖→任务执行器 |
| `pick.py`、`brd_raw.py`、`pcb_reader.py` 等 | 仍含解析/兼容逻辑，需要时追进去 |

识别方式：若看到 `sys.modules[__name__] = _implementation`，通常是模块别名；若有函数体或复杂组合逻辑，就不能当成纯空壳。

## 3. 按你的问题直接选阅读路线

| 你想搞懂/修改什么 | 最短路线 |
|---|---|
| “adapters 到底干什么？” | [入口](adapters/README.md) → [逐文件索引](adapters/07_FILE_INDEX.md) |
| “BRD 导入后为什么没有真实 XY？” | `readers.read_brd_import()` → `brd_reader.extract_brd_design()` → `extracta.extract_brd_data()` |
| “ODB 是怎样解析的？” | `application/deep_manufacturing.py` → `adapters/odb_reader.py` → `design_inputs/odb_features.py` |
| “板厂 YAML 怎样生效？” | `adapters/pcb_configuration.py` → `domain/pcb_rules.py` → `src/dfm_engine.py` |
| “报告为什么少图/隐藏低优先级？” | [报告教程](adapters/04_REPORTS.md) → `workbench_report.py` → `review_report.py` / `issue_pictures.py` |
| “坐标 TXT、BOM、IPC 怎样核对？” | `application/pcb_materials.py` → `adapters/pcb_supplements.py` / `bom_reader.py` → `domain/pcb_materials.py` |
| “怎么加新功能不改错层？” | [实操阅读与扩展](adapters/06_READING_AND_PRACTICE.md) |

## 4. 三条最重要的阅读原则

1. **先读调用者和返回值，再读内部细节。**先知道一个函数为什么被调用，省去大量无关代码。
2. **分清设计约束、真实几何、显示预览。**Constraint Manager 的最小线宽不等于实际最窄铜；简化显示图不参与量测。
3. **分清“读取成功”和“检查通过”。**`parsed`、`extracted`、`exported` 是阶段状态；`partial`、缺数据、预算耗尽不能被解释成整板制造通过。

下一步建议：打开 [adapters 教程入口](adapters/README.md)，按你的具体问题只读对应的一篇。
