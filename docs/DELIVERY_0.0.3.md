# EQ PCB-DFM 0.0.3

## 交付物

- 只交付 `EQ_PCB_DFM_0.0.3.exe`，不生成 ZIP，不附带运行所需的散文件或 Markdown 文档。
- 路径：`delivery/EQ_PCB_DFM_0.0.3_Final_20261203/EQ_PCB_DFM_0.0.3.exe`
- 大小：77,518,240 字节
- SHA-256：`97d2fa3533e0adecaa73f5cdf584177ae9d69d76006d4c2053a4c6720af3576a`
- 版本标识：`20261203-EQ-PCB-DFM-0.0.3`
- 内置授权：app_id `Evan.MPA_DFM`，有效期 2026-12-03 至 2027-01-31。
- 验收证据：`output/delivery_003_20261203/delivery.json`。

## 0.0.3 范围

本版把“同一产品多文件/多来源”接入实际导入与分析流程：

1. “导入文件…”可混选 BRD、Gerber 归档或散装图层、ODB++、IPC-2581、BOM、坐标、IPC-D-356。
2. 后台按文件头、容器结构和表头识别，确认导入清单后再提交；ODB++/IPC 多 Step 时要求明确选择。
3. 再次导入为追加，不清空已确认的 BOM、叠构和补充资料；重复路径不重复分析，原文件变更必须重建资料集。
4. 每个来源分别执行对应引擎，并统一使用当前所选 PCB 厂商、板型与能力等级；新增“资料集 / 厂商能力”页逐来源显示执行、结论、关键输入取得数与缺口。
5. 结论只合并判定，不平均各来源百分比、不跨来源取最小值、不跨原点拼接几何；任一来源明确不符合则保持不通过，来源未完成或关键资料缺失则为需复核。
6. 修复旧“数据可用率”提示残留：阻塞文字按当前结构化统计重建，显示 `checked/total`，补齐后移除，回落后重新生成。

## 验证结果

- 发布自检：有效授权、过期、未生效、程序不匹配、签名篡改、缺少内置授权共 6 种场景全部符合预期。
- 实际 GUI 启动成功，标题为 `MPA · PCB/SMT工作台`。
- Qt 自检 49 项全部通过；100% 与 200% 缩放两轮均通过；未加载 Tk。
- 冻结源码模块 347/347 与当前 `src` 一致；未打入客户资料标记、Tk、Qt WebEngine 或 QtPdf 模块。
- 真实 905 Gerber RAR 已用 0.0.3 签名 EXE 的实际界面完成导入。
- 真实 905 的 BRD、Gerber RAR、ODB++ TGZ、BOM XLSX 已只读识别为四类，前后文件哈希一致。
- 多来源与相关专项 229 项通过、0 失败、0 跳过（含 29 项新增资料集测试）；流水线、安全与报告专项 117 项通过、0 失败、0 跳过。
- 交付目录仅包含本 EXE，无 ZIP、无 license 边车文件、无配置目录。

## 限制

- 本轮未重新运行真实 905 的全套多来源 CAM 分析，也未重新生成客户版报告；结论不能替代客户全流程验收。
- 真实 905 仍受原有制造阻塞项和 `brd2odb.exe` 缺失限制，不得据此宣称全板制造 PASS。
- SMT 仍未验证，执行保持禁用。
- 多来源分析最多为主来源加 8 个补充来源；不自动扫描相邻未选文件。
- 不包含完整 Valor 级拓扑 DRC、跨文件自动配准或新铜图合成。

## 复现检查

```powershell
.\.venv\Scripts\python.exe -X utf8 tools\verify_qt_release.py `
  --exe delivery\EQ_PCB_DFM_0.0.3_Final_20261203\EQ_PCB_DFM_0.0.3.exe `
  --admin C:\Users\SZV01201\AppData\Local\EvanMPADFMReleaseAdmin\20261202_PCBTwoRoutes `
  --evidence output\delivery_003_20261203\release_verify

.\.venv\Scripts\python.exe -X utf8 output\verify_frozen_r6.py `
  delivery\EQ_PCB_DFM_0.0.3_Final_20261203\EQ_PCB_DFM_0.0.3.exe `
  output\delivery_003_20261203\frozen_r6.json

.\.venv\Scripts\python.exe -X utf8 tools\finalize_delivery_003.py `
  --exe delivery\EQ_PCB_DFM_0.0.3_Final_20261203\EQ_PCB_DFM_0.0.3.exe `
  --evidence output\delivery_003_20261203
```
