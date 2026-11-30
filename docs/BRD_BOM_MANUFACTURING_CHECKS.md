# BOM 对当前 BRD + 制造检查补齐

## BOM 的唯一器件依据

- BOM 与**本次选择的 `.brd` 原生提取器件**核对，不与 ODB++、通用 CAD 库存、对象 JSON 或旧阅读器截断位号列表核对。
- 原生清单必须绑定当前可读取 BRD 的 SHA-256；若保留源路径，还须与本次路径一致。无提取、缺哈希、换板、文件变化时不使用该清单。
- 原生 SYMBOL 提取有独立的 `components_complete` 标记。其他图层提取失败不等于器件提取失败，但器件提取不完整时不能计为完整匹配。
- 逐位号检查封装、面别、料号、双方明确的 DNP；未知属性留待复核。重复位号或属性冲突不静默选第一条；保留原对象与属性记录。
- 保留 `cad_total/cad_side/cad_records/duplicate_cad_refdes` 机器兼容键，但其内容现在只能来自通过绑定校验的 BRD。界面和报告显示 BRD，Excel 页名为 `BOM与BRD器件核对`。
- ODB++ 继续作为独立制造几何证据，不提供 BOM 器件权威清单，也不自动证明与 BRD 对齐。

## 附件未检查字段的处理

| 项目 | 本版可执行范围 | 仍不能证明的范围 |
|---|---|---|
| 最小/最大机械钻孔、最小激光孔 | NC 工具孔径 + 明确工艺；即使无违规也回填已执行证据 | 成品孔公差、未知孔型、加工位置偏差 |
| 机械/激光单边孔环 | 明确镀孔、起止层、对齐后的孔壁到端点最终铜边界 | 未确认内层功能盘、制造公差 |
| 激光盲孔、通孔到盲孔/盲孔到盲孔间距 | 明确工艺/总层数/孔跨度/网络；共同钻孔深度内不同网络孔壁间距 | 未知网络/类别、未配准孔源 |
| NPTH 到成型边、焊盘到阻焊 | 已有几何扫描补齐状态映射；焊盘放大量可使用文件明确的板厂规则 | 没有明确开窗意图或对象身份时不猜 |
| 阻焊最小开窗 | 独立开窗旋转包围矩形短边量测 | 异形窄颈、连通开窗完整拓扑最小宽度 |
| 丝印间隙 | 同面独立丝印图形边沿距离 | 字符识别、同一连通字符内部笔画间隙 |
| 最小单板尺寸、孔壁到成型边 | 封闭 Profile；单板尺寸额外要求 `outline_role: "single_board"`；孔必须确认对齐 | 不把铜包围盒或拼板 Profile 当单板，不自动推算 SET |
| 二线/四线测试焊盘 | 明确测试方式、面别、实际轮廓、毫米/坐标对齐，并核对同面最终铜 | 不从锡膏圆形猜测试点；探针可达性不在该尺寸检查中 |
| 覆盖膜开窗尺寸/间距 | X2 Coverlay 或显式文件角色映射；真正覆盖膜开窗量测 | 不把阻焊层冒充覆盖膜；异形窄颈仍待复核 |
| 覆盖膜开窗到焊盘/线路 | 明确同面铜对象、开窗意图 `coverlay_open_required: true` 及对齐后比较放大量 | 缺对象身份/露铜政策不猜；不借用阻焊桥阈值 |
| SET/工作板/工艺边、锣槽/废料宽度 | 带来源、单位、确认及范围的显式量测，按所选板厂文件数值比较 | 不从任意轮廓或文件名推测拼板身份 |
| 层偏、塞孔深度、凹陷、镀层均匀性、油墨厚度等 | 可导入明确生产量测并比较；只代表注明样本/范围 | 普通 BRD/Gerber 不能反推生产实测，也不作整板生产验收证明 |

Hongban Flex 的阻焊桥能力表为空时仍缺规则，不编造阈值、不套用覆盖膜开窗间距。树脂塞孔 via 到确认非树脂大孔仍为 **15 mil = 0.381 mm 中心距**，不改为孔壁间距。程序只检查，不移动过孔或修改客户设计。

## 显式资料合同

BRD 流程使用界面生成的 BRD 哈希绑定补充资料；独立 Gerber 使用检查目录中的 `dfm_geometry.json` 或显式选择的独立资料。新增量测项目由 Gerber/NC 扫描链执行；独立 ODB++ 仍保持其原有外层对象与孔工艺检查范围，不能将其解释为也执行了全部新增量测。以下是结构示意，不是可采信的客户测量：

```json
{
  "outline_role": "single_board",
  "layer_roles": {"cvl_top.gbr": "coverlay_top"},
  "manufacturing_measurements": [
    {
      "capability_path": "plug_hole/resin_plug_depth",
      "value": 90,
      "unit": "percent",
      "source": "SYNTHETIC EXAMPLE ONLY - replace with actual microsection report",
      "scope": "sample V1",
      "confirmed": true
    }
  ]
}
```

- 支持路径及方向列在 `src/domain/manufacturing_inspections.py:MEASURED_RULES`；长度输入统一为 mm，非长度必须严格按合同为 percent/ratio/count 等。规则仍读取选中的板厂文件，不内置新猜测阈值。
- `plating/blind_via_fill_aspect` 的纵横比定义和方向不明确，量测只保存为待复核，不按猜测上限判通过。
- 二维工作板/SET 值按输入轴顺序比较；只有明确 `allow_rotation: true` 才允许旋转匹配。`stiffener/pi_alignment_tol` 还需明确 `process: "machine"` 或 `"manual"`。胶厚/铜厚比选择厚铜规则需明确 `finished_copper_um`。
- `source` 是用户声明的量测报告来源，不是软件验证过的报告真实性；不能仅凭字符串当作生产认证。坐标未提供时只生成资料问题，不生成板上坐标或 Allegro 跳转。
- 补充文件是可选输入资料，不是程序运行所必需的外置 JSON；空模板、规则和签名授权仍打包进单一 EXE。

## 结果与验证

- 界面逐项显示“未获取 / 已取得数据 / 部分检查 / 已检查”，同时保留未检查原因、所需资料、量测值与来源，不把无违规等同于已完成检查。
- Excel 有 `统一检查状态`、`制造检查实测` 和 `能力库覆盖`；JSON 保留完整结构；CSV/TXT/文档报告使用同一分析结果。实际几何问题保留毫米坐标，文档样本不伪造坐标。
- 可运行 `MPA-DFM.0.0.2.exe --check-brd-bom <程序目录外的结果.json>`，生成明确标注合成的输入与报告并验证新合同；自检仍受签名和到期检查约束。
- 新自检中的 `.brd` 仅用于合成哈希绑定测试，**不是有效 Cadence 板、不是原生提取或真实客户验收证据**。实际客户 BRD/Gerber/ODB++/BOM 验收仍待提供同版数据。

## 本次交付与证据（2026-11-30）

- 新程序：`delivery/MPA-DFM.0.0.2_BRD-BOM_Checks_20261130/MPA-DFM.0.0.2.exe`，40,959,624 字节，SHA-256 `e8e97a645ecabd0552c126e42071fe6e3501766435a961f50d52de6bb70dce66`。
- 单 EXE 压缩包：`delivery/MPA-DFM.0.0.2_BRD-BOM_Checks_20261130.zip`，40,583,753 字节，SHA-256 `dd1945f5499eba2b55b309e1c8ec7347cfe39ea973c76206eaf490280461b427`。ZIP 中只有上述 EXE，无运行必需外置授权/模板文件。
- 构建标识：`20261130-MPA-DFM.0.0.2-BRD-BOM-Manufacturing-Checks`；内置 Ed25519 签名授权/发行信息，授权期 2026-11-30 至 2027-01-28。非 Windows Authenticode 证书签名，不宣称离线防系统时间回拨。
- 可选合成示例：`delivery/MPA-DFM.0.0.2_BRD-BOM_Examples_20261130.zip`，2,074 字节，SHA-256 `47bb77b780b665bbe1279727c3073d9cec4c6a7cb5dd601bd4abed4a4086b9ff`。不含客户板或有效 BRD，不是运行依赖。
- 实际从交付 ZIP 解压到独立空目录，部署验签及新 `--check-brd-bom` 已通过；解压目录仍只有一个 EXE，见 `output/brd_bom_coverage/zip_acceptance/verification.json`。
- 打包 EXE 完整验收已通过：有效、过期、未生效、程序不匹配、篡改、缺授权按预期接受/拒绝；真实主窗、白色五区/单入口/三种窗口尺寸、模板、孔工艺、多资料、走线、SMT、查看器、Gerber、Flex、自动 BRD、F01–F10、新 BRD/BOM 专项共 19 组结果，见 `output/brd_bom_coverage/release_verified/verification.json`。仍为软件/合成数据验收，不冒称客户实板验证。
- 合成界面截图及观察：`output/brd_bom_coverage/screens/index.html`；保留白色五区主框架、单一执行入口；无 BRD 时零核实、待复核中文显示，覆盖页同时保留逐项状态和原始几何缺口。
- 四个历史基线文件均仍存在且哈希不变，见 `output/brd_bom_coverage/historical_verification.json`；本次未覆盖历史交付。438 个源码/配置/模板指纹保存在 `source_hashes.json`，不包含私钥内容。
- 附件相关路径到实现方式的辅助清单：`output/brd_bom_coverage/capability_implementation_matrix.csv`（60 个映射路径，不代表本次客户板已执行或通过了 60 项）。
- 交付 ZIP 解压后的 EXE 所生成 XLSX 已回读验证；另导出并回读 CSV/TXT/JSON，7 条合成制造量测数值/规则值保留、树脂深度不符合保留、JSON 的 BOM 匹配与禁止放行保持一致，见 `zip_acceptance/report_readback.json` 和 `cross_format/verification.json`。
- 源码专项：`geometry_latest.xml` 98 通过；`latest_reports_and_skipped.xml` 42 通过；`prebuild.xml` 115 通过、1 个本机 Tcl/Tk 初始化跳过；该跳过及上一轮完整回归的 Tcl/Tk 跳过均在 `retest_release.xml` 58 项中复测通过。Ruff 致命错误/未定义名扫描与新增模块 F 检查、compileall、按 Windows CRLF 配置的 `git diff --check` 通过。
- 中间全套 `full_regression.xml` 776 通过、1 个 Tcl 初始化跳过、17 子测试通过；后续 `final_regression.xml` 794 通过、1 个 Tk 初始化跳过、17 子测试通过。两者为当时源码快照，不能替代最终交付源码全套记录。
- **最终交付源码全套**：`output/brd_bom_coverage/delivery_regression.xml`，**796 通过、17 个子测试通过，0 失败、0 跳过**，401.88 秒。此轮覆盖当前交付构建的源码，EXE 与 ZIP 无需因测试完成而重建。
