# 07 · adapters 全部 59 个 Python 文件速查

[返回入口](README.md)

> 整理日期：2026-12-02。只统计 `src/adapters/` 直接下的 `.py`，包含 `__init__.py`，不含 `__pycache__`。
> 下列分类是文档逻辑分组，不是已经存在的源码子文件夹。每个文件只列一次；主要入口不是全部函数清单。
> “输入→输出”是阅读提示，不表示所有函数共用同一套字典合同。

## A. 门面和包说明（5 个）

| 文件 | 主要入口 | 功能、输入→输出 | 阅读提醒 |
|---|---|---|---|
| [`__init__.py`](../../src/adapters/__init__.py) | 无 | 包职责说明 | 不会自动执行所有模块 |
| [`readers.py`](../../src/adapters/readers.py) | `read_brd_design/read_brd_import/read_input` | 路径/kind→对应读入结果 | 只汇总部分格式；轻量BRD关闭几何 |
| [`reports.py`](../../src/adapters/reports.py) | `export_workbench/export_brd/export_manufacturing` | 结果/项目→转交具体writer | 小转发入口，不是排版实现 |
| [`cad.py`](../../src/adapters/cad.py) | `AllegroSession`、`export_manufacturing` | CAD会话或BRD→底层工具调用 | 原生工具在实际使用时才需要 |
| [`analysis.py`](../../src/adapters/analysis.py) | 旧模块别名 | 映射到 `application.engines` | 无独立算法，顺导入跳转 |

## B. 文件输入、几何适配和网络台账（19 个）

详解：[01 输入解析](01_INPUTS.md)。

| 文件 | 主要入口 | 功能、输入→输出 | 阅读提醒 |
|---|---|---|---|
| [`brd_reader.py`](../../src/adapters/brd_reader.py) | `read_brd_objects/extract_brd_design` | BRD→归档对象、约束/设计事实和来源 | 离线约束不等于实际布线几何 |
| [`brd_components.py`](../../src/adapters/brd_components.py) | `brd_component_records` | BRD→位号/可得封装记录与警告 | 不等同原生完整器件清单 |
| [`design_snapshot.py`](../../src/adapters/design_snapshot.py) | `load_design_snapshot` | BRD嵌入归档→设计JSON或None | 有界读取；几何判定不在此 |
| [`brd_exports.py`](../../src/adapters/brd_exports.py) | `load_exports/parse_drc_report/parse_netlist` | Allegro已有导出→结构化证据 | 旧多能力路径，有发现/有限解析逻辑 |
| [`bom_reader.py`](../../src/adapters/bom_reader.py) | `read_bom/import_bom/export_bom` | BOM表格→标准位号行、质量信息；也可导出CSV | 读取不等于与设计匹配 |
| [`placement_reader.py`](../../src/adapters/placement_reader.py) | `read_placements` | 明确单位CSV→器件原点records | 通用合同，非当前补充TXT的全部入口 |
| [`pcb_supplements.py`](../../src/adapters/pcb_supplements.py) | `read_coordinates/read_ipc356` | 坐标TXT/CSV或IPC356→独立rows/台账 | 不按XY猜网或对齐 |
| [`gerber_reader.py`](../../src/adapters/gerber_reader.py) | `parse_gerber` | RS-274X→基础图元/中心线/孔径 | 不把基础图元当最终铜面 |
| [`gerber_input.py`](../../src/adapters/gerber_input.py) | `staged_gerbers/inspect_gerbers` | 文件/目录/归档→受控暂存/清单 | 暂存路径限上下文使用 |
| [`gerber_package.py`](../../src/adapters/gerber_package.py) | `parse_gerber_package` | Gerber包→最终层几何、X2器件记录 | 焊盘坐标不等于器件原点 |
| [`gerber_analysis.py`](../../src/adapters/gerber_analysis.py) | `read_film/analyze_gerbers/attach_gerber_result` | 底片→最终几何/制造扫描→PCB结果适配 | 有解析与扫描集成，不是纯规则文件 |
| [`odb_reader.py`](../../src/adapters/odb_reader.py) | `parse_odb` | ODB Job/归档+Step→层/器件/FID图元 | 多Step需选择，子集不代表全板覆盖 |
| [`ipc2581_reader.py`](../../src/adapters/ipc2581_reader.py) | `parse_ipc2581` | IPC B/C+Step→层/孔/端子/逻辑网络layout | XML安全限制，未知保持partial |
| [`ipc2581_geometry.py`](../../src/adapters/ipc2581_geometry.py) | `GeometryDecoder` | 受支持XML图元/字典→毫米几何与描画 | 不猜单位、变换和形状 |
| [`drill_reader.py`](../../src/adapters/drill_reader.py) | `drill_files/read_drill` | Excellon+明确元数据→孔/槽几何 | 孔工艺/镀覆/跨度未知不能猜 |
| [`drill_inputs.py`](../../src/adapters/drill_inputs.py) | `read_drills` | 目录+options→`(drills, errors)` | 单文件失败保留缺口 |
| [`hole_process_inputs.py`](../../src/adapters/hole_process_inputs.py) | `odb_process_inputs` | ODB layout+工艺属性→孔/铜/板框/选项 | 使用逐孔ID，不按最近FID猜身份 |
| [`normalized_manufacturing.py`](../../src/adapters/normalized_manufacturing.py) | `scan_normalized_layout` | 同源IPC/ODB layout→既有制造扫描bundle | 层角色/几何策略适配及扫描组合 |
| [`net_inventory.py`](../../src/adapters/net_inventory.py) | `inventory/native_inventory/gerber_inventory/odb_inventory` | 明确网络记录→统一网络台账 | 不从无属性铜面恢复真实网名 |

## C. CAD、原生导出与脚本（9 个）

详解：[02 CAD 与导出](02_CAD_AND_EXPORTS.md)。

| 文件 | 主要入口 | 功能、输入→输出 | 阅读提醒 |
|---|---|---|---|
| [`extracta.py`](../../src/adapters/extracta.py) | `extract_brd_data` | BRD→原生器件/叠构/设计更新/对象及日志 | 调extracta，不弹PCB Editor；哈希绑定 |
| [`extracta_objects.py`](../../src/adapters/extracta_objects.py) | `parse_objects/pcb_geometry_options/write_object_csvs` | 原生视图→对象几何/选项/兼容CSV | 器件/引脚/逐层铜盘数量不同 |
| [`manufacturing_export.py`](../../src/adapters/manufacturing_export.py) | `export_brd_manufacturing/verify_export_manifest` | BRD→原生Gerber/NC/ODB及manifest | 私有副本；缺工具不伪造；消费前复验 |
| [`gerber_export.py`](../../src/adapters/gerber_export.py) | `gerber_files/export_brd_gerbers` | 目录→文件清单；BRD→原生底片 | 和快照反推的cap_artwork不同 |
| [`native_ipc_export.py`](../../src/adapters/native_ipc_export.py) | `export_native_ipc` | BRD副本→IPC原生产物与台账 | 坐标TXT由应用辅助导出模块另写 |
| [`allegro_skill.py`](../../src/adapters/allegro_skill.py) | `write_bundle` | 输出目录→SKILL/启动脚本/说明 | 生成脚本不等于已运行提取 |
| [`allegro_bridge.py`](../../src/adapters/allegro_bridge.py) | `discover_editor/AllegroSession/arrange_editor` | BRD+可靠坐标→实际Editor只读视图定位 | 数字信箱/应答，不修改设计 |
| [`allegro_trace.py`](../../src/adapters/allegro_trace.py) | `AllegroTraceSession/trace_number` | 明确查询参数→原生只读走线搜索 | 复用实际Editor会话 |
| [`impedance_plugin.py`](../../src/adapters/impedance_plugin.py) | `write_plugin/prepare_load_script/write_action` | 参数/目录→高亮插件包和动作文件 | 不是三维场求解器或实测阻抗 |

## D. 配置与证据（7 个）

详解：[03 配置与证据](03_CONFIGURATION_AND_EVIDENCE.md)。

| 文件 | 主要入口 | 功能、输入→输出 | 阅读提醒 |
|---|---|---|---|
| [`configuration.py`](../../src/adapters/configuration.py) | `read_yaml/RuntimeConfig/load_runtime_config` | YAML→严格字典；运行配置→任务参数 | 拒重复键；非法现有文件不回退 |
| [`pcb_configuration.py`](../../src/adapters/pcb_configuration.py) | `load_capability/load_capability_db/capability_fingerprint` | 板厂/板型/等级→能力与来源信息 | 选档策略调用Domain |
| [`object_configuration.py`](../../src/adapters/object_configuration.py) | `object_rules` | 对象规则/覆盖→规则及双哈希五元组 | 不要误当单个dict |
| [`smt_configuration.py`](../../src/adapters/smt_configuration.py) | `load_smt_profile/verify_profile_sources` | SMT YAML→验证后文档及指纹 | 代码保留不代表当前UI开放执行 |
| [`smt_evidence.py`](../../src/adapters/smt_evidence.py) | `load_evidence/prepare_objects/evidence_fingerprints` | BRD绑定JSON/附件→已关联对象与缺口 | 坐标系、毫米、哈希和对齐需明确 |
| [`step_reader.py`](../../src/adapters/step_reader.py) | `parse_step` | STEP文本→schema/实体/产品/单位清单 | 不解算实体、高度或装配空间 |
| [`dfm_reference.py`](../../src/adapters/dfm_reference.py) | `read_dfm_reference` | 外部DFM工作簿→参考证据及原单位 | 不执行宏，不自动确认阈值档位 |

## E. 报告与图片（11 个）

详解：[04 报告与图片](04_REPORTS.md)。

| 文件 | 主要入口 | 功能、输入→输出 | 阅读提醒 |
|---|---|---|---|
| [`workbench_report.py`](../../src/adapters/workbench_report.py) | `export_report/build_combined_workbook/filter_report_priority` | PCB/SMT快照→单目标多格式报告 | 格式分流、快照复验、独占发布 |
| [`review_report.py`](../../src/adapters/review_report.py) | `review_entries/build_review_workbook` | 分析→简洁/详细评审Workbook | 全成员表不受图片预算裁切 |
| [`pcb_report.py`](../../src/adapters/pcb_report.py) | `build_dfm_workbook/generate_dfm_excel/generate_dfm_text` | PCB分析→工程工作簿/文本 | 不等于当前默认评审布局 |
| [`smt_report.py`](../../src/adapters/smt_report.py) | `append_smt_sheets/export_smt_report` | SMT结果→工作表或独立报告 | 不重新决定能力判定 |
| [`issue_pictures.py`](../../src/adapters/issue_pictures.py) | `IssuePictureContext/embed_picture/add_issue_summary` | 同源几何+问题成员→定位/细节图片及说明 | 无图保留原因，不补造设计 |
| [`geometry_raster.py`](../../src/adapters/geometry_raster.py) | `render_png/render_to_file` | 显示model→PNG与渲染统计 | 不碰GUI，不用简化图回做量测 |
| [`stackup_picture.py`](../../src/adapters/stackup_picture.py) | `render_stackup/render_stackup_png` | 明确叠构数据→图片流/文件 | 未知材料厚度不填默认值 |
| [`staged_workbooks.py`](../../src/adapters/staged_workbooks.py) | `prepare_workbooks` | 暂存工作簿→正式发布路径引用 | 修正Excel内产物路径，不做规则 |
| [`brd_report.py`](../../src/adapters/brd_report.py) | `write_excel/write_text/write_html/write_csv/write_json/write_all` | 多能力bundle→全量BRD报告 | 缺失资料/产物清单单独呈现 |
| [`coordination_report.py`](../../src/adapters/coordination_report.py) | `export_coordination/write_coordination_preview` | 制造/BOM项目→报告和可追溯预览 | 不猜缺失坐标 |
| [`store_report.py`](../../src/adapters/store_report.py) | `write_report` | 资料库检查bundle→XLSX/TXT/HTML/JSON | 消费结果，不重读BRD/BOM |

## F. Checklist 表格（3 个）

详解：[04 报告与图片](04_REPORTS.md)。

| 文件 | 主要入口 | 功能、输入→输出 | 阅读提醒 |
|---|---|---|---|
| [`checklist_reader.py`](../../src/adapters/checklist_reader.py) | `read_template/detect_layout/read_items` | Excel模板→结构/条目/识别警告 | 列名识别；规则判定主要在Domain |
| [`checklist_writer.py`](../../src/adapters/checklist_writer.py) | `fill_checklist/auto_fill_checklist` | 模板+事实/决定→填写后文件与统计 | 低层直接保存，正式流程走应用用例 |
| [`checklist_report.py`](../../src/adapters/checklist_report.py) | `write_excel_report/write_text_report/write_report` | 填写结果→明细/人工待办/覆盖说明 | 不是制造判定算法 |

## G. BRD 多能力适配器（5 个）

详解：[05 BRD 能力与兼容](05_BRD_CAPABILITIES_AND_COMPAT.md)。

| 文件 | 主要入口 | 功能、输入→输出 | 阅读提醒 |
|---|---|---|---|
| [`brd_manufacturing.py`](../../src/adapters/brd_manufacturing.py) | `cap_artwork/cap_nc_drill/cap_odbpp` 等 | Context→制造类局部Result和可得产物 | 快照产物不等于原生生产文件 |
| [`brd_capability_reports.py`](../../src/adapters/brd_capability_reports.py) | `cap_board_report/cap_net_report/cap_drc_report` 等 | Context→各类单项报告/缺口 | 与全bundle报告不同 |
| [`brd_assembly.py`](../../src/adapters/brd_assembly.py) | `cap_placement/cap_bom/cap_variant` 等 | Context→装配证据、清单和准备度 | 不编坐标/变体/替代料 |
| [`brd_mcad.py`](../../src/adapters/brd_mcad.py) | `cap_dxf/cap_idf/cap_idx/cap_step/cap_creo` | Context→二维DXF或三维导出准备度 | 准备度清单不是三维实体 |
| [`brd_database.py`](../../src/adapters/brd_database.py) | `cap_netlist/cap_parameters/cap_techfile` 等 | Context→数据库信息导出/差异和缺口 | 可读约束清单非原生techfile |

## 数量核对

```text
5 门面 + 19 输入/适配 + 9 CAD + 7 配置证据
       + 11 报告图片 + 3 Checklist + 5 BRD能力 = 59
```

**查用途看本表，追执行看调用者，学细节看对应分篇。**不需要为了理解一个功能读完全部文件。
