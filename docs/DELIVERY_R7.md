# R7：出货报告、孔壁证据与BOM来源

## 修改范围

- Qt及旧Tk保存对话框使用产品名建议：`S-860-000905_FAB_BRD_Rev_A.brd` → `S-860-000905_FAB_Rev_A-DFM.xlsx`。只移除独立`BRD`标记及相邻分隔符，保留其它产品/版本下划线；ODB++保留原输入产品名。用户自选的保存路径不会被后端偷偷改写。兼容脚本的旧`default_report_name`接口保留。
- BRD逐孔测量使用明确圆孔径、网络、镀覆和全铜层跨度。STRtree保守包络筛选、圆解析距离精算；距离=中心距−两半径。记录孔对ID、两网、层跨度、中心坐标、孔径、最近孔壁点和能力。预算/缺网/盲埋/槽孔缺口不当作通过，圆通孔检查不是全板CAF认证。
- 约束设置与几何实测分别保留。约束低于能力仍是约束检查失败，不能拿实测合格抵消；同时明确实测孔对可满足能力，并附同源孔图，避免“约束0.1524mm”冒充真实最小孔距。
- 图片是原生孔几何重绘，不是CAD屏幕截图；细节有孔壁最近点线和毫米标注。所有记录和图片只用所属来源坐标，不平移/镜像拼接外部ODB++。
- BRD器件保留缺XY位号（坐标仍为未知），用COMPONENT属性清单交叉检查SYMBOL；额外属性位号不再被漏掉，出现不一致则完整性为否，不能虚称完整提取。
- 锡膏、裸PCB、原理图、装配图依据明确对象类型或物料描述标明非贴装用途，不凭位号前缀推断。不作为漏放器件失败，仍保留用途复核记录。
- 有明确导入的ODB++时，BRD+BOM路径同时生成独立BOM/ODB++核对。BRD身份检查不由ODB++替代；缺CMP、step-repeat、字段或版本身份仍记录缺口。不能保证任意BRD/ODB均完整获取。
- BOM问题通过明确finding成员关联保留位号，按原因及状态分别汇总；不同原因不再共享第一条缺件描述。制造BOM核对同样进入Issue明细。
- Issue summary增加字体/换行余量；依据长文本拆续行，避免Excel单行409pt上限造成不可见；保留原记录及全部文字。
- 首组图片取消错误的强制分页，与测量记录同页；图片行额外保留打印间距，实测Excel打印图文间隙21pt，避免说明文字顶到图片。详细模式第二组起保留分页。
- 使用独立`eq.ico`/`eq.png`资源替换Qt窗口和EXE图标；旧EVAN资源保留不覆盖，授权应用ID不变，SMT执行仍禁用。

## 参考与验收

已只读分析用户指定8份Valor XLSM，未执行宏，结构统计见`output/delivery_r7_20261203/valor_reference_review.json`。学习产品来源命名、汇总链接和问题图文证据，不复制其规则阈值、未确认单位或客户设计。

新增回归：`tools/test_delivery_evidence_r7.py`（名称、孔距精算与暴力对照、预算、同网排除、缺网/坐标/槽孔、BOM非贴装用途、缺XY身份保留、独立来源核对、图片和续行）。

真实资料流程：`tools/check_delivery_evidence_r7.py`，输出到独立`output/delivery_r7_20261203/real_board`，前后验证输入哈希。该脚本明确选择真实输入，仅供开发验收，不内嵌客户文件到EXE，也不是授权绕过入口。

全量回归使用`tools/run_regression_groups.py`串行分组，保存每组UTF-8日志与JUnit；保留并注明旧Tk初始化或原生消息循环问题，不用分组结果冒充单进程干净验收。

最终分组全量收集2,216项：**2,196通过、20跳过、0失败，17子测试通过**。20项均为旧Tk/Tcl初始化资源问题；跳过文件`test_gerber_panel_units.py`和`test_gui_0_0_1.py`单独重新执行24通过、0跳过，见`skipped_rerun.xml`，不把复测24项再次加进全量总数。最终报告/架构/相关Tk专项166通过；制造孔/原生提取/PCB流程专项118通过；新增R7文件28项。原有测试文件未修改。

报告只读复核与Excel打印：`tools/validate_delivery_workbook_r7.py`。发行许可/GUI验证：`tools/verify_qt_release.py`。最终数值、失败/跳过与打包证据以`output/delivery_r7_20261203`下实际结果为准。

## 真实资料专项结果

`tools/check_native_evidence_r7.py`重新调用本机extracta提取用户905板：SYMBOL=377、COMPONENT=377，身份清单377，无属性清单额外位号；ODB++的PCB step=383对象，额外6项为原文件中的`no_refdes+1`至`no_refdes+6`，不是推测补出的BRD器件。两份来源不能混成一份“完整BRD”。

1536个有明确网络和全跨度的圆通孔，异网最小孔壁净距0.4064mm、要求0.3mm，网络SOC_MAIN_5V0/GND，L1–L6。BRD约束0.1524mm仍作为约束不足保留；实测孔对满足该限值，不等于通过CAF可靠性或全板制造签核。

另用独立暴力枚举复核299,427个异网圆通孔对，最小值及孔索引122/1435与空间索引扫描完全相同，见`native_evidence/bruteforce_crosscheck.json`。

BOM的SOLDER_PASTE1、PCB1、SCH1、ASSYDWG1由明确描述识别为耗材/裸板/图纸用途，不判漏放器件；本次没有“完整器件清单未找到普通BOM位号”的明确冲突。面别/封装/DNP等缺字段仍需复核，不自动判一致或贴装通过。

专项报告：`output/delivery_r7_20261203/native_evidence/S-860-000905_FAB_Rev_A-DFM.xlsx`，是新鲜原生提取+约束/BOM/圆通孔测量报告，**不是完整CAM重跑结果**。输入哈希前后未变。Excel可打开，Issue summary和孔距Issue1可由Excel引擎打印，图片、数值和长证据均可见；输出见`excel_real/`。真实长说明页可以合法跨页，不强制缩小到不可读的一页。

旧客户快照包含已删除的PyInstaller临时规则路径，重新验证时正确拒绝，未关闭来源校验或篡改哈希复用它。完整原生制造重跑另见`real_board/acceptance.json`；该文件缺失时不得声称全流程完成。

完整原生制造重跑现已返回，报告用最终排版代码重新输出到`output/delivery_r7_20261203/final_report/S-860-000905_FAB_Rev_A-DFM.xlsx`。25个sheet，孔距Issue1含双图并经Excel打印为1页；汇总按可读字号打印4页，长依据可见，不生成Info。此报告相较`native_evidence`还含实际CAM扫描结果，但仍非完整制造放行：存在发现数量/孔工艺/逐孔一致性预算耗尽、部分提取焊盘与最终铜不一致、route无产物、原生brd2odb不可用等661条阻塞。保留“不通过、releasable=false”，不把函数返回或报告成功生成说成全部检查通过。真实重跑在源码服务下执行，最终EXE验证仍以合成自检为范围。

## 最终程序

- EXE：`delivery/EQ_PCB_DFM_R7_Final2_20261203/EQ_PCB_DFM_R7.exe`
- ZIP：`delivery/EQ_PCB_DFM_R7_Final2_20261203.zip`，只包含上述单个EXE。
- EXE SHA-256：`0a41b9d06f54923487a46a3112399f6131d4bfbe4ec0d0958b09e1909a8c3583`
- ZIP SHA-256：`3d84bd5e52e331d9c41516d6b6ec3718f52eb56667f3a315b23c6245d9d1c244`
- 内嵌授权：2026-12-03至2027-01-31。341个冻结项目模块与当前源码结构化代码对象相同，无Tk/WebEngine/PDF Python模块；存在Qt6Pdf DLL不代表内置PDF功能。
- 授权正反例/GUI8类验证通过；Qt42项自检通过；ZIP隔离解压并在100%/200%模拟缩放下42项自检通过。最终EXE未执行真实客户板完整流程，自检夹具是合成资料。
- `delivery/EQ_PCB_DFM_R7_20261203`（无Final）及`Final`为中间包，不推荐；Final2补齐当前构建环境中自动打入的psutil BSD许可声明。不要把旧包哈希当作最终程序。开发验证额外安装的PyMuPDF/Excel COM仅用于本机报告打印核验，没有嵌入产品或增加产品PDF功能。

## 使用方式

1. 启动Final2目录中的`EQ_PCB_DFM_R7.exe`，导入产品BRD。
2. 如需同看BOM/ODB++核对，用“补充PCB资料”明确导入同版本ODB++，多Step时只选要检查的单板Step。不是把ODB++拿来冒充BRD器件清单。
3. 导入BOM并执行分析；不从普通Gerber铜图形猜器件位号或网络。缺版本/属性/完整性继续显示复核。
4. 导出默认简洁报告，建议文件名已跟随当前分析快照产品；Issue summary中的“查看全部位置”可到对应明细，孔距页显示层跨度、实测与要求及两张同源图。
5. 需要完整制造BOM逐行表时勾选“制造BOM核对”。未勾选不影响分析结论，相关问题仍保留在Issue页；CSV/TXT/JSON保持完整快照。
6. 客户现有`MPA-DFM.xlsx`、BRD、ODB++和BOM均未覆盖或修改。先检查本次`native_evidence`专项报告，不把其未重跑的CAM范围当成已完成。
