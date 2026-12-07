"""Gongjing SMT capability rewrite (r2): executable-only rules, conflicts commented.

写入策略（用户 2026-12-04 确认）：
1. 两个采集表都覆盖的重叠项，数值/口径一致才写为规则；
2. 仅单表出现的明确供应商值，软件能执行检查的可写；
3. 软件能执行 = 对象几何自动测量 / 设计输入自动带入 / 共进专用分档判定 /
   设计端人工确认参数比较（smt_rules.analyze_smt 核心能力）；
4. 冲突、NA、严格大于、pitch 口径不可测、制程参数无引擎、单位不支持（℃/g 等）
   一律以 YAML 注释保留原文与原因，不参与判定、不打包为规则数据；
5. 不写 requirements / source_workbooks 大存档；meta 保留源文件 sha256 溯源，
   不写 source_files。

源文件只读；输出拒绝覆盖。生成文本确定可复现（parity 测试逐字节比对）。
"""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

import openpyxl
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DESIGN_SHEET = "设计端前置校验条件"
PROCESS_SHEET = "SMT制程能力初评"

# (sheet, row, field, label, op, value, unit, severity, extra_note)
# value=None 仅 board_warpage：分档判定由专用检查执行，规则字段用于带入实测值。
ACTIVE = [
    (1, 3, "board_size_x", "单板 X 上限", "<=", 500, "mm", "high",
     "设计端F3与初评E3一致：最大500*590；最小尺寸两表冲突，由专用检查 gj_vacuum_min_size 分档判定"),
    (1, 3, "board_size_y", "单板 Y 上限", "<=", 590, "mm", "high",
     "设计端F3与初评E3一致：最大500*590；初评E80回流炉最大宽度500mm，590方向过炉口径需确认"),
    (1, 4, "panel_size_x", "拼板 X 上限", "<=", 500, "mm", "high",
     "设计端F4与初评E4一致；尺寸较大需增加载具，避免板弯不良（专用检查 gj_large_board_carrier）"),
    (1, 4, "panel_size_y", "拼板 Y 上限", "<=", 590, "mm", "high",
     "设计端F4与初评E4一致；尺寸较大需增加载具，避免板弯不良"),
    (1, 15, "process_edge_mm", "工艺边宽度（单板/单边≥5）", ">=", 5, "mm", "high",
     "设计端F15单板≥5mm与初评E5单边≥5mm一致；F5芯片类≥5/其余≥3以客户设计为准，分档见专用检查 gj_process_edge_tier"),
    (1, 8, "chip_to_edge", "芯片类元件到板边", ">=", 5, "mm", "high",
     "设计端F8≥5mm与初评E8芯片类≥5mm一致；初评E130分板后板边到器件≥5.0mm；非芯片分档见专用检查"),
    (1, 10, "board_thickness", "板厚范围", "range", (.3, 3), "mm", "high",
     "设计端F10与初评E10一致：最小0.3/常用1.6/最大3mm；初评E99超薄板<0.6mm需载具支撑；分板窗口0.8~3.2见专用检查"),
    (1, 16, "rail_clear_width", "传送边元件禁布距离", ">=", 3, "mm", "high",
     "设计端F16明确值；人工确认参数比较（拼板图确认）"),
    (1, 17, "tooling_hole_diameter", "定位孔直径范围", "range", (3, 4), "mm", "high",
     "公差±0.1mm；对象几何自动测量"),
    (1, 18, "tooling_hole_to_edge", "定位孔中心到板边", ">=", 5, "mm", "high",
     "孔位位置度公差±0.1mm；对象几何自动测量"),
    (1, 19, "tooling_hole_asymmetry", "定位孔防呆/非对称（需要）", ">=", 1, "ratio", "high",
     "原文：需要；建议不对称分布防止反向喂板；人工确认参数比较"),
    (1, 20, "mark_count", "全局光标数量", ">=", 3, "count", "high",
     "整板≥3个，对角线两端对称分布；对象几何自动测量"),
    (1, 20, "mark_diameter", "全局光标直径（定值1.0mm）", "range", (1, 1), "mm", "high",
     "圆形铜盘直径1.0mm，原文为定值；对象几何自动测量"),
    (1, 20, "mark_keepout", "光标周边空旷识别区（1.0~1.5取下限）", ">=", 1, "mm", "high",
     "周边留1.0～1.5mm无阻焊、无丝印、无铜箔；取下限1.0mm，上限口径待确认"),
    (1, 24, "silkscreen_width", "最小丝印线宽", ">=", .15, "mm", "high",
     "字符笔画宽度0.15～0.20mm；Gerber丝印层自动测量"),
    (1, 24, "silkscreen_char_height", "最小字符高度（极限0.6见原文）", ">=", .8, "mm", "high",
     "最小字符高度0.8mm，极限最小0.6mm；字符间距≥0.15mm，不得与焊盘、光标、器件重叠"),
    (1, 29, "stamp_hole_diameter", "邮票孔孔径（定值φ0.3）", "range", (.3, .3), "mm", "high",
     "原文φ0.3mm定值；I列建议0.5~0.8mm为设计建议不套用；人工确认参数比较（拼板图）"),
    (1, 29, "stamp_hole_pitch", "邮票孔中心距（定值0.6）", "range", (.6, .6), "mm", "high",
     "孔间距（中心距）0.6mm定值；每段连接2～3个孔；人工确认参数比较"),
    (1, 29, "stamp_hole_to_pad", "邮票孔到板边/器件边缘", ">=", .5, "mm", "high",
     "连接筋宽度0.5～0.8mm；邮票孔区域内不布器件、不走线；人工确认参数比较"),
    (1, 30, "routing_bridge_width", "工艺边连接桥宽度", "range", (3, 5), "mm", "high",
     "按拼板长度均匀布置；桥位与槽内不布器件；人工确认参数比较"),
    (1, 35, "tantalum_spacing", "钽电容/铝电解与周边器件间距", ">=", .5, "mm", "high",
     "对象几何自动测量"),
    (1, 37, "qfp_pitch", "QFP/SOP 最小Pitch", ">=", .35, "mm", "high",
     "供应商填0.35pitch；E列口径0.4/0.5mm稳定量产为解释列不套用；封装尺寸确认后几何测量"),
    (1, 38, "qfp_spacing", "QFP/SOP与相邻器件间距", ">=", .5, "mm", "high",
     "对象几何自动测量"),
    (1, 40, "bga_ball_diameter", "BGA最小球径", ">=", .2, "mm", "high",
     "设计端F40明确最小球径0.2mm；初评E64球径0.2~0.76mm为参考值需实测，下限一致；封装确认后几何测量"),
    (1, 41, "bga_spacing_to_tall", "BGA与周边高大器件间距", ">=", 1, "mm", "high",
     "对象几何自动测量"),
    (1, 44, "qfn_spacing", "QFN与周边器件间距", ">=", .5, "mm", "high",
     "对象几何自动测量"),
    (1, 46, "connector_pitch", "连接器最小Pitch", ">=", .4, "mm", "high",
     "设计端F46与初评E58连接器最小0.4mm一致；初评E65细间距连接器0.3mm需按排数引脚数验证，适用性工程评审"),
    (2, 140, "test_pad_diameter", "ICT最小测试PAD直径", ">=", 1.27, "mm", "high",
     "Pad最小1.27mm；焊盘空间受限时可评估微针；对象几何自动测量"),
    (2, 141, "test_pad_pitch", "ICT最小测试PAD间距（针床）", ">=", .55, "mm", "high",
     "针床针距最小0.55mm；飞针可评估更小间距0.4mm；对象几何自动测量"),
    (2, 11, "board_warpage", "PCB翘曲度（按板厚分档，专用检查执行）", ">=", None, "percent", "high",
     "初评E11/E16一致：板厚≥1.6mm≤0.5%、<1.6mm≤0.7%；本字段仅用于带入已确认实测值，分档判定由 gj_warpage_tier 执行"),
]

# 注释保留项：(sheet, row, field, label, op, value, unit, severity, reason, extra_note)
EXCLUDED = [
    (1, 3, "board_min_size_x", "单板 X 下限", ">=", None, "mm", "high", "两表冲突",
     "设计端F3最小50×50；初评E2真空线体100×150/非真空50×50；由专用检查 gj_vacuum_min_size 分档判定"),
    (1, 3, "board_min_size_y", "单板 Y 下限", ">=", None, "mm", "high", "两表冲突",
     "同上；线体归属待确认"),
    (1, 7, "component_spacing", "通用器件间距", ">=", None, "mm", "high", "口径不可执行",
     "F7与E7一致写0.35pitch，但pitch是引脚/中心距口径，不是边沿间距，程序无对应测量"),
    (1, 8, "component_to_edge", "通用元件到板边", ">=", None, "mm", "high", "两表冲突",
     "设计端F8≥5mm；初评E8芯片类≥5mm其余≥3mm（以客户设计为准）；芯片由 chip_to_edge 测量，非芯片由 gj_nonchip_to_edge_tier 分档判定"),
    (1, 9, "component_to_vcut", "元件到连接筋/V-CUT", ">=", None, "mm", "high", "两表冲突",
     "设计端F9 NA（不涉及V-cut）；初评E9建议≥5mm为建议值；口径冲突待确认"),
    (1, 13, "bga_pitch", "BGA球距", ">=", None, "mm", "high", "两表冲突",
     "F13最小0.4~最大1.27mm；F40写0.35pitch；初评E58 BGA/QFN最小0.35mm、E64 0.4~1.27参考值需实测"),
    (1, 20, "mark_to_edge_mm", "光标到板边", ">=", None, "mm", "high", "建议值非阈值",
     "I列推荐距板边≥5mm为设计建议，非供应商填写阈值"),
    (1, 26, "silkscreen_clearance", "丝印到焊盘净空", ">=", None, "mm", "high", "严格大于口径",
     "F26原文：大于0.2mm；严格大于边界待确认（等于0.2是否接收）"),
    (1, 30, "routing_slot_width", "铣槽/铣刀直径", ">=", None, "mm", "high", "两表冲突",
     "设计端F30锣板铣刀直径φ1.0mm；初评E126最小分板间距/铣刀直径≥2.0mm"),
    (1, 33, "chip_to_vcut", "芯片到V-CUT", ">=", None, "mm", "high", "NA",
     "F33 NA（不涉及V-cut工艺）"),
    (1, 36, "tantalum_to_edge", "钽电容到板边", ">=", None, "mm", "high", "NA未填写",
     "F36 NA；板边距离未单独填写，E列建议值不套用"),
    (1, 36, "tantalum_to_vcut", "钽电容到V-CUT", ">=", None, "mm", "high", "NA",
     "F36 NA（不涉及V-cut工艺）"),
    (1, 39, "qfp_to_edge", "QFP到板边", ">=", None, "mm", "high", "NA未填写",
     "F39 NA；板边距离未单独填写"),
    (1, 39, "qfp_to_vcut", "QFP到V-CUT", ">=", None, "mm", "high", "NA",
     "F39 NA（不涉及V-cut工艺）"),
    (1, 43, "qfn_pitch", "QFN/DFN 最小Pitch", ">=", None, "mm", "high", "两表冲突",
     "设计端F43填0.4pitch；初评E58 BGA/QFN最小0.35mm；底部散热焊盘见原文"),
    (1, 42, "bga_to_edge", "BGA到板边", ">=", None, "mm", "high", "NA未填写",
     "F42 NA；板边距离未单独填写"),
    (1, 42, "bga_to_vcut", "BGA到V-CUT", ">=", None, "mm", "high", "NA",
     "F42 NA（不涉及V-cut工艺）"),
    (1, 45, "qfn_to_edge", "QFN到板边", ">=", None, "mm", "high", "NA未填写",
     "F45 NA；板边距离未单独填写"),
    (1, 45, "qfn_to_vcut", "QFN到V-CUT", ">=", None, "mm", "high", "NA",
     "F45 NA（不涉及V-cut工艺）"),
    (1, 47, "connector_spacing", "连接器周边操作空间", ">=", None, "mm", "high", "严格大于口径",
     "F47原文：＞2mm；严格大于边界待确认"),
    (1, 48, "connector_to_edge", "连接器到板边", ">=", None, "mm", "high", "NA未填写",
     "F48 NA；板边距离未单独填写"),
    (1, 50, "crystal_transformer_spacing", "异形件与周边器件间距", ">=", None, "mm", "high", "严格大于口径",
     "F50原文：＞2mm；严格大于边界待确认"),
    (1, 51, "crystal_to_edge", "晶振/变压器/传感器到板边", ">=", None, "mm", "high", "NA未填写",
     "F51 NA；板边距离未单独填写"),
    (2, 13, "stencil_min_aperture", "钢网最小开口", ">=", 180, "um", "medium", "制程参数无引擎",
     "E13最小开口180×180um；E32另有0201开口0.3×0.3mm口径；钢网开口属制程参数，设计端程序无测量引擎"),
    (2, 13, "stencil_aperture_spacing", "钢网最小开口间距", ">=", 170, "um", "medium", "制程参数无引擎",
     "E13间距170um；同上"),
    (2, 30, "stencil_thickness", "钢网厚度范围", "range", (80, 130), "um", "medium", "制程参数无引擎",
     "常用100um/最小80um/最大130um；厚度公差±10um；属制程选择参数"),
    (2, 34, "stencil_area_ratio", "钢网开口面积比下限", ">=", None, "ratio", "high", "两表冲突+无引擎",
     "E34写面积比＞1.5/宽厚比＞0.66；H34写面积比≥0.66、宽厚比≥1.5，互换冲突；专用覆盖行 gj_stencil_ratio_conflict 恒为待复核"),
    (2, 34, "stencil_aspect_ratio", "钢网开口宽厚比下限", ">=", None, "ratio", "high", "两表冲突+无引擎",
     "同上；澄清前不能判定"),
    (2, 38, "paste_pad_spacing", "最小可控印刷焊盘间距", ">=", 200, "um", "high", "无对应字段引擎",
     "E38 200um；桥连验证条件见原文；装配补充规则走 assembly_rules.paste_spacing_mm，不在能力库字段引擎内"),
    (2, 125, "depanel_board_thickness", "分板板厚范围", "range", (.8, 3.2), "mm", "high", "专用检查已覆盖",
     "E125 0.8~3.2mm与贴装板厚0.3~3mm口径不同；由 gj_depanel_thickness 按已确认板厚执行"),
]

# 未映射但值得留档的项目（仅注释，不生成规则块）。
APPENDIX = [
    "AI1!F6/F12 最小封装填\"1005\"，初评E6/E54=01005（H54注明需核实是否指0402）——封装口径冲突，无封装能力清单引擎",
    "AI1!F14 / AI2!E85 峰值温度235~250℃两表一致——当前单位制无℃，不能执行",
    "AI1!F11 / AI2!E12 表面处理ENIG/OSP/沉锡两表一致——定性能力清单，无判定字段",
    "AI1!F21 局部光标：数量2-3个、φ1.0、空旷区1.0~1.5mm——无局部光标字段引擎",
    "AI1!F27 二维码/条形码：QR建议5×5mm、条高≥5mm——建议值且无码区检查引擎",
    "AI1!F28 V-CUT深度/残厚 NA（不涉及V-cut工艺）",
    "AI1!F31 chip最小封装01005；F32 chip间距＞0.3mm（严格大于）；F34钽电容0.35pitch；F49晶振/变压器0.5pitch——口径待确认",
    "AI2!E56 最大贴装器件120×90或150×25mm；E57最大重量320g（无g单位）；E66异形件最大高度25~50mm——无对应字段引擎",
    "AI2!E80 回流炉最大PCB宽度500mm——与最大板500×590的590方向过炉口径需确认",
    "AI2!E94 二次回流底面元件重量/焊接面积＜30g/in²（无复合单位）；E99超薄板<0.6mm需载具——待专用检查扩展",
    "AI2!E115 最小可返修0201、01005暂不保证；E133选择性波峰焊最小间距≥1mm——无对应字段引擎",
    "AI2!E14/E15/E31/E33 来料尺寸公差±0.1mm、板厚±10%、钢网厚度/开口公差±10um——接收公差类，非设计端判定",
    "AI2 其余锡膏管理/SPI/AOI/X-Ray/设备台账/MES/ESD/质量产能等约130行——纯制程与工厂管理项，非设计端可判定输入",
]


def _rule(sheet_no, row, field, label, op, value, unit, severity, extra, sheets):
    sheet = sheets[sheet_no - 1]
    column = "F" if sheet_no == 1 else "E"
    raw = str(sheet.cell(row, 6 if sheet_no == 1 else 5).value or "").strip()
    rule = dict(id=f"GJ-SMT-{field.upper()}", field=field, label=label, scope="design", unit=unit, op=op,
                severity=severity, source_cell=f"{sheet.title}!{column}{row}",
                note=(raw + ("；" + extra if extra else "")),
                advice="核对当前工艺适用性；原文的限制、冲突和未填写项仍需工程评审")
    if op == "range":
        rule.update(min=value[0], max=value[1])
    else:
        rule["value"] = value
    return rule


def convert(design_source, process_source):
    design_source, process_source = Path(design_source), Path(process_source)
    before = {p: sha256(p.read_bytes()).hexdigest() for p in (design_source, process_source)}
    books = [openpyxl.load_workbook(p, data_only=True) for p in (design_source, process_source)]
    sheets = [books[0][DESIGN_SHEET], books[1][PROCESS_SHEET]]
    doc = dict(schema_version=1, meta=dict(
        factory="共进 / Gongjing", revision="2026-12-04-r2", scope="SMT",
        source_sha256={p.name: h for p, h in before.items()},
        mapping_note="仅写软件可执行的检查：两表重叠项须口径一致，单表明确值可写；冲突、NA、严格大于、"
                     "pitch口径不可测、制程参数无引擎、单位不支持一律注释保留原文，不参与判定。"
                     "分档/条件判定由 src/domain/smt_gongjing 专用检查执行。"),
        profiles=dict(smt=dict(label="共进 · SMT", source_sheet=f"{DESIGN_SHEET} + {PROCESS_SHEET}",
                               rules=[_rule(*entry, sheets) for entry in ACTIVE])))
    from src.domain.smt_rules import validate_profile
    validate_profile(yaml.safe_load(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)))
    for wb in books:
        wb.close()
    for path, digest in before.items():
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("转换期间源文件已变化：" + str(path))
    lines = ["# 共进 SMT 能力库（r2 重写版，2026-12-04）",
             "# 写入策略：两表重叠项一致才写；单表明确值且软件可执行才写；",
             "# 可执行 = 对象几何测量 / 设计输入带入 / 专用分档判定 / 设计端人工确认参数比较。",
             "# 注释块为暂不启用项目（冲突/NA/严格大于/无引擎/单位不支持），不参与判定、不打包为规则数据。",
             yaml.safe_dump(doc, allow_unicode=True, sort_keys=False).rstrip("\n"),
             "",
             "# ================= 暂不启用项目（注释保留原文与原因） ================="]
    for sheet_no, row, field, label, op, value, unit, severity, reason, extra in EXCLUDED:
        rule = _rule(sheet_no, row, field, label, op, value, unit, severity, extra, sheets)
        lines.append(f"# [{reason}] {label}（{rule['source_cell']}）")
        lines.extend("# " + line if line else "#" for line in
                     yaml.safe_dump([rule], allow_unicode=True, sort_keys=False).rstrip("\n").splitlines())
        lines.append("#")
    lines.append("# ================= 未映射项留档（无规则块） =================")
    lines.extend("# - " + item for item in APPENDIX)
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design_source")
    parser.add_argument("process_source")
    parser.add_argument("output")
    args = parser.parse_args()
    target = Path(args.output)
    if target.exists():
        raise FileExistsError("不覆盖已有配置：" + str(target))
    text = convert(args.design_source, args.process_source)
    target.write_text(text, encoding="utf-8")
    doc = yaml.safe_load(text)
    print(f"{target}: {len(doc['profiles']['smt']['rules'])} active rules, "
          f"{len(EXCLUDED)} commented rules, {len(APPENDIX)} appendix notes")


if __name__ == "__main__":
    main()