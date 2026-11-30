# 报告 Sheet 选择与 Rigid CX 叠构导入

本轮在既有硬板/软板叠构显示之上增加两件事：报告 Sheet 可按需输出，以及
`叠构剖面` / `叠构图` 可由 Stack-up 工程的 Rigid CX（config + catalogue）自动生成。
所有数据仍按“设计值 / 供应商标称值 / 实测值”分层标注，未确认内容不写成实测。

## 1. 可选 Sheet

`src/domain/report_sheets.py` 是报告层唯一的 Sheet 白名单。导出对话框按该表
逐项勾选，未勾选的页在生成工作簿末尾删除；未知标题忽略，全部删除会报错而
不会产出空报告。

可选页（默认全选）：

`Main`、`叠构剖面`、`叠构图`、`BRD器件坐标`、`问题坐标`、`坐标说明与来源`、
`原生导出与校验`、`几何覆盖与缺数据`、`逐项能力`、`孔工艺实测`、`数据来源`、
`能力库覆盖`、`器件清单`、`统一检查状态`、`制造检查实测`、`几何扫描预算`。

说明：

- 选择只影响本次导出，不改分析结果、判定结论、覆盖率或源文件。
- `Issue summary`、`Info`、`IssueN` 等核心明细页始终保留；没有实测坐标的
  缺数据/未接入提示不再单独生成 `IssueN` 空页，而是保留在 `Issue summary`
  与 `能力库覆盖`，汇总行链接到能力库覆盖。
- 选择通过 `board_meta["report_sheets"]` 传入 `export_report`，对 PCB 与
  综合 DFM 报告同时生效；CSV/JSON 快照不使用该字段。
- 综合 DFM 报告的 PCB 页仍会加 `PCB_` 前缀；Main 目录中的链接会在改名时同步
  更新。

## 2. Rigid CX 导入与叠构页

`src/domain/rigid_cross_section.py` 把 Stack-up 工程的 `rigid` 段（或单独的
`config + catalogue`、`rigid_cross_section`、`cross_section`）转换为 DFM 的
`stackup` / `material_stackup`：

- 层数、CORE 数量/位置、材料系列、目标厚度、阻焊厚度、铜层配置、盲埋孔定义
  沿用参考工程 `D:\Evan\Stack-up\PCB\native\python\pcb_model.py` 的生成规则。
- CORE/PP 材料按 `catalogue` 的 `type/code/rc/nominal_mm/dk/df` 匹配；找不到
  精确材料/RC 时保留兜底警告，不静默替换。
- `config.coppers` 明确的铜厚标为 `Rigid CX config.coppers`；未明确时使用
  参考工程的默认铜厚规则，来源写 `Rigid CX 默认铜厚规则（需确认）`，厚度
  只作为设计/待确认值，不冒充压合后实测成品铜厚。
- 材料库 `nominal_mm` 是供应商标称厚度，不是实测板厚；`totals.actual_mm`
  也只是生成合计，报告中仍标注“非实测”。
- 导入仍做来源快照与层数一致性校验：层数与当前 BRD 不一致时拒绝导入。

工作簿行为：

- 有叠构数据时同时生成 `叠构剖面`（逐铜层表 + 同源剖面图）和 `叠构图`
  （自上而下的物理层序表 + 层序图）；没有叠构数据时两页都不生成。
- `叠构图` 每行标注类型、材料、厚度、位置、来源和“已知叠构铜厚（非实测）”
  /“待确认示意”等显示口径。
- `叠构剖面` 增加“厚度口径”说明；`Main` 末尾生成报告目录，链接到保留的
  每个 Sheet。

## 3. 本轮同时修正的报表问题

- `Info` 第二块表头（F/G 列）此前套用了 A–D 列样式，已按实际列设置表头。
- `Main` 铜厚为空时不再显示“铜厚: um”，改为“未获取”或“按叠构逐层，见
  「叠构剖面」”。
- 合并报告在部分 `IssueN` 页被省略时不再访问不存在的页，链接只指向实际
  生成的明细页。

## 4. 验证

专项：`tools/test_report_sheets_rigid.py`、`tools/test_issue_grouping_coverage.py`、
`tools/test_flex_stackup.py`、`tools/test_workbench_report.py` 等。完整回归结果
记录在本轮交付证据目录，不把合成示例当作客户板验收。

## 5. 边界

- 仍无真实客户 BRD/BOM/Gerber/ODB++ 与压合切片数据；Rigid CX 验证使用参考
  工程示例与合成叠构。
- 多区域软硬结合、真实弯折形变、补强区域几何、实际生产切片不在本导入
  范围内；多区域层表保持待确认。
- 已交付旧 EXE 不包含本轮源码；需要按 `tools/build_release.py` 重新构建并
  验证后才可称为新版本。

## 6. 本轮交付

- 目录：`delivery/MPA-DFM.0.0.2_ReportSheets_RigidCX_20261130/`
- 文件：`MPA-DFM.0.0.2_ReportSheets_RigidCX.exe`，41,028,461 字节，SHA-256 `f58e2fc74971e5ce56077d23c2536d58250bf06364090da362cf15865958a2f7`
- 内置授权有效期：2026-11-30 至 2027-01-28；交付目录只有 EXE，无外部 JSON。
- 包内自检：`--check-report-sheets <结果.json>` 用合成 Rigid CX 验证 Sheet 选择和两页叠构；`tools/verify_embedded_release.py --report-sheets` 已跑通授权/篡改/过期/缺失/GUI/模板/孔工艺/源码包/遍历/SMT/查看器/Gerber/报告 Sheet 全部用例。
- 旧版 `delivery/MPA-DFM.0.0.2_BRD_Pipeline_20261130/MPA-DFM.0.0.2.exe` 未改动（SHA-256 `ce42ef990718c40aeba06b71777cf2f909a4bbacb2a224afb4a5ba73611a800b`）。
- 证据：`output/release_ReportSheets_RigidCX_20261130/` 与 `output/report_sheets_rigid_20261130/`。

