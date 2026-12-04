# 05 · BRD 多能力文件与兼容入口怎么读

[返回入口](README.md) · [全部文件速查](07_FILE_INDEX.md)

## 1. 为什么 adapters 里有几个一千多行的 `brd_*.py`？

它们来自 BRD“多能力分析与交付”路径，不只是解析器：一个能力函数会读取上下文里的证据、形成局部结论，并可能生成对应产物。

入口注册在 [`src/brd_analysis/catalog.py`](../../src/brd_analysis/catalog.py)：

| 类别 | 当前实现 | 性质 |
|---|---|---|
| DRC、物理、电气 | `domain/brd_drc.py`、`brd_physical.py`、`brd_electrical.py` | 纯规则与派生事实 |
| 制造输出 | `adapters/brd_manufacturing.py` | 受限证据到制造/沟通文件 |
| 单项报告 | `adapters/brd_capability_reports.py` | Board/Net/Via 等独立报告 |
| 装配 | `adapters/brd_assembly.py` | 坐标、BOM、丝印、测试点、Variant 等证据与产物 |
| 机械交换 | `adapters/brd_mcad.py` | DXF 与其它格式的导出准备度 |
| 数据库导出 | `adapters/brd_database.py` | 网表、器件表、参数、注释、差异等 |

**这些文件仍被注册，不能简单说“全部废弃”。**但它们也不等于当前 Qt 主流程的 `brd_pipeline.py` 和原生制造导出器。

## 2. 所有 `cap_xxx(ctx)` 先看共同合同

典型形式：

```python
def cap_xxx(ctx: Context) -> Result:
    # 读取 ctx 提供的设计/快照/导出证据
    # 验证所需资料是否存在，单位/标定是否可靠
    # 输出局部 Result，必要时写产物并登记
    ...
```

| 对象 | 实际定义位置 | 主要用途 |
|---|---|---|
| `Context` | `application/brd_context.py` | 延迟读取/缓存设计、快照、几何、外部导出，避免每项重读大板 |
| `Capability`、`Result` | `domain/brd_model.py` | 能力身份、结论、指标、明细、缺失、补法、产物 |
| 事实工具 | `domain/brd_facts.py` | 根据上下文提供的数据提炼事实，不自己读文件 |
| 注册目录 | `brd_analysis/catalog.py` | 按类别/ID选择能力、惰性加载 |
| 调度执行 | `application/brd_runner.py` | 运行选定能力、汇总 bundle |
| 整体报告 | `adapters/brd_report.py` | 将 bundle 统一输出 |

局部 `PASS/WARN/INFO/UNAVAILABLE` 是这种能力模型的状态，不能机械等同于工作台整体 `fail/review/pass`。产物写成功或单项 PASS，不足以证明完整制造检查已通过。

## 3. 五个大文件分别负责什么？

### 3.1 `brd_manufacturing.py`：基于可用证据输出文件

| 函数 | 作用 |
|---|---|
| `cap_artwork()` | 基于可解析且可信标定的快照生成受限 Gerber，标明缺少填充/异形焊盘等语义 |
| `cap_nc_drill()`、`cap_nc_route()` | 根据可用孔/轮廓数据形成钻孔或路线类产物/缺口 |
| `cap_ipc2581()`、`cap_odbpp()` | 对相应输出能力给准备度和所需原生工具方案，不伪造专有格式 |
| `cap_ipc356()` | 处理可取得的测试网表证据/输出范围 |
| `cap_pick_place()`、`cap_bom()` | 输出当前可证明的坐标/BOM 数据，缺列需说明 |

`cap_artwork()` 明确拒绝不可信经验标定；即使生成成功也写明只用于检查/预览/沟通，不是完整生产数据。**正式原生 Gerber 路线是 `manufacturing_export.py → gerber_export.py`，不是它。**

### 3.2 `brd_capability_reports.py`：单项报告也作为“能力”

`cap_board_report()`、`cap_component_report()`、`cap_pin_report()`、`cap_net_report()`、`cap_via_report()`、`cap_etch_report()`、`cap_layer_report()`、`cap_unconnected_report()`、`cap_drc_report()`、`cap_constraint_report()`、`cap_testpoint_report()`。

它把可信来源转为单项 RPT/CSV/HTML：引脚连接、未连接、DRC 违规等必须有对应证据，不能输出空表让人误以为不存在问题。

与 `brd_report.py` 的区别：前者是每个能力自己的独立报告；后者是一次多能力 bundle 的统一报告。

### 3.3 `brd_assembly.py`：装配所需信息与准备度

`cap_placement()`、`cap_rotation()`、`cap_refdes()`、`cap_bom()`、`cap_assembly_drawing()`、`cap_silkscreen()`、`cap_testpoint()`、`cap_variant()`。

它围绕坐标、旋转、位号、BOM、装配图、丝印、测试点、装配变体展开。可用证据来自上下文/外部导出；缺坐标不能编，缺 DNP/替代料就不能假称装配变体已确认。

这也不等同于当前完整 SMT 用例：SMT 综合流程在 `application/smt_workflow.py`，且当前发行界面暂不开放 SMT 执行。

### 3.4 `brd_mcad.py`：二维 DXF 与三维准备度分开

| 函数 | 作用/边界 |
|---|---|
| `cap_dxf()` | 由真实快照几何写 DXF；标定不可信要警告，不作为可靠机械尺寸证明 |
| `cap_idf()`、`cap_idx()`、`cap_step()`、`cap_creo()` | 缺封装体/高度/模型映射等时给明确 unavailable 和准备度资料，不伪造三维装配 |

别因为生成了“准备度 CSV”就认为产生了可用 STEP。

### 3.5 `brd_database.py`：设计数据库信息的可追溯导出

`cap_netlist()`、`cap_symbol_spreadsheet()`、`cap_placement()`、`cap_parameters()`、`cap_annotation()`、`cap_techfile()`、`cap_design_difference()`、`cap_report_export()`。

它尽量导出可证明信息，同时保留缺失列与原因。尤其：

- 网络名清单不等于网络→引脚连接关系。
- 位号存在不等于有料号、封装和真实放置坐标。
- 可读约束清单 `constraints.tcf` 不等于能写回 Allegro 的原生私有 techfile。
- 设计差异只能比较双方实际有的证据，缺列不能自动当相同。

## 4. 兼容层为什么存在？

项目迁移到分层结构后，旧 CLI、测试和调用方仍可能使用旧模块名。许多文件通过下面方式让旧名指向新实现：

```python
import sys
from src.adapters import brd_reader as _implementation
sys.modules[__name__] = _implementation
```

这不是“复制一套逻辑”，而是保持模块身份和历史 patch/mock 路径。看见这种代码就跳到 `_implementation`，不必继续研究空壳。

## 5. 常用旧路径 → 真正实现

| 旧入口 | 当前实现 |
|---|---|
| `src/brd_design.py` | `src/adapters/brd_reader.py` |
| `src/gerber_analysis.py` | `src/adapters/gerber_analysis.py` |
| `src/gerber_export.py` | `src/adapters/gerber_export.py` |
| `src/dfm_report.py` | `src/adapters/pcb_report.py` |
| `src/workbench_report.py` | `src/adapters/workbench_report.py` |
| `src/allegro_bridge.py`、`src/allegro_skill.py` | `src/adapters/` 下同名实现 |
| `src/design_inputs/bom.py` | `src/adapters/bom_reader.py` |
| `src/design_inputs/gerber.py` | `src/adapters/gerber_reader.py` |
| `src/design_inputs/gerber_package.py` | `src/adapters/gerber_package.py` |
| `src/design_inputs/odb.py` | `src/adapters/odb_reader.py` |
| `src/brd_analysis/cat_manufacturing.py` | `src/adapters/brd_manufacturing.py` |
| `src/brd_analysis/cat_assembly.py` | `src/adapters/brd_assembly.py` |
| `src/brd_analysis/context.py` | `src/application/brd_context.py` |
| `src/brd_analysis/runner.py` | `src/application/brd_runner.py` |
| `src/brd_analysis/writers.py` | `src/adapters/brd_report.py` |
| `src/services/pcb_analysis.py` | `src/application/pcb_workflow.py` |
| `src/services/smt_analysis.py` | `src/application/smt_workflow.py` |
| `src/adapters/analysis.py` | `src/application/engines.py` |

上表是常见路径，不表示所有旧模块都只是别名。例如 `src/dfm_engine.py` 自己还做配置加载和前后哈希校验；`src/design_inputs/odb_features.py` 仍是实际解析代码。

## 6. 怎样快速读一个大 `cap_*` 函数？

只读四块，先不要钻内部格式化：

1. 开头的 `if not ctx.has_*`：告诉你最低资料需求。
2. 取数语句：来自 `ctx.design`、`ctx.exports` 还是快照？
3. `Result` 的 summary/status/warning/need/howto：告诉你结论到底覆盖什么。
4. `res.artifact()` 和 writer：告诉你真正写出了什么文件。

例：研究“为什么没出 Gerber”，先看 `cap_artwork()` 的 `has_snapshot/has_scale/scale_confident`；研究“为什么原生导出缺 Gerber”，则看 `manufacturing_export` 的阶段日志。**先确认走的是哪条路径，再找原因。**

下一篇：[06 · 阅读路线与最小实操](06_READING_AND_PRACTICE.md)。
