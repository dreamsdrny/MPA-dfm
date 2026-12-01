# MPA-DFM

**制造可行性分析平台** · Manufacturing Capability Analysis Platform

面向 PCB / SMT 设计资料的离线 DFM（可制造性）分析工具：读取 Cadence Allegro `.brd`、Gerber / Excellon、ODB++、BOM / Placement，按可配置的设计基线与供应商制程能力逐项比对，输出带来源、坐标和覆盖状态的问题清单与 Excel / CSV / JSON 报告。

> **仓库范围说明**
>
> 本仓库公开发布源码、文档与测试。为避免泄露业务数据，以下内容**不在**公开仓库中：
>
> - `config/internal/` 中的公司内部设计基线与规则
> - `config/suppliers/` 中的真实供应商制程能力阈值
> - `delivery/` 历史交付包、客户板卡 / BOM 资料、授权私钥与 `license.json`
>
> 首次运行前请按 [开发教程的配置章节](docs/DEVELOPMENT.md#5-配置体系) 放入自己的配置，并按 [启动与授权](docs/DEVELOPMENT.md#3-启动与授权) 准备本机开发授权。

## 主要能力

| 模块 | 说明 |
|---|---|
| Gerber 独立工作台 | 直接导入单文件、整套目录或 ZIP / TAR / TGZ，无需先有 BRD；支持底片预览、问题坐标与报告导出 |
| BRD DFM 分析 | 解析 Cadence Allegro `.brd` 的约束、叠构、器件、孔 / 焊盘 / 走线对象，按板厂能力逐项比对 |
| 参数与叠构校验 | 线宽 / 线距 / 孔环 / 阻焊桥等参数按成品铜厚和内层叠构分档检查，未确认项不判通过 |
| 实际几何 / 对象检查 | Gerber、NC Drill、ODB++ 的铜层几何与对象检查，记录测量值、来源、覆盖缺口 |
| SMT 能力分析 | 设计值与产线过程值分离，支持供应商能力 YAML、内部基线对比和已确认对象轮廓检查 |
| PCB → SMT 自动资料链 | 关联后台引脚/焊盘/过孔/走线、占位轮廓和 BOM/Gerber；精确位号、DNP、冲突与分面完整性检查 |
| 制造资料协同 | BOM 仅对当前 `.brd` 哈希绑定的原生器件清单核对；Gerber / ODB++ 提供独立制造几何，不替代 BRD 器件依据 |
| 报告输出 | XLSX / CSV / TXT / JSON，包含结论、逐项能力、问题坐标、器件坐标、来源和覆盖状态 |
| Allegro 联动 | PCB 分析后台 extracta 提取坐标和逐层铜厚，不打开 Editor；显式定位/高亮才启动只读 PCB Editor |
| Checklist / BRD 审查 | 兼容入口提供 Checklist 自动填写、八大类 BRD 审查与资料库（`store-brd` / `store-bom`）配对 |

分析结论遵循 `fail > review > pass`：缺数据、未确认工艺、部分几何覆盖都不自动放行。`geometry_complete=False` 表示当前几何算法尚未覆盖全板，不能把“任务完成”当成制造通过。

BOM 对 BRD 的版本绑定、附件制造字段实际检查范围、显式生产量测合同及剩余缺口，见 [docs/BRD_BOM_MANUFACTURING_CHECKS.md](docs/BRD_BOM_MANUFACTURING_CHECKS.md)。

R7 统一检查状态、逐层成品铜厚确认、PCB/Gerber/BOM → SMT 操作及补充列见 [docs/PCB_SMT_R7.md](docs/PCB_SMT_R7.md)。

R9 针对894外部DFM报告的补充装配检查、明确工艺规则和剩余资料缺口见 [docs/DFM_REPORT_REVIEW_R9.md](docs/DFM_REPORT_REVIEW_R9.md)。

R10 根据302报告补充PTH焊接面间距、螺丝孔净空、后跟余量、热连接候选、支撑肋与软硬结合板分板资料合同，见 [docs/DFM_302_LESSONS_R10.md](docs/DFM_302_LESSONS_R10.md)。

## 目录结构

当前调用链、分层职责、BOM/BRD 与制造检查源码导航及后续整理顺序，见 [代码逻辑与框架导航](docs/CODE_LOGIC_FRAMEWORK.md)。

硬板/软板叠构剖面已在源码中支持板型切换、明确非铜材料和局部补强，界面与Excel共用数据模型，见 [硬板与软板叠构显示](docs/RIGID_FLEX_STACKUP.md)。该源码更新尚未重新打包进此前交付EXE。

当前 BRD 主流程已集中到应用层协调器，按“可选BOM → 设计快照 → 原生提取 → 设计/BOM核对 → 同源自动导出 → 制造/一致性 → 汇总”执行，见 [BRD七阶段流程](docs/BRD_SEVEN_STAGE_PIPELINE.md)。

```text
MPA-DFM/
├─ mpa_dfm.py / evan_dfm.py    统一工作台入口：启动校验 → GUI
├─ main.py / gui.py / evan_brd.py
│                              兼容 CLI 与旧窗口入口（同样执行启动校验）
├─ src/
│  ├─ bootstrap.py             组合根：日志 → 授权 → 配置 → 依赖检查
│  ├─ domain/                  纯领域规则（不依赖 Tk / 文件系统）
│  ├─ application/             工作流与请求快照
│  ├─ adapters/                BRD / Gerber / ODB++ / BOM 读取与报告写入
│  ├─ infrastructure/          授权、快照、有界任务、日志、归档、发布
│  ├─ services/                兼容服务导出
│  ├─ ui/                      Tk 界面、TaskRunner 与过期结果拒绝
│  ├─ design_inputs/           多格式资料适配与协同
│  └─ brd_analysis/            BRD 八大类分析能力目录
├─ config/                     运行配置（内部基线与供应商能力需自备）
├─ docs/                       架构、验收、Gerber / SMT / 走线筛选说明
├─ demo/                       演示 BRD、DRC、Placement 等样例
├─ skill/                      Allegro 走线筛选插件（.il / .form）
├─ templates/                  叠构、几何、Placement 模板
├─ tools/                      测试、构建、发布与验收脚本
└─ TUTORIAL.md                 使用教程
```

更细的依赖方向与调用合同见 [分层架构](docs/LAYERED_ARCHITECTURE.md) 和 [架构说明](docs/ARCHITECTURE.md)。

## 快速开始（源码）

环境要求：Windows 10/11 x64、Python 3.12、Git。GUI 依赖 Tk；CAD 原生导出与坐标联动需要本机安装并授权 Cadence PCB Editor（ODB++ 导出另需 ODB++ Inside）。

```powershell
git clone https://github.com/dreamsdrny/MPA-dfm.git
cd MPA-DFM
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 跑测试（无需授权）
.\.venv\Scripts\python.exe -X utf8 -m pytest tools -q

# 查看兼容 CLI 用法（--help 不执行授权检查）
.\.venv\Scripts\python.exe -X utf8 main.py --help
```

启动图形界面需要有效的授权与签名配置（仓库内的 `config/license_policy.json` 故意保持未初始化状态）。本机开发可用 TEST 发行者生成临时授权：

```powershell
.\.venv\Scripts\python.exe -X utf8 tools\prepare_test_deployment.py --out output\dev_deployment
Copy-Item output\dev_deployment\license.json .
Copy-Item output\dev_deployment\config\license_policy.json config\
Copy-Item output\dev_deployment\config\integrity_manifest.json config\
.\.venv\Scripts\python.exe -X utf8 mpa_dfm.py
```

TEST 授权只能用于本机开发，不能用于正式交付。详细步骤、恢复方法和常见错误见 [开发教程](docs/DEVELOPMENT.md)。

## 文档

| 文档 | 内容 |
|---|---|
| [TUTORIAL.md](TUTORIAL.md) | **使用教程**：安装与授权、Gerber / BRD / SMT 操作、坐标定位、报告与常见问题 |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | **开发教程**：环境、授权、目录职责、配置、测试、构建与发布 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 既有算法、数据可靠性与边界 |
| [docs/LAYERED_ARCHITECTURE.md](docs/LAYERED_ARCHITECTURE.md) | 分层架构、请求合同与迁移结果 |
| [docs/ACCEPTANCE_TESTS.md](docs/ACCEPTANCE_TESTS.md) | 已执行测试与待实机验收事项 |
| [docs/GERBER_STANDALONE.md](docs/GERBER_STANDALONE.md) | Gerber 独立分析流程与限制 |
| [docs/SMT_TESTING.md](docs/SMT_TESTING.md) | SMT 能力、对象检测与测试说明 |
| [docs/PCB_TRACE_FILTER.md](docs/PCB_TRACE_FILTER.md) | Allegro 走线筛选插件操作说明 |
| [docs/IMP_QUICK_START.md](docs/IMP_QUICK_START.md) | 阻抗 / 走线高亮快速上手 |

## 构建与发布

正式交付使用 PyInstaller 构建，并由独立管理员目录中的 Ed25519 私钥签发授权：

```powershell
.\.venv\Scripts\python.exe -X utf8 tools\build_release.py `
  --out "delivery\Evan_MPA_DFM_20261125" `
  --admin "$env:LOCALAPPDATA\EvanMPADFMReleaseAdmin\20261125" --days 60
```

- 构建会生成签名的 `config/integrity_manifest.json`、绑定 EXE SHA-256 的 `license.json` 和 `release.json`；不再生成同名 ZIP，交付区只保留一个版本文件夹。
- 私钥由 Windows DPAPI 保护，保存在管理员目录，**不进入仓库和交付包**。
- 续期使用 `tools/renew_release_license.py`，发布验收使用 `tools/verify_release.py`。
- 修改配置后必须重新构建并重新签发，不能只替换交付目录里的文件。

## 已知边界

SMT新增能力及交付说明：[多报告增量 R11](docs/SMT_MULTI_REPORT_R11.md)。新增16类装配检查，共40类补充检查，包含R10机械检查；所有历史报告阈值需当前工艺确认，缺资料不自动放行。
最新：[BOM主副料、同器件SMD脚/阻焊与报告增量 R12](docs/SMT_BOM_PIN_MASK_R12.md)，47类补充检查，保留全部历史能力与资料完整性限制。
源码增量：[BRD / ODB++ / STP协同 R13](docs/SMT_ODB_STEP_R13.md)。BRD仍为主，ODB严格核对后采用制造层；STP无CAD内核不自动生成实体。R13已打包交付，交付包不再带 .md 文档。
最新：[统一工作台 · TXD采集表 · 叠构剖面 R14](docs/WORKBENCH_TXD_STACKUP_R14.md)。顶部改为「整体分析 · PCB + SMT」与「导出分析报告…」（选内容与一种格式，不再自动附 .txt/.json）；SMT 页改为供应商/产线选择并完整入库同兴达采集表；叠构新增比例剖面图与报告图片。
最新：[总览查看器 · 执行点阵动画 · 图形显示重写 R15](docs/VIEWERS_PROGRESS_R15.md)。项目总览可直接导入并查看 Gerber／ODB++ 图形；执行动画按真实阶段累计（灰→绿，缺口黄、失败红）；图形显示改为后台位图 + 单帧替换，消除全屏放大的卡顿与残影。
最新：[能力库覆盖逐项标识 · 重复问题点合并 R16](docs/ISSUE_DEDUP_COVERAGE_R16.md)。报告新增「能力库覆盖」页，逐条写明哪项已判定/缺数据/未接入以及需要什么资料；同一问题点跨层合并为一行（820 实测 101→62 行），链接页列出全部坐标与位号，每个问题点只截一张图。
审计后源码修复：[R17 结果一致性、坐标成员、查看器与报告](docs/AUDIT_FIXES_R17.md)。修正占位覆盖误计、状态丢失、装配失败摘要、跨阈值串坐标、滚轮低清循环/透明层、显式导入用途、单一定时器与页签导航；完整坐标明细不再截断。尚未重打包，旧交付仍为原版。R15/R16 上述历史效果说明以审计和 R17 验证边界为准。
界面重构：[R18 侧栏工作台与嵌入式版图](docs/WORKSPACE_VISUAL_R18.md)。参考 Qiao 界面的页面组织，集中数据源/执行/报告入口，参数与问题分离，新增隔离的合成演示板；截图和动图见 `output/r18_ui/final_demo/`。保留原有算法与放行门槛，尚未重打包 EXE。
当前版本：[R19 白色原始 MPA 对比布局与孔工艺](docs/CLASSIC_WHITE_HOLE_PROCESS_R19.md)。恢复左设置/右原始不符合项，保留R18代码；新增树脂via→非塞孔大孔15mil**中心距**、直径补偿后孔边距、内层孔铜距及盲埋孔跨度复核，文件规则缺失不判通过。
最新交付：[MPA-DFM.0.0.2 BRD七阶段流程](docs/BRD_SEVEN_STAGE_PIPELINE.md)。Rigid/Flex共用“BRD快照→提取→设计与可选BOM核对→Gerber/NC/ODB++同源导出→制造与一致性→汇总”，新增BOM数量/范围展开/重复原记录/特殊对象分类与流程报告。程序`delivery/MPA-DFM.0.0.2_BRD_Pipeline_20261130/MPA-DFM.0.0.2.exe`，ZIP同目录旁，主包只有EXE；自动原生导出需本机对应CAD工具与许可。保留[BRD-BOM制造检查](docs/BRD_BOM_MANUFACTURING_CHECKS.md)、[审计F01–F10修复](docs/AUDIT_FIX_F01_F10.md)、Flex修复、独立Gerber/ODB++、R19和内置授权；不修改客户设计、不覆盖历史交付，未知/部分范围不放行。

- 当前不提供完整的全网表跨层开短路证明、完整最小线宽骨架、全部焊盘栈 / 公差 / 装配可达性检查。
- 未确认的孔工艺、制造资料对齐、供应商门槛或缺数据项一律阻止自动放行。
- Gerber / ODB++ 解析覆盖常用子集，不等同商业 CAM 的全格式语义。
- Cadence 原生导出、坐标联动、ODB++ 转换需要在目标机器与真实板卡上验收。

本工具用于设计阶段筛查和评审辅助，不能替代板厂 CAM 检查、DRC 签核或最终制造放行。

最新交付（2026-12-01）：[自动获取参数与网络定位](docs/AUTO_PARAMETERS_NETWORKS.md)。执行 PCB 分析后自动回填全部对应参数框（所有行固定显示），无资料显示未获取原因；网络定位直接消费本轮 BRD 原生对象 / ODB++ EDA / Gerber X2 网络快照，移除手工导入坐标及生成 SKILL 按钮。程序：`delivery/MPA-DFM.0.0.2_AutoParams_Networks_20261201/MPA-DFM.0.0.2_AutoParams_Networks.exe`，同名 ZIP 在目录旁；只含一个内置授权 EXE。

最新交付（0.0.3s）：[先导入再执行与网络视图](docs/IMPORT_FIRST_NETWORK_0_0_3S.md)。导入 BRD 不再自动分析；可先导入 BOM，再点击顶部执行。网络定位入口位于“版图”工具栏，支持分栏、预览/坐标/详情页签、全屏 F11、缩放和平移。最终程序：`delivery/MPA-DFM.0.0.3s_ImportFirst_NetworkView_Final_20261201/MPA-DFM.0.0.3s.exe`，同名 ZIP 在目录旁；历史交付保留。

## 许可证

[GNU AGPL-3.0](LICENSE)。
