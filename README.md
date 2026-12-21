# MPA-DFM · 制造能力分析和 PCB/SMT 制作分析

**MPA-DFM（Manufacturing Capability Analysis Platform）** 是一套**完全离线**的 PCB / SMT 制造可行性分析工具：读取
Cadence BRD、Gerber/Excellon、ODB++、IPC-2581 与可选 BOM，按显式登记的板厂能力库与几何规则检查设计资料，输出问题清单、
证据、器件/位置坐标与可评审报告。

用于**投产前筛查与工程评审**，不替代板厂 CAM、DRC 签核、SMT 过程能力验收或最终制造放行。

- 桌面程序：`MPA · PCB/SMT 工作台`（PySide6 Qt Widgets）
- 判定口径：`fail > review > pass`，缺数据 / 部分覆盖 / 预算耗尽 / 候选未确认一律**不算通过**
- 数据边界：不联网、不上传资料；能力库与内部基线配置默认不入库（见 `.gitignore`）

---

## 1. 支持的输入

| 类别 | 格式 |
|---|---|
| 设计主来源 | Cadence Allegro `.brd`、ODB++（目录或 ZIP/TAR/TGZ，含 `.Z` 成员）、整套 Gerber 目录 |
| 制造资料 | Gerber（`.art` / `.gbr` / `.gtl` …）、Excellon 钻孔、NC Route、IPC-2581 B/C 受控子集 |
| 元器件资料 | BOM（CSV / TSV / XLSX / XLSM / TXT）、器件坐标 TXT/CSV（Allegro `COMP_XY` 或显式列） |
| 电气与配置 | IPC-D-356 网表、逐层叠构 JSON、补充几何 JSON、工艺/对象配置 JSON |

## 2. 分析能力

- 设计参数与板厂能力比对（板厂 × 板型 × 能力等级 × 铜厚）
- 逐层铜厚、线宽、颈宽、独立铜间距量测；阻焊桥、开窗与焊盘完整性
- 孔型（含通孔/盲孔/埋孔显式信号）、孔到孔、孔到铜、孔环、槽孔与镀覆属性
- 铜网络连通性、逻辑端子与物理分量台账、制造几何覆盖与缺口统计
- BOM 与 BRD 原生器件清单身份核对；BOM 与 ODB++/坐标/制造 step 名单核对
- IPC-D-356 按位号 + 引脚的网络字段核对；BRD 原生导出资料一致性核对
- PCB / PCBA 联合分析与问题项处理建议（解决方案报告）

## 3. 输出

XLSX（可内嵌定位图/细节图）、HTML、CSV（UTF-8）、JSON 分析快照、BRD 原生制造导出目录 `manufacturing-*`
（含 `manufacturing_manifest.json`），以及独立输出目录中的 `pcb-run-*/pcb_analysis.json`。

---

## 4. 环境要求与安装

- Windows 10/11 x64，Python 3.12（历史验证版本 3.12.13）
- 关键依赖：PySide6-Essentials、Shapely/GEOS、NumPy、gerbonara、openpyxl、PyYAML、cryptography、defusedxml、Pillow

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt        # 运行依赖
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt     # 运行 + 测试/打包依赖
```

## 5. 启动

```powershell
# Qt 桌面工作台（推荐入口）
.\.venv\Scripts\python.exe -X utf8 mpa_dfm_qt.py

# 查看参数与内置自检开关
.\.venv\Scripts\python.exe -X utf8 mpa_dfm_qt.py --help
```

旧 Tk 入口（`gui.py` / `main.py` / `mpa_dfm.py`）仅用于兼容与历史诊断，不建议作为新功能验证入口。

## 6. 质量检查与测试

```powershell
# 静态与编译检查
.\.venv\Scripts\python.exe -X utf8 -m ruff check src mpa_dfm.py mpa_dfm_qt.py --select F,E9
.\.venv\Scripts\python.exe -X utf8 -m compileall -q src mpa_dfm.py mpa_dfm_qt.py main.py

# 单元与路径回归（测试脚本位于 tools/）
.\.venv\Scripts\python.exe -X utf8 -m pytest tools -q
```

涉及 Qt/Tk 的 GUI 回归需**进程隔离**逐个运行，不要在同一进程或管道中并发操作窗口与光标；
跳过、超时、访问冲突必须单独列出，不得当作通过。

## 7. 打包发布

```powershell
.\.venv\Scripts\python.exe -X utf8 tools/build_release.py --out <交付目录> --admin <管理员私钥目录> --days 60 --qt-only
```

`tools/build_release.py` 会在创建密钥与构建前校验授权天数与目录隔离，记录源码/资源/依赖清单哈希，并在构建前后内容变化时拒绝签发。
第三方告示由 `src/application/release_notices.py` 在构建期生成，仓库不再维护静态副本。

---

## 8. 目录结构

```text
main.py / gui.py / mpa_dfm.py    CLI 与旧 Tk 兼容入口
mpa_dfm_qt.py                    Qt 桌面入口（含 --check-* 自检）
evan_brd.py / evan_dfm.py        BRD 解析与历史 DFM 脚本
src/
  adapters/        外部格式适配器（Gerber、ODB++、IPC、BRD、报告渲染）
  application/     工作流编排、Qt 应用层、报告与版本
  domain/          规则与判定（几何、孔型、SMT、能力巡检、PCBA 参考）
  ui/              Qt 界面组件
  infrastructure/  取消、来源留痕等基础能力
  services/ design_inputs/ brd_analysis/
templates/         规则与报告模板（装配规则、能力模板示例）
tools/             构建脚本与回归用例（test_*.py）
docs/              开发文档、交付记录与发布说明
config/            通用规则与配置示例（板厂能力库、内部基线不入库）
```

## 9. 文档索引

| 文档 | 内容 |
|---|---|
| [docs/README.md](docs/README.md) | 开放范围、能力矩阵与界面总览（主文档） |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | 开发教程：源码结构、入口与调试方式 |
| [docs/SRC_DIRECTORY_GUIDE.md](docs/SRC_DIRECTORY_GUIDE.md) | 源码目录指南 |
| [docs/FUNCTION_REFERENCE.md](docs/FUNCTION_REFERENCE.md) | 函数参考 |
| [docs/REPORT_DEVELOPMENT.md](docs/REPORT_DEVELOPMENT.md) | 报告族开发与导出说明 |
| [docs/TUTORIAL.md](docs/TUTORIAL.md) | 使用教程 |
| `docs/RELEASE_*.md` | 各版本发布记录（0.0.4 → 0.1.1） |
| `docs/DELIVERY_*.md` | 交付与验收记录 |

## 10. 许可与声明

- 源码许可：[GNU AGPL-3.0](LICENSE)
- 能力库、板厂参数与客户设计资料属于各自权利人，不随本仓库分发；仓库只保留通用规则文件与 `*.example` 配置示例
- 本工具输出为工程参考，最终制造与装配放行由板厂、CAM 与工艺签核负责
