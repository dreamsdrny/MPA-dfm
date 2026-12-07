# EQ PCB DFM 0.0.3：15项审计修复

Build ID：`20261207-EQ-PCB-DFM-0.0.3-AUDIT15`。保留已有工作区改动，不回退历史代码或覆盖历史程序。交付只提供新目录中的 `EQ_PCB_DFM_0.0.3.exe`，最终哈希及验收结果见 `output/audit15_003_20261207/`。

## 修复及验收对应

| 编号 | 修复 | 专项回归 |
|---|---|---|
| 1 | 设计字段源单位来自统一合同，毫米不再贴上mil标签；经过显式换算 | `test_01_*` |
| 2 | 人工样本只替换占位/同来源同范围记录，保留独立CAF几何、Issue成员和不利台账 | `test_02_*` |
| 3 | 按实际子分析的叠构生成联合台账，子来源先于聚合副本，参考铜厚不升级为放行证明 | `test_03_*` |
| 4 | BOM候选表头同义列重复明确拒绝，不静默选第一列（CSV/Excel） | `test_04_*` |
| 5 | 丝印描画使用正片存活几何，负片和被clear记录不再产生假线宽 | `test_05_*` |
| 6 | Issue保存fail/warn_limit/info，分组取最不利状态；“打开”仅作评审处理状态 | `test_06_*` |
| 7 | 原生预览/孔壁/BOM共享路径绑定frame，仍拒绝异源定位 | `test_07_*` |
| 8 | 叠构导入返回标准化层表，深度分析也标准化外部调用输入 | `test_08_*` |
| 9 | 后续来源保留喷印/阻焊颜色/内部规则/通用限值，XY/对象策略仍隔离 | `test_09_*` |
| 10 | 数值入口拒绝bool/NaN/Inf/负数，0约束保留；未知铜厚None；板厚0明确不符合 | `test_10_*` |
| 11 | 隔离进程可拥有阶段子进程，传递隔离任务合同；内层超时能杀掉本阶段，外层Job负责取消整个拥有树 | `test_11_*` |
| 12 | 旧CLI设计报告复用暂存/独占发布，已有报告不覆盖；DFM命令退出0=pass/1=fail/2=review | `test_12_*` |
| 13 | 旧Gerber/ODB库存及孔铜网络投影共用存活算法，外层对象也不复活旧身份 | `test_13_*` |
| 14 | 共进专用输入校验有限数、量纲、来源和百分比范围 | `test_14_*` |
| 15 | 失效时清除旧叠构投影，手动确认的输入单独保留并重新投影 | `test_15_*` |

用例位于 `tools/test_audit15_fixes.py`。原有受新合同影响的夹具改为明确铜厚、正片极性和来源绑定frame，未通过放宽生产判定消除失败。

## 复核与打包门槛

1. `python -m ruff check src --select F,E9 --no-cache` 和 AST/compile检查。
2. `python -m pytest tools/test_audit15_fixes.py -q`。
3. `python tools/check_audit15.py --out <新的证据.json>`：15项源码集成复核，含真实IPC解析、多来源、Qt和嵌套spawn。
4. `python tools/run_isolated_regression.py --out <新的目录>`：每模块独立进程，避免混合Tk/Qt原生运行时；跳过项单列且不计作通过。
5. 测试通过后，用 `tools/build_release.py --embedded --qt-only` 重新构建，不把旧EXE改名。
6. `tools/verify_audit15_release.py` 比对冻结代码/配置并在授权EXE内运行15项检查；`tools/verify_qt_release.py` 验证有效、到期、未生效、错误哈希、篡改、缺授权及真实Qt控件。

正常启动不加载合成数据。EXE的 `--check-audit15` 和其他诊断一样先走正式授权，不新增绕过许可证开关。源码/EXE合成验收不等于重新验证真实客户板、全格式CAM或制造签核。当前Qt仍只开放PCB，SMT后端修复不等于已开放SMT交付。
