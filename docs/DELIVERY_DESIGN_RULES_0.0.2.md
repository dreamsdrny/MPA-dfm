# 内部 PCB 设计规则 9 类现场问题 0.0.2

构建身份：`20261204-EQ-PCB-DFM-0.0.2-DESIGN-RULES`。

## 本次范围

在 `config/internal/pcb/pcb_design_rules.yaml` 新增 9 类现场问题规则，并由
`src/domain/pcb_design_checks.py` 实现真实几何检查。选择任一板厂时，Gerber/BRD、
规范化 ODB++/IPC-2581 及旧版 ODB 入口的默认分析路径都会执行这些内部规则：

1. **器件之间间距太近**：不同器件焊盘边沿间距（对象规则 `pad_to_pad_mm` 存在时由
   `object_pad_spacing` 执行，不重复报告）；器件本体间距需要显式 `component_bounds`
   合同（含强制 `class` ic/chip），按 ic–ic 1.25 / ic–chip 0.63 / chip–chip 0.25 mm。
2. **SMD 焊盘上有孔**：已对齐 SMD 焊盘与已对齐钻孔相交 → `warn_limit` 复核
   （塞孔/盖孔工艺需人工确认），不冒充硬失败。
3. **测试点尺寸**：复用显式 `test_pad_geometry`（id/method/side/outline），内部基线
   直径 0.8 mm、边沿间距 0.47 mm，与板厂 `test/min_pad_*` 并行。
4. **图形到板边间距太小**：阻焊/钢网/覆盖膜到板边内部基线 0.2 mm 恒执行；铜/丝印
   到板边仅在板厂限值缺失时用内部基线（板厂限值存在时由既有检查执行，避免重复）。
   需要闭合多边形板框；图形在板框外距离记 0。
5. **丝印在焊盘上**：丝印与同面阻焊开窗（缺阻焊时用已对齐焊盘）相交面积
   > 0.002 mm² → 发现。
6. **关键焊盘无保护胶带**：需要显式 `protective_tape` 声明（critical_pads +
   regions[side/outline]）；未声明记覆盖缺口，不失败也不报错。
7. **T面镭雕白油块盲孔**：需要显式 `laser_mark_regions`（仅 top）；盲孔判定为
   start_layer=1 且 end_layer<总层数；通孔排除；缺跨度/对齐记缺口。
8. **0201 焊盘间距**：封装归属仅来自显式 `component_packages` 或焊盘 `package`
   （"0201" 子串匹配）；同位号同层恰 2 焊盘；间隙超出 [0.254, 0.45] mm → 发现
   （comparison max/min）。
9. **拼版无流板标识**：需要显式 `panel_declaration`（is_panel + flow_marks）；
   is_panel=true 且无标识 → 发现；未声明记缺口。

## 判定与证据约定

- 内部基线 → `warn_limit`（建议复核）；显式 `design_rules` 覆盖 → `fail`。
- 缺数据 ≠ 通过：每条规则输出覆盖行（measured/missing/incomplete），报告保留缺口。
- 每条发现携带 `rule_source`/`rule_sha256`（文件指纹 + 生效规则指纹），载入时与
  分析中途重校验，防止规则文件被中途替换。
- 扫描预算（ScanLimits）耗尽 → errors + 覆盖 incomplete，绝不输出 PASS。
- 原始客户输入只读，不修改。

## 验收

- 新增回归 `tools/test_pcb_design_rule_checks.py`（15 例）与
  `tools/test_design_rules_diagnostic.py`；冻结验收诊断
  `src/application/design_rules_diagnostic.py`（EXE `--check-design-rules`）。
- 发布验证工具 `tools/verify_design_rules_release.py`（源码一致 + 冻结验收 +
  单 EXE ZIP 读回）。

证据目录与最终回归/验收数字：待本轮完整回归与 EXE 验证完成后填写。