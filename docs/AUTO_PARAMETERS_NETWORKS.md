# PCB 自动获取参数与网络定位（2026-12-01）

> 0.0.3s 操作更新：导入 BRD 后不再自动执行完整分析；先导入 BRD/BOM，再点顶部执行。新网络窗口布局和交付见 [IMPORT_FIRST_NETWORK_0_0_3S.md](IMPORT_FIRST_NETWORK_0_0_3S.md)。下文保留 0.0.2 的数据合同与历史验收。

## 用户流程

1. 导入当前 BRD，点击顶部执行按钮（范围选择 PCB）；不需要逐项填写设计参数。
2. 后台执行同一轮 BRD 快照、原生提取、设计检查、制造资料导出、几何计算。
3. “数据源 → 自动获取参数”保留所有字段，自动回填数值；没有资料的框显示“未获取”，并列出原因。
4. “版图 → 网络定位”直接读取本轮网络快照，不再需要导入坐标文件或生成/运行 SKILL 脚本。
5. BRD、Gerber、ODB++ 有多个独立网络来源时，可在网络窗口上方切换来源；绝不按同名网络混合未对齐的坐标。

## 数据合同

- `parameter_snapshot.fields`：字段的值、单位、来源、设计/几何口径、范围、未知原因及观测记录。
- `parameter_snapshot.special`：铜厚、表面处理、极性、拼板；未知布尔值保持未知，不默认为“否”。
- `net_inventory`：网络名、引脚/过孔/走线或铜图元、包络、中心、来源、警告。
- `network_inventories`：独立解析来源，不互相覆盖或跨原点拼接。
- 数值框采用单独的显示变量，几何候选值不能被读回下一轮当成手工确认/全板设计输入。
- 界面回填不触发输入版本变化；换板、重新执行、来源失效时清除旧观测和网络窗口内容。

## 框架分工

| 文件 | 责任 |
|---|---|
| `src/adapters/net_inventory.py` | 归一化 BRD 原生对象、Gerber X2 .N、ODB++ EDA/FID；不扫描邻近 CSV |
| `src/adapters/gerber_analysis.py` | 保留 .N 属性（含填充区）、正负极性和最终铜范围；记录合格及异常描画线宽 |
| `src/adapters/odb_reader.py`、`src/odb_dfm.py` | 在解析/分析时保存 EDA 网络清单和明确 FID 图元 |
| `src/application/parameter_snapshot.py` | 统一分析结果到表单字段的纯数据投影 |
| `src/application/net_locate.py` | 本轮网络来源选择，保留独立坐标系 |
| `src/application/pcb_workflow.py`、`gerber_analysis.py`、`source_bundle.py` | BRD/独立制造分析末端接入快照 |
| `src/ui/dfm_dialog.py` | 主线程回填、版本检查、窗口同步 |
| `src/ui/dfm_params.py` | 所有行固定可见，只读显示值、依据与缺失原因 |
| `src/ui/net_locate_dialog.py` | 不再导入坐标/生成脚本；显示分析快照、筛选、来源切换、坐标与预览 |
| `src/ui/auto_parameters_diagnostic.py` | 包内 GUI/真实解析验收入口（合成资料） |

## 不得混淆

- 普通 Gerber 不带网络名；只有明确的 X2/X3 `.N` 属性才能提供网络身份，不能凭铜块连通关系命名。
- BRD 无可用 extracta 时仍可尝试 Net.xml 网络名；没有明确对象就不能定位坐标。
- 描画线宽、局部间距或检查候选不是全板极值证明；设计叠构铜厚、油墨标称值不是生产实测。
- 成品塞孔深度、生产公差等没有切片/确认数据时保持未获取；不使用板厂能力阈值冒充板上数据。
- 原生导出依赖本机 CAD 工具与有效许可；没有工具仍保留缺口，不伪装成功。
- 交付内不包含 `AUTO_GND` 等合成网络作为默认数据；它们只在显式管理员自检中临时生成。

## 验证

专项：`tools/test_auto_parameters_network.py`。包内自检：

```text
程序.exe --check-auto-parameters <交付目录之外的结果.json>
```

自检仍执行授权和完整性校验。实际运行 BRD 原生提取未得到真实客户板验收；现有证据为合成数据、真实格式解析和实际 GUI 控件验证。

## 本轮交付

- EXE：`delivery/MPA-DFM.0.0.2_AutoParams_Networks_20261201/MPA-DFM.0.0.2_AutoParams_Networks.exe`。
- ZIP：`delivery/MPA-DFM.0.0.2_AutoParams_Networks_20261201.zip`，包内只有一个 EXE，无必需外部 JSON。
- EXE 大小 41,055,523 字节；SHA-256 `dd34ee8eb495b0bf0ebd9f21edecdd1d84ef35f6195e8af08e7057acdd09616b`。
- ZIP 大小 40,679,934 字节；SHA-256 `ce97039f7aa181e52413ff1a48036d21eb3a65e7d90445bf8ff84c90eea6d8b8`。
- 内嵌授权有效期 2026-12-01 至 2027-01-29。Ed25519 发行/授权签名，不是 Windows Authenticode 证书签名。
- 全量回归 872 passed、17 subtests passed。截图细节修正后专项 61 passed、1 环境跳过；该跳过用例独立重跑 1 passed。
- 包内验收 18 类场景通过（含有效/过期/篡改/缺失授权、GUI、模板、BRD七阶段、Sheet选择和自动参数/网络）。
- ZIP 解压到隔离空目录，只保留 EXE；部署和自动参数/网络 GUI 自检通过，运行未产生必需旁置文件。
- 证据：`output/auto_parameters_networks_20261201/`，其中 `packaged/automatic_parameters.png` 与 `packaged/automatic_networks.png` 为 EXE 实际窗口。
- 本轮开始时工作区 `delivery/` 已为空；本次只创建新目录和新 ZIP，没有删除或替换任何历史 EXE。不能在缺少旧文件时声称重新验证了历史文件哈希。
