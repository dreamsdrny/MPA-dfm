# 程序、函数和职责索引

本表对应当前实现，不是未来架构。以`路径:符号`查代码，`def`后的docstring是函数合同；用IDE“查找引用”追调用，不按相似名称猜同一功能。

## 入口和界面

| 路径:符号 | 功能与输入/输出 | 注释与修改注意 |
|---|---|---|
| `mpa_dfm.py:main` | 默认工作台路由 | 保留兼容诊断，不取消授权 |
| `mpa_dfm_qt.py:main` | 参数→启动校验→Qt主窗/诊断 | `freeze_support()`为冻结子进程服务 |
| `src/bootstrap.py:prepare_startup` | 返回StartupContext：部署/规则/资源/依赖 | 不成功不得建业务窗 |
| `src/ui/qt_workbench.py:QtWorkbench.load_source` | BRD/制造资料后台导入 | source_generation隔离旧回调 |
| `QtWorkbench.configure_brd` | 可选工具路径对话框 | 确认后生效，取消不变，不能自动分析 |
| `QtWorkbench.browse_output` | 选择分析输出文件夹 | 任务运行/退出/授权不可用时不改变快照目录 |
| `QtWorkbench.run_analysis` | 捕获输入、BOM、叠构/规则并提交执行 | revision变化拒收；measurements不回灌 |
| `QtWorkbench.accept_payload` | 结果投影至表格/叠构/图形/结论 | PCB＋SMT用共用综合结论 |
| `QtWorkbench.invalidate` | 清除当前有效结果与关联网络窗 | 不是删除原始输入 |
| `QtWorkbench.export_report` | 先固定快照→布局/报告内容/Sheet/格式选择→后台导出 | 模态窗口后复验授权/关闭状态；默认仅汇总/问题明细/IPC，低优先级需勾选 |
| `NetworkDialog._start_latest_view` | 单构图任务＋最后选择 | 不把前一网络结果当当前 |
| `src/ui/qt_tasks.py:QtTasks.submit/_receive` | 有界工作线程、UI回调、取消/到期拒收 | Worker不能操作QWidget |
| `src/ui/qt_progress.py:AnalysisIndicator` | 灰框、绿色旋转、橙色结束动画 | 不是制造判定或实际百分比 |
| `src/ui/qt_models.py:RecordModel` | QAbstractTableModel字典行 | 未获取与0分开显示 |
| `src/ui/qt_tables.py:RecordProxy/TablePanel` | 数值排序、关键词/状态筛选、完整行详情 | 显示操作不改原始结论 |
| `src/ui/qt_viewer.py:BoardView.set_model` | 新来源原子替换场景 | zoom不能调用重建 |
| `BoardView.zoom/fit/focus_point` | 中心/鼠标锚点缩放、适应与坐标见证 | 毫米Y映射屏幕负Y，不能混原点 |
| `src/ui/qt_stackup.py:StackupView` | 绘制共用Rigid/Flex剖面 | 不补造未知材料/厚度 |

## 应用协调

| 路径:符号 | 功能 | 数据/异常边界 |
|---|---|---|
| `application/qt_workbench.py:import_source` | BRD轻读或deep source读取 | 不执行完整分析 |
| `application/pcb_materials.py:import_supplement/import_gerber_set` | 明确选择IPC/坐标/制造文件，支持多.art暂存 | 捕获原文件和暂存副本哈希，不发现相邻文件 |
| `attach_materials` | 两条PCB流程共用补充核对、独立底图、结果快照 | ODB/BOM不冒充当前BRD身份；TXT/IPC逐身份核对 |
| `adapters/pcb_supplements.py:read_coordinates/read_ipc356` | 明确单位TXT/CSV/IPC356有界读取 | 无单位/非法数字拒绝，器件号/端子不按邻近猜测 |
| `domain/pcb_materials.py:compare_components/compare_terminal_nets` | 名单/属性和端子网络差异 | 保留重复原始记录；外部差异是复核，不断言谁正确 |
| `analyze_source` | BRD/独立制造分析分支、BOM和深度结果合并 | 首尾verify_sources，保留同轮主结果 |
| `network_view_model` | 真实图元/明确中心线转可视模型 | 缺轮廓只能标示意，循环检查取消 |
| `application/board_inputs.py:prepare_deferred_geometry` | Run后补充重解析BRD | 当前BRD哈希必须等于导入快照 |
| `application/brd_pipeline.py:run_brd_pipeline` | 七阶段BRD总流程、可选SMT、run_id | 供应商缺数据不伪装完成 |
| `application/brd_auxiliary.py:export_brd_auxiliary` | 本轮BRD的IPC与毫米器件坐标导出 | 保留BRD哈希、产物指纹和缺工具原因 |
| `adapters/native_ipc_export.py:export_native_ipc` | 调用ipc356_out/ipc2581_out原生命令 | 受控副本、验证非空/结束记录/XML、不执行shell字符串 |
| `application/ipc_net_inventory.py:attach_ipc_net_inventory` | IPC356作为独立网络坐标来源 | 不与Gerber猜网、不证明全网DRC |
| `application/native_board_view.py:native_board_model` | 制造底图不可用时显示真实原生对象 | 明确中心线/占位边界不是完整铜 |
| `application/pcb_workflow.py:run_pcb_analysis` | 设计→BOM→制造→覆盖→结论 | 手工确认和原生数据优先级明确 |
| `verify_analysis_sources` | 报告/定位前核对所有来源 | 变化抛ValueError，不显示过期结果 |
| `application/brd_extraction.py:enrich_design` | 原生对象/叠构更新设计 | design_stackup不是成品实测 |
| `application/deep_manufacturing.py:DeepRequest` | 冻结请求对象 | 内部映射仍需深拷贝 |
| `import_deep_source/analyze_deep_source` | 独立三格式导入/归一化扫描/网络 | partial永不全板放行 |
| `application/smt_bom.py:inspect_bom/compare_bom` | BOM审计读取、绑定当前BRD比较 | 重复位号/数量缺陷保留为发现 |
| `application/qt_settings.py:read_options` | 有界JSON、重复键/非有限数拒绝 | 工艺不能换来源身份 |
| `parse_smt_overrides/run_smt_only` | 实测合同解析、SMT-only原生提取 | scope分离，哈希校验 |
| `application/overall_analysis.py:compute_smt_snapshot/combined_summary` | SMT快照与综合结论入口 | fail不能被平均覆盖 |
| `application/parameter_snapshot.py:build_parameter_snapshot` | 所有参数行都有值或原因 | 显示投影不是下一轮输入 |
| `application/reports.py:export_report` | UI中立导出入口 | 只验证当前选择PCB/SMT/DFM |

## 格式适配与规则

| 路径:符号 | 功能与重要注释 |
|---|---|
| `adapters/ipc2581_reader.py:parse_ipc2581/_parse_ipc2581` | 有界隔离XML解析，逻辑网/孔跨度/层序清单；未知语义partial |
| `adapters/ipc2581_geometry.py:GeometryDecoder.decode/strokes/centerlines` | 图元/变换、明确描画宽、中心线；中心线不是填充铜骨架 |
| `adapters/odb_reader.py:parse_odb` | ODB matrix/EDA/features子集，明确Step |
| `adapters/gerber_analysis.py:read_film/attach_gerber_result` | 真实Gerber最终铜、极性/属性和结果合并 |
| `adapters/normalized_manufacturing.py:scan_normalized_layout` | IPC/ODB转既有孔/阻焊/丝印等扫描合同 |
| `adapters/extracta.py:discover_extracta/extract_brd_data` | 发现已安装工具、后台原生提取，单位/字段必须明确 |
| `adapters/manufacturing_export.py:export_brd_manufacturing/verify_export_manifest` | 同源副本导出和产物清单复验 |
| `domain/feature_ownership.py:surviving_features` | 后续clear扣除身份，禁止旧网复活 |
| `domain/layer_measurements.py:measure_layer_width` | 声明宽/相向截面/侵蚀分裂局部见证，非全骨架证明 |
| `measure_layer_spacing` | 独立最终铜分量最短间距，非全异网DRC |
| `domain/net_connectivity.py:check_connectivity` | 铜分量＋明确镀孔Z边＋逻辑端子/局部net-tie |
| `domain/pcb_geometry.py:supplemental_checks` | 孔径、NPTH、明确逐焊盘制造补充检查 |
| `domain/pcb_design_checks.py:scan_design_rule_checks` | 内部设计基线9类现场问题；缺数据记覆盖缺口，显式覆盖才fail |
| `adapters/design_configuration.py:design_rules` | 载入pcb_design_rules.yaml＋指纹/防中途变化，镜像object_rules |
| `domain/pcb_issues.py:group_issues/issue_locations` | 可追溯问题归并、精确成员匹配；不同阈值/来源不混 |
| `domain/combined_verdict.py:combined_verdict` | 综合报告/UI共用判定，任一明确失败优先 |
| `domain/stackup_visual.py:build_visual` | Rigid/Flex剖面模型，共用于界面/报告 |

## 报告和安全基础设施

| 路径:符号 | 功能 | 关键注释 |
|---|---|---|
| `adapters/review_report.py:review_entries` | PCB/SMT分组并保留所有成员 | 无位号不猜，未代表补充发现不遗漏 |
| `build_review_workbook` | Main/summary/IPC/可选缺口/IssueN简洁或详细报告 | 默认仅汇总+问题明细+IPC；Info不写；低优先级需勾选 |
| `domain/report_content.py:normalize_content/describe_content` | 报告内容勾选规范化与说明 | 展示层筛选，不改判定/严重度/覆盖率 |
| `adapters/issue_pictures.py:IssuePictureContext._layers/render` | 严格同源图层、全板/局部自适应重绘 | 非CAD截图，不从附件复制客户图 |
| `adapters/pcb_report.py:build_dfm_workbook` | 原完整工程PCB工作簿 | 兼容Sheet/报告内容选择；Info始终不写 |
| `adapters/workbench_report.py:export_report` | 验证→选择布局→单文件暂存→发布 | 不覆盖输入/旧文件 |
| `ui/qt_viewer.py:BoardWidget.set_model/_layer_mode` | 图层行/复选框/全部图层切换 | 几何与同层问题标记同步隐藏；隐藏状态按图层名保留 |
| `ui/qt_workbench.py:notices_action/_notices_text/show_notices` | 菜单“显示 → 关于 → 第三方许可…”按需打开全文 | 不占报告页；有界读取随包清单，读取失败显式提示 |
| `_write_document_from_workbook` | HTML内嵌图片和表格/链接 | 图片跟随锚点单元格，不散放页尾 |
| `src/excel_layout.py:format_workbook` | 通用工程格式＋评审固定布局 | 评审图块宽/高不被自动缩列破坏 |
| `infrastructure/snapshots.py:capture_sources/verify_sources` | 路径内容SHA-256快照 | 目录同样有指纹，文件改动拒绝 |
| `infrastructure/cancellation.py:CancellationToken/task_scope/checkpoint` | 线程局部取消/授权过期 | TaskCancelled继承BaseException以穿透普通恢复 |
| `infrastructure/isolated.py:isolated_call` | 有界子进程解析；Qt源码/冻结均可启用 | 防止单次GEOS停顿阻塞任务退出 |
| `infrastructure/publication.py:publish_files` | 独占发布与本轮回滚 | 不删竞争写入者文件 |
| `infrastructure/archives.py:InputContainer` | 有界只读ZIP/TAR/目录 | 不extractall，不接受路径穿越/链接 |
| `infrastructure/bounded_lzw.py:decompress` | 有输出上限/取消的Unix compress解码 | 改编上游流程，保留许可，绝不无界解压 |
| `infrastructure/embedded_release.py:read_embedded_release/append_embedded_release` | EXE尾部签名信封、前缀哈希 | 私钥不能入EXE，不自哈希循环 |
| `tools/inspect_valor_reports.py:inspect` | 只读XLSM表/图片锚点结构 | 不执行VBA，读前后哈希相同 |

表中相对路径位于`src/`，除明确列出的顶层/`tools/`外。新函数必须附合同注释和边界测试；查完整符号可运行`python -m pydoc <module>`，但业务模块导入应避免GUI副作用。
