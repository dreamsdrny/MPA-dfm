# 04 · 报告、图片与 Checklist 输出

[返回入口](README.md) · [更完整的报告开发合同](../REPORT_DEVELOPMENT.md)

## 1. 先回答“我应该改哪个文件？”

| 需求 | 优先文件 |
|---|---|
| 导出前快照/来源检查、应用入口 | `src/application/reports.py` |
| 格式分流、同轮验证、防覆盖、最终发布 | `adapters/workbench_report.py` |
| 当前简洁/详细评审布局 | `adapters/review_report.py` |
| 工程审计 PCB 工作簿和 PCB 文本 | `adapters/pcb_report.py` |
| SMT 工作表 | `adapters/smt_report.py` |
| 实际位置图、全板定位图、图片失败原因 | `adapters/issue_pictures.py` |
| 报告内容、可选 Sheet、低优先级选择策略 | `domain/report_content.py`、`report_sheets.py`、`report_priority.py` |
| BRD 多能力 bundle 报告 | `adapters/brd_report.py` |
| 制造资料与 BOM 协同报告 | `adapters/coordination_report.py` |
| BRD/BOM 资料库配对报告 | `adapters/store_report.py` |
| Checklist 写回/填写报告 | `adapters/checklist_writer.py`、`checklist_report.py` |

**最常见误读：**当前 UI 默认简洁评审，不代表底层 `workbench_report.export_report()` 默认也选简洁；其未传布局时默认 `engineering`。调试时必须看实际 `board_meta`。

## 2. 当前工作台导出完整链路

```text
application.reports.export_report(kind, path, pcb, smt, board_meta)
  → 深拷贝请求，校验输入/BRD身份和输出目录
  → adapters.reports.export_workbench()
  → adapters.workbench_report.export_report()
     1. 校验 kind、格式、来源、同轮关系
     2. 拒绝覆盖源资料或已有目标
     3. 临时目录中写完整文件
     4. 末端再次核验来源
     5. publication.publish_files() 独占创建目标
```

应用代码建议调用 `application.reports.export_report()`，不要为了方便跳过用例层直接拿 `build_dfm_workbook().save()` 当正式导出。

`reports.py` 是小门面，真实格式逻辑在 `workbench_report.py`。二者与 Application 的同名 `export_report()` 不是同一职责。

## 3. `workbench_report.py` 怎样选择输出？

| 条件 | 路径 |
|---|---|
| `.csv` | `_write_csv()`，完整记录快照 |
| `.json` | 写报告 payload，含原分析快照 |
| `.xlsx/.html` + concise/detailed | `review_report.build_review_workbook()` |
| `.xlsx/.html` + engineering + PCB | `pcb_report.build_dfm_workbook()` |
| engineering + SMT/DFM | SMT 或合并工作簿 |
| `.html` | 从生成工作簿转换，图片内嵌 base64，无旁置图片目录 |
| `.txt` | 文本输出路径；PCB/DFM 叙述及快照不受低优先级展示筛选影响 |

导出返回发布后的输出路径列表。一次选择只写一个目标文件，不隐式附带 TXT/JSON，也不会自动覆盖旧报告。

合并 DFM 报告还校验 PCB/SMT 来源 BRD 和 `overall_run_id`。不能把两次不同分析随意拼成同轮整体结果。

## 4. 简洁与详细：结果一样，只改变图片密度

`review_report.py:build_review_workbook(kind, pcb=None, smt=None, board_meta=None)` 接收分析字典，返回内存中的 `openpyxl.Workbook`，自身不是完整的安全发布服务。

### 常见页

- `Main`：结论、来源、模式、筛选说明、范围限制。
- `Issue summary`：问题类别、描述、数量、优先级、器件、代表图及链接。
- `Issue1..N`：全部已选问题成员及坐标、量测、要求、来源。
- 按勾选和实际记录增加“检查范围与缺口”“制造BOM核对”“器件坐标核对”“IPC端子核对”“PCB资料清单”等。

| 模式 | 表格成员 | 图册 |
|---|---|---|
| `concise` 简洁 | 全部已选成员 | 每类选择一处代表位置双图 |
| `detailed` 详细 | 全部已选成员 | 尝试每位置双图，受图片预算限制 |
| `engineering` 工程审计 | 走 PCB/SMT 完整工程布局 | 另有工程页签/信息组织 |

当前评审总渲染预算为 200 张（约 100 个位置双图），缩略图复用局部图。预算不足只限制图片，**不能裁掉表格记录**。

### 低优先级选择不是重新计算

`filter_report_priority()`、`review_report.py` 配合 Domain 选择策略，处理整体隐藏和单项保留。

- XLSX/HTML 可以隐藏低/Info，或保留指定问题。
- 原判定、严重度统计、覆盖和放行条件不因隐藏而改成通过。
- CSV/TXT/JSON 保持完整数据口径。
- `member_ids/finding_id` 保证位置跟随所属问题筛选，不能靠模糊文字匹配。

## 5. `pcb_report.py`：工程版，不是当前所有报告的唯一实现

关键函数：

```text
build_dfm_workbook(analysis, board_meta=None, *, pictures=True, ...)
generate_dfm_excel(analysis, output_path, ...)
generate_dfm_text(analysis, output_path, ...)
```

它把分析项目、问题、位置、来源、能力和统计组织为工程工作簿。`exclude_sheets` 是允许排除的页签标题；不允许最后留下空工作簿。

文件头可能保留旧版 `Info` 布局描述。当前默认评审页应以 `review_report.py` 的实际输出为准，不要只读历史 docstring 就判断 UI 一定会生成某个 Sheet。

## 6. `issue_pictures.py`：画的是同源真实几何，不是 CAD 截屏

关键入口：`pcb_entries()`、`smt_entries()`、`IssuePictureContext`、`embed_picture()`、`add_issue_summary()`。

```text
问题成员
  → 确认 source_id / coordinate_frame_id
  → 获取对应 report_geometry_sources 或受支持原资料/原生对象
  → 校验有限 XY / 图层
  → render(mode="overview" 或 "detail")
  → 图像字节 + 说明，或 None + 明确失败原因
```

图片来源优先使用本轮保存的同源最终几何；必要时按对应 ODB/IPC/Gerber 来源读取。不同原点的坐标表/BOM 记录不能叠到另一来源铜图下面。

**禁止补造的东西：**最近器件号、未确认封装外形、虚构“改善后设计”、无依据的跨层距离线。

没图可能因为：

1. 没有可信 XY；
2. 问题来源和坐标系不匹配；
3. 没有同源最终层/对象轮廓；
4. 图层/图片预算不足；
5. 资料解析失败。

正确做法是保留成员和原因，而不是删掉整条问题。

## 7. 通用图片、叠构图片与暂存路径修正

| 文件 | 入口 | 作用 |
|---|---|---|
| `geometry_raster.py` | `render_png(model, ...)` | 把查看器模型渲染为 `(png_bytes, stats)`，显示简化/裁切有统计；不读取 GUI 控件 |
| `geometry_raster.py` | `render_to_file()` | 上述渲染的文件输出包装 |
| `stackup_picture.py` | `render_stackup()` | 根据明确叠构模型返回 PNG `BytesIO`，未知厚度不填默认值 |
| `stackup_picture.py` | `render_stackup_png()` | 保存叠构图 |
| `staged_workbooks.py` | `prepare_workbooks(staged, target)` | 发布前把工作簿内暂存产物引用改成正式输出引用 |

`geometry_raster` 面向显示模型，不应拿显示简化后的模型回流到制造量测。

## 8. BRD、协同和资料库：三种不同报告对象

| 模块 | 输入是什么 | 输出/用途 |
|---|---|---|
| `brd_report.py` | 多能力 `bundle` | Excel/TXT/HTML/CSV/JSON；总览、能力明细、缺失资料及产物清单 |
| `coordination_report.py` | 制造资料/BOM 协同 `project` | 关联报告、可追溯预览，不猜坐标 |
| `store_report.py` | 资料库检查 `bundle` | 配对、核对、差异、未配对报告；不重新解析 BRD/BOM |

相似的 `write_report()` 名字不代表输入合同相同。先看调用方传的是分析结果、资料项目还是库检查 bundle。

## 9. Checklist：识别模板、做决定、写结果分开

### `checklist_reader.py`

`read_template()` 读取工作簿，`detect_sheet()`、`detect_layout()` 识别页签/表头和列别名，`read_items()` 提取条目。

它不依赖固定列号：先识别，必要时旧模板回退并警告。虽然文件头带有部分“规则大脑”的历史说明，**实际条目判定主要在 `domain/checklist_rules.py` / `checklist_decisions.py`**。

### `checklist_writer.py`

`fill_checklist(template, facts, output_path, ..., decisions=None)`：

1. 使用传入 `decisions`；没有时调用 Domain `decide_items()`。
2. 加载模板，按识别列写 Check/签核/原因。
3. 已有 Check/签核值不直接覆盖，备注按逻辑追加。
4. 追加填写记录并另存工作簿。
5. 返回 `decisions/stats/filled` 等，供报告使用。

**边界提醒：**该低层 writer 自己直接 `.save(output_path)`，不能将工作台报告的“独占不覆盖”安全合同一概套给所有 writer。正式使用从 `application/checklist.py` 及 `checklist_workflow.py` 追调用链，输出选择新文件。

### `checklist_report.py`

`write_excel_report()`、`write_text_report()`、`write_report()` 输出填写明细、人工待办、模板识别/未覆盖规则说明；不是重新运行制造规则。

## 10. 修改报告前的最短检查顺序

```text
result 中有原始记录吗？
  → group_issues / review_entries 后成员还在吗？
  → 内容/低优先级筛选后还在吗？
  → Sheet表格行还在吗？
  → 最后才看图片和打印版式
```

不要把“没有图片”“汇总缩写了位号”“隐藏了低优先级”都当成“算法漏算”。先找丢失发生在哪一层。

下一篇：[05 · BRD 多能力与兼容层](05_BRD_CAPABILITIES_AND_COMPAT.md)。
