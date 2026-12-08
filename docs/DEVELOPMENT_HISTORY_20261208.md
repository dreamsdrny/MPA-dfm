# MPA-DFM 开发教程历史存档（2026-12-08 重写前）

> 本文保留旧开发教程及历次交付记录，仅供追溯；不是当前源码或本次 EXE 的验收结论。当前教程见 [DEVELOPMENT.md](DEVELOPMENT.md)。

本文按当前源码重写，替代旧版累积说明。阅读顺序：[项目总览](README.md) → [使用教程](TUTORIAL.md) → 本教程 → [函数与程序索引](FUNCTION_REFERENCE.md) → [报告开发](REPORT_DEVELOPMENT.md)。历史交付包不加载工作区源码，修改Python后必须重新构建EXE。

如果源码逐文件读起来太慢，先看 [src 目录速读地图](SRC_DIRECTORY_GUIDE.md)；本次针对 `src/adapters/` 的功能、输入输出、真实调用链和兼容入口，另见 [adapters 中文分组教程](adapters/README.md) 及 [全部文件速查](adapters/07_FILE_INDEX.md)。

## 1. 软件是什么、不是什么

MPA-DFM是离线PCB/SMT制造可行性分析工具。输入BRD、Gerber/Excellon、ODB++、IPC-2581和可选BOM，按明确规则比对设计/几何，输出问题、证据、位置及报告。默认图形界面使用PySide6 Qt Widgets。

它不是PCB设计编辑器，不替客户修改BRD。内置Qt图形浏览不依赖外部CAD；BRD原生对象提取和制造导出需要本机已安装、已授权的Cadence工具。解析支持子集不等于完整商业CAM；部分几何、缺逻辑网表或未知工艺时不能制造放行。

判定原则：`fail > review > pass`；缺数据不等于0，真实0有效；能力阈值不是量测结果；局部最小值不冒充全板极值；不同输入坐标系不混叠。

## 2. 配置体系

环境：Windows 10/11 x64、Python 3.12。运行依赖在`requirements.txt`，测试和打包依赖在`requirements-dev.txt`。主要库：Qt、Shapely/GEOS、NumPy、gerbonara、openpyxl、PyYAML、cryptography、defusedxml、Pillow。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -X utf8 -m pytest tools/test_layered_architecture.py -q -p no:cacheprovider
.\.venv\Scripts\python.exe -X utf8 mpa_dfm.py
```

正式启动要求有效离线授权、可信发行者及签名配置。`config/internal/`是设计基线，`config/suppliers/`是供应商能力，`templates/`保存明确工艺合同。没有配置就不能声称已检查对应规则。真实规则、客户板和私钥不应提交公开仓库。

`tools/prepare_test_deployment.py --out <独立测试目录>`只产生TEST发行者配置/临时许可证，不能作为生产发行授权。不要覆盖当前生产配置。常规单元测试不需授权；EXE自检也不绕过授权。`mpa_dfm_qt.py --help`可先看参数。

## 3. 程序名称和入口

| 名称/路径 | 用途 | 注意 |
|---|---|---|
| `mpa_dfm.py` | 默认工作台总入口，普通启动转到Qt | 保留历史诊断分支 |
| `mpa_dfm_qt.py` | Qt专用入口`main()` | 先`prepare_startup()`，再建业务窗 |
| `evan_dfm.py` / `--legacy-tk` | 明确选择的历史Tk入口 | 不在Qt-only EXE中作为业务界面 |
| `main.py` | 兼容命令行工具 | 具体参数以`--help`为准 |
| `MPA_DFM.spec` | PyInstaller构建描述 | Qt-only排除Tk、WebEngine与PySide6.QtPdf模块；Qt发行版自带的Qt6Pdf.dll可能被DLL收集带入但应用不加载 |
| `tools/build_release.py` | 构建并签发内嵌授权 | 私钥必须位于管理员目录，不入包 |
| `tools/verify_qt_release.py` | 独立副本授权/GUI/格式验收 | 过期、未生效、缺失、篡改等必须拒绝 |

窗口名称“MPA · PCB/SMT工作台”，页内标题“MPA PCB 制作分析”，五区为数据源、检查、问题、版图、报告。版本身份由`src/application/version.py:BUILD_ID`提供，不通过改EXE文件名冒充新版。

## 4. 分层架构

```text
Qt Widgets (`src/ui/qt_*.py`)
        ↓ 请求快照/回调
应用用例 (`src/application/`)
        ↓ 领域数据          ↓ 格式/工具
纯规则 (`src/domain/`)     适配器 (`src/adapters/`)
        ↑                  ↓ 文件/子进程/签名
        └──── 通用基础设施 (`src/infrastructure/`)
```

领域层不依赖GUI/文件I/O；UI不能直接解析业务文件。兼容`src/dfm_*.py`、`src/services/`常为facade，先追踪其导入再修改，避免在两个位置重复业务逻辑。

## 5. 从启动到导入

`mpa_dfm_qt.main()`创建Qt应用后调用`src/bootstrap.py:prepare_startup()`。启动校验顺序为日志→部署授权/签名→配置→依赖→业务窗。失败只能显示错误，不创建`QtWorkbench`。

`QtWorkbench.load_source(path,kind,step)`：
1. 清除上一来源结果，递增`source_generation`。
2. 用`QtTasks.submit("import",...)`后台调用应用层`import_source()`。
3. 多Step明确询问，不能把多个Step混成一块板。
4. 成功后仅显示已导入，不执行完整制造分析。

BRD读取经`import_brd`/`read_brd_import`走轻量合同；BOM经`inspect_bom()`读取且保留哈希。BRD导入期间允许独立BOM任务。更换BOM立即清除旧结果，取消选文件则保留原状态；执行时重验导入BOM指纹。

“分析条件”提供板厂/板类型/能力等级/输出/SMT条件。“BRD 分析设置”只配置可选工具路径，留空自动发现，取消不改变设置；独立制造资料不需此工具。

分析条件采用固定双列布局，不再放在内层滚动框；“选择文件夹…”显式选择输出目录。执行中禁改输出目录，避免界面目录和已捕获工作目录不一致。

## 6. BRD执行调用链

```text
QtWorkbench.run_analysis()
  → application.qt_workbench.analyze_source()
  → prepare_deferred_geometry()             # 显式Run后补充重解析
  → PCBAnalysisRequest                      # 深拷贝请求
  → brd_pipeline.run_brd_pipeline()
     → prepare_brd_data() / extracta         # 原生提取
     → pcb_workflow.run_pcb_analysis()
        → enrich_design()                   # 原生值/手工确认优先级
        → analyze_design()                  # 参数能力检查
        → attach_bom()                      # 当前BRD身份核对
        → analyze_brd_manufacturing()        # 同轮制造导出/几何
     → compute_smt_snapshot()               # 可选PCB+SMT
  → 可用制造输出的深度几何/网络补充
  → verify_analysis_sources() → UI接收
```

`run_brd_pipeline()`捕获BRD/BOM、原生提取来源哈希、阶段状态及同轮run_id。导出失败保留明确缺口，不能退回纯参数“全部通过”。外部CAD只对受控副本工作，不能保存客户原板。

Qt的BRD流程额外调用`export_brd_auxiliary()`：在设计分析前使用本轮BRD副本导出IPC-D-356A、IPC-2581及毫米器件坐标表。IPC356是电气测试网表，不是IPC2581制造层；IPC2581当前输出明确网表/叠构/封装/板框，未输出铜层不冒充完整制造数据。ODB++仍需另装brd2odb，不从IPC/Gerber拼一个伪ODB文件。检查页“BRD 导出资料”逐项显示本轮路径和失败原因。

原生IPC356独立作为网络来源供查看，不按XY接近把网络赋给Gerber铜。若附加深度解析失败，保留已完成BRD设计/BOM/制造检查并列缺口；若底片不可读，优先显示原生器件/铜盘/中心线预览，不把它称为完整最终铜。

Qt BRD交互默认几何预算为10,000候选、2,000发现，允许明确工艺配置中的`scan_limits`覆盖。预算和时间不足会明确列未完成，并保留原生对象/导出结果，不把快速扫描当成完整CAM。板厚同时读取BOARD_THICKNESS/BOARD_BOARD_THICKNESS（两者冲突拒绝），原生唯一闭合板框优先给出板尺寸；相同OUTLINE/DESIGN_OUTLINE仅按精确拓扑去重，不合并不同板框。

## 7. 独立制造资料执行

`import_deep_source()`选择IPC/ODB/Gerber读取器，`analyze_deep_source()`统一协调：参数比对→现有制造扫描→逐层宽/颈/独立铜间距→铜网络图→来源与规则末端校验。

IPC使用`defusedxml`禁止DTD/外部实体，限制文件/节点/深度/递归。支持明确单位、层序、字典图元、变换、孔/槽、逻辑端子等子集；未知元素保留partial。SlotCavity轮廓不是刀具直径，未给刀径不猜。

`surviving_features()`扣除后续clear，防止旧网在另一网重画后复活。`measure_layer_width()`只证明本算法范围的描画/相向横截面/局部分裂颈部，不是连续骨架全局证明。`measure_layer_spacing()`只查独立最终铜分量，不等同全异网DRC。`check_connectivity()`只用明确铜接触、镀孔跨度和逻辑端子建立网络，不用距离猜连接。

## 8. SMT与BOM

`design_facts()`将设计事实与工艺量测分scope；`parse_smt_overrides()`要求明确field/value/unit/source，0有效，未知字段不静默忽略。`analyze_smt_workflow()`执行参数、对象、装配及覆盖协调。

BOM只能与哈希绑定当前BRD的原生器件清单核对。Gerber/ODB/IPC器件不替代BRD身份；缺位号不猜最近器件。SMT-only也要核对原生提取BRD哈希，不借另一块板的对象。

### BOM 分层关联（0.0.2-BOM-LINK）

- `domain.bom_association` 独立记录位号、物料身份、可选属性、装配状态和物理兼容性。`matched` 只表示位号已关联且已提供字段无冲突，不表示全部属性或制造通过；`refdes_matched` 单列统计。BOM 可以不含封装、面别、坐标、DNP 列。
- BOM 未提供可选列为 `not_provided`；提供但设计未提供为 `missing`；双方明确不同为 `conflict`。未知 DNP 不默认贴装。已给定约束在设计侧缺失时仍保留待验证，明确字段冲突、重复位号、数量问题仍报出。
- CPN、IPN、MPN 独立保留；不把 `???` 或 CAD Value 当批准的 MPN，不全局去连字符猜料号。Value 仅记录候选证据。`association_graph` 保存物料→实例→CAD模型来源链接，`library_models` 为空；未接入 `D:\LIbPratice\PCB_LIB`，焊盘/引脚/长宽/间距/高度兼容性始终尚未验证。
- 基于明确描述/类型识别锡膏、裸板、文档和 PCBA 总成，保留为 `not_applicable`；无位号总成保存在 `nonplacement_rows`，不产生空位号错误。普通器件空位号仍告警，不按位号前缀豁免。
- BOM 与 BRD/ODB++ 器件清单核对无需 Gerber。`adapters.odb_reader.read_odb_inventory()` 只读 CMP/PRP/EDA，不解析铜/阻焊/profile 图形。Qt BOM 表双击只在同来源底图定位，BRD 原点预览不需要 CAM；原点十字不是本体尺寸。
- 报告勾选“制造 BOM 核对”后，新增“BOM分层关联”保留全部器件、非贴装物料、独立验证和来源，正常分类不进入 Issue。物理兼容性和整体制造放行限制保持不变。
- `tools/check_bom_links.py --out <证据.json>` 提供只读核对验收；可传 `--bom`、`--native-snapshot`、`--odb-inventory`、`--step`。EXE 授权启动后对应 `--check-bom <证据.json>`，不绕过许可证。

## 9. GUI、任务和显示

- `RecordModel`/`RecordProxy`：虚拟表格，数字按数值排序，筛选不修改分析。
- `QtTasks`：信号把工作线程结果交还UI；取消/到期拒绝成功回调，回调异常有记录。源码Qt工作线程与EXE一样启用解析隔离，耗时GEOS解析可以按超时/取消结束，不只在冻结EXE中生效。
- `revision`：输入变化拒绝旧分析；`source_generation`：拒绝旧导入；网络窗口只运行一个构图任务，保留最后选择。
- `BoardView`：持久场景，缩放/平移/全屏不清空场景；显式缩放保留像素小数，避免取整累计漂移。
- 当前交互禁用普通鼠标滚轮缩放；新图和适应模式随窗口大小自动适应，显式放大/缩小按钮保留。空图提示是固定像素居中Label，不作为毫米场景文字放大后裁切。
- `AnalysisIndicator`：灰框等待，绿色旋转表示正在运行，收到本轮有效结果后橙色填满；失败/取消回灰并提示未完成。橙色只代表本轮流程结束，不代表DFM通过，不根据动画伪造百分比。
- 图层列表点击行文字或复选框都会切换；关闭图层时同一显示层的问题标记一起隐藏，避免出现“图层已关但红色标记还在”的假象。`_hidden_layers`按图层名保留，重绘/切换同来源后仍生效；“全部图层”即使已是当前项，再次选择也会恢复全部。
- 问题/量测双击先核验来源，再定位；跨层见证不画成同一平面的线。
- `StackupView`：Rigid/Flex共用明确材料合同；未知介质/保护层厚度不加默认值。

## 10. 报告与软件输出

第三方组件与许可不占用报告页，放在菜单栏“显示 → 关于 → 第三方许可…”：组件/版本/许可标识来自随包`THIRD_PARTY_NOTICES.txt`，用户主动打开才显示全文；不依赖导出报告，读取失败时显示明确错误而不是空对话框。

默认Qt报告选择“简洁评审”，可切“详细评审”或“工程审计”。导出对话框的“报告内容”默认只勾选Issue summary、对应问题明细和IPC端子核对，Info页不再输出；低优先级（低/Info）默认隐藏，需要时手动勾选。可另行勾选问题坐标、检查范围与缺口、制造BOM核对、器件坐标核对、PCB资料清单。简洁/详细仍保留全部已选器件和位置；工程审计保持原能力/来源Sheet选择。隐藏低优先级只是版面筛选，Main会记录筛选说明，原判定/严重度计数/可放行结论不变。实现与图片合同见[报告开发](REPORT_DEVELOPMENT.md)。

`export_report()`先固定结果快照并验证来源；报告只写用户选择的一个目标文件，不隐式附带TXT/JSON。使用临时工作区→末端再验→独占创建目标，已有文件不覆盖。图片仅来自对应输入/坐标系；截图实为真实几何重绘，不声称CAD屏幕截取或生成“改善后”设计。

## 11. 开发一个新检查项

1. 明确输入字段、单位、source、缺失原因、完整性，不能先填示例值。
2. 在domain写纯函数，返回量测、阈值、status、见证坐标/端点和scope。
3. 在adapter读取真实资料，不允许策略JSON改写来源身份/几何。
4. 在application捕获及末端验证来源，检查取消，合并到统一证据/结论。
5. UI只显示；新量测是观察投影，不回灌下一轮设计输入。
6. 至少测：已知通过/失败、临界、0、缺失、无穷/非法、异源、取消、预算与报告读回。

注释解释“为什么”及不变量，例如“槽宽不是刀径”“被clear的旧网络不能复活”，不要只把赋值翻译成中文。对外函数写明输入合同、输出范围和异常；项目函数索引见[函数与程序索引](FUNCTION_REFERENCE.md)。

## 12. 验收与打包

```powershell
.\.venv\Scripts\python.exe -X utf8 -m ruff check src --select F,E9
.\.venv\Scripts\python.exe -X utf8 -m compileall -q src mpa_dfm.py mpa_dfm_qt.py
.\.venv\Scripts\python.exe -X utf8 -m pytest tools -q -p no:cacheprovider --junitxml output/regression.xml -rs
.\.venv\Scripts\python.exe -X utf8 -m pytest tools/test_review_report.py tools/test_issue_pictures.py -q
.\.venv\Scripts\python.exe -X utf8 tools/build_release.py --out delivery/NEW_BUILD --admin C:/PRIVATE/NEW_ADMIN --name MPA-DFM_New --days 60 --embedded --qt-only
.\.venv\Scripts\python.exe -X utf8 tools/verify_qt_release.py --exe delivery/NEW_BUILD/MPA-DFM_New.exe --admin C:/PRIVATE/NEW_ADMIN --evidence output/NEW_BUILD
```

`C:/PRIVATE/...`是路径占位符，不是可交付私钥。管理员目录不能放到包里。每次新目录构建，保留旧版，不reset未知修改。内嵌Ed25519授权不等于Windows Authenticode签名。EXE源码比对、哈希、空目录解压和真实控件截图分别留证。

不要同时运行多个会操作真实Windows窗口/光标/全屏的GUI回归进程。文件解析/静态检查可以并行，GUI验收应串行或放不同桌面会话；否则焦点、原生消息循环与测试环境可能相互影响。原生异常日志即使pytest显示passed也须单独复测并记录，不能当作干净验收。

源码Qt启用spawn解析隔离后，验收脚本必须由真实`.py`文件（带`if __name__ == '__main__'`）或`python -c`启动，不能把包含Qt后台解析的脚本经管道传给`python -`；Windows spawn无法重载`<stdin>`。测试使用pytest或`tools/check_brd_only.py`，不得为方便诊断关闭正式工作线程的隔离。

## 13. 当前限制和排错

| 现象 | 检查方式 |
|---|---|
| BRD工具未找到 | BRD分析设置、安装授权、extracta/ODB导出器路径；不要填伪数据 |
| 很多未获取 | 看scope/required_data/检查缺口，不以无错误当通过 |
| 图片未生成 | 查来源ID/坐标系、明确位号/XY、对应轮廓与图片预算 |
| 表格数与图片数不同 | 所有位置表完整保留；简洁只首处，详细受200张渲染预算 |
| 报告拒绝保存 | 输入/规则发生变化、目标已存在、试图写到输入目录；选独立新文件 |
| Qt源码改了EXE没变 | 历史EXE不读工作区，重新构建验证 |
| 旧Tk测试偶发跳过 | 记录Tcl/Tk环境原因并独立复测，不混同Qt用例通过 |

未完成：全IPC/ODB语义、step-repeat完整展开、连续骨架全局极值、完整局部net-tie及真实客户板全网制造签核。需要真实资料、目标机授权CAD、多屏/混合DPI和实际大板性能验收。本教程不以合成测试代替生产合格证明。

## 14. 带注释的最小调用示例

下例是开发者直接调用应用层的方式。它不修改输入，也不创建业务GUI；`current_board.xml`需由开发者提供真实合法文件，路径不是软件内置示例默认值。

```python
from pathlib import Path
from src.application.deep_manufacturing import (
    DeepRequest, import_deep_source, analyze_deep_source,
)
from src.application.reports import export_report
from src.infrastructure.cancellation import CancellationToken, task_scope

board = Path("current_board.xml").resolve()
token = CancellationToken()  # GUI正式任务由启动授权给出expires

with task_scope(token):
    # 1. 捕获来源指纹并解析。多Step时必须由用户明确选择。
    imported = import_deep_source(board, "ipc2581", step="PCB")
    if imported.get("status") == "needs_step":
        raise ValueError("必须先选择一个Step")

    # 2. 请求只提供真正知道的值。None表示未知铜厚，不能写默认35um。
    request = DeepRequest(
        str(board), "ipc2581", step="PCB", factory="hongban",
        board_type="rigid", level="standard", design={"copper_um": None},
    )
    payload = analyze_deep_source(imported, request, progress=print)

    # 3. result用于检查/报告，model是经过显示简化的图形。
    # 不拿model图形做新量测，不把parameter_snapshot回写request.design。
    result, model = payload["result"], payload["model"]
    print(result.get("verdict"), result.get("releasable"))

    # 4. 使用未占用的新目标。若来源已变化或目录不安全，导出会拒绝。
    export_report("pcb", "review_NEW.xlsx", pcb=result,
                  board_meta={"report_layout": "detailed"})
```

`progress=print`仅是CLI示例；Qt工作线程使用信号回主线程，不得在progress回调直接更新QWidget。外部脚本直调应用层不等于生产启动授权；正式桌面仍需走`prepare_startup()`。

## 15. 结果合同详解

典型`payload`是`{"result": pcb_result, "smt": smt_result, "model": view_model}`。`result`或`smt`之一可以为空，但不能都为空。应用层负责来源/规则核验，UI负责版本拒收。下面列出常改字段及不变量：

| 字段 | 含义 | 为什么不能混用 |
|---|---|---|
| `analyzed_design` | 本轮用于比对的输入事实 | 不等于实际成品检测记录 |
| `items` | 能力/规则逐项比对 | `info`不是通过，缺capability不能默认0 |
| `issues` | 规则问题级记录 | 一条可能代表多个位置，不用条数当器件数 |
| `problem_locations` | 对象/位置级记录，含finding_id | 坐标成员以ID归属，不用宽松字符串匹配 |
| `input_fingerprints` | 本轮文件/目录内容指纹 | 定位/导出前复验，不只比较修改时间 |
| `geometry_sources` | source_id→kind/path/frame/step | 防止不同文件的XY混绘 |
| `report_geometry_sources` | 与frame绑定的最终层WKB | 是完整同源图形，不是显示简化多边形 |
| `parameter_snapshot` | GUI全参数行显示投影 | 量测不是下一轮设计输入 |
| `geometry_coverage` | 规则实际数据覆盖/所需资料 | 没发现违规不意味着扫描完整 |
| `release_blockers` | 阻止放行的明确缺口 | 精简报告也必须保留 |
| `layer_measurements` | 各层量测、见证、预算和scope | 非连续骨架全局极值 |
| `connectivity` | 物理分量/逻辑端子/发现/完整性 | 无逻辑网表不能反推全部应连接对象 |
| `overall_run_id` | PCB+SMT同轮标识 | 两次不同分析不能随便合并DFM报告 |

位置典型字段：`item/field/layer/refdes/pin/other_refdes/other_pin/net/x_mm/y_mm/measured/capability/unit/source/source_id/coordinate_frame_id/witness_mm`。有XY但没有refdes时只能写“未获取器件号”；有refdes无XY时依然保留成员，只是不画位置图。`witness_layers`不同则不可画成同一XY面上的间距线。

## 16. 状态与测试设计实例

若新增“某类间距”检查，domain函数应返回有界结果而不是直接写Excel。例如下面只是合同示意，不是新增生产阈值：

```python
def compare_explicit_gap(actual_mm, required_mm, source):
    """仅比较已确认距离；本函数不负责推断几何或全板完整性。"""
    if actual_mm is None or required_mm is None or not source:
        return {"status": "review", "reason": "缺量测/阈值/依据"}
    # 0是有效距离，不能写 if not actual_mm。
    if actual_mm < required_mm:
        return {"status": "fail", "measured": actual_mm,
                "required": required_mm, "unit": "mm", "source": source}
    return {"status": "pass", "measured": actual_mm,
            "required": required_mm, "unit": "mm", "source": source}
```

生产实现还需类型/finite/非负校验、几何误差带、预算、对象身份与覆盖记录；不要将此示意函数直接替代既有扫描器。测试至少包括：actual=0、None、NaN、负数、bool、临界误差带、同层与跨层、缺source、规则变化、扫描取消，以及导出的值与原记录完全一致。

排查报告“少器件”时先对比`issue_locations(..., with_coordinates=False)`成员数，再核对表行数，最后核对有XY/轮廓的位置图数。三者口径不同：没有坐标的成员必须保留在表，不强行补图；图片预算也只能限制图，不能限制记录。

## 17. 单BRD原生导出与实板验收

`tools/check_brd_only.py --board <真实.brd> --out <独立输出目录> --timeout 1200`用于源码层显式实板验收，调用真实工具而非模拟生产者，前后复核BRD哈希。它只供开发测试，不作为正式EXE授权入口。正式程序同样先校验内嵌授权，不增加绕过授权参数。

已定位的`S-860-000862_FAB_BRD_Rev_A.brd`原生提取包含291个器件、14层铜叠构、730个引脚原点、10,924个逐层铜盘、1,842个孔、1,838个via、1,004条描画走线，不能把逐层铜盘数当器件数。首次实际导出23个Artwork films、7份钻孔、IPC356和IPC2581；NC Route未出文件不等于板上无槽孔；本机未找到brd2odb，ODB++未生成，禁止将其他文件改名当作ODB++。

本机Cadence 17.4的BOARD_THICKNESS有明确`63 mil`，另一板厚字段为空；已补读前者，换算1.6002mm（设计厚度，不等于成品实测）。OUTLINE与DESIGN_OUTLINE是完全相同轮廓，精确去重后可绘板框；不同轮廓仍不自动拼接。

第一次真实流程882.75秒结束并取得20个底图层、121项记录、1,949处位置，结论不通过。部分Gerber几何扫描触及180秒预算，ODB++缺工具，仍不可称为制造检查全部完成。之后针对大型FAB_DRAWING无制造角色仍被解析、交互预算及板厚/板尺寸投影作修订；每次实际验收范围和最终包信息以`output/brd_only_ui_20261202/delivery.json`及`real_final/acceptance.json`为准，不把早期源码实板执行说成最终EXE已对该板执行。

最终R2源码实板验收625.05秒完成：122项记录、1,950处位置、20个底图层，器件291个，原BRD哈希不变；23份Gerber、7份钻孔、IPC356A、IPC2581和毫米器件坐标生成。NC Route无输出、ODB++缺转换器、Gerber部分扫描仍触及180秒预算，结论不通过且不可放行。此处“完成”仅为用例正常结束返回结果，不代表全部制造算法/数据覆盖完成。

本轮完整回归983通过、17子测试通过、0失败/跳过；该用例集在最后板厚/板尺寸与预算修订前收集，最后修订另有171项专项通过。R2 EXE独立副本8类验收、28项Qt自检、ZIP空目录解压及100%/200%缩放因子模拟通过。328个冻结项目模块与当前源代码编译相同，客户BRD未嵌入EXE；尚未对最终EXE执行真实客户板分析（真实板是在对应源码Qt流程下验收）。

最终交付：`delivery/MPA_PCB_SMT_BRDOnly_Verified_R2_20261202/MPA_PCB_SMT_Workbench_R2.exe`；ZIP位于该目录旁。内嵌授权2026-12-02至2027-01-30。EXE SHA-256 `08306e9ddd98b9d20c70a0d226b5dee268387943cb80390bfa24a956aae4075f`，ZIP SHA-256 `c3ba6572e621df9c0c2e8878caa61722e5bd1d3fa5f20e64b4428eccc57debdc`。

器件坐标：`brd-auxiliary-*/component_coordinates_mm.txt`（带明确X_mm/Y_mm的CSV格式TXT，同时保留CSV副本）；电气网表：`ipc356/netlist.ipc`；制造交换网表/叠构/轮廓：`ipc2581/board.xml`；其源BRD和产物哈希见`auxiliary_manifest.json`。原始BRD没有保存更改，客户数据不打入EXE。真实工程图及导出目录可能含敏感数据，不应提交公共仓库。

## 18. PCB两条路径测试版

本轮先完成PCB，Qt界面仅开放“仅 PCB”，PCB+SMT/仅SMT执行选项禁用；SMT后端代码保留但不作为已验证交付能力。

### 路径一：只有BRD

导入`.brd` → 可选BOM → 执行。提取器件/叠构/孔盘/走线并核对当前BRD，调用原生工具尝试Gerber `.art`、NC、ODB++、IPC356及IPC2581，再执行板厂能力/制造几何检查。**导出后的坐标TXT和IPC网表还会读回参与逐器件/端子身份核对**，不是只生成文件不使用。原生同轮产物由BRD哈希绑定，不拿外部坐标猜网。

缺少brd2odb时ODB++阶段显示未取得，不能改名Gerber/XML生成假ODB++。本轮真实862板源码流程506.55秒结束、124项检查、1,950位置、20个图层；291器件坐标TXT和IPC网表已读回。仍有Gerber180秒预算、ODB转换器缺失等覆盖限制，结论不通过。实际结果见`output/pcb_two_routes_20261202/real_brd/`。

### 路径二：制造资料可不完整

1. 用“导入文件/目录”选ODB++ job/归档或Gerber；`.art`可多选，严格只读所选文件，不自动混入邻近版本。
2. 只有ODB++也可执行；ODB++＋BOM无需BRD。BOM比较所选step CMP器件/封装/料号/面别，报告叫“制造BOM核对”，**不写成BRD身份核实通过**。
3. “补充制造 / IPC / 坐标…”添加IPC-D-356、电气网表、TXT/CSV坐标、另一份Gerber/ODB++或IPC2581。最多8来源；新主来源使旧补充资料失效。
4. 多个制造底图分别检查，版图页下拉切换来源；问题/量测定位检查frame，不混画另一原点。外部坐标仅按器件号对照原始XY/明确属性，不能产生假封装轮廓。
5. IPC356按refdes+pin精确核对网络字段，保存完整独立网络源；一致只证明字段相同，不等于物理铜开短路已证明。
6. 输出`pcb-run-*/pcb_analysis.json`及用户选择的评审报告，包含制造BOM、坐标、IPC端子和资料清单页。目标不能位于输入job/films目录内。

TXT支持两类明确合同：`UUNITS = MILS/MM`的Allegro COMP_XY（`!`分隔）和带`REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT`列的CSV/TSV。无单位、非有限数、歧义重复列拒绝；缺旋转/面别保留缺口。未知完整性不能把未列对象判为必然不存在。

### ODB真实资料兼容与安全

真实710 ODB含Unix compress `.Z`成员，原先粗略最坏估计把常见文件误拒绝。现使用`bounded_lzw.decompress()`逐短语检查实际输出上限和取消，不取消128MiB单文件/512MiB总量限制；保留上游unlzw3/Mark Adler归属和许可。本地6个真实成员与上游解码字节逐一一致，坏码/超量仍拒绝。

ODB解析仅对支持的制造角色消耗图形预算，不将巨型装配/制图未知层当铜层解析；未知层保留清单/警告。扫描复用导入的同step图形，避免重复解码。对象扫描超预算保留缺口并继续独立逐层/资料检查，不能将没有结果当通过。真实大板可能仍受时间/内存预算约束，以对应验收JSON为准。

真实710 ODB＋其COMP_XY TXT在源码Qt中无需BRD/CAD执行，含14层量测、28显示层、1,560条TXT记录、1,569行逐位号核对，形成报告和JSON，结论需复核。该次用例总时间约1,229.5秒（含导入/报告），两项扫描180秒超时及逐层/网络候选预算明确保留。不能用“流程正常返回”宣称这些扫描已完整完成；最终EXE仅做合成路由/授权/GUI验收，未重跑真实大板。

本轮全量1,002通过、17子测试通过、0失败/跳过，是运行开始时收集的代码/用例集；后续ODB复用/报告/引脚字段修订另由206项专项覆盖，数量不重复叠加为全量。最终R2内333个项目模块与源代码编译相同，发行8类验收、34项Qt自检（含仅ODB、ODB＋BOM、坐标TXT、报告页）、ZIP空目录解压及100%/200%缩放模拟通过。

交付程序：`delivery/MPA_PCB_TwoRoutes_FinalTest_R2_20261202/MPA_PCB_TwoRoutes_FinalTest_R2.exe`，仅开放PCB测试，SMT代码未删除但执行禁用。旁边同名ZIP仅含EXE，内嵌授权2026-12-02至2027-01-30。EXE SHA-256 `2310cc36d0b765bddba266f16ff933931ac25e72e03fb13f6121c8ec96d01fb3`；ZIP SHA-256 `80cfadd9def23a28298460328faf785684655a69809b5f2420dd6825888ad270`。早期FinalTest因动态依赖unlzw3漏包未通过启动验收，最终R2明确打包该兼容依赖并复验；不要使用中间版本。

**当前最终测试选择：**R4在R3的“Gerber＋坐标TXT＋BOM、不含ODB++”组合之外，补充报告页固定第三方组件/许可清单，以及版图图层关闭后同步隐藏该层问题标记、行点击切换、隐藏状态保留和“全部图层”恢复。名单核对仍使用明确坐标表而非空BRD清单，完整性始终未确认；仅有Gerber且无坐标/ODB器件时不能凭铜图形恢复器件号，仍列缺口。R4程序位于`delivery/MPA_PCB_TwoRoutes_FinalTest_R4_20261202/`，发行哈希与验证证据见`output/pcb_two_routes_20261202/delivery.json`；R3/R2保留为历史中间包，不再推荐。

R4全量回归1,019通过、2跳过、17子测试通过、0失败（跳过均为旧Tk/Tcl初始化环境），163项专项覆盖报告内容/许可/图层与双路线；EXE 8类授权/GUI验收、36项Qt自检（含报告页许可与图层标记隐藏）、ZIP隔离解压及100%/200%模拟通过，334个冻结项目模块按结构化代码对象与当前源码全部相同。R4 EXE SHA-256 `a556e3238d7797297b6b4eb2c237c489e4dc073e1babff184cd4262e36b9c73f`；ZIP SHA-256 `ba1c63e7bc6a79054c6d2a5dd74a124b7a522a2afa37b89edfa7c6795821890a`。

R3的209项专项与R2的1,010项全量属于历史中间包，不与R4全量混算；R4跳过项只有Tcl初始化环境，不是业务用例失败。

**R6（当前最终测试选择）：**R6在R5“第三方许可移入显示→关于”的基础上，把导出对话框改为可批量复选的“报告内容 / 可选 Sheet / 低优先级单项”三个列表：支持一键打开全部、一键关闭全部、Shift+点击或 Shift+右击连续切换一段范围，右键菜单提供全选、全不选和反选。低优先级（低 / Info）默认仍不输出，但可在“低优先级单项”页只勾选需要保留的个别问题；未勾选的低优先级继续隐藏，勾选“低优先级问题点”则输出全部。筛选仍是展示层，不改变结论、严重度、覆盖率或放行判定；CSV/TXT/JSON 保持完整快照，内容选择和低优先级隐藏只作用于 Excel/HTML。R6程序位于`delivery/MPA_PCB_TwoRoutes_FinalTest_R6_20261202/`，发行哈希与验证证据见`output/pcb_two_routes_20261202/delivery.json`。

R6全量回归1,024通过、1跳过（旧Tk/Tcl环境）、17子测试通过、0失败；EXE 8类授权/GUI验收、39项Qt自检（新增报告复选列表批量/范围切换与低优先级白名单检查）、ZIP隔离解压及100%/200%模拟通过，336个冻结项目模块按结构化代码对象与当前源码全部相同。R6 EXE SHA-256 `215652e178215b917f24dca7fcabeb722bef2f96c2558476c33c19f731e4dda8`；ZIP SHA-256 `d5e3ce8ab8cf0f8da805207330eb552cb33cb65ca951a1649f4d5543e92b0c05`。

R5的1,021项全量与R4的1,019项全量属于历史中间包，不与R6全量混算。

**全覆盖扩展（当前工作区，未重建EXE）：**本轮只新增测试文件，不改动既有测试与源码。新增`tools/test_domain_units_extended.py`、`test_snapshot_geometry_extended.py`、`test_archives_extended.py`、`test_brd_physical_units.py`、`test_checklist_io_extended.py`、`test_pcb_reader_units.py`、`test_report_generator_units.py`、`test_aux_dialogs_units.py`、`test_application_units_extended.py`、`test_acceptance_diagnostics.py`、`test_dfm_locate_units.py`、`test_brd_analysis_demo.py`、`test_legacy_cli_units.py`、`test_checklist_diagnostics_units.py`、`test_ui_shell_units.py`、`test_pick_and_small_units.py`、`test_legacy_cli_extended.py`、`test_pcb_diagnostic_units.py`、`test_application_facades_units.py`、`test_rigid_cross_section_units.py`、`test_smt_extended_units.py`、`test_brd_catalog_units.py`、`test_extracta_objects_units.py`、`test_allegro_bridge_units.py`、`test_checklist_workflow_units.py`、`test_main_window_more_units.py`、`test_analyze_dialog_units.py`、`test_gerber_panel_units.py`、`test_manufacturing_dialog_units.py`、`test_dfm_dialog_units.py`、`test_small_edges_units.py`、`test_smt_sources_extended_units.py`、`test_smt_report_units.py`、`test_gerber_reader_units.py`、`test_normalized_manufacturing_units.py`、`test_isolated_units.py`、`test_report_priority_units.py`、`test_gerber_package_units.py`、`test_brd_mcad_units.py`、`test_brd_capability_reports_units.py`、`test_brd_assembly_units.py`、`test_brd_database_units.py`、`test_brd_manufacturing_units.py`、`test_brd_reader_units.py`、`test_brd_exports_units.py`、`test_smt_panel_units.py`、`test_net_locate_dialog_units.py`、`test_qt_workbench_units.py`、`test_dfm_dialog_handlers_units.py`。全部使用合成夹具/快照补测深层分支，`brd_mcad`、`brd_capability_reports`、`brd_assembly`、`brd_database`、`brd_manufacturing`、`brd_reader`、`brd_exports`、`smt_panel`、`smt_sources`、`extracta_objects`、`allegro_bridge`、`pcb_diagnostic`、`impedance_panel`等模块达到99%左右；`net_locate_dialog.py`98%、`qt_workbench.py`99%、`dfm_dialog.py`由80%提升。覆盖为多轮`coverage run --append --source=src`合并结果，`output/coverage_full.json`总计41,291条语句、覆盖38,235条、缺3,056条、92.6%（显示93%）。

本轮收集2,188项，按文件分三组串行执行：844通过+661通过+674通过=2,179通过、8跳过（旧Tk/Tcl初始化环境）、17子测试通过。单进程一次跑完2,188项时在`test_workbench_ui.py`附近出现原生访问冲突（0xC0000005，无pytest汇总），分组后同组用例均正常；分组中`test_audit_f01_f10.py::test_examples_cover_f01_through_f10`在组内因Tk资源失败，单独复测通过，属于既有Tk环境偶发，未改动该用例。以上为合成覆盖扩展，不代表真实客户板或SMT已验证；SMT仍执行禁用，BRD→ODB++仍缺`brd2odb.exe`。

### 给测试者的操作顺序

**EQ 0.0.3（当前修订）：**同一产品可混选BRD、Gerber、ODB++、BOM、坐标等资料；按内容识别、逐来源执行并统一比较所选PCB厂商能力，不平均百分比、不跨来源抵消缺口。详见[DELIVERY_0.0.3.md](DELIVERY_0.0.3.md)。只交付`EQ_PCB_DFM_0.0.3.exe`、不附ZIP，验收记录见`output/delivery_003_20261203/`。

**EQ 0.0.2（历史修订）：**Main仅保留指定14字段，问题集中到九列Issue summary，单项页提供具体内容、改进方向及往返链接；参考810 XLSM仅只读学习版式，不执行宏。详见[DELIVERY_0.0.2.md](DELIVERY_0.0.2.md)。只交付`EQ_PCB_DFM_0.0.2.exe`、不附ZIP，验收记录见`output/delivery_002_20261203/`。下述0.0.1与R7为历史功能记录，不是当前发行路径。

**EQ 0.0.1（当前修订）：**Gerber RAR/RAR5、安全限量解包、主输入目录自动作为输出目录、同类BOM集中Issue页、清晰Layout图片与往返超链接、深蓝白EQ紫色下划线图标，详见[DELIVERY_0.0.1.md](DELIVERY_0.0.1.md)。最终验收记录与当前包路径以`output/delivery_001_20261203/`为准。

**2026-12-03 R7修订：**报告产品名、孔壁实测/尺寸图片、BOM非贴装用途与BRD/ODB++独立核对、EQ图标和Excel排版见[DELIVERY_R7.md](DELIVERY_R7.md)。R6为历史包，新交付与真实资料证据位于`delivery/EQ_PCB_DFM_R7_Final2_20261203/`和`output/delivery_r7_20261203/`。不能沿用上文R6哈希或旧覆盖率作为R7源码验证结果。

| 你的资料 | 主来源入口 | 可选补充 | 结果口径 |
|---|---|---|---|
| 只有BRD | 导入文件→选`.brd` | BOM可不选 | 原生提取/导出可用资料再检查，缺工具明确说明 |
| 只有ODB++ | 导入归档或Job目录（自动识别matrix） | 全部可空 | PCB几何/属性/逐层/网络子集检查，不需BRD/CAD |
| ODB++＋BOM | 先ODB++，再导入BOM | IPC/坐标可空 | 制造BOM核对，不伪称BRD身份或SMT验证 |
| Gerber `.art`一套 | 导入文件多选，或导入整个目录/归档 | IPC356、坐标TXT、BOM或独立ODB++ | 所选底片分别分析，无位号来源不能猜器件 |
| Gerber＋TXT＋BOM | Gerber为主 | 补充坐标TXT、导入BOM | 用TXT器件表核对BOM，几何底图不混坐标 |
| ODB++＋Gerber＋IPC＋TXT＋BOM | 任选一个制造主来源 | 其余用补充资料及BOM按钮 | 每来源分别扫描、报告合并，底图下拉分开显示 |

所有组合先选择独立输出目录，再点击“执行分析”。结果橙色为本轮运行结束；看“结论”“检查缺口”“PCB补充资料核对”和对应BOM表后才导出报告。首次检查大板可能十几分钟以上，超预算位置保留未完成，不按等待动画判断已通过。
