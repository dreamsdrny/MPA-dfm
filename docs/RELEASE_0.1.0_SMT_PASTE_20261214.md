# 0.1.0 SMD 焊盘锡膏覆盖检查（2026-12-14）

## 变更

新增 `smd_paste_coverage`：

- 同面最终锡膏层与 SMD 铜盘求交；
- 计算 `覆盖面积 / 铜盘面积`；
- 未配置 `smd_paste_coverage_min` 时，覆盖不足只输出 `review` 候选；
- 配置阈值后，低于阈值输出 `fail`；
- 缺失锡膏层时保留 `missing`，不自动通过。

对应报告问题：“报告外层 SMD 焊盘未被锡膏覆盖，或是未被完全覆盖”。

## 代码位置

- `src/domain/smt_pad_integrity.py`：`smd_paste_coverage`、`smd_paste_coverage_min`。
- `src/domain/smt_manufacturing.py`：纳入装配检查完整性条件。
- `src/adapters/report_families.py`：报告归入“SMD焊盘锡膏覆盖”。

## 验证

- 定向测试：`test_smt_pad_integrity.py`、`test_smt_manufacturing.py`、`test_report_false_positive_six.py`、`test_review_report.py` 共 49 项通过。
- 新增用例覆盖：50% 覆盖为 review、配置 0.8 后为 fail、100% 覆盖不输出。
- 0.1.0 EXE 与全量回归结果见 `output/verify_010/`。

## 限制

- 钢网有意缩孔/避孔属于工艺策略；未确认 `smd_paste_coverage_min` 前只作候选，不能直接判缺陷。
- 该检查只针对 SMD 铜盘与锡膏层；不证明钢网厚度、开孔形状、锡膏体积或实际印刷质量。
