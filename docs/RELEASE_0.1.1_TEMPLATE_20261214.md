# 0.1.1 装配规则模板补齐（2026-12-14）

## 变更

`templates/assembly_rules.json` 补上：

```json
"smd_paste_coverage_min": null
```

使模板与 `smt_manufacturing.validate_rules()` / `smt_pad_integrity.NUMERIC_RULES` 的字段一致，避免导出的模板缺少新规则键。

规则行为不变：

- 未配置 `smd_paste_coverage_min`：覆盖不足只出 `review` 候选；
- 配置后：按阈值判 `fail`/`pass`。

## 验证

- `test_smt_multireport.py`、`test_smt_report_extensions.py`、`test_smt_pad_integrity.py`、`test_smt_manufacturing.py` 共 47 项通过。
- 全量隔离回归：165 个模块、2937 项；2927 通过、0 失败、0 错误、10 跳过；源码快照一致。
- 0.1.1 EXE：`EQ_PCB_DFM_0.1.1.exe`，SHA-256 `69aa0bf0492d00352a80210394f22f9692bb125f75b374ad5337fe118909ba47`。
- 冻结检查全部 `valid=true`：deployment、joint、design-rules、pcba-reference、hongban、qt、boundary5、audit15。
- 全量回归结果见 `output/verify_011/final_regression.json`。
