# adapters 中文速读教程

> 源码目录：`D:\Evan\MPA-DFM\MPA-DFM\src\adapters`
> 文档按 2026-12-02 工作区源码整理，聚焦代码用途，不是 EXE 操作手册。
> `daapters` 是拼写误差，实际文件夹名是 **`adapters`**。

## 1. 一句话说明作用

**`adapters` 负责“把外部文件/工具接进来，把内部结果输出出去”。**

可以把它理解为翻译器：BRD、Gerber、ODB++、IPC、BOM 的格式不同，先转换成 Python 数据；检查完成后，再将结果转换成 Excel、HTML、JSON 或图片。

它不是整个软件的流程总控，也不是所有规则的定义处：

- 流程总控：`src/application/`。
- 纯规则/量测：`src/domain/`。
- 公共文件安全/子进程/哈希：`src/infrastructure/`。
- 界面：`src/ui/`。

## 2. 文件夹实际长什么样？

整理时有 **59 个 `.py` 文件，包含 `__init__.py`**。源码是平铺的，没有下面这些实体子文件夹；本教程为便于理解，做了逻辑分组：

```text
src/adapters/                   # 实际是平铺目录
  ├─ 输入类：BRD / BOM / Gerber / ODB / IPC / 坐标 / 孔
  ├─ CAD类：extracta / Allegro / 原生制造导出 / SKILL
  ├─ 配置类：运行参数 / PCB能力 / SMT能力 / 对象规则
  ├─ 输出类：工作台报告 / 评审报告 / 图片 / Checklist
  ├─ BRD能力类：制造 / 装配 / 机械 / 数据库 / 单项报告
  └─ 门面与兼容类：readers / reports / cad / analysis
```

本次只增加文档，不重构、不移动源码。`__pycache__` 是 Python 自动缓存，不属于要学习的业务模块。

## 3. 不用从头读，按问题选一篇

| 文档 | 解决的问题 | 建议用法 |
|---|---|---|
| [01 输入解析](01_INPUTS.md) | BRD/BOM/Gerber/ODB/IPC 到底读出了什么？坐标和孔从哪里来？ | 做导入时读 |
| [02 Cadence 与原生导出](02_CAD_AND_EXPORTS.md) | extracta、SKILL、Allegro 定位、制造导出有什么区别？ | 做 BRD/CAD 联动时读 |
| [03 配置与证据](03_CONFIGURATION_AND_EVIDENCE.md) | YAML、能力档位、对象 JSON、来源哈希怎样生效？ | 改规则配置时读 |
| [04 报告与图片](04_REPORTS.md) | 哪个文件决定 Sheet、布局、图片和安全保存？ | 改输出时读 |
| [05 BRD 多能力与兼容层](05_BRD_CAPABILITIES_AND_COMPAT.md) | `brd_*.py` 为什么那么大？旧导入路径要不要读？ | 阅读历史能力路径时读 |
| [06 阅读路线与最小实操](06_READING_AND_PRACTICE.md) | 怎样快速追代码、运行一个小例子、正确扩展？ | 建议首次阅读先看 |
| [07 全部文件索引](07_FILE_INDEX.md) | 59 个文件分别干什么、入口叫什么？ | 当查字典用，不必顺读 |
| [src 各目录地图](../SRC_DIRECTORY_GUIDE.md) | Application/Domain/Adapters 等怎么分工？ | 分层不熟时先看 |

## 4. 先认识四个小入口

| 文件 | 真正作用 | 容易误会的地方 |
|---|---|---|
| [`readers.py`](../../src/adapters/readers.py) | 汇总少数读入入口，并明确选择 kind | **不是当前全部格式的总注册表**，不含全部深度格式路径 |
| [`reports.py`](../../src/adapters/reports.py) | 转发工作台、BRD 和制造协同报告 | 不是最终排版实现 |
| [`cad.py`](../../src/adapters/cad.py) | 暴露 Allegro 会话与制造导出接口 | 不等于所有 CAD 代码都在此文件 |
| [`analysis.py`](../../src/adapters/analysis.py) | 将旧模块名映射到 `src.application.engines` | **没有独立分析算法** |

`__init__.py` 仅说明包职责，不会自动注册/执行所有适配器。

## 5. 真正的三条主链

### A. BRD 原生分析

```text
application/brd_pipeline.run_brd_pipeline()
  → application/brd_extraction.prepare_brd_data()
  → adapters/extracta.extract_brd_data()          原生器件/叠构/对象
  → application/pcb_workflow                    设计/BOM/制造分析
  → adapters/manufacturing_export              Gerber/NC/ODB原生导出
```

启用辅助导出时另走 `application/brd_auxiliary.py → adapters/native_ipc_export.py`。离线初次导入 BRD 则走 `readers.py → brd_reader.py`，不能和原生提取混为一谈。

### B. 独立制造资料分析

```text
application/deep_manufacturing.import_deep_source()
  → adapters/odb_reader.py 或 ipc2581_reader.py
  → Gerber分支经 application/gerber_analysis.py
application/deep_manufacturing.analyze_deep_source()
  → 适配已有制造扫描 + Domain逐层量测/网络检查
  → result（检查快照） + model（显示模型）
```

### C. 当前工作台报告

```text
application/reports.export_report()
  → adapters/reports.export_workbench()
  → adapters/workbench_report.export_report()
     ├─ 简洁/详细：review_report.py
     ├─ 工程审计：pcb_report.py / smt_report.py
     └─ 图片：issue_pictures.py
  → infrastructure/publication.py 安全发布
```

## 6. 阅读时一直带着这张检查表

- **输入是什么？**路径、layout、design、分析快照还是 GUI 模型？
- **输出是什么？**记录列表、最终几何、检查结果、路径列表，还是工作簿对象？
- **有没有副作用？**只读、写文件、启动外部工具、启动隔离子进程？
- **缺数据怎么表达？**`None`、`warnings`、`partial`、`unavailable`、`release_blockers`？
- **来源和坐标系是否一致？**`sha256`、`source_id`、`coordinate_frame_id`、Step？

最值得记住：**能读文件，不等于能完整分析；有 XY，不等于已经和 BRD 对齐；有报告，不等于可制造放行。**
