# 共进 SMT 能力库与专用判定（2026-12-04，r2 重写版）

## 任务一：Excel → YAML 转换（r2 重写）

- 源文件（只读，未改动）：
  - `D:\Evan\总结知识\制程能力\邮件问SMT厂\共进\SMT设计端条件采集表-AI (1).xlsx`
    （sheet「设计端前置校验条件」，49 项，供应商填写列 F）
  - `D:\Evan\总结知识\制程能力\邮件问SMT厂\共进\SMT设计端条件采集表-AI (2).xlsx`
    （sheet「SMT制程能力初评」，173 行 × 18 工序段，供应商填写列 E）
- 产物：`config/suppliers/smt/smt_capability_gongjing.yaml`（r2，清空重写）
  - **30 条有效规则**（单 profile `smt`）+ **30 条注释保留规则** + 13 条未映射项留档注释；
  - 按用户要求：**不写 `meta.source_files`**；不写 requirements / source_workbooks 大存档；
    `meta.source_sha256` 保留源文件指纹溯源：
    - AI (1).xlsx `2c4d9af60af41d99caf06b58e63e6311deb3dde1ef1215575a58185eb9a293ff`
    - AI (2).xlsx `cfbff63ff6ae2680829d01ac7950e1f255511628e55502b93a8584ec11231948`
  - 源 Excel 副本按 TXD 惯例留在 `config/suppliers/smt/` 存档。
- 转换器：`tools/convert_gongjing_survey.py`（r2，可复跑、拒绝覆盖、转换前后校验源指纹，
  生成文本确定可复现，测试逐字节比对）。

### r2 写入策略（用户 2026-12-04 确认）

1. 两表都覆盖的**重叠项，数值/口径一致才写**为规则（如最大板/拼板 500×590、
   板厚 0.3~3mm、芯片到板边≥5、连接器 pitch 0.4、工艺边 F15/E5 ≥5）；
2. 仅单表出现的明确供应商值，**软件能执行检查**的可写；
3. "软件能执行" = 对象几何自动测量（smt_objects / smt_extended）/ 设计输入自动带入
   （板尺寸/板厚/工艺边等）/ 共进专用分档判定 / 设计端人工确认参数比较
   （定位孔防呆、邮票孔、连接桥、传送边禁布）；
4. **不能检查的一律注释保留原文与原因，不参与判定、不打包为规则数据**：
   - 两表冲突：元件到板边（F8≥5 vs E8 分档）、最小板尺寸（50×50 vs 真空 100×150）、
     BGA 球距（0.4~1.27 vs 0.35）、QFN pitch（0.4 vs 0.35）、铣刀直径（φ1.0 vs ≥2.0）、
     元件到 V-CUT（NA vs 建议≥5）、钢网面积比/宽厚比（E34/H34 互换）；
   - NA：V-CUT 相关全部、钽/QFP/BGA/QFN/连接器/晶振到板边未填写项；
   - 严格大于：chip 间距＞0.3、连接器/异形件＞2、丝印压盘＞0.2；
   - 口径不可执行：0.35pitch 为中心距口径，程序无边沿间距换算；
   - 制程参数无引擎：钢网厚度/开口/间距、印刷焊盘间距、分板板厚（专用检查已按板厚覆盖）；
   - 单位不支持：℃（峰值温度 235~250 两表一致但无温度单位）、g、g/in²；
   - 建议值非阈值：光标到板边（I 列）、QR 码尺寸等。
5. 冲突/分档项中软件仍可判定的部分由专用检查执行（见任务二），注释中注明去向。

## 任务二：专用 SMT 判定代码

- 新文件夹 `src/domain/smt_gongjing/`（`__init__.py` + `checks.py`）：
  通用单阈值引擎无法表达的条件/分档判定，7 项检查：
  1. `gj_vacuum_min_size` 线体最小板尺寸：<50×50 两口径一致 → fail；
     50×50~100×150 之间 → review（需确认真空/非真空线体归属）；
  2. `gj_process_edge_tier` 工艺边分档：有芯片类器件 <5mm → fail；
     无芯片 <3mm → fail；3~5mm → review（原文以客户设计为准）；类别未知 → review；
  3. `gj_nonchip_to_edge_tier` 非芯片元件到板边：<3mm → fail（两口径一致下限）；
     3~5mm → review（F8/E8 冲突）；芯片类由通用 `chip_to_edge` 规则测量，不重复报告；
  4. `gj_warpage_tier` 翘曲度按板厚分档：≥1.6mm 上限 0.5%，<1.6mm 上限 0.7%
     （`board_warpage` 保留为 null 规则字段，仅用于带入已确认实测值）；
  5. `gj_depanel_thickness` 分板板厚窗口 0.8~3.2mm（与贴装 0.3~3mm 不同）→ 超窗 review；
  6. `gj_large_board_carrier` >400×300mm 需载具评审 → review；
  7. `gj_stencil_ratio_conflict` 面积比/宽厚比口径冲突 → 始终 review，澄清前不作定量判定。
- 接线：`src/application/smt_workflow.py` 两处分支按 `meta.factory` 含「共进/gongjing」
  门控调用；有对象资料时用已确认几何测量，无资料时仅参数判定 + 覆盖缺口。
  发现并入 `assembly_findings/assembly_coverage/assembly_errors`，参与总结论与覆盖率。
- 缺数据只记覆盖缺口（review/unavailable），绝不输出通过；公差/预算沿用
  TOLERANCE=.004、MAX_FINDINGS=5000 约定。
- 厂商注册：Tk `src/ui/smt_panel.py`（下拉 + `_builtin_profile` + 提示语）、
  Qt `src/ui/qt_workbench.py`（`addItem("共进 / Gongjing","gongjing")`）；
  `smt_profiles(factory)` 按文件名派生，无需改动。
- 打包：`MPA_DFM.spec` 整体打包 config 自动包含；`Evan_BRD.spec`/`Evan_DFM.spec`
  已补显式条目。注释块不被 YAML 解析，不成为程序规则数据。

## 验证

- 新套件 `tools/test_smt_gongjing.py`：20 项（精简结构与指纹溯源、转换器逐字节复现、
  有效规则全部可执行、冲突/不可检查项确认被注释且不被解析、null 不通过、
  基线比较 null 安全、7 项分档判定、工作流有/无证据接线、他厂不受影响、Tk/Qt 注册）。
- 受影响既有套件 25 个文件合跑：365 通过 / 0 失败。
- 全量回归：首轮 `output/gongjing/full_regression/`（149 文件；唯一失败为
  test_r14_workbench 找不到 TXD 源 Excel——该副本被外部移动，已按原指纹
  `f6a48ad6…` 从原始目录恢复并复跑通过）；r2 重写后重跑
  `output/gongjing/r2_full_regression/`。
- ruff `--select F,E9` 全部通过。

范围声明：合成夹具验证，不证明真实板卡制造放行；注释保留的冲突/NA/严格大于口径
需共进书面澄清后，再按 r2 策略转写为有效规则（更新后须重新转换并复跑回归）。