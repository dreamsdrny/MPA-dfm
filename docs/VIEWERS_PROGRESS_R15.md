# R15：总览查看器、执行点阵动画与图形显示重写

构建标识：`20261127-Overview-Viewers-Progress-R15`。

## 1. 项目总览新增内容

- 页面改为可滚动工作区：状态卡 → 本轮执行进度 → Gerber／ODB++ 图形查看器 → 资料路径与跳转按钮；小窗口不再切掉底部按钮。
- **Gerber 图形查看器**卡片：`导入 Gerber…`（文件／整套目录／压缩包）→ 后台读取 → 显示“N 层 · M 个问题标记 · 文件名”→ `查看图形`。
- **ODB++ 图形查看器**卡片：`step` 输入 + `导入 ODB++…`（Job 目录或归档）→ `查看图形`；多 step 未选择时明确报错，不自动混合。
- 顶部「导入资料」菜单同步增加 `导入 ODB++（查看器 + SMT 协同）…`；PCB 页仍保留原有 Gerber 配套导入。
- 查看器只读显示，不参与判定；状态栏写明“独立读取底片图形，仅用于查看；制程判定仍以分析结果为准”。ODB++ 未确认同版同原点时写“可查看，不得据此判位置”。

## 2. 执行点阵动画

`src/ui/progress_matrix.py`：方框内 18×5 点阵。

| 状态 | 画面 | 触发 |
|---|---|---|
| 未执行 | 全灰点、0/90 | 启动、输入变化、结果过期 |
| 执行中 | 绿点按**已完成阶段**累计，前沿几点脉冲 | 每个真实阶段回调 |
| 完成 | 全部绿点，动画停表 | 无缺口 |
| 有缺口 | 绿点=已跑完阶段，**黄点=未取得资料** | 装配覆盖存在 missing 或 geometry_coverage |
| 失败 | 红点=已尝试，灰点=未执行 | 分析异常 |

阶段来源是服务真实回调：PCB 的 `extracta / gerber / drill / route / odb / gerber_analysis / odb_analysis`，SMT 的 `smt_sources / smt_rules / smt_geometry / smt_assembly`（`analyze_smt_workflow(progress=…)`，后台线程只投递字符串到队列，不触碰 Tk）。**未知阶段名不推进动画**；没有可测进度时只脉冲、不自动爬升，动画文字同时显示“当前阶段 · 已完成 x/y 阶段 · n/90 点”，因此不会比真实工作更“像完成了”。

## 3. 图形显示重写（消除卡顿与残影）

旧路径把全部底片图形一次性塞进浏览器 SVG（`write_preview` 用 `geometry.svg(0.1)`），全屏放大时浏览器重排海量 path → 卡顿、拖影。新路径：

- `src/domain/geometry_view.py`：图形模型（外环+孔+线、边界、点数、简化公差、是否截断），纯数据可测。
- `src/adapters/geometry_raster.py`：PIL 位图渲染，视野裁剪、按角色配色、问题圈号、比例尺与 mm/px；一次产出一整张 PNG。
- `src/ui/geometry_viewer.py`：Tk 侧**只替换一张 PhotoImage**（绑定到本画布解释器），不做逐元素重绘；`<Configure>`/滚轮/拖动经 `_schedule` 合并，同一时刻只保留一个待渲染请求；后台线程渲染，结果按 `revision` 校验，**过期帧直接丢弃**（残影根因）；交互期间先出 1/3 分辨率预览，停手后补全分辨率；首次渲染发生在窗口映射前时会自动补一帧，避免留下小图；渲染失败清空画面并说明原因，不拿旧帧冒充当前视野。
- 支持：适应窗口、＋/－、滚轮以光标为锚、拖动平移、双击适应、图层显隐（点选）、问题列表点选定位、全屏（按钮或 F11 等效，Esc 退出）。
- 诚实标注：状态栏显示 `px · mm/px · 图层 · 问题` 与“显示已简化”，图形模型记录 `simplified_mm` 与 `truncated`；查看器不用于量测，判定仍走分析结果。
- 浏览器 HTML 预览仍保留给报告使用；`Gerber 预览`／`ODB++ 问题预览`按钮改为打开内置查看器（读取本轮判定实际使用的同一批底片）。

## 4. 修改文件

- `src/domain/geometry_view.py`、`src/adapters/geometry_raster.py`、`src/ui/geometry_viewer.py`、`src/application/geometry_view.py`：图形模型、位图渲染、查看器控件与服务入口。
- `src/ui/progress_matrix.py`：点阵动画。
- `src/ui/dfm_dialog.py`：总览布局、查看器入口与后台装载、动画与阶段接线、预览改走内置查看器、导入菜单。
- `src/application/smt_workflow.py`、`src/application/smt_analysis.py`、`src/ui/smt_panel.py`：SMT 阶段回调（`progress`）。
- `evan_dfm.py`、`tools/verify_release.py`：新增 `--check-viewer-ui` 打包自检并纳入交付验收。

## 5. 测试与验收

- 新增 `tools/test_geometry_viewer.py`（图形模型/视野数学/真实底片装载/坏文件拒绝/合并重绘/过期帧丢弃/渲染失败不冒充/图层显隐/问题定位/无图形不弹窗）、`tools/test_progress_matrix.py`（灰点起点、只按阶段累计、未知阶段不推进、阶段内比例、缺口黄点、失败红点、完成停表、复位、销毁取消定时器）。
- `tools/test_r14_workbench.py` 增加总览入口与动画说明文字断言、查看器读取真实底片并渲染断言；`tools/test_deployment_cli.py` 增加 `--check-viewer-ui` 断授权 + 真控件断言。
- 全套 596 passed + 该文件单跑 12 passed（本机 Tcl/Tk 资源缺 `ttk/progress.tcl` 时跳过，非产品缺陷），17 subtests；分层依赖与静态高影响检查通过。
- 打包 GUI 自检使用合成底片（`synthetic_data=true`、`native_board_tested=false`），不代表真实板已验收。
