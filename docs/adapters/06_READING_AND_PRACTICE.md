# 06 · 快速阅读路线、最小实操与扩展方法

[返回入口](README.md) · [全部文件速查](07_FILE_INDEX.md)

## 1. 只有 15 分钟时怎么读？

这是建议时间分配，不要求读完所有实现。

| 时间 | 只做什么 | 应该获得的答案 |
|---|---|---|
| 2 分钟 | [入口](README.md) 的职责和三条主链 | Adapters 不是主流程总控 |
| 3 分钟 | `readers.py`、`reports.py`、`cad.py`、`analysis.py` | 哪些是转发，哪些要继续跳转 |
| 5 分钟 | 按任务挑一个公开入口和返回值 | 输入、输出、状态、副作用是什么 |
| 3 分钟 | 找一个真实调用者和一条测试 | 这些字段怎么被使用、边界是什么 |
| 2 分钟 | 记录来源/单位/完整性限制 | 哪些结论不能下 |

**不要从 `allegro_skill.py` 的大字符串或 `brd_assembly.py` 第一行开始硬读。**先知道自己要研究的是导入、原生提取、扫描还是输出。

## 2. 每个函数只写四句笔记

以 `pcb_supplements.read_coordinates()` 为例：

```text
输入：COMP_XY TXT 或有明确单位的 CSV/TSV 路径。
输出：rows + warnings + complete=False + scope。
副作用：只读文件，不改板，不启动 CAD。
边界：不保证器件全集，不证明与其它底图原点/版本一致。
```

能写出这四句，再去看表头别名、解析正则和异常分支；暂时写不出，说明还没读到关键合同。

## 3. 不需要 CAD 的最小阅读实验

下面是完整的**合成数据**例子，不读取客户设计，不需要创建 GUI。它只演示两个适配器的输入输出，不代替正式桌面启动授权或真实 DFM 验收。

将代码保存为项目根目录的临时学习文件 `adapter_quickstart.py`，从项目根目录运行。输出只写入 Python 临时目录，用完自动清理：

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from src.adapters.bom_reader import read_bom
from src.adapters.pcb_supplements import read_coordinates


def main():
    with TemporaryDirectory(prefix="mpa-adapter-tutorial-") as folder:
        root = Path(folder)
        bom_path = root / "bom.csv"
        bom_path.write_text(
            "refdes,footprint,part_number\n"
            "R1,R_0603,DEMO-RES\n",
            encoding="utf-8",
        )
        coordinates_path = root / "coordinates.csv"
        coordinates_path.write_text(
            "REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\n"
            "R1,2.54,5.08,90,TOP,R_0603\n",
            encoding="utf-8",
        )

        bom = read_bom(bom_path, strict="audit")
        coordinates = read_coordinates(coordinates_path)

        assert bom["rows"][0]["refdes"] == "R1"
        assert coordinates["rows"][0]["x_mm"] == 2.54
        assert coordinates["complete"] is False
        print("BOM位号：", bom["rows"][0]["refdes"])
        print("BOM质量提示：", bom["warnings"])
        print("器件坐标：", coordinates["rows"][0])
        print("覆盖范围：", coordinates["scope"])


if __name__ == "__main__":
    main()
```

```powershell
# 在 D:\Evan\MPA-DFM\MPA-DFM 下执行
.\.venv\Scripts\python.exe -X utf8 adapter_quickstart.py
```

观察重点：两个文件都有 `R1`，但这里只是读取，并没有自动证明两者是完整同版，也没有开始制造判定。要做正式比较，应进入对应 Application 用例与 Domain 比较器。

## 4. 用 VS Code/搜索追踪真实调用者

推荐顺序：**入口 → 调用者 → 返回值消费者 → 测试 → 内部工具函数**。

若已安装 `rg`，可以在项目根目录搜索：

```powershell
rg -n "read_coordinates|read_ipc356" src/application src/adapters
rg -n "extract_brd_data|prepare_brd_data" src/application src/adapters
rg -n "build_review_workbook|report_layout" src/application src/adapters
rg -n "sys.modules\[__name__\]" src
```

VS Code 的“查找所有引用”若被动态导入/兼容别名影响，再用全文搜索函数名。不要只看 `readers.read_input()` 就认定所有当前格式都由它统一注册；IPC 和深度路径在 `application/deep_manufacturing.py` 有独立分流。

## 5. 四条任务路线与测试对照

| 任务 | 代码阅读链 | 可参考的现有测试 |
|---|---|---|
| BOM 新表头/替代料 | `bom_reader` → Domain BOM规则 → `application/smt_bom` 或 `pcb_materials` | `test_design_inputs.py`、`test_bom_alternates.py`、`test_pcb_two_routes.py` |
| ODB/IPC 新图元 | `deep_manufacturing` → reader → geometry/features → Domain量测 | `test_deep_manufacturing_qt.py`、`test_manufacturing_coordination.py` |
| 原生 BRD 提取 | `brd_pipeline` → `brd_extraction` → `extracta` / `extracta_objects` | `test_extracta.py`、`test_extracta_objects.py`、`test_brd_pipeline.py` |
| 报告与图片 | `application/reports` → `workbench_report` → `review_report` / `issue_pictures` | `test_workbench_report.py`、`test_review_report.py`、`test_issue_pictures.py` |

测试文件位于 `tools/`。测试中的 mock/合成 exporter 证明的是代码合同，不代表真实安装 CAD 已验收。

### 只验证架构边界的快速命令

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest tools/test_layered_architecture.py -q -p no:cacheprovider -k "test_domain_has_no_io_or_outward_dependencies or test_ui_depends_only_on_application_ui_and_lifecycle_infrastructure or test_non_ui_layers_do_not_import_ui"
```

报告专项：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest tools/test_workbench_report.py tools/test_review_report.py tools/test_issue_pictures.py -q -p no:cacheprovider
```

涉及真实 GUI 的测试不要并行争用同一桌面/光标。真实 CAD 导出验收应显式选测试板、独立输出目录，并验证原板哈希未改变。

## 6. 新增一个输入格式，应该改哪些层？

不要先把所有代码堆进 UI，建议分四步：

1. **Adapters：**实现受控读取 `parse_xxx(path, ...) → dict`，明确单位、身份、完整性、警告和预算；不猜位号/坐标/工艺。
2. **Domain：**需要新检查时写纯计算，输入已读取的数据和规则，返回量测、阈值、状态与范围。
3. **Application：**在实际用例分支中接入读取器，捕获/复验来源、处理 Step/取消、绑定坐标系并合并结果。仅给 `readers.py` 增加一个 kind 不一定能接通 Qt。
4. **UI/报告：**通过 Application 显示或导出，不在 UI 直接打开业务文件；结果字段保持可追溯。

最低测试矩阵：合法、非法、缺单位、0、NaN/Inf、重复身份、未知语义、多 Step、取消、预算耗尽、输入变化、不同坐标源、报告读回。

## 7. 新增或修改一条检查，避免改错位置

| 变化 | 放哪里 |
|---|---|
| 文件列名别名/命令解码 | 对应 Adapter |
| 阈值来源和受控配置读取 | Adapter配置 + 配置验证 |
| 距离/比较/完整性判定 | Domain |
| 执行前后检查、步骤顺序、结果归并 | Application |
| 新增列/Sheet/图片版式 | 报告 Adapter，选择策略必要时在 Domain |
| 新控件、交互和显示 | UI |

注意现有 `gerber_analysis.py`、`normalized_manufacturing.py`、BRD 能力适配器仍含部分扫描或局部判定组合；文档描述的是当前事实，不声称迁移已经完全结束。新功能尽量遵循分层边界，避免再复制一套规则。

## 8. 最容易浪费时间的八种读法

1. 按字母顺序读完 59 个文件，而不是从具体任务入口读。
2. 把 `sys.modules` 别名当第二套实现反复阅读。
3. 只读 docstring，不核对实际函数和调用方。
4. 把设计约束当实际最小几何。
5. 把引脚 Flash/铜盘中心当器件放置原点。
6. 只看 `parsed/exported`，忽略 warnings/complete/coverage。
7. 为消除“未获取”填一个默认工艺/铜厚，制造假通过。
8. 改了源码就认为旧 EXE 自动更新；冻结交付包需要重新构建和验收。

查某个文件时打开 [07 · 全部文件索引](07_FILE_INDEX.md)，不必回头重读整套教程。
