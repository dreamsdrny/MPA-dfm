# 0.0.5 六类误报修正记录（2026-12-11）

## 范围

本次只修正报告分类与聚合，不改变客户板的设计结论，也不把资料缺口当作通过：

1. 层数参考范围 `6` 在 `2–32` 内时，从 `warn_limit/高` 降为 `info/低` 资料提示。
2. BRD 异网孔壁约束 `0.254 < 0.3` 只保留一条“约束设置 / 需复核”，不再冒充孔壁实测，也不再和能力台账重复计数；实测 `0.457200 mm` 作为同页证据保留。
3. `joint_ipc_unconnected` 的 `review` 记录聚合为“IPC不连接端子（观察项）”，不再作为缺陷问题。
4. `joint_pad_copper` 的 `review` 记录聚合为“焊盘与最终铜投影候选”，保留 Pin/层示例，明确“方向/投影未独立验证前不能判真实缺铜”。
5. `joint_hole_process` 的 971 条 `review` 聚合为“孔工艺属性资料缺口”，说明这是元数据完整性核对，不是 971 个孔加工缺陷。
6. Excellon 精确刀具直径按刀具聚合；`0.2032 ≥ 0.2` 不再产生 960 条 `warn_limit`，也不再给精确刀具值套用多边形离散 `0.004 mm` 容差。

## 代码位置

- `src/domain/capability_inspection.py`：层数参考项、孔壁约束能力项去重。
- `src/domain/pcb_rules.py`、`src/domain/pcb_issues.py`、`src/application/hole_wall_spacing.py`：孔壁约束单条 `review/中`。
- `src/application/pcb_joint_analysis.py`：`review` 观察项聚合、资料缺口去重。
- `src/domain/pcb_geometry.py`：Excellon 刀具精确值、按刀具聚合。
- `src/adapters/review_report.py`：资料提示不因隐藏低优先级而消失，进入“分析依据”。

## 验证

- 定向回归：`tools/test_report_false_positive_six.py` 7 项通过。
- 报告/交付相关回归：116 项通过。
- 全量隔离回归：165 个模块、2929 项；2918 通过、0 失败、0 错误、11 跳过；前后源码快照一致。
- 0.0.5 EXE：
  - `delivery/EQ_PCB_DFM_0.0.5.exe`
  - SHA-256 `90c1c134c4fd585179fa3e554816ed58451ec2b35277009b61af7a258e136b58`
  - BUILD_ID `20261211-EQ-PCB-DFM-0.0.5-SIX-FALSE-POSITIVES`
  - 授权 2026-12-11 ～ 2027-02-08
  - 冻结检查通过：deployment、joint、design-rules、pcba-reference、hongban、qt、boundary5、audit15。
- 真实 870 分析快照复核：
  - 层数：`info/低`，不再进入 Issue summary。
  - 孔壁间距：1 条 `review/中`，描述含实测 `0.457200`，无第二条能力台账重复。
  - `joint_ipc_unconnected`：1 条 `info/低`，8 个 Pin。
  - `joint_pad_copper`：1 条 `info/低`，178 条候选，示例为真实 Pin。
  - `joint_hole_process`：1 条 `info/低`，971 孔资料缺口。
  - Excellon 最小工具孔径：0 条问题。
- 证据与报告：`output/verify_005/S-860-000870_FAB_Rev_A-DFM-0.0.5.xlsx`、`output/verify_005/six_category_check.json`。

## 保留限制

- BRD 约束 `0.254 < 0.3` 仍是需要板厂确认的设计约束风险；实测只覆盖 1 对异网圆通孔，盲埋孔/槽孔未覆盖。
- `joint_pad_copper` 仍是候选，需独立方向/投影验证后才能升级为真实缺铜。
- `joint_hole_process` 仍需补齐孔工艺属性；缺资料不等于孔工艺正确。
- Excellon 工具孔径不等于成品孔径；若客户要求成品孔径，需另做镀覆余量/成品孔检查。
- 本记录是软件分类修正，不是客户板制造签核。
