# 0.0.9 独立 Gerber 不要求 Excellon（2026-12-14）

## 变更

独立 Gerber / Gerber 压缩包分析默认不再自动读取目录里的 `.drl`，也不再把“缺 Excellon”列为缺陷或资料缺口：

- `drill_checks` 默认值 = 是否显式提供 `drill_directory` 或 `drills` 元数据。
- 未显式提供时：
  - 不读取目录中的 `.drl`；
  - `drill_geometry`、`drill_tool_diameter` 等钻孔覆盖记为 `not_applicable`；
  - `capability:drill/*` 占位项不进入报告；
  - 不生成“缺 Excellon / 孔环未检查”错误。
- 显式提供 `drill_directory`、`drills` 或 `drill_checks=true` 时，仍执行原有钻孔检查。
- BRD 原生 NC Drill 路径显式设置 `drill_checks=true`，不会因该默认值丢失钻孔检查。

## 代码位置

- `src/adapters/drill_inputs.py::read_drills()`：无显式钻孔源且未 opt-in 时返回空。
- `src/domain/layout_checks.py`：无钻孔时按 `drill_checks` 决定 `missing` 或 `not_applicable`；过滤钻孔相关 coverage。
- `src/application/gerber_analysis.py::run_gerber_analysis()`：设置默认策略并过滤 `capability:drill/*` 占位项。
- `src/adapters/gerber_analysis.py::_analyze_gerbers()`：同样设置默认策略。
- `src/application/manufacturing_workflow.py`：BRD 原生 NC 设置 `drill_checks=true`。

## 759 Gerber 复核

`S-860-000759_Gerber_Rev_A`（Gerber 目录内含一个非同板名 `.drl`）：

- 报告 6 类问题，无钻孔/Excellon 问题。
- `capability:drill/*` 项 0 个。
- `drill_geometry` / `drill_tool_diameter` 为 `not_applicable`。
- `gerber_errors` 无 Excellon/钻孔错误。
- 报告：`C:\Users\SZV01201\AppData\Local\Temp\opencode\mpa759-verify2\S-860-000759_Gerber_DFM-0.0.9.xlsx`

## 验证

- 定向回归：`test_report_false_positive_six.py`、`test_pcb_geometry_checks.py`、`test_pcb_analysis_service.py`、`test_pcb_two_routes.py`、`test_layout_geometry.py` 共 79 项通过。
- 新增用例：Gerber 目录内有 `.drl` 但未显式指定钻孔源时，不产生 Excellon 错误/钻孔检查项。
- 全量隔离回归：165 个模块、2936 项；2925 通过、0 失败、0 错误、11 跳过；源码快照一致。
- 0.0.9 EXE：`EQ_PCB_DFM_0.0.9.exe`，SHA-256 `34e4531aa440712dc7f2b536079bbde3431701481d3ba1a8fcde47f98b9dcd22`。
- 冻结检查全部 `valid=true`：deployment、joint、design-rules、pcba-reference、hongban、qt、boundary5、audit15。
- 全量回归结果见 `output/verify_009/final_regression.json`。
