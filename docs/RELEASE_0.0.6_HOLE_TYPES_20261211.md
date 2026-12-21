# 0.0.6 孔类型与信号连接读取（2026-12-11）

## 功能

- 从 BRD 对象导出读取每个孔的 `START_LAYER_NAME` / `END_LAYER_NAME` / `NET_NAME`。
- 按明确跨层分类：
  - 通孔：`L1–LN`；
  - 盲孔：`L1–内层` 或 `内层–LN`；
  - 埋孔：两个内层之间；
  - 缺起止层/层数未知/跨层无效：待确认，不归入通孔。
- 报告新增“孔类型与信号连接”表，按孔型、跨层、刀具/钻孔、网络汇总。
- `VIA_LIST` 焊盘栈定义不当作已放置过孔；不用 `VIA8-16` 名称猜孔型。

## 代码位置

- `src/domain/hole_types.py`：`classify_span()`、`summarize_holes()`、`hole_type_label()`。
- `src/adapters/extracta_objects.py`：`parse_objects()` 写入 `hole_type/span_layers/span_label`；`pcb_geometry_options()` 生成 `hole_type_summary`。
- `src/application/pcb_workflow.py`：分析结果写入 `hole_type_summary`。
- `src/adapters/review_report.py`：新增“孔类型与信号连接”表。

## 870 板结果

- 971 个钻孔对象全部为通孔（L1–L6）：
  - `VIA8-16` 0.2032 mm：960 个；
  - `VIA8-16-1` 0.40005 mm：6 个；
  - 3.0 mm 插件孔：5 个。
- 盲孔 0 个，埋孔 0 个。
- 按孔型/跨层/刀具/网络汇总 29 行。
- 输出：
  - `S-860-000870_FAB_Rev_A-DFM-0.0.6.xlsx`
  - `S-860-000870_hole_type_summary_0.0.6.json`

## 验证

- 定向回归：`test_cadence_hole_types.py`、`test_report_false_positive_six.py`、`test_review_report.py`、`test_brd_reader_units.py`、`test_brd_physical_units.py` 共 104 项通过。
- 0.0.6 EXE：`EQ_PCB_DFM_0.0.6.exe`，SHA-256 `9a11e02a5bb891ae7cc9d7a26d6c3e80bb02f5e658c238a6b0cff1edf35b0380`。
- 全量隔离回归：165 个模块、2933 项；2922 通过、0 失败、0 错误、11 跳过；前后源码快照一致。
- 冻结检查通过：deployment、joint、design-rules、pcba-reference、hongban、qt、boundary5、audit15。
- 全量回归结果见 `output/verify_006/final_regression.json`。

## 限制

- BRD 二进制 `DRILL CHART` 只有孔径/数量/跨度，没有逐孔网络；逐孔网络/坐标需要对象级导出（extracta/IPC-2581/ODB++）。
- 缺起止层时只能记“待确认”，不能按孔径或焊盘栈名称猜盲埋孔。
- 识别孔型不等于制造放行；盲埋孔仍需板厂能力、激光/机械工艺、叠构和孔环确认。
