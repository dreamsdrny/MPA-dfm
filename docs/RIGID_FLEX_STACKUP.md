# 硬板 / 软板叠构剖面显示

## 修改内容

“问题 → 叠构剖面”和 Excel 的 `叠构剖面` sheet 现在使用同一份板型感知模型：

- 选择 `rigid`：标题为**硬板 Rigid**，显示铜层、明确的芯板/介质、阻焊及表面处理。
- 选择 `flex`：标题为**软板 FLEX**，显示铜层以及明确提供的覆盖膜、胶层、柔性介质、局部补强。没有非铜材料资料时显示待确认保护层/介质，不套用硬板“芯板/阻焊”作为已知软板结构。
- 板型切换、铜厚、层数、板厚、表面处理变化会刷新当前剖面；不需要再手动刷新或重新导入铜层才能从硬板切到软板。
- 点击任一材料层可查看厚度、材料、来源及局部范围。铜层仍与左侧铜层表选择联动；非铜层点击不误选铜层。
- 补强以短色带表示**注明范围的局部层**，并不表示图中短带长度就是实物尺寸。没有补强范围则拒绝接受为已知补强层。
- 多层或放大后的剖面可滚动；未知厚度不显示为0。所有非铜层均为标注示意，不把色带高度当作实物厚度比例。
- Excel 增加板型、板厚及非铜层的材料/厚度/位置/来源/局部范围记录；插图保持原始宽高比，孔跨度说明与图例分行，避免重叠。

## 数据从哪里来

1. **BRD 原生提取**：继续读取已有 extracta `LAYER` 视图；明确的 `LAYER_TYPE` 如 `DIELECTRIC/CORE/PREPREG/COVERLAY/ADHESIVE/SOLDERMASK/SOLDER_MASK` 可转换成非铜叠构层，保留 `LAYER_MATERIAL`、原始层序和单位换算后的厚度。
2. 仅以名称“像PI/覆盖膜”或仅因选了FLEX，不能证明实际材料身份。未识别类型不猜测；没有局部范围的 stiffener 不自动推断。
3. **板厂确认叠构 JSON**：原有铜层 `stackup` 合同继续兼容，新增可选 `board_type`、`board_thickness_mm` 和 `material_stackup`。明确板型可以随叠构导入切换；已知板厚为毫米，非铜层厚度为微米。
4. 手工导入叠构不被后续原生提取覆盖。换板/当前提取失败时，不沿用旧板的非铜材料资料。

示意结构如下，数值均为合成示例，不是客户板默认值：

```json
{
  "board_type": "flex",
  "layer_count": 2,
  "board_thickness_mm": 0.116,
  "stackup": [
    {"index": 1, "name": "TOP", "copper_um": 18, "source": "SYNTHETIC copper table"},
    {"index": 2, "name": "BOTTOM", "copper_um": 18, "source": "SYNTHETIC copper table"}
  ],
  "material_stackup": [
    {"kind": "coverlay", "side": "TOP", "material": "PI", "thickness_um": 12.5, "source": "SYNTHETIC stack table"},
    {"kind": "adhesive", "side": "TOP", "thickness_um": 15, "source": "SYNTHETIC stack table"},
    {"kind": "dielectric", "after_layer": 1, "material": "PI", "thickness_um": 25, "source": "SYNTHETIC stack table"},
    {"kind": "adhesive", "side": "BOTTOM", "thickness_um": 15, "source": "SYNTHETIC stack table"},
    {"kind": "coverlay", "side": "BOTTOM", "material": "PI", "thickness_um": 12.5, "source": "SYNTHETIC stack table"},
    {"kind": "stiffener", "side": "BOTTOM", "material": "FR4", "thickness_um": 200, "scope": "connector J1 only", "source": "SYNTHETIC local stiffener drawing"}
  ]
}
```

### 非铜层合同

- `kind`：`dielectric/mask/coverlay/adhesive/stiffener`。
- 位置二选一：表面 `side: TOP/BOTTOM`；铜层间 `after_layer: 1` 表示第一铜层之后，必须存在下一铜层。铜层间只允许介质/胶层。
- 相同位置的输入记录按物理**自上到下**顺序显示；底面记录同样按铜层朝底面的顺序给出，不能自动倒序猜测。
- `thickness_um` 为正有限数；未知留 `null`，不提供0作为占位。已知厚度必须提供非空 `source`。
- `stiffener` 必须有非空 `scope`，说明局部作用范围；不自动把补强厚度加到整板厚度。
- 单层软板基膜需明确 `side`，不根据铜层数量猜基膜在上还是在下。
- 只有胶层而没有明确介质时，仍保留“介质待确认”，不把胶层当作已知基膜。

## 实现文件

| 文件 | 责任 |
|---|---|
| `src/domain/stackup_visual.py` | 板型模型、材料层合同、缺失示意、局部补强 |
| `src/ui/dfm_params.py` | 板型刷新、材料输入保留、叠构JSON及板厚导入 |
| `src/ui/stackup_view.py` | 实际界面绘图、滚动、材料点击及图例 |
| `src/adapters/extracta.py` | 解析已有BRD层表中的明确非铜类型 |
| `src/application/brd_extraction.py` | 原生资料刷新、保护手工输入、清除过期资料 |
| `src/application/pcb_inputs.py` | 叠构文件读取/来源快照及合同校验 |
| `src/domain/pcb_rules.py` | 结果保留非铜层与明确板厚供报告读取；不新增放行规则 |
| `src/adapters/stackup_picture.py`、`pcb_report.py` | 与界面同模型的图片及Excel表格 |

## 验证及边界

- 新专项 `tools/test_flex_stackup.py`：Rigid/Flex切换、覆盖膜/胶层/PI/补强层序、单层软板、资料未知/非法、原生类型与毫米换算、手工资料保护、旧材料清除、Excel板型与插图、板厚、图例排版及宽高比。
- 证据目录：`output/stackup_flex_20261130_195943/`。`before.zip` 为本次目标文件改前备份；`screens_final/index.html` 为最终合成界面截图、图片和导出工作簿，不是客户板证明。`acceptance.json` 记录3份工作簿回读（硬板、材料未知软板、明确材料软板）、板厚/局部补强和原交付哈希未变。
- 首轮专项61通过；新增材料/流程/架构组合99通过；报告排版专项77通过；后续UI/业务/架构组合90通过。全套回归另记实测结果，不复用上次交付数量。
- 一轮完整回归 `full_regression.xml`：845通过、17子测试通过，0失败、0跳过，358.05秒；随后增加的排版/板厚/材料合同测试包含在 `final_contracts.xml`，86项通过、0跳过。最后源码快照的完整回归另记，不将中间数量冒写为最终结果。
- 最终源码全套 `final_regression.xml`：**852通过、17个子测试通过、0失败，1个本机Tcl/Tk初始化跳过**，338.28秒；跳过的异步归档识别用例在 `skipped_retest.xml` 独立复测 **1通过、0跳过**（2.70秒）。未重新构建EXE。
- 本轮仅修改源码和显示/报告，不改变BOM/BRD权威清单、制造阈值、15mil中心距、取消/授权与历史交付。不将剖面显示完成当作设计或生产放行。
- 软硬结合多区域剖面、真实弯折形变、补强区域几何和实际生产切片仍不在此单区域显示合同内。多区域BRD层表保持待确认，不拼成一套伪完整叠构。
- 已交付EXE不会自动加载工作区新源码；本轮未重新构建EXE，不把此前程序说成包含本次修改。

报告 Sheet 选择与 Rigid CX（config + catalogue）自动导入见
`docs/REPORT_SHEETS_RIGID_CX.md`。
