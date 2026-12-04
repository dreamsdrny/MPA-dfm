# 01 · 输入解析：外部文件怎样变成内部数据

[返回入口](README.md) · [全部文件速查](07_FILE_INDEX.md)

## 1. 先分清解析输出的五种东西

| 数据 | 常见字段 | 代表什么 |
|---|---|---|
| 设计参数 | `design`、`sources`、`*_mm` | 设计事实或约束，可能不是几何实测 |
| 器件/BOM | `rows`、`component_records`、`refdes` | 位号、封装、料号、坐标等记录 |
| 制造图形 | `films`、`records`、`geometry_wkb` | 每层最终几何及原始图元记录 |
| 孔资料 | `holes`、`diameter_mm`、`plated` | 实际孔轮廓及明确的加工属性 |
| 完整性说明 | `warnings`、`status`、`complete` | 这次读到了多少、哪些语义还不支持 |

`geometry_wkb` 常为 Shapely 几何的 WKB 十六进制字符串，便于快照/跨进程传输；它不是屏幕像素，也不是客户原文件内容。需要时用 `shapely.from_wkb()` 还原。

## 2. BRD 离线读取：先看规则，不冒充实际布线

### 2.1 `brd_reader.py`

关键入口：

```text
read_brd_objects(path, raw=None)
extract_brd_design(path, raw=None, *, include_geometry=True)
field_sources(extracted)
```

**输入：**`.brd` 路径，或调用者已读取的原始 bytes。

**流程：**有界读 BRD → 找嵌入归档/XML → 解析物理/间距约束、层、网络、器件等 → 配合 `src/brd_raw.py` 补充可识别信息 → 保留来源、单位和警告。

**输出：**字典，包含 `ok`、`error`（失败时）、`physical_csets`、`spacing_csets`、层/器件信息、`sources`、`warnings` 等。

三个要点：

1. `MIN_LINE_WIDTH` 是设计设置的约束，不是“扫描最终铜得到的最窄线宽”。
2. `readers.read_brd_import()` 明确传 `include_geometry=False`，用于轻量导入；它仍解析基本事实，不代表完整制造分析。
3. 此模块区分约束单位和设计单位，并保留推断/冲突说明；不能拿约束换算系数直接做 CAD 坐标定位。

`to_design_params()` 是旧参数转换入口，其签名存在 `copper_um=35.0` 默认值。不要因为兼容 API 有默认值，就把未知铜厚宣称为真实 35μm；当前分析请求要保留未知值及来源。

### 2.2 `brd_components.py`

`brd_component_records(brd_path, raw=None)` 从离线 BRD 对象/封装证据中形成器件记录。它会保留来源不完整的警告。**不等于** `extracta` 的原生、哈希绑定完整器件清单，不能自动用于证明当前 BRD 全部器件已核实。

### 2.3 `design_snapshot.py`

`load_design_snapshot(path)` 从 BRD 嵌入归档读取设计 JSON 快照。找不到/内容不可解码通常返回 `None`；超过安全预算会报错。

它只负责读取。几何规整/标定在 `domain/design_geometry.py` 等模块。**预览快照可能缺语义或依赖标定，不等于完整原生制造数据库。**

### 2.4 `brd_exports.py`

读取用户已有的 Allegro 导出：`parse_allegro_report()`、`parse_drc_report()`、`parse_netlist()`、`parse_ipc356()`、`load_exports()`。

- 通用报告：识别标题、键值、定宽表格。
- DRC 报告：提取可识别字段，未完全解析的违规块保留摘要。
- 网表：处理支持的 NET/PIN 或简单文本格式。
- `load_exports()`：为 BRD 多能力上下文汇总导出证据，包含文件发现逻辑。

注意：这里的 `parse_ipc356()` 属于旧能力路径的有限读取，不能等同于当前补充资料用的 `pcb_supplements.read_ipc356()`。

## 3. BOM 与器件坐标：不是一类文件

### 3.1 `bom_reader.py`

最值得读的顺序：`read_bom()` → `_read_bom()` → 表头识别/逐行展开逻辑。

| 入口 | 作用 |
|---|---|
| `read_bom(path, strict=None)` | 返回行、表头、列映射、质量警告、统计等完整读取结果 |
| `import_bom(path, strict=None)` | 兼容接口，只取 `rows` |
| `export_bom(path, rows, spreadsheet_safe=True)` | 按合同导出 CSV，并做电子表格安全处理 |

支持 `.csv/.tsv/.txt/.xlsx/.xlsm`，不是传统二进制 `.xls`。Excel 读取缓存值、只读、禁外部链接保留，不执行宏，也不替 Excel 计算公式。

```text
原始表头 Part Reference / 位号 / Designator
  → 统一 refdes
原始 PCB Footprint / 封装
  → 统一 footprint
原始 IPN / 料号
  → 统一 part_number
```

返回合同包括：`contract/format/sheet/header_row/rows/warnings/columns/unmapped/stats/part_numbers`。

`strict=None` 时 CSV 默认严格、Excel 默认宽容；`strict="audit"` 是审计口径，会有界展开明确位号范围并保留数量/重复证据。**读取成功不等于 BOM 与当前设计相符**，比较在 Application/Domain 中完成。

### 3.2 `placement_reader.py` 与 `pcb_supplements.py` 的区别

| 文件/函数 | 面向什么输入 | 典型返回 | 关键差别 |
|---|---|---|---|
| `placement_reader.read_placements()` | 通用器件坐标 CSV 合同 | `status/records/warnings` | `x_mm/y_mm` 或每行 `x/y/unit`；要求明确 TOP/BOTTOM；缺 rotation 当前实现填 0 |
| `pcb_supplements.read_coordinates()` | 当前 PCB 补充 TXT/CSV/TSV | `kind/rows/warnings/complete/scope` | Allegro COMP_XY 或明确单位列；缺旋转/面别保留缺口，完整性保持 `False` |

别把两者的返回键 `records` 和 `rows` 混用。当前补充坐标问题应先跟 `application/pcb_materials.py`，不要只凭文件名去改旧入口。

`read_coordinates()` 接受两类主要合同：

```text
# 形式一：Allegro COMP_XY
UUNITS = MILS
R1!100!200!90!N!R_0603

# 形式二：明确毫米列的 CSV
REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT
R1,2.54,5.08,90,TOP,R_0603
```

以上是**解释格式的合成记录**，不是任何真实客户板。读到真实 XY 也只证明这张坐标表提供了这些值，不能自动证明与另一份 Gerber 原点/镜像/版本一致。

### 3.3 `pcb_supplements.read_ipc356()`

读取 IPC-D-356 电气测试网表，要求明确 `UNITS CUST 0/1` 和结束记录 `999`；由 gerbonara 解析测试记录并转换毫米，返回独立的 `rows` 与 `inventory`。

它用于按**位号+引脚**核对网络字段，不能按 XY 靠近给普通 Gerber 铜猜网络；端子字段一致也不等于已经证明物理铜没有开短路。

## 4. Gerber：基础图元、资料包、最终几何是不同入口

### 4.1 四个模块的分工

| 模块 | 入口 | 用途 |
|---|---|---|
| `gerber_reader.py` | `parse_gerber(path)` | 基础 RS-274X 适配，保留中心线/闪光/孔径；不当成完整布尔运算后的铜面 |
| `gerber_input.py` | `staged_gerbers(source)`、`inspect_gerbers(folder)` | 将单文件/目录/归档安全准备为可读资料，暂存目录仅在上下文中有效 |
| `gerber_package.py` | `parse_gerber_package(path)` | 读取多层最终几何及明确 X2 器件属性，用于资料导入/协同 |
| `gerber_analysis.py` | `read_film()`、`analyze_gerbers()`、`attach_gerber_result()` | 还原最终几何、适配制造扫描、把结果并入 PCB 分析 |

### 4.2 为什么必须处理极性？

```text
dark/positive 图元 → 加铜
clear/negative 图元 → 扣铜
按顺序执行 → 最终制造铜
```

若只把所有正图元堆在一起，会把已经被 clear 删除的铜/网络重新算出来。`read_film()` 保留原始对象与最终几何；后续归属计算使用 Domain 的 `surviving_features()`。

`parse_gerber_package()` 只使用明确的 X2 `.C/.P` 等身份属性；焊盘 Flash 坐标是**引脚焊盘位置**，不是器件放置原点。代码明确不平均焊盘坐标“生成器件中心”。

`analyze_gerbers()` 不仅“读文件”，还连接能力配置、扫描与覆盖记录。想看纯距离计算，要继续追到 `domain/layout_geometry.py`、`domain/layout_checks.py`。

## 5. ODB++：Job/Step 组织和 feature 解码分开看

入口：`odb_reader.parse_odb(path, step=None, object_checks_only=False)`。

```text
InputContainer 安全打开 Job/归档
  → matrix：层定义与 Step
  → 选定一个 Step；多 Step 返回 needs_step
  → eda/data：封装、网络和 FID 索引
  → components：CMP器件 / PRP属性 / TOP引脚记录
  → design_inputs/odb_features.py：解码各层 features
  → 返回 films + component_records + profile + warnings
```

主要输出：`selected_step`、`layer_definitions`、`films`、`component_records`、`component_complete`、`net_names`、`eda_links_available`、`geometry_complete` 等。

- `TOP` 在 components 文件中是命令记录，不能一律理解成板的顶面；面别来自层/记录上下文。
- FID 通过源索引连接图元和逻辑对象，不通过“最近焊盘”猜配。
- 缺 `components`、非法命令、未知符号都应保留缺口。
- `object_checks_only=True` 是明确的外层对象范围，不是全层解析加速后还能声称全板覆盖。
- Step-repeat 未完整展开，不能把子板清单冒充完整拼板清单。
- 当前实现保留 `geometry_complete=False` 和子集警告，成功返回也不代表完整商业 CAM。

归档读取与 `.Z` 解码由 Infrastructure 处理，不要在 reader 中另写无预算 `extractall()`。

## 6. IPC-2581：语义组织与几何解码两层

| 模块 | 作用 |
|---|---|
| `ipc2581_reader.py:parse_ipc2581(path, step=None)` | 验证 B/C 文档、单位、Step、层序、逻辑端子、孔/槽，并组织返回 layout |
| `ipc2581_geometry.py:GeometryDecoder` | 解码受支持图元、字典、坐标变换、描画和中心线 |

`parse_ipc2581()` 的公开入口调用隔离执行，主要内容在 `_parse_ipc2581()`。

返回通常包含 `format/status/films/profile/stackup/logical_nets/terminals/holes/components/warnings`。有多 Step 时先返回 `needs_step`，调用者选完再解析。

几个特别重要的不变量：

1. XML 使用 `defusedxml` 禁止 DTD/实体/外部访问，并限制文件、节点、深度和图元预算。
2. Layer 清单顺序不自动等于可信完整铜层 Z 顺序，需明确 Stackup。
3. `SlotCavity` 是槽轮廓，槽宽不自动等于加工刀具直径。
4. PadStack 声明有孔但缺真实 Hole/跨度时，不能从焊盘中心补造镀孔。
5. 未支持语义要保留 `partial`/警告；`geometry_complete` 不自动变成 `True`。

## 7. 钻孔与孔工艺：几何和工艺意图分开

| 模块 | 作用 |
|---|---|
| `drill_reader.py:drill_files()` | 发现支持的 Excellon/NC 文件 |
| `drill_reader.py:read_drill(path, metadata=None)` | 读孔/铣槽真实轮廓，校验明确镀覆、跨度、工艺、格式和逐孔属性 |
| `drill_inputs.py:read_drills(folder, options)` | 批量读取并返回 `(drills, errors)`；单文件失败也要列缺口 |
| `hole_process_inputs.py:odb_process_inputs()` | 将 ODB 孔和显式工艺元数据准备成孔检查输入 |

`read_drill()` 返回 `holes` 中有 `geometry`、`diameter_mm`、`plated`、`start_layer/end_layer`、`process`、`alignment_confirmed`、`net` 等。

不知道 `plated` 就保留未知；不能因为孔小就判激光、因为贯穿图形就猜通孔。独立文件的 `alignment_confirmed` 也不代表自动与 BRD 对齐。

## 8. 两个连接模块：不是新的文件格式

### `normalized_manufacturing.py`

`scan_normalized_layout(layout, design, capability, options=None)` 将**已经解析好的同一来源** IPC/ODB layout 转换成既有制造扫描需要的结构，然后调用 Domain 扫描。

它负责层角色转换、WKB 还原、孔/焊盘/走线策略适配，也有部分补充距离扫描逻辑；因此不是“纯 reader”。这是当前代码事实，不要误以为所有计算都已经完全迁到 Domain。

### `net_inventory.py`

`inventory()`、`native_inventory()`、`gerber_inventory()`、`odb_inventory()` 把不同来源的**明确网络身份**组织成可显示/定位的统一台账。不从没有网名的铜形状反推真实网名。

## 9. 本篇最短阅读顺序

只挑一条：

- **BOM：**`read_bom()` → `_read_bom()` → `_extract_rows()` → 返回 `warnings/stats`。
- **ODB：**`parse_odb()` → `_parse_odb()` → `parse_features()` → 返回 `films/component_records`。
- **IPC：**`parse_ipc2581()` → `_parse_ipc2581()` → `GeometryDecoder`。
- **BRD：**`read_brd_import()` → `extract_brd_design()`；需要真实坐标再读 [Cadence 教程](02_CAD_AND_EXPORTS.md)。

下一篇：[02 · Cadence 与原生导出](02_CAD_AND_EXPORTS.md)。
