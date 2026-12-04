# 03 · 配置读取、能力选择与可信证据

[返回入口](README.md) · [全部文件速查](07_FILE_INDEX.md)

## 1. 配置与量测不能混为一谈

```text
能力YAML：要求最小间距多少？        → required / capability
BRD/制造资料：实际或设计值多少？   → actual / measured / design
Domain：在明确范围内比较两者       → status / reason / coverage
```

把“板厂能做到 0.1mm”写成“这块板实际间距 0.1mm”，会造成错误通过。适配器的工作是读取和验证配置，不替缺失量测填值。

## 2. `configuration.py`：所有 YAML 读取的基础边界

### `read_yaml(path, limit=1024*1024)`

作用：有界读取 UTF-8 YAML，使用 `SafeLoader`，拒绝重复键，要求顶层是对象。

为什么拒绝重复键？普通加载器可能对相同键“后值覆盖前值”，工程规则会因此无声变化。例如两个 `min_spacing` 不能偷偷只取后一个。

### `RuntimeConfig` 与 `load_runtime_config(resources)`

读取 `config/internal/application.yaml`，只处理运行任务参数：

```yaml
schema_version: 1
tasks:
  max_workers: 4
  max_pending: 16
```

以上是与类默认值一致的运行配置示意，不是 PCB 能力配置。`max_workers` 只允许 1..32，`max_pending` 只允许 1..1024；布尔值不能作为整数混入。

旧部署缺少此文件时兼容使用默认值；**文件已存在但非法不能静默回退**。启动授权和签名清单校验在 `src/bootstrap.py:prepare_startup()` 先行完成，不能只调用这个加载器就宣称已完成正式部署授权。

## 3. `pcb_configuration.py`：找到规则文件，再交给 Domain 选档

| 入口 | 作用 |
|---|---|
| `configuration_root()` | 找到源码/冻结包中的 `config` 根目录 |
| `load_capability_db(factory)` | 读指定板厂的完整能力库 |
| `load_capability(board_type, level, factory)` | 读取后调用 Domain 的 `select_capability()` 选择档位 |
| `capability_fingerprint(factory)` | 规则文件内容指纹，必要时先做签名完整性验证 |
| `rule_metadata(factory, board_type, level, digest)` | 整理规则来源、修订号、板型和等级标签 |
| `list_board_types/list_levels/level_label` | 给应用层提供有效选项和显示标签 |

链路：

```text
供应商YAML
  → pcb_configuration 负责 I/O / 完整性 / 来源
  → domain.pcb_rules.select_capability() 负责选档规则
  → domain.pcb_rules.analyze_design() 负责数值比较
```

兼容入口 `src/dfm_engine.py:analyze_design()` 把它们组合起来，并在分析前后核对能力库指纹。**不要只修改报告中显示的阈值来改变判定，规则来源与实际比较都要一致。**

## 4. `object_configuration.py`：对象规则与显式覆盖

`object_rules(overrides=None)` 读取 `config/internal/pcb/pcb_object_rules.yaml`，交给 `domain.pcb_objects.validate_object_rules()` 验证基础规则和显式覆盖。

它返回 **五元组**，不是单个规则字典：

```python
rules, path, explicit, file_sha256, effective_sha256 = object_rules(overrides)
```

| 成员 | 含义 |
|---|---|
| `rules` | 最终生效规则 |
| `path` | 规则文件路径 |
| `explicit` | 验证器返回的显式覆盖标记 |
| `file_sha256` | 原规则文件内容哈希 |
| `effective_sha256` | 最终规则序列化后的哈希，覆盖变化也能识别 |

这解释了为什么某些分析器会保存/比较整个 `object_bundle`，而不是只存路径。新代码先解包，别误将五元组直接传给只接收规则字典的函数。

## 5. `smt_configuration.py`：读取之后再做业务校验

```text
load_smt_profile(path)
  → 捕获内容快照
  → read_yaml()（4MiB上限）
  → domain.smt_rules.validate_profile()
  → 复验来源
  → 返回带 path / sha256 的配置文档
```

`verify_profile_document()`、`verify_profile_sources()` 用于之后复核配置版本。读取规则成功，不代表 SMT 在当前发行界面已开放执行；当前 PCB 测试版保留了这些后端能力。

## 6. `smt_evidence.py`：几何证据先绑定当前 BRD

### 6.1 `load_evidence(path, brd_path)`

此函数读对象 JSON，不是随意接受一份坐标列表。关键条件：

- `schema_version == 1`。
- `brd_sha256` 与当前真实 BRD 内容一致。
- `coordinate_system == "brd"` 且 `unit == "mm"`。
- `coordinate_alignment_confirmed is True`。
- 链接资料和分块对象有相符哈希，数量/总大小受预算限制。

对象分块由 `object_chunks()` 约束为同目录单文件名，不能带任意相对层级或绝对路径。仅填写一个“我确认了”的标志也不应代替工程核实，模板默认未知值应保持未知。

### 6.2 `prepare_objects(data, gerber_dir="")`

把已验证证据关联为分析输入：读取坐标、封装轮廓、BOM、Gerber；检查位号、面别、哈希及对齐。返回：

```text
(data, context)
context 包含 bounds / films / input_errors / brd_components
```

不要只拿 `data` 忽略 `input_errors`，否则会把资料缺口藏起来。

### 6.3 快速签名与内容指纹不同

| 函数 | 比较什么 | 用途 |
|---|---|---|
| `source_signature()` | 路径、大小、修改时间 | 变化提示，不是内容一致性证明 |
| `evidence_fingerprints()` | 相关文件 SHA-256 与集合 | 绑定本轮证据 |
| `verify_evidence_fingerprints()` | 重新计算后与快照比较 | 检测内容变化/资料集合变化 |

不能只靠“文件大小一样、时间没变”认定输入没变。

## 7. `step_reader.py`：只是 STEP 资料清单，不是三维求解器

`parse_step(path)` 检查 STEP 文本头尾、实体编号/预算、schema、PRODUCT 名和可识别长度上下文。

输出包含：`entity_counts`、`products`、`unit_to_mm`、`warnings`，而 `mechanical_bodies/height_mm/assembly_space` 保持 `None`。

**原因：**没有三维 CAD 内核解算实体/装配变换；CARTESIAN_POINT 可能是控制点，不能用点集合外接盒冒充器件本体、高度和可达性。

## 8. `dfm_reference.py`：外部 DFM 表是参考证据，不是可执行规则

`read_dfm_reference(path)` 读取外部工作簿里的可识别指标/单位，并记录来源校验。`measurement_basis()`、`heading_unit()`、`converted()` 用于解释受支持的量纲。

它不会：

- 执行宏或修改工作簿；
- 从图片猜生产阈值；
- 自动选择板厂档位；
- 将统计计数等非距离字段按通用 mil 表头乱换算。

若想新增板厂要求，要修改受控能力配置和验证逻辑，而不是偷偷把参考报告中的某个数值当阈值。

## 9. 为什么这么多地方反复校验哈希？

一次分析可能运行很久。用户在中间替换 BRD/BOM、规则或制造资料后，早期读入和最终报告就可能不是同一版本。

```text
开始时 capture_sources()
  → 解析/计算
  → 结束时 verify_sources()
  → 导出前再次验证
```

这些公共机制在 `infrastructure/snapshots.py`，不同适配器与应用用例按合同使用。哈希一致能证明**内容未变化**，不能单独证明外部 Gerber 和 BRD 本来就是同一个原点/版本；坐标对齐还要单独确认。

下一篇：[04 · 报告与图片](04_REPORTS.md)。
