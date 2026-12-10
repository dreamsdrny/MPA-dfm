# PCB 生产问题统计：覆盖盘点与优化方向（2026-12-08）

> 任务一：通读 PCB 分析代码，盘点“生产问题统计”的现状与缺口。
> 任务二：给出优化与调整方向（按优先级）。
> 方法：源码逐文件核实 + 两个并行盘点（实际执行检查清单 / 能力库逐条交叉核对）。本文只描述现状与方向，未修改生产逻辑。

实际实现位置（旧 `src/*.py` 多为兼容 shim）：
- 参数引擎 `src/domain/pcb_rules.py:analyze_design`
- 几何扫描 `src/adapters/gerber_analysis.py` → `src/domain/layout_checks.py` → `pcb_geometry / pcb_objects / pcb_design_checks / hole_manufacturing / manufacturing_inspections`
- IPC/ODB `src/adapters/normalized_manufacturing.py`；深度 `src/application/deep_manufacturing.py`（layer_measurements + net_connectivity）
- 问题/统计 `src/domain/pcb_issues.py`；结论 `src/domain/verdict.py`；汇总 `src/domain/results.py`
- 报告 `src/adapters/pcb_report.py`（工程版）、`review_report.py` / `delivery_report.py` / `delivery_review.py`（交付版）

---

## 一、统计“算错/算漏”的缺陷（P0，先修）

这些是当前代码就会产生的统计错误，比“缺检查项”更优先：

| 编号 | 缺陷 | 位置 | 后果 |
|---|---|---|---|
| S1 | 几何合入后只刷新 `issue_summary` 的 高/中/总计，危险/低/关闭 仍是参数阶段旧值 | `adapters/gerber_analysis.py:777-780` | Main 严重度计数与实际问题不符 |
| S2 | `compute_risk_score` 仅在参数阶段 `build_issue_report` 调一次，几何 fail 合入后不重算 | `pcb_issues.py:806`（唯一调用点） | 评分/风险等级/预估良率漏掉几何问题 |
| S3 | 各编排器统计口径不一致：deep 只算高/中/总计；multi_source 只算总计；qt_brd 只算高/中/总计 | `deep_manufacturing.py:393`、`pcb_multi_source.py:133`、`qt_workbench.py:176` | 同板不同路径统计不同 |
| S4 | 三套分母并存：error/warning_count 数 items；issue_summary 数 issues；Issue summary 显示合并组数 | `verdict.py:22` vs `pcb_issues.py:550` vs `group_issues` | “不符合 N 项”与“问题 N 类”口径混淆 |
| S5 | 几何 fail 严重度封顶“高”（参数 fail→危险） | `gerber_analysis.py:697` vs `pcb_issues.py:206` | 几何致命问题进不了“危险”，罚分偏低 |
| S6 | 覆盖统计 `unmapped` 计数器初始化为 0 后从未自增，恒报 0 | `pcb_coverage.py:195,296` | release blocker 里“未接入 N 项”被低估 |
| S7 | `_flatten` 丢弃标量布尔叶子（如 `test.shipping_test:true`），完全不进覆盖清单 | `pcb_coverage.py:_flatten` | 部分能力项静默消失 |
| S8 | 内部 panel/assembly 规则是硬编码副本，与 YAML 不一致且改 YAML 无效；`test_pad_to_edge` 硬编码 1.27mm vs YAML `test_point.to_board_edge` 2.5mm | `pcb_issues.py:121 PANEL_RULES / ASSEMBLY_RULES` | 规则双源、数值矛盾 |
| S9 | CAP_ITEMS 存在死路径（`surface_finish/thickness`、`coverlay/window/spacing/to_pad/to_trace` 旧名），真实键未映射 | `pcb_coverage.py:CAP_ITEMS` | 覆盖清单出现无效项 |

**根因**：缺少唯一统计重算入口。建议新增 `recompute_issue_statistics(result)`：统一重算全严重度计数 + 风险评分 + 明确三套口径，在所有合入点（gerber/deep/multi_source/qt_brd）末尾调用；并修复 unmapped 计数与 _flatten 布尔叶子。

## 二、统计“呈现”缺口（P0）

- 交付版 Main（`delivery_review.py:MAIN_FIELDS`，当前默认 delivery_v3）只有 14 字段，**丢失**工程版已有的：可制造性评分、预估良率、数据覆盖率、能力库覆盖、严重度分布。
- 无“按工序类别 / 按层 / 按判定状态(fail/warn/缺数据)”的问题分布统计。
- 覆盖率口径单一（仅参数 `compute_coverage`），几何/网络/证据覆盖分散，无统一“检查完成度”。
- 良率 `score±2` 为固定启发式区间，与问题类型/数量无真实关联（代码已注明非良率预测）。

## 三、检查“覆盖”缺口

### 3.1 已声明但引擎完全未接入（YAML 有、代码无）
内部 `pcb_design_rules.yaml` 中以下整段被 `validate_design_rules`（仅 13 个 mm 键 + 5 个 bool 键）静默忽略：
- `high_speed` 全部：3W、LVDS/TTL 5H、蛇形线间距、地孔 50mil、差分阻抗公差 10%
- `power` 全部：内/外层载流 A/mm、20H
- `differential_impedance` 8 协议预设（仅用于生成约束/SKILL 导出，从不与实测/估算阻抗比对）
- `spacing` 多数：pth_to_smd 1.5、shield_to_smt 0.5、0402_side 0.3、0603_side/term、ic_to_ic、smd_to_connector 3.0、metal_shell_gap 1.0、pth_to_pth 2.5（仅做规则一致性提示，不量实际孔距）
- `board_edge.mounting_hole_clearance` 4.0、`test_point.to_board_edge` 2.5 / `to_position_hole` 5.0
- `silkscreen.line_width` 0.15、`solder_mask.bridge` 0.075（仅规则一致性提示，几何按板厂能力判）
- `panel` 全部（被硬编码副本替代，见 S8）

### 3.2 供应商能力声明但从未比对（证据类/未映射）
- **阻抗**：HB `impedance/tolerance_88…95/below_50/high_speed`、Sihui `impedance.*`/`stackup.impedance_match_tol` 全部 df={} 或未映射；`analyze_design` 从不读 `impedance` 段。**全工程无阻抗计算或公差判定**（`brd_electrical.cap_impedance` 仅 IPC-2141 估算 Er=4.2/h=0.2mm，INFO 级“不可用于验收”，从不比对目标）。
- **生产公差**：线宽公差、焊盘位置公差、钻/孔位/孔壁公差、层间对位、翘曲、镀层均匀性、填孔率/凹陷、油墨厚度、表面处理厚度——结构上证据类，正确不自动判，但除手工 `capability_inputs` 外无实测导入。
- **材料**：`material.caf_spacing` 在 `evaluate_capabilities:283` 被显式跳过；core/prepreg/铜 class（Sihui `stackup.*`/`hole_copper.*` 完全未映射）。
- **拼板利用率**：板厂 90/84/80% 档位从不与设计比对（只有内部硬编码 0.7 建议）。
- **V-CUT 避铜** `routing.vcut_to_copper` 0.35mm：真实可制造性规则，无几何检查。
- **Sihui 未映射段**：stackup、hole_copper、impedance、tolerance_class、test.min_pad、solder_mask.min_bridge_single/ink_thickness、plating.dimple_bump_*、drill.via_drill_tol。
- **HB 特有**：flex 无 impedance/material/reliability 声明；rigid `silkscreen.min_char_size` 缺 width → 字符尺寸检查无法完成。

### 3.3 完全缺失的生产问题类别（几何扫描器无）
酸角/锐角(acid trap)、铜丝/残铜(sliver)、孤立铜/死铜、热焊盘/花焊盘(thermal relief)、泪滴(teardrop)、过孔盖油(via tenting)、背钻/残桩(back-drill/stub)、叠层对称/翘曲、V割/邮票孔分板。
（注：工具哲学“缺数据≠通过”，这些多以 missing/未接入 出现在覆盖清单——诚实，但意味着不会被统计为“已检查”。）

### 3.4 对象规则默认 null → 不覆盖就不跑
`pcb_object_rules.yaml`：`via_to_mask_mm`、`hole_to_unconnected_copper_mm`、`pad_to_mask_mm` 默认 null。

---

## 四、优化与调整方向（按优先级）

### P0 统计正确性与呈现（改动集中、可回归，先做）
1. 统一统计重算入口 `recompute_issue_statistics`，修 S1–S5（全严重度 + 风险随几何重算 + 口径标注 + 几何 fail 严重度对齐）。
2. 修 S6 unmapped 计数、S7 _flatten 布尔叶子、S9 死路径；S8 内部规则改为 YAML 驱动并消除 1.27/2.5 矛盾。
3. 交付版 Main 补回 评分/良率/覆盖率/能力库覆盖/严重度分布。
4. 新增 按工序/按层/按判定状态 三维分布；统一“检查完成度”指标。

### P1 接入已声明未检查的规则（消除静默忽略）
5. 间距类（已有焊盘/孔几何基础，成本低）：pth_to_smd、0402/0603、smd_to_connector、mounting_hole_clearance、test_point.to_board_edge/to_position_hole。
6. 拼板 Mark/定位孔/利用率几何自动计数，替代手工字段；接入板厂利用率档位。
7. high_speed/power/differential_impedance：先建“需资料”占位与数据合同，再逐步几何化（3W/蛇形/载流需网络与走线几何）。

### P2 新增高价值生产问题检查（需几何算法）
8. 酸角/铜丝/孤立铜：复用 Shapely/STRtree + surviving_features。
9. 热焊盘/泪滴/过孔盖油：对象级，需焊盘栈与阻焊语义。
10. 阻抗判定接入：brd_electrical 估算 + 叠层 Dk/h，作为“需复核”（明确估算非验收）；后续接场求解器/实测 coupon。
11. 叠层对称/翘曲、背钻残桩、V割/邮票孔：先建数据合同。

### P3 工程化与可信度
12. 良率模型可解释化或明确标注非预测。
13. 证据类检查实测导入模板 + 自动比对（层间对位/粗糙度/镀层均匀性/填孔率/油墨/表面处理厚度）。
14. 统计与新增规则补合成夹具回归，沿用 run_isolated_regression 闭环。

---

## 五、建议落地顺序
先 P0（统计硬伤 S1–S9 + 交付版呈现），再 P1 中“间距/测试点/拼板计数”这类已有几何基础的项，最后按产线痛点挑 P2（酸角/铜丝/阻抗）。每步沿用：补失败用例 → 修改 → 专项/全量回归 → 重新打包 EQ_PCB_DFM_0.0.1.exe。

## 六、范围与诚实性
本文所有“未接入/证据类/部分检查”均为工具刻意保留的诚实缺口（缺数据≠通过），不是隐性放行。优化方向是在不破坏该哲学的前提下，把“已声明未检查”逐步接入、把统计算准算全。未执行真实客户板或原生 CAD 分析；SMT 仍未开放。