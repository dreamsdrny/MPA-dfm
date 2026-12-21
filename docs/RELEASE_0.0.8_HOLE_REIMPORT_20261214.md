# 0.0.8 孔型回读与层数兜底修正（2026-12-14）

## 发现并修复的代码错误

1. **`HOLE_TYPE` 回读被丢弃**
   `src/pick.py::parse_skill_csv()` 对 `KIND=VIA/PIN` 的历史兼容逻辑会把 `HOLE_TYPE` 清空，导致 0.0.7 导出的 `through/blind/buried` 回读后仍变成 `unknown`。
   现在：只要 `HOLE_TYPE` 是明确的 `through/blind/buried`，就参与判定；`IS_THROUGH` 与 `HOLE_TYPE` 冲突时保持 `unknown`，不猜。

2. **层数缺失时孔型全部 unknown**
   `src/adapters/extracta_objects.py::pcb_geometry_options()` 在 `layer_count` 缺失但层名列表完整时，未用层名数补齐，导致 `BOTTOM` 无法映射。
   现在：`layer_count` 缺失/无效时，用 `len(layer_names)` 补齐。

3. **非整数跨层导致异常**
   `src/domain/hole_types.py::classify_hole()` 对 `span=("1","6")` 直接 `sorted()` 会抛异常。
   现在：非整数跨层返回 `unknown`，不崩溃。

4. **孔径回退**
   `summarize_holes()` 在 `drill_mm` 键存在但为 `None` 时不会再忽略 `diameter_mm`。

## 验证

- `test_cadence_hole_types.py`、`test_extracta_objects_units.py`、`test_pick_and_small_units.py` 共 77 项通过。
- 新增用例：`through/blind/buried` 回读；`IS_THROUGH` 冲突；非整数跨层；层数缺失兜底。
- 0.0.8 EXE：`EQ_PCB_DFM_0.0.8.exe`，SHA-256 `c7f1cebe38fe160b92d24e711009a4d8fb1f268b6bacabfc358eb7627b582c77`。
- 冻结检查全部 `valid=true`：deployment、joint、design-rules、pcba-reference、hongban、qt、boundary5、audit15。
- 全量隔离回归：165 个模块、2935 项；2926 通过、0 失败、0 错误、9 跳过；前后源码快照一致。
- 全量回归结果见 `output/verify_008/final_regression.json`。
