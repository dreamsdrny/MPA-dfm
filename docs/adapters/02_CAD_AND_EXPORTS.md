# 02 · Cadence、SKILL 与原生制造导出

[返回入口](README.md) · [全部文件速查](07_FILE_INDEX.md)

## 1. 先分清五种不同能力

| 你要做的事 | 主要文件 | 是否需要 Cadence |
|---|---|---|
| 离线读 BRD 约束/归档信息 | `brd_reader.py` | 不调用 Cadence，但读取范围有限 |
| 原生提取器件、叠构、孔盘、走线 | `extracta.py`、`extracta_objects.py` | 需要 `extracta.exe` 及相应环境/许可 |
| 生成可在 PCB Editor 运行的提取脚本 | `allegro_skill.py` | 生成文本不需要；实际执行需要 |
| 原生生成 Gerber/NC/ODB/IPC 文件 | `manufacturing_export.py` 等 | 需要对应工具；ODB 转换器另装 |
| 在实际 PCB Editor 中缩放定位/查走线 | `allegro_bridge.py`、`allegro_trace.py` | 需要 PCB Editor |

**重要纠偏：**旧模块有“坐标不在 `.brd` 里”之类注释，应按“当前离线归档/快照读取方式拿不到可靠原生坐标”理解，不是说 BRD 设计数据库不存在坐标。`extracta` 和 PCB Editor 都是从该数据库读取。

## 2. `extracta.py`：不弹 Editor 的原生提取

关键入口：`extract_brd_data(brd_path, output_dir, editor_path="", timeout=90)`。

```text
确认源BRD SHA-256
  → discover_extracta() 找工具
  → 私有临时目录复制 board.brd，校验副本哈希
  → 写 views.txt，指定原生视图与字段
  → 调 extracta.exe
  → parse_components / parse_layers / parse_material_layers
  → 追加对象视图提取 → extracta_objects.parse_objects()
  → 验证源文件/副本未变化
  → 写 extraction.json、兼容CSV和日志
```

### 2.1 输出为什么既有 `components` 又有 `updates`？

| 字段 | 用途 |
|---|---|
| `components` | 原生器件记录，含真实放置原点、旋转、面别等 |
| `components_complete` | 本次器件清单是否完整，不能只看列表非空 |
| `stackup` | 明确铜层叠构及铜厚，缺失保持未知 |
| `updates` | 可交给应用层补充的参数，例如层数、叠构、板厚 |
| `objects` | 原生孔/焊盘/引脚/走线/板框等对象证据 |
| `source_brd_sha256` | 说明这份提取属于哪一个确切 BRD 版本 |
| `warnings`、`status` | 缺工具、部分输出、冲突等实际状态 |

`status="extracted"` 不等于 DFM 通过；有警告可能降为 `partial`，没工具是 `unavailable`。调用者必须看完整性和警告。

### 2.2 最值得读的校验

- `parse_view()`：必须有明确字段标识和单位，不从数值大小猜单位。
- 叠构铜层数要与 `BOARD_LAYERS` 一致；冲突时撤回自动铜厚/层数更新。
- `BOARD_THICKNESS` 与 `BOARD_BOARD_THICKNESS` 都存在时必须一致，不随便挑一个。
- 原生板厚是设计厚度，不是制造后实测厚度。
- 结束时源 BRD 和受控副本都不能变化。

## 3. `extracta_objects.py`：将原生视图变成内部对象

| 函数 | 作用 |
|---|---|
| `parse_objects(folder, unit, components, copper_layers=())` | 解读原生对象视图，形成内部几何/身份记录，未知记录保留缺口 |
| `pcb_geometry_options(payload, layer_count, aligned)` | 准备现有 PCB 几何检查使用的选项与对象资料 |
| `write_object_csvs(folder, payload)` | 写兼容读取器使用的对象 CSV |

阅读时区分**器件数、引脚原点数、逐层铜盘数、孔数**。同一引脚可在多个层有铜盘，不能把铜盘数量当器件数量。

`aligned` 不能对独立外部 Gerber 无依据地设为真；手工确认与原生同源资料的优先级也必须保留。

## 4. 原生制造导出：`manufacturing_export.py`

入口：

```python
export_brd_manufacturing(
    brd_path, out_dir, editor_path="", odb_exporter="", timeout=180,
    progress=None,
)
```

它协调四个阶段，每阶段使用受控 BRD 副本：

| 阶段 key | 工具/下层入口 | 主要产物 |
|---|---|---|
| `gerber` | `gerber_export.export_brd_gerbers()` | 原生 Artwork 底片及来源说明 |
| `drill` | `nctape.exe` | NC Drill、参数和日志 |
| `route` | `ncroute.exe` | NC Route（可能无输出，须说明） |
| `odb` | `brd2odb.exe` | ODB++ Job/归档，需独立安装的转换器 |

返回的 `manifest` 是**本轮导出台账**，不是规则检查结果：

```text
manifest
  brd / brd_sha256            源设计身份
  directory                  本轮独立 manufacturing-* 目录
  stages                     各工具的状态、文件、日志、原因
  artifacts                  实际产物及 SHA-256
  source_unchanged            原板是否未改变
  manifest_path              manufacturing_manifest.json
```

### 4.1 状态怎么读？

| 状态 | 含义 | 不能推出什么 |
|---|---|---|
| `exported` | 该阶段取得实际输出 | 不代表资料完整无误或整板通过 |
| `no_output` | 工具运行但未得到该类文件 | 不能证明板上没有槽孔 |
| `unavailable` | 缺工具/许可/输出无效等 | 不能生成空文件伪装完成 |
| `timeout` | 导出超时 | 不能使用旧轮次产物补齐 |
| `invalid` | 副本变化等身份问题 | 不能继续认为跨格式同源 |

### 4.2 为什么检查 NC 日志？

NC 坐标是整数/小数位和单位共同解释的。代码核验本次日志中的 `3.5`、`METRIC`、Enhanced Excellon 和零偏移；若解释合同不成立就拒绝猜坐标格式。

`native_drill_metadata(manifest, aligned=False)` 只给**本轮已知 nctape 产物**补充原生语义。不能把它当通用外部文件名猜孔工艺的函数。

`verify_export_manifest(manifest)` 在消费前重验源 BRD、阶段绑定与产物哈希，避免分析时混入旧板或被改过的文件。

## 5. Gerber 和 IPC 的独立导出模块

### `gerber_export.py`

- `gerber_files(folder)`：列举支持的 Gerber 文件。
- `export_brd_gerbers()`：调用原生工具批量导出并保留来源，原 BRD 不写回。

别把它和 [BRD 能力路径](05_BRD_CAPABILITIES_AND_COMPAT.md) 的 `brd_manufacturing.cap_artwork()` 混为一谈：后者可基于快照/已有证据生成受限沟通产物；当前原生路径由真正的 CAD 导出器产生。

### `native_ipc_export.py`

`export_native_ipc(board, output, editor_path="", timeout=180)` 使用受控副本调用 Cadence IPC 导出器，生成支持的 IPC 网表/交换资料和台账；缺工具不生成占位文件。

辅助资料整合在 `application/brd_auxiliary.py:export_brd_auxiliary()`：

```text
native_ipc_export → IPC356 / IPC2581
extracta原生components → 毫米器件坐标 CSV + 同内容 TXT
                      → auxiliary_manifest.json
```

**坐标 TXT 的写出在 Application，不在 `native_ipc_export.py`。**IPC2581 实际包含哪些制造层，必须看真实输出和解析覆盖，不能因为扩展名是 XML 就假定有完整铜层。

## 6. `allegro_skill.py`：生成脚本，而不是在 Python 里直接读原生对象

`write_bundle(out_dir)` 写出 SKILL `.il`、PCB Editor `.scr`、几何提取脚本和操作说明等，并返回各文件路径。

脚本运行后可产生：

| 文件 | 数据意义 |
|---|---|
| `evan_components.csv` | 器件原点、旋转、面别 |
| `evan_holes.csv` | 孔/过孔位置及可用属性 |
| `evan_pads.csv` | 引脚焊盘外框/尺寸等证据 |
| `evan_traces.csv` | 明确走线段、层、宽度、网络 |
| `evan_pick.log` | 步骤计数和错误信息 |

`*_UU` 是设计用户单位，文件首行 `UNITS` 声明单位，不要直接把所有数值当 mm，也不要将其误叫底层 DBU。

## 7. `allegro_bridge.py`：让实际 Editor 跳到问题处

核心类：`AllegroSession`。其任务是**只读打开实际 BRD 并更新视野**，不是修改/保存设计。

```text
discover_editor() 找工具
  → AllegroSession(...)
  → prepare() 写启动脚本与私有信箱路径
  → launch() 用 -readonly -s 启动 Editor
  → locate({x_mm, y_mm}, radius_mm)
      写 point.tmp → 原子替换 point.dat
  → SKILL 定时器读取数字信箱、缩放视图
  → point.ack 返回序号和状态
```

- `point_mm()` 检查 XY 为有限数值；`locate()` 也校验正数半径。
- 请求带递增序号，确认应答是否属于当前请求。
- 可选导出分支中，必须先完成导出再发 READY，不能让 GUI 读取半写文件。
- `arrange_editor()` 只排列本次启动的 Editor 和本工作台窗口。
- 关闭工作台不会据此关闭用户 CAD；不要通过全局进程名杀 CAD。

## 8. 查走线与阻抗插件

| 模块 | 入口 | 作用 |
|---|---|---|
| `allegro_trace.py` | `AllegroTraceSession`、`trace_number()` | 只读原生走线搜索，复用 Editor 会话边界 |
| `impedance_plugin.py` | `write_plugin()`、`prepare_load_script()`、`write_action()` | 生成可移动的原生高亮插件包和动作文件，校验所给层/线宽/间距等参数 |

这些不是通用电磁场求解器，不能把“高亮匹配的几何”当成实测阻抗已验证。

## 9. 按故障点阅读，别一次读完 SKILL 大字符串

| 现象 | 优先看哪里 |
|---|---|
| 找不到 extracta | `discover_extracta()`、`discover_editor()` 与工具目录 |
| 提取有器件但缺叠构 | `extract_brd_data()` 各分支警告、原始 `.out` |
| 有导出状态但 NC 不可用 | 阶段日志、格式合同、manifest 校验 |
| ODB 阶段缺失 | `discover_odb_exporter()`，确认真实 `brd2odb.exe` |
| CAD 不跳转 | `prepare/launch/locate/status`、信箱和 ack 序号 |
| 文件有坐标却不允许定位 | 来源/坐标系是否经应用层验证，而不仅是 XY 非空 |

下一篇：[03 · 配置与证据](03_CONFIGURATION_AND_EVIDENCE.md)。
