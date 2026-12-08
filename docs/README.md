# MPA-DFM 制造可行性分析平台

> **P1/P2 最新交付：**用户指定五项问题已修复并重新打包；完整回归2757通过、0失败/错误、11项旧Tk环境跳过，69项Qt自检及8类发行验收通过。程序路径及哈希见 [Priority5 修复与交付](PRIORITY5_FIXES_20261208.md)。下方 R2 记录仅说明上一轮交付，不作为本轮新包的验收结果。

> **2026-12-08 开发文档更新：**以源码重写的 [开发教程](DEVELOPMENT.md) 与 [审查/修改方案](DEVELOPMENT_REVIEW_20261208.md) 为本次开发依据。本次 `EQ_PCB_DFM_0.0.1.exe` R2 已完成交付验收（源码回归2737通过、8项旧Tk环境跳过；59项Qt自检通过）。下方 R6 构建、包路径、授权日期及旧功能概述是历史说明。当前 Qt 已含批量资料集及联合分析；旧说明中“仅一个主来源/不做配准”等概述须结合新教程理解。
> 本次程序、验收及授权记录见 [0.0.1 — 2026-12-08 交付记录](DELIVERY_0.0.1_20261208.md)，不要使用 12 月 3 日同版本号的历史包信息。

> 当前桌面程序：**MPA · PCB/SMT工作台**
> 页内标题：**MPA PCB 制作分析**
> 当前构建：`20261202-MPA-PCB-ReportOptions-R6`

MPA-DFM（Manufacturing Capability Analysis Platform）是一个**离线**的 PCB / SMT 制造可行性分析工具。它读取 BRD、Gerber/Excellon、ODB++、IPC-2581 和可选 BOM，按明确的板厂能力库与几何规则检查设计资料，输出问题、证据、器件/位置坐标和可评审报告。

它用于**投产前筛查与工程评审**，不替代板厂 CAM、DRC 签核、SMT 过程能力验收或最终制造放行。

---

## 1. 当前版本开放范围

本轮 PCB 双路径测试版只开放 **仅 PCB**：

| 能力 | 状态 | 说明 |
|---|---|---|
| BRD 路径 | 开放 | 原生提取器件、叠构、孔、焊盘、走线，并尝试导出 Gerber / NC Drill / NC Route / IPC356 / IPC2581 / 器件坐标 |
| ODB++ 路径 | 开放 | 可直接检查 ODB++ Job，无需 BRD；可选 BOM |
| Gerber / Excellon 路径 | 开放 | 直接检查所选底片；器件号缺失时列缺口，不猜最近器件 |
| IPC-2581 路径 | 开放（受控子集） | 支持明确单位、层序、图元、孔/槽和逻辑端子；未知语义保留 partial |
| 补充资料 | 开放 | IPC-D-356、器件坐标 TXT/CSV、额外 Gerber/ODB++/IPC-2581，最多 8 个补充来源 |
| SMT 分析 | **暂不开放执行** | 后端代码保留，界面执行项禁用；本轮不以 SMT 结果作为交付能力 |
| Qt 桌面界面 | 默认 | PySide6 Qt Widgets；旧 Tk 入口仅用于兼容和历史诊断 |
| 内嵌授权 EXE | 默认交付 | 交付目录只放 EXE，不要求旁置 `license.json` |

判定口径始终为：

```text
fail > review > pass
```

缺数据、部分覆盖、预算耗尽、候选未确认都**不会**被当作通过。

---

## 2. 核心能力

### 2.1 输入

- Cadence Allegro `.brd`
- Gerber（`.art` / `.gbr` / `.gtl` 等，可整套目录或多选文件）
- Excellon / NC Drill / NC Route
- ODB++ Job 目录或归档（ZIP / TAR / TGZ，支持 Unix compress `.Z` 成员）
- IPC-2581 B/C 受控子集
- BOM（`.csv` / `.tsv` / `.xlsx` / `.xlsm` / `.txt`）
- IPC-D-356 电气测试网表
- 器件坐标 TXT/CSV（Allegro COMP_XY 或明确列格式）
- 逐层叠构 JSON、补充几何 JSON、工艺 / 对象配置 JSON

### 2.2 分析

- 设计参数与板厂能力库比对（板厂 × 板型 × 能力等级 × 铜厚）
- 逐层铜厚、线宽、颈宽、独立铜间距量测
- 孔型、孔到孔、孔到铜、孔环、槽孔与镀覆属性检查
- 阻焊桥、开窗、焊盘与对象级制造检查
- 铜网络连通性、逻辑端子与物理分量台账
- ODB++ / Gerber / IPC 制造几何覆盖与缺口统计
- BOM 与当前 BRD 原生器件清单身份核对
- BOM 与 ODB++ / 坐标 / 制造 step 器件名单核对
- IPC-D-356 按位号 + 引脚的网络字段核对
- BRD 原生导出资料的一致性核对

### 2.3 输出

- XLSX 报告（可内嵌定位图 / 细节图）
- HTML 报告（图片跟随锚点单元格）
- CSV（UTF-8，单表多记录类型）
- JSON（完整分析快照，供复核与二次开发）
- 独立输出目录中的 `pcb-run-*/pcb_analysis.json`
- BRD 原生制造导出目录 `manufacturing-*`（含 `manufacturing_manifest.json`）

---

## 3. 三条常用资料路径

| 你手上的资料 | 主来源入口 | 可选补充 | 结果口径 |
|---|---|---|---|
| 只有 `.brd` | 导入文件 → 选 BRD | BOM、叠构、工艺配置 | 原生提取后尝试导出并检查；缺工具明确列缺口 |
| 只有 ODB++ | 导入目录 / 归档 | BOM、IPC356、坐标、额外底片 | ODB++ 对象 / 逐层 / 网络子集检查，不需要 BRD/CAD |
| ODB++ + BOM | 先导入 ODB++，再导入 BOM | IPC356、坐标 | “制造 BOM 核对”，不伪称 BRD 身份或 SMT 验证 |
| 一套 Gerber | 导入目录，或多选文件 | 坐标 TXT、BOM、IPC356、ODB++ | 所选底片分别分析；无位号来源不猜器件 |
| Gerber + 坐标 + BOM | Gerber 为主来源 | 坐标 TXT、BOM | 用坐标表核对 BOM，几何底图不混坐标 |
| BRD + 外部制造资料 | BRD 为主来源 | Gerber/ODB/IPC/坐标/BOM | 原生导出与本轮 BRD 哈希绑定；外部来源独立坐标系 |

> **不要混版。** 不同来源的原点、镜像、旋转和版本不会被自动对齐。未证明对齐时只保留制造坐标与预览，不生成猜测的 BRD 跳转。

---

## 4. 界面总览

主窗口固定五个区：

| 区 | 内容 |
|---|---|
| **数据源** | 导入主来源、BOM、确认叠构、工艺/对象配置、补充资料、分析条件、自动获取参数、逐层叠构、BOM 表 |
| **检查** | 结论指标、判定依据、PCB 检查、逐层线宽/颈宽、检查缺口、网络连接台账、执行日志、SMT 条件（未开放）、BOM 核对、BRD 导出资料、PCB 补充资料核对 |
| **问题** | 对象级问题与坐标；双击有可靠坐标的记录可联动定位 |
| **版图** | 持久图形场景、来源下拉、缩放/平移/适应、网络定位入口 |
| **报告** | 选择内容与格式并导出、导出状态 |

执行期间：

- **绿色旋转**：本轮任务正在运行，不代表通过。
- **橙色填满**：本轮流程结束，不代表 DFM 通过。
- **灰色**：未执行、已取消或未完成。

---

## 5. 快速开始

### 5.1 直接运行已构建 EXE

本轮仓库内可执行验收包：

```text
delivery/MPA_PCB_TwoRoutes_FinalTest_R6_20261202/MPA_PCB_TwoRoutes_FinalTest_R6.exe
```

- 无需安装 Python。
- 授权内嵌在 EXE 尾部，交付目录只放 EXE。
- 本轮内嵌授权有效期：**2026-12-02 至 2027-01-30**。
- 双击启动，或把 `.brd` 拖到 EXE，或执行：

```powershell
.\MPA_PCB_TwoRoutes_FinalTest_R6.exe "D:\PCB\board.brd"
```

EXE 校验失败、授权过期、程序被修改或替换后与授权不匹配时，启动会被拒绝。历史 EXE 不会读取更新后的工作区源码。

### 5.2 从源码运行

环境：Windows 10/11 x64、Python 3.12。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -X utf8 mpa_dfm.py
```

正式启动需要有效离线授权和签名配置。常规单元测试不需要授权；`tools/prepare_test_deployment.py` 只生成测试发行者配置和临时许可证，不能作为生产授权。

### 5.3 命令行入口

```powershell
# 默认工作台（普通启动转到 Qt）
.\.venv\Scripts\python.exe -X utf8 mpa_dfm.py

# Qt 专用入口
.\.venv\Scripts\python.exe -X utf8 mpa_dfm_qt.py

# 兼容命令行工具（参数以 --help 为准）
.\.venv\Scripts\python.exe -X utf8 main.py --help

# 历史 Tk 入口，仅兼容
.\.venv\Scripts\python.exe -X utf8 evan_dfm.py --legacy-tk
```

---

## 6. 报告与评审布局

报告页点击“选择内容与格式并导出…”后：

| 选项 | 输出 |
|---|---|
| **简洁评审**（默认） | Main + Issue summary + 对应 IssueN + IPC 端子核对（有记录时） |
| **详细评审** | 同结构；每个位置全板定位图与局部细节图 |
| **工程审计** | 原完整能力、来源、预算与可选 Sheet |

- 第三方组件与许可不占用报告页：菜单栏“显示 → 关于 → 第三方许可…”可查看组件、版本、许可标识全文。该清单随程序分发，不依赖导出的报告文件；用户主动打开才显示。
- “报告内容”和“可选 Sheet”都是复选列表：每行点击切换勾选，支持 Shift+点击（或 Shift+右击）连续切换一段范围，也可用“一键打开全部 / 一键关闭全部”，右键还可全选/全不选/反选。
- 默认只输出 Issue summary、对应问题和 IPC 端子核对；低优先级（低 / Info）问题默认不输出。需要某个低优先级问题时，在“低优先级单项”页只勾选该条，报告只保留所选条目；勾选“低优先级问题点”则输出全部低优先级。Info 工作表已移除。
- 格式：XLSX / HTML / CSV / JSON。
- 图片预算：200 张（约 100 个位置双图）；超出预算仍保留全部位置表并明确标注“图片预算不足”。
- 表内器件号、引脚、层、XY、量测、要求、单位、来源全部保留；未知写“未获取”，不猜最近器件。
- CSV/TXT/JSON 是完整数据快照，不声称包含内嵌图片；内容勾选与低优先级隐藏只作用于 Excel/HTML；需要图请选 XLSX 或 HTML。
- 导出只写用户选择的一个目标文件，不隐式附带 TXT/JSON，不覆盖输入或已有旧文件。
- 隐藏低优先级只是版面筛选，不改变原判定、严重度计数或可放行结论，Main 会写入筛选说明。

---

## 7. 目录结构

```text
MPA-DFM/
├─ mpa_dfm.py               # 默认工作台入口
├─ mpa_dfm_qt.py            # Qt 专用入口
├─ main.py                  # 兼容命令行入口
├─ evan_dfm.py              # 历史 Tk 入口（--legacy-tk）
├─ src/
│  ├─ ui/                   # Qt / Tk 界面
│  ├─ application/          # 用例编排、快照、报告导出
│  ├─ domain/               # 纯规则与判定
│  ├─ adapters/             # BRD/Gerber/ODB/IPC/BOM 适配与报告写入
│  ├─ infrastructure/       # 授权、哈希、取消、隔离、发布
│  ├─ services/             # 服务兼容层
│  └─ brd_analysis/         # BRD 分析目录 / 上下文 / 结果
├─ config/
│  ├─ internal/             # 内部设计规则基线
│  ├─ suppliers/            # 板厂 / SMT 能力库 YAML
│  └─ license_policy.json   # 发行者公钥与授权模式
├─ templates/               # 叠构 / 几何 / 孔工艺 / SMT 模板
├─ tools/                   # 测试、构建、验收、诊断脚本
├─ demo/                    # 合成演示板与资料，不是真实客户板
├─ docs/                    # 本教程与开发文档
├─ delivery/                # 已构建交付包（历史包保留）
└─ output/                  # 分析 / 验收证据输出
```

当前架构：

```text
Qt Widgets / CLI
      ↓ 快照、回调
应用用例 (src/application)
      ↓ 领域数据            ↓ 格式 / 工具
纯规则 (src/domain)      适配器 (src/adapters)
      ↑                    ↓ 文件 / 子进程 / 签名
      └──── 通用基础设施 (src/infrastructure)
```

领域层不依赖 GUI 和文件 I/O；UI 不直接解析业务文件。兼容模块 `src/dfm_*.py`、`src/services/*` 多为 facade，修改前先追踪其导入链。

---

## 8. 配置体系

| 路径 | 作用 | 注意 |
|---|---|---|
| `config/internal/application.yaml` | 工作线程与排队上限 | 必须包含在签名完整性清单中 |
| `config/internal/pcb/pcb_design_rules.yaml` | 内部 PCB 设计规则基线 | 设计建议，不等于板厂实测能力 |
| `config/internal/smt/smt_design_rules.yaml` | 内部 SMT 设计规则 | SMT 当前不开放执行 |
| `config/suppliers/pcb/*.yaml` | 红版 / 四会 PCB 能力库 | 阈值必须与所选板厂、板型、等级、铜厚匹配 |
| `config/suppliers/smt/*.yaml` | 立景 / 同兴达 / 共进 SMT 能力库 | 共进含专用分档判定（`src/domain/smt_gongjing/`）；其余仅配置与后端，不作为已验证交付 |
| `config/license_policy.json` | 发行者公钥、授权模式 | 私钥不进入仓库或交付包 |
| `templates/*.json` | 叠构、几何、孔工艺、装配规则模板 | 未知值保持 `null` / `false`，不要填示例值 |

规则未配置、单位不明、档位未命中时，结果写“未取得 / 待确认 / 需复核”，不会自动套默认阈值。

---

## 9. 开发与验证

```powershell
# 静态检查
.\.venv\Scripts\python.exe -X utf8 -m ruff check src --select F,E9

# 编译检查
.\.venv\Scripts\python.exe -X utf8 -m compileall -q src mpa_dfm.py mpa_dfm_qt.py

# 全量测试
.\.venv\Scripts\python.exe -X utf8 -m pytest tools -q -p no:cacheprovider

# 构建内嵌授权 EXE（管理员私钥目录必须在交付目录之外）
.\.venv\Scripts\python.exe -X utf8 tools/build_release.py `
  --out delivery/NEW_BUILD --admin C:/PRIVATE/NEW_ADMIN `
  --name MPA-DFM_New --days 60 --embedded --qt-only

# 独立授权 / GUI / 格式验收
.\.venv\Scripts\python.exe -X utf8 tools/verify_qt_release.py `
  --exe delivery/NEW_BUILD/MPA-DFM_New.exe `
  --admin C:/PRIVATE/NEW_ADMIN --evidence output/NEW_BUILD
```

真实板只读验收：

```powershell
.\.venv\Scripts\python.exe -X utf8 tools/check_brd_only.py `
  --board "D:\REAL\board.brd" --out output/real_board --timeout 1200
```

`C:/PRIVATE/...` 是路径占位符。发行私钥、真实客户板、真实供应商原始表格和客户报告不得提交公开仓库。

---

## 10. 判定与能力边界

- 缺数据、partial、预算耗尽不自动放行；`fail > review > pass`。
- 只读客户设计；报告不覆盖输入或旧文件；原始附件宏不执行。
- IPC-2581 / ODB++ 支持受控子集，未知语义保留 partial。
- 连续骨架全局线宽、完整全网跨层 DRC、全部 net-tie 语义、全装配/治具可达性尚未完成。
- Gerber 部分扫描可能触及 180 秒预算；ODB++ 导出需要额外安装 `brd2odb.exe`。
- 没有 `brd2odb` 时，不得把 Gerber/XML 改名冒充 ODB++。
- NC Route 未出文件不等于板上没有槽孔；Artwork 未定义图层不等于制版层不存在。
- 合成测试、自检和模拟缩放不能替代真实客户板、目标机 CAD、物理多屏和 Excel 打印验收。
- 新 EXE 必须重新构建、签发并验证；历史 EXE 不读取工作区代码。

本软件用于筛查和工程评审，不替代板厂 CAM、DRC 签核或最终制造放行。

---

## 11. 文档索引

| 文档 | 内容 |
|---|---|
| [使用教程](TUTORIAL.md) | 安装/启动、界面、三条资料路径、补充资料、结果判读、报告、常见问题 |
| [开发教程](DEVELOPMENT.md) | 环境、配置/授权、五区界面、导入/执行调用链、领域边界、测试、打包 |
| [函数与程序索引](FUNCTION_REFERENCE.md) | 程序名称、路径/函数、作用、输入输出和关键注释 |
| [DFM 报告开发](REPORT_DEVELOPMENT.md) | Valor 结构参考、简洁/详细/工程布局、位置双图、预算和验证 |
| [src 目录速读地图](SRC_DIRECTORY_GUIDE.md) | 按实际文件夹说明职责、关键入口、兼容层和最短阅读路线 |
| [adapters 中文分组教程](adapters/README.md) | 输入解析、Cadence/原生导出、配置证据、报告图片、BRD 能力与 59 个文件索引 |

---

## 12. 许可

本项目使用 [GNU AGPL-3.0](../LICENSE)。第三方组件通知见 [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt)。

- Qt 采用动态库；Qt-only 构建不包含 WebEngine 与 Qt PDF。
- Ed25519 内嵌授权签名不是 Windows Authenticode 证书签名。
- 本项目不声称获得 IPC、Cadence、Siemens 或 The Qt Company 的认证或背书。
# 联合分析构建（2026-12-04）

新增多来源身份/刚性配准、跨文件对象映射、IPC与实际铜连通核对、验证后叠构互补及厂商证据台账。仅BRD时回读本轮原生制造/IPC产物；缺导出器不伪造。使用合同和能力边界见 [联合分析0.0.1说明](JOINT_ANALYSIS_0.0.1.md)。
