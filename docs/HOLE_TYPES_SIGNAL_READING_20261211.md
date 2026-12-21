# BRD 通孔 / 盲孔 / 埋孔 / 信号连接读取（0.0.6）

## 判定口径

只用对象明确的起始层/结束层判定，不用 `VIA8-16`、`VIA20D10` 这类焊盘栈名称猜孔型：

| 跨层 | 孔型 |
|---|---|
| `L1` 到 `LN` | 通孔（贯穿全板） |
| `L1` 到内层，或内层到 `LN` | 盲孔（一端到外层） |
| 两个内层之间 | 埋孔 |
| 缺起始/结束层、层数未知、跨层无效 | 待确认，不归入通孔 |

`VIA8-16` 里的 8/16 是钻孔/焊盘尺寸，不是 8–16 层。`VIA_LIST` 是允许使用的焊盘栈定义，不等于已经放置的过孔。

## 数据流与代码位置

1. **对象级 BRD 导出**
   `extracta` 的 `pads.out` 每行带 `CLASS`、`PAD_STACK_NAME`、`START_LAYER_NAME`、`END_LAYER_NAME`、`NET_NAME`、`DRILL_HOLE_NAME`。
   `src/adapters/extracta_objects.py::parse_objects()` 读取这些字段。

2. **孔型分类**
   `src/domain/hole_types.py::classify_span(start, end, layer_count)` 返回 `through/blind/buried/unknown`。
   `parse_objects()` 为 `holes` 和 `vias` 写入 `hole_type`、`span_layers`、`span_label`。

3. **传给检查与报告**
   `src/adapters/extracta_objects.py::pcb_geometry_options()` 把层名转成 `L1..LN`，在 `manufacturing_holes.holes` 中保留 `hole_type/net/start_layer/end_layer`，并生成 `hole_type_summary`。
   `src/application/pcb_workflow.py` 把 `hole_type_summary` 写入分析结果。

4. **报告**
   `src/adapters/review_report.py` 新增“孔类型与信号连接”表：
   对象、孔型、起始层、结束层、钻孔/刀具 mm、数量、网络、焊盘栈。

## 本次 870 板实际结果

- 971 个钻孔对象，全部为通孔（L1–L6）：
  - `VIA8-16` 0.2032 mm，960 个；
  - `VIA8-16-1` 0.40005 mm，6 个；
  - 3.0 mm 插件孔 5 个。
- 盲孔 0 个，埋孔 0 个。
- 按孔型/跨层/刀具/网络汇总为 29 行，包含 GND、电源、MDIN/MDIP 等网络。

## 限制

- BRD 二进制里的 `DRILL CHART` 可以提供孔径、数量和跨度，但没有逐孔网络；逐孔网络/坐标需要对象级导出（extracta / IPC-2581 / ODB++）。
- 如果对象行没有 `START_LAYER_NAME`/`END_LAYER_NAME`，只能记“待确认”，不能按孔径或名称猜盲埋孔。
- 盲埋孔是否可制造还要结合板厂能力、激光/机械工艺、叠构和孔环，不因孔型识别成功就自动放行。
