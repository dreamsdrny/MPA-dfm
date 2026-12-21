# 0.0.7 evan_holes.csv 孔型字段补全（2026-12-14）

## 变更

`src/adapters/extracta_objects.py::write_object_csvs()` 不再把 `IS_THROUGH` 和 `HOLE_TYPE` 留空：

- `through` → `IS_THROUGH=YES`，`HOLE_TYPE=through`
- `blind` → `IS_THROUGH=NO`，`HOLE_TYPE=blind`
- `buried` → `IS_THROUGH=NO`，`HOLE_TYPE=buried`
- 待确认 → 两列为空，保留未确认，不猜通孔

孔型仍来自对象 `START_LAYER_NAME` / `END_LAYER_NAME`，不是焊盘栈名称或孔径。

## 验证

- `tools/test_extracta_objects_units.py` 13 项通过。
- 全量隔离回归：165 个模块、2933 项；2923 通过、0 失败、0 错误、10 跳过；前后源码快照一致。
- 0.0.7 EXE：`EQ_PCB_DFM_0.0.7.exe`，SHA-256 `7bc2196a8e6b96e0435028251abbc08f25636431c28288f57285d6e409e88f39`。
- 冻结检查全部 `valid=true`：deployment、joint、design-rules、pcba-reference、hongban、qt、boundary5、audit15。
- 本变更只影响 CSV 导出，不改变 0.0.6 的孔型汇总/报告判定。
