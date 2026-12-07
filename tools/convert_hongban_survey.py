"""Import the 08-31 rigid survey, retaining every cell and explicit rule semantics.

No formulas/macros are executed. Ambiguous times/percent signs and reference
recommendations remain review items rather than invented supplier approvals.
"""
import argparse
from copy import deepcopy
from datetime import date, datetime, time
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LEVELS = ("standard", "automotive", "extreme")


def serial(value):
    if isinstance(value, (datetime, date, time)):
        return {"excel_type": type(value).__name__, "text": value.isoformat()}
    return value


def criterion(field, op, limit, unit="", **kwargs):
    return dict(field=field, op=op, limit=limit, unit=unit, **kwargs)


def build_rigid(sheets):
    """Explicit transcription. Each substantive Excel row has exactly one rule."""
    rows = sheets[0]["rows"]
    by_row = {r["row"]: r["cells"] for r in rows}
    identities={}
    category=item=""
    for row,cells in by_row.items():
        category=cells[0] or category
        item=cells[2] or item
        identities[row]=(category,item)
    result = {}
    for level_index, level in enumerate(LEVELS):
        extreme = level == "extreme"
        auto = level == "automotive"
        rules = {}
        category = item = ""

        def add(row, path, criteria=(), fields=None, mode="numeric", note=""):
            cells = by_row[row]
            category,item=identities[row]
            raw = cells[4 + level_index]
            # The workbook says added/reference rows require factory confirmation.
            reference = ("新增" in category or "补充" in category or row in
                         (7, 8, 9, 10, 15, 16, 17, 46, 47, 48, 49, 54, 55, 56, 57,
                          72, 73, 74, 75, 76, 87, 97, 107, 112, 113, 119, 120, 143, 144))
            rules[path] = dict(label=item + (" / " + str(cells[3]) if cells[3] else ""),
                category=category, source_sheet=sheets[0]["title"], source_row=row,
                source_value=deepcopy(raw), reference_only=reference, mode=mode,
                criteria=list(criteria), design_fields=fields or {}, note=note,
                required_data="明确设计/实测值及单位、范围、来源；生产/认证项目需相应报告，不可由Gerber反推")

        def c(field, op, limit, unit="", **kwargs):
            return criterion(field, op, limit, unit, **kwargs)

        def scalar(row, path, op, limit, unit="", field=None, **kwargs):
            add(row, path, [c("value", op, limit, unit)], {"value": field} if field else {}, **kwargs)

        def evidence(row, path, note=""):
            add(row, path, mode="evidence", note=note)

        def pair(row, path, op, limits, field=None):
            add(row, path, [c("size", op, limits, "mm")], {"size": field} if field else {})

        scalar(3, "material/core_min", "min", .064 if auto else .05, "mm", "core_thickness_mm")
        scalar(4, "material/prepreg", "enum", ["1080PP" if auto else "106PP" if extreme else "1017PP"], field="prepreg")
        scalar(5, "material/impedance_targets", "enum", [200] if extreme else [50, 90, 100], "ohm")
        scalar(6, "material/copper_class", "enum", [3 if auto or extreme else 2], field="ipc_class")
        scalar(7, "material/layer_count", "range", [2, 56 if extreme else 32], "count", "layer_count")
        add(8, "material/tg_td", [c("tg", "min", 200 if extreme else 150, "C"), c("td", "min", 430 if extreme else 350, "C")],
            {"tg": "material_tg_c", "td": "material_td_c"})
        add(9, "material/dk_df", [c("dk", "range", [3.2, 4.15] if auto or extreme else [3.5, 4.2]),
            c("df", "range", [.0011, .013] if auto or extreme else [.014, .02])], {"dk": "material_dk", "df": "material_df"})
        scalar(10, "material/caf_spacing", "min", .35 if extreme else .4 if auto else .3, "mm",
            note="只核对明确异网孔壁净距证据；不使用BRD孔间距约束值；几何间距不等于CAF可靠性认证")
        pair(11, "panel/max_working_panel", "max_pair", [725, 619])
        pair(12, "panel/max_array", "max_pair", [650, 500] if extreme else [510, 320])
        pair(13, "panel/min_pcs", "min_pair", [2, 2] if extreme else [3, 3], "board_size")
        scalar(14, "panel/min_breakaway_rail", "min", 3 if extreme else 5, "mm", "process_edge_mm")
        evidence(15, "panel/scale_compensation", "原文5%%含糊，未按5%或5‰猜测；需板厂澄清")
        add(16, "panel/utilization", [c("value", "min", 90, "percent", when={"layer_count": [2, 2]}),
            c("value", "min", 84, "percent", when={"layer_count": [4, 4]}),
            c("value", "min", 80, "percent", when={"layer_count": [6, None]})])
        add(17, "panel/fiducial", [c("pad", "exact", .8 if extreme else 1, "mm"), c("opening", "exact", 1.4 if extreme else 2, "mm")],
            note="原表给名义直径，未给公差；按名义尺寸核对，不擅自改成最小值")
        # Row 18 is a heading, not an empty production capability.
        for i, (lo, hi) in enumerate(((0, 25), (25, 35), (35, 52), (52, 70), (70, 87), (87, 105))):
            text = by_row[19+i][4+level_index]
            line, space = [float(v) for v in re.findall(r"[\d.]+", text)]
            add(19+i, f"trace/min_line_spacing_by_copper/{i}", [c("line", "min", line, "mm"), c("space", "min", space, "mm")],
                note=f"仅成品铜厚 {lo}<T<={hi}um 档；首档包含正铜厚")
            rules[f"trace/min_line_spacing_by_copper/{i}"]["selector"] = dict(copper_um=[lo, hi], lower_exclusive=True)
            rules[f"trace/min_line_spacing_by_copper/{i}"]["design_fields"] = dict(line="min_line_width",space="min_spacing")
            rules[f"trace/min_line_spacing_by_copper/{i}"]["context_fields"] = dict(copper_um="copper_um")
        for i in range(4):
            unit = "um" if i == 0 else "percent"
            scalar(25+i, f"trace/line_width_tolerance/{i}", "max", (12 if extreme else 15) if i == 0 else (15 if extreme else 20), unit)
            rules[f"trace/line_width_tolerance/{i}"]["selector"] = dict(width_um=[[50, 75], [75, 100], [100, 150], [150, None]][i],
                lower_exclusive=i in (2, 3), upper_exclusive=i == 0)
        for r, kind in ((29, "pth_to_pth"), (30, "pth_to_blind"), (31, "blind_to_blind")):
            scalar(r, "trace/hole_to_hole_spacing/"+kind, "min", .35 if extreme else .4 if auto else .3, "mm", kind+"_spacing")
        add(32, "trace/trace_to_board_edge", [c("inner", "min", .22 if extreme else .25, "mm"),
            c("outer", "min", .15 if extreme else .2, "mm")], {"inner": "copper_to_edge_inner", "outer": "copper_to_edge_outer"})
        for i in range(12):
            scalar(33+i, f"trace/smt_pad_position_tol/{i}", "max", [20, 25, 30][i%3] if extreme else
                ([25, 30, 40] if i >= 6 else [25, 30, 35])[i%3], "um")
            rules[f"trace/smt_pad_position_tol/{i}"]["selector"] = dict(
                pad_um=[0, 200] if i < 6 else [200, None], pad_shape="round" if i%6 < 3 else "rect",
                copper_um=[[0, 44], [44, 55], [55, None]][i%3], lower_exclusive=True, pad_upper_exclusive=i < 6)
        scalar(45, "trace/aoi_min_detect", "min", 8.1, "mil")
        scalar(46, "trace/etch_factor", "min", 4 if extreme else 3, "ratio", "etch_factor")
        scalar(47, "trace/copper_roughness", "max", 2.5 if extreme else 3 if auto else 4, "um", "copper_roughness_um")
        scalar(48, "trace/imaging", "enum", ["LDI激光成像"])
        scalar(49, "trace/additive_process", "enum", ["mSAP工艺"])
        scalar(50, "lamination/dielectric_thickness_tol", "enum", ["IPC4101 classB"])
        scalar(51, "lamination/layer_registration", "max", .075 if extreme else .1, "mm")
        scalar(52, "lamination/rigid_squeeze", "max", .5, "mm")
        scalar(53, "lamination/board_thickness", "range", [.3, 5 if extreme else 3.5], "mm", "board_thickness")
        scalar(54, "lamination/inner_oxidation", "range", [.05, 3], "mm")
        add(55, "lamination/board_thickness_tolerance", [c("deviation", "max", .05 if extreme else .06, "mm", when={"nominal_mm": [0, .6]}),
            c("deviation_percent", "max", 8 if extreme else 10, "percent", when={"nominal_mm": [.6, None]}, lower_exclusive=True)])
        scalar(56, "lamination/warpage", "max", .35 if extreme else .5 if auto else .75, "percent", "warpage_percent")
        scalar(57, "lamination/vacuum_fill", "min", 95 if auto or extreme else 90, "percent")
        scalar(58, "drill/min_mech_drill", "min", .15 if extreme else .2, "mm", "min_mech_drill")
        scalar(59, "drill/max_mech_drill", "max", 7.3 if extreme else 6.5, "mm", "max_mech_drill")
        scalar(60, "drill/laser_registration", "max", .025, "mm")
        scalar(61, "drill/min_laser_via", "min", .075 if extreme else .08, "mm", "min_laser_via")
        scalar(62, "drill/min_laser_blind", "min", .075 if extreme else .1 if auto else .09, "mm", "min_laser_blind")
        add(63, "drill/laser_dielectric_limit", [c("dielectric", "max", d, "mm", when={"hole_mm": [h, h]}) for h,d in
            zip((.09, .1, .114), (.072, .08, .091) if extreme else (.063, .07, .08))])
        for r, key, limits in ((64, "annular_ring_mech", [.065, .115, .13] if extreme else [.075, .125, .14]),
                              (65, "annular_ring_laser", [.065, .105, .115] if extreme else [.075, .115, .125])):
            add(r, "drill/"+key, [c("value", "min", v, "mm", when={"copper_um": [lo, hi]}, lower_exclusive=True)
                for lo,hi,v in zip((0,35,45), (35,45,55), limits)])
            rules["drill/"+key]["design_fields"] = dict(value="min_annular_ring" if key.endswith("mech") else "min_annular_ring_laser")
            rules["drill/"+key]["context_fields"] = dict(copper_um="copper_um")
        scalar(66, "drill/pth_drill_tol", "max", .05 if extreme else .075, "mm")
        scalar(67, "drill/npth_drill_tol", "max", .025 if extreme else .05, "mm")
        scalar(68, "drill/hole_wall_roughness", "max", 20 if extreme else 25 if auto else 30, "um")
        scalar(69, "drill/hole_position_tol", "max", .05 if extreme else .075, "mm")
        scalar(70, "drill/npth_to_edge", "min", .25, "mm", "npth_to_edge")
        add(71, "drill/via_diameter_tol", [c("value", "max", .075, "mm", when={"hole_mm": [0,.7]})])
        scalar(72, "drill/mech_aspect_ratio", "max", 20 if extreme else 8, "ratio")
        scalar(73, "drill/backdrill_stub", "range", [.05, .3 if extreme else .35], "mm", "backdrill_stub_mm")
        scalar(74, "drill/half_hole_tolerance", "max", .075, "mm")
        scalar(75, "drill/hdi_registration", "max", .075 if extreme else .1, "mm")
        scalar(76, "drill/press_fit_tolerance", "max", .025, "mm", "press_fit_tolerance_mm")
        add(77, "plating/class1", [c("copper", "min", 15 if extreme else 13, "um"), c("line", "min", 3, "mil"), c("space", "min", 3, "mil")])
        for r, cls, single, mean in ((78,2,18,20),(79,3,20,25)):
            add(r, f"plating/class{cls}", [c("single", "min", single, "um"), c("mean", "min", mean, "um")])
        if extreme:
            evidence(80, "plating/blind_via_fill_aspect", "Excel时间01:01:00，不自动恢复为1:1；需确认深径比定义与原始比值")
        else:
            scalar(80, "plating/blind_via_fill_aspect", "max", .8, "ratio", note="最大深径比；量测需明确孔深/孔径定义")
        scalar(81, "plating/blind_via_fill_rate", "min", 98 if extreme else 95 if auto else 90, "percent")
        add(82, "plating/blind_via_fill_dimple", [c("inner", "max", 10 if extreme else 15, "um"), c("outer", "max", 15 if extreme else 18, "um")])
        scalar(83, "plating/plating_uniformity", "max", 5 if extreme else 6, "um")
        scalar(84, "plating/pth_aspect_ratio", "max", 8 if extreme else 6, "ratio", "pth_aspect_ratio")
        for r, name, limit in ((85,"inner",13 if extreme else 15),(86,"outer",20 if extreme else 25)):
            add(r, "plating/dimp_bump_"+name, [c("dimple", "max", limit, "um"), c("bump", "max", limit, "um")])
        scalar(87, "plating/outer_copper", "enum", [1,2,3], "oz")
        for r in range(88,96):
            scalar(r, f"impedance/tolerance_{r}", "max", 8 if extreme else 10, "percent")
            rules[f"impedance/tolerance_{r}"]["selector"] = dict(nominal_ohm=([50,None] if r==88 else
                [[50,60],[60,70],[70,80],[80,90],[90,100],[100,150],[150,180]][r-89]))
        scalar(96, "impedance/below_50", "max", 4 if extreme else 5, "ohm")
        rules["impedance/below_50"]["selector"] = dict(nominal_ohm=[0,50],upper_exclusive=True,lower_exclusive=True)
        scalar(97, "impedance/high_speed", "max", 5 if extreme else 7, "percent")
        scalar(98, "plug_hole/ink_types", "enum", ["防焊塞孔","树脂塞孔"])
        for r, name, thk, lo, hi in ((99,"soldermask",.5,.2,.6 if extreme else .45), (100,"resin",.3,.15,.7 if extreme else .5)):
            add(r, "plug_hole/"+name+"_plug_min", [c("thickness", "min", thk, "mm"), c("diameter", "range", [lo,hi], "mm")])
        scalar(101, "plug_hole/ink_plug_depth", "min", 100 if extreme else 80 if auto else 70, "percent", "ink_plug_depth_percent")
        scalar(102, "plug_hole/resin_plug_depth", "min", 100 if extreme else 90, "percent", "resin_plug_depth_percent")
        scalar(103, "plug_hole/resin_plug_cap_copper", "min", 12 if extreme else 5, "um")
        scalar(104, "plug_hole/plug_colors", "enum", ["白色","黑色","绿色"])
        evidence(105, "plug_hole/plug_aspect_ratio", "Excel时间12:01/18:01；不得猜孔径:板厚或板厚:孔径，需板厂确认")
        scalar(106, "plug_hole/plug_alignment", "max", 2, "mil")
        evidence(107, "plug_hole/via_in_pad", "有空间且允许移孔方可满足；需工程确认，不等于任意盘中孔可制造")
        add(108, "solder_mask/ink_thickness_by_copper", [c("value", "range", [10, maximum], "um", when={"copper_oz": [oz,oz]})
            for oz,maximum in ((1,40),(1.5,50),(2,50))])
        add(109, "solder_mask/min_bridge_by_copper", [c("value", "min", v, "um", when={"copper_oz": [oz,oz], "color":color})
            for oz,green,black in ((1,55,75),(1.5,80,90),(2,90,100)) if extreme for color,v in (("绿色",green),("黑色",black))] if extreme else
            [c("value", "min", v, "um", when={"copper_oz": [oz,oz], "color":color})
             for oz,green,black in ((1,64,90),(1.5,90,100),(2,100,115)) for color,v in (("绿色",green),("黑色",black))])
        scalar(110, "solder_mask/min_opening", "min", .15 if extreme else .2, "mm", "solder_mask_opening")
        scalar(111, "solder_mask/opening_tolerance", "max", 20 if extreme else 30, "um")
        scalar(112, "solder_mask/registration", "max", 20 if extreme else 25, "um")
        add(113, "solder_mask/colors_gloss", [c("color","enum",["黑色","绿色","蓝色"]),c("gloss","enum",["亮光","哑光"])])
        finishes = {
            "ENIG": dict(gold=[.05,.08] if auto or extreme else [.03,.06], nickel=[6,8] if extreme else [3,6]),
            "hard_gold": dict(gold=[.8,2] if extreme else [.1,1], nickel=[2.54,10]),
            "ENEPIG": dict(gold=[.05,.1] if auto or extreme else [.03,.1], palladium=[.05,.1] if auto or extreme else [.03,.1], nickel=[3,8]),
            "OSP": dict(film=[.15,.6]), "immersion_tin": dict(film=[1,1.5])}
        for r,(finish,metals) in enumerate(finishes.items(),114):
            add(r, "surface_finish/"+finish, [c(m,"range",bounds,"um") for m,bounds in metals.items()])
        scalar(119, "surface_finish/shelf_life", "max", 365, "day", note="拆包前OSP/沉锡/沉金，其他工艺需确认")
        evidence(120, "surface_finish/gold_finger", "高寿命建议Au>=2.5um是待确认建议，不能替代电金能力上限")
        add(121, "silkscreen/min_line_width", [c("value","min",5 if extreme else 6,"mil",when={"method":"screen"}),
            c("value","min",3 if extreme else 3.5,"mil",when={"method":"inkjet"})])
        add(122, "silkscreen/min_clearance", [c("value","min",3.5 if extreme else 6,"mil",when={"method":"screen"}),
            c("value","min",3 if extreme else 4,"mil",when={"method":"inkjet"})])
        scalar(123, "silkscreen/min_to_solder_mask", "min",6,"mil","silkscreen_to_mask")
        scalar(124, "silkscreen/copper_substrate_clearance", "min",6,"mil")
        add(125, "silkscreen/min_char_size", [c("height","min",28,"mil",when={"method":"screen"}),
            c("height","min",20 if extreme else 22,"mil",when={"method":"inkjet"})], note="新版仅给字高，未臆造字符最小宽度")
        scalar(126, "silkscreen/min_to_outline", "min",8,"mil","silkscreen_to_outline")
        scalar(127, "silkscreen/ink_max_thickness", "max",.8,"mil")
        scalar(128, "silkscreen/ink_min_thickness", "min",.4,"mil")
        scalar(129, "silkscreen/colors", "enum",["黑色","黄色"] if extreme else ["白色"])
        scalar(130, "routing/min_routing_width", "min",1 if extreme else 1.2,"mm","min_routing_width")
        scalar(131, "routing/vcut_to_copper", "min",.3 if extreme else .35,"mm","vcut_to_copper_mm")
        add(132, "routing/mouse_bites", [c("bridge","min",1.5 if extreme else 2,"mm"),
            c("diameter","max" if extreme else "gt",.35,"mm"),c("wall_gap","min",.25 if extreme else .4,"mm")],
            note="原表常规孔径>0.35与极限<=0.35方向不同，照录并需工程复核")
        scalar(133, "routing/outline_tolerance", "max",.075 if extreme else .1,"mm","outline_tolerance")
        pair(134, "routing/min_board_size", "min_pair",[2,2] if extreme else [3,3],"board_size")
        scalar(135, "routing/min_inner_radius", "min",.4 if extreme else .5,"mm","inner_radius_mm")
        scalar(136, "routing/countersink_tolerance", "max",.075 if extreme else .1,"mm")
        evidence(137, "routing/step")
        scalar(138, "routing/marking", "enum",["镭雕二维码","喷印二维码"])
        scalar(139, "test/min_pad_2wire", "min",.1 if extreme else .12,"mm","test_pad_2wire")
        for r,name in ((140,"outgoing"),(141,"reliability"),(142,"shipment_report")):
            evidence(r,"test/"+name)
        scalar(143,"test/flying_probe_min_pad","min",.05,"mm","flying_probe_pad_mm")
        scalar(144,"test/impedance_method","enum",["板内","阻抗条"])
        scalar(145,"tolerance/default_outline","max",.075 if extreme else .1,"mm")
        for r,name in enumerate(("materials","insertion_loss","return_loss","crosstalk","glass_skew","current_capacity","ir_drop","pdn"),146):
            evidence(r,"signal_integrity/"+name,"无数值/完整测试合同不判SI/PI合格；需仿真/测试证据和项目标准")
        add(154,"reliability/thermal_stress",[c("temperature","min",288,"C"),c("duration","min",10,"s"),c("cycles","min",3,"count")])
        evidence(155,"reliability/solderability")
        scalar(156,"reliability/ionic_cleanliness","max",.387 if extreme else .7,"ug_NaCl/cm2")
        evidence(157,"reliability/sir")
        evidence(158,"reliability/insulation")
        scalar(159,"reliability/voltage","range",[500,1000],"V")
        evidence(160,"reliability/temperature_cycle","原文双85%与温度循环名称不一致，不能当成冷热循环条件；需完整试验合同")
        evidence(161,"reliability/appearance","客户标准优先；无客户标准时按原表IPC二级/三级，不静默改为车规三级")
        scalar(162,"reliability/peel_strength","gt",1.05,"kg/cm")
        scalar(163,"reliability/salt_spray","min",48,"hour")
        add(164,"reliability/hast",[c("humidity","range",[65,100],"percent"),c("pressure","range",[0,.203],"MPa")],note="只核设备范围；不证明产品已通过HAST")
        add(165,"reliability/thermal_shock",[c("high","range",[50,200],"C"),c("low","range",[-80,50],"C")],note="设备温度范围不是产品验收周期；需报告")
        evidence(166,"reliability/caf","原文双85%需确认温湿度、偏压、时长与判定标准")
        for r,name in ((167,"embedded_copper"),(168,"embedded_components")):
            evidence(r,"special_process/"+name)
        for start,section,names in (
            (169,"certification",("iso9001","iatf16949","iso14001","ul","rohs_reach_halogen","imds","ppap","mes","4m","ppm","rework")),
            (180,"process_control",("cleanroom","spc","fai","avi")),
            (184,"laboratory",("microsection","sem_edx","ionic_tester","tdr","sir_caf","environment_chambers")),
            (190,"packaging",("vacuum","storage","shelf_life","esd","moisture_card")),
            (195,"delivery",("dfm_report","eq_response","sample_lead_time","production_lead_time","yield")),
            (200,"general_control",("spc_msa","scale","coupons","first_last_inspection","registration_avi","change_control","copper_roughness")),
            (207,"rigid_control",("backdrill","vcut","press_fit","hdi","heavy_copper","warpage"))):
            for r,name in enumerate(names,start):
                evidence(r,section+"/"+name)
        # Replace only unambiguous numeric supplemental cells. Notes remain advice.
        scalar(206,"general_control/copper_roughness","max",2.5 if extreme else 3 if auto else 4,"um")
        scalar(207,"rigid_control/backdrill","range",[.05,.3 if extreme else .35],"mm")
        add(208,"rigid_control/vcut",[c("remaining","min",.1 if extreme else .3,"mm"),c("tolerance","max",.075 if extreme else .1,"mm")])
        scalar(209,"rigid_control/press_fit","max",.025,"mm")
        scalar(210,"rigid_control/hdi","range",[1,24 if extreme else 18],"count",note="Any-layer层数范围，叠层结构及阶数需工程确认")
        scalar(211,"rigid_control/heavy_copper","max",4 if extreme else 3 if auto else 2,"oz")
        add(212,"rigid_control/warpage",[c("value","max",.35 if extreme else .5,"percent",when={"thickness_mm":[.5,None]}),
            c("value","max",.5 if extreme else .75,"percent",when={"thickness_mm":[0,.5]},upper_exclusive=True)])
        # Quick checklist is advisory and sometimes conflicts with the main sheet.
        for row in sheets[2]["rows"]:
            if row["row"] < 3:
                continue
            cells=row["cells"]
            rules[f"design_checklist/{cells[0]}"] = dict(label=cells[2],category=cells[1],source_sheet=sheets[2]["title"],
                source_row=row["row"],source_value=cells[2],reference_only=True,mode="evidence",criteria=[],design_fields={},
                note="设计建议，不覆盖主表板厂能力；不同数值保留两套出处，需工程确认",required_data="逐项设计评审及仿真/检验/协议依据")

        # Legacy geometry API consumes these nodes; keep it synchronized, not a
        # second stale database. Complex/color/copper-dependent values stay typed.
        cap = dict(inspection_rules=rules)
        def put(section,key,value): cap.setdefault(section,{})[key]=value
        def node(value,unit): return dict(value=value,unit=unit)
        for path,rule in rules.items():
            parts=path.split("/");cs=rule["criteria"]
            if len(parts)==2 and len(cs)==1 and not cs[0].get("when") and cs[0]["op"] in ("min","max","min_pair","max_pair"):
                put(parts[0],parts[1],node(cs[0]["limit"],cs[0]["unit"]))
        put("trace","min_line_spacing_by_copper",[dict(copper_min_um=lo,copper_max_um=hi,
            line_um=rules[f"trace/min_line_spacing_by_copper/{i}"]["criteria"][0]["limit"]*1000,
            space_um=rules[f"trace/min_line_spacing_by_copper/{i}"]["criteria"][1]["limit"]*1000)
            for i,(lo,hi) in enumerate(((0,25),(25,35),(35,52),(52,70),(70,87),(87,105)))])
        put("trace","line_width_tolerance",[dict(width_min_um=lo,**({"width_max_um":hi} if hi else {}),
            **{"tol_um" if i==0 else "tol_pct":rules[f"trace/line_width_tolerance/{i}"]["criteria"][0]["limit"]})
            for i,(lo,hi) in enumerate(((50,75),(75,100),(100,150),(150,None)))])
        put("trace","hole_to_hole_spacing",{k:node(.35 if extreme else .4 if auto else .3,"mm") for k in ("pth_to_pth","pth_to_blind","blind_to_blind")})
        put("trace","trace_to_board_edge",dict(inner=.22 if extreme else .25,outer=.15 if extreme else .2,unit="mm"))
        put("trace","smt_pad_position_tol",[dict(rule_path=f"trace/smt_pad_position_tol/{i}",**rules[f"trace/smt_pad_position_tol/{i}"]["selector"],
            tol_um=rules[f"trace/smt_pad_position_tol/{i}"]["criteria"][0]["limit"]) for i in range(12)])
        put("lamination","board_thickness",dict(min_mm=.3,max_mm=5 if extreme else 3.5))
        put("lamination","dielectric_thickness_tol",dict(value="IPC4101 classB"))
        for key in ("annular_ring_mech","annular_ring_laser"):
            put("drill",key,dict(value=None,unit="mm",by_copper=[dict(copper_max_um=c["when"]["copper_um"][1],value=c["limit"],unit="mm")
                for c in rules["drill/"+key]["criteria"]],note="按所在铜层成品铜厚选档；>55um无数据，不外推"))
        put("drill","laser_dielectric_limit",[dict(hole_um=h*1000,dielectric_max_um=d*1000) for h,d in zip((.09,.1,.114),(.072,.08,.091) if extreme else (.063,.07,.08))])
        for key,limit in (("pth_drill_tol",.05 if extreme else .075),("npth_drill_tol",.025 if extreme else .05)):
            put("drill",key,dict(round_mm=limit,note="仅圆孔，原表未给槽长/槽宽公差"))
        put("drill","hole_position_tol",[dict(tol_mm=.05 if extreme else .075)])
        put("plating","blind_via_fill_dimple",dict(value=None,unit="um",inner=10 if extreme else 15,outer=15 if extreme else 18))
        put("plating","blind_via_fill_aspect",dict(value=None if extreme else .8,unit="ratio",definition="depth/diameter",comparison="max",
            note="极限原值是Excel时间，待确认" if extreme else "最大镭射盲孔填孔纵横比"))
        for key,thk,lo,hi in (("soldermask_plug_min",.5,.2,.6 if extreme else .45),("resin_plug_min",.3,.15,.7 if extreme else .5)):
            put("plug_hole",key,dict(board_thickness_mm=thk,hole_mm=lo,hole_max_mm=hi))
        put("plug_hole","ink_types",["防焊塞孔","树脂塞孔"])
        put("plug_hole","plug_colors",["白色","黑色","绿色"])
        put("plug_hole","plug_aspect_ratio",dict(value=None,unit="ratio",note="Excel时间12:01/18:01；定义及数值待确认"))
        put("solder_mask","min_bridge_by_copper",[dict(copper_oz=oz,value=max(g,b),unit="um",by_color={"绿色":g,"黑色":b},
            note="未指定颜色时按已知颜色中较严值初筛，蓝油无对应能力需复核") for oz,g,b in
            (((1,55,75),(1.5,80,90),(2,90,100)) if extreme else ((1,64,90),(1.5,90,100),(2,100,115)))])
        put("solder_mask","ink_thickness_by_copper",[dict(copper_oz=o,min_um=10,max_um=m) for o,m in ((1,40),(1.5,50),(2,50))])
        for finish,metals in finishes.items(): put("surface_finish",finish,{m+"_um":v for m,v in metals.items()})
        for key,val in (("min_line_width",5 if extreme else 6),("min_clearance",3.5 if extreme else 6)):
            put("silkscreen",key,node(val,"mil"))
        put("silkscreen","min_char_size",dict(height_mil=28,note="只给丝印字高；喷印见inspection_rules，未提供字宽"))
        result[level]=cap
    return result


def convert(workbook, previous):
    import openpyxl
    wb=openpyxl.load_workbook(workbook,data_only=True,read_only=True)
    try:
        sheets=[dict(title=s.title,rows=[dict(row=index,cells=[serial(v) for v in row])
            for index,row in enumerate(s.iter_rows(values_only=True),1) if any(v is not None for v in row)]) for s in wb]
    finally: wb.close()
    if len(sheets)!=3 or sheets[0]["rows"][-1]["row"]!=212 or len(sheets[2]["rows"])!=23:
        raise ValueError("工作簿结构变化，需人工复核转换映射")
    db=deepcopy(previous)
    db["meta"].update(revision="2026-08-31-import-2026-12-04",rigid_source_sha256=hashlib.sha256(Path(workbook).read_bytes()).hexdigest(),
        rigid_source_workbook=Path(workbook).name,rigid_source_sheets=sheets,
        rigid_import_note="新增/补充指标按原说明作为待板厂确认参考；Excel时间/5%%等异常保留原值，禁止猜测；软板未由本硬板表更新")
    db["meta"]["source_files"]=list(dict.fromkeys(db["meta"].get("source_files",[])+[Path(workbook).name]))
    db["board_types"]["rigid"].update(build_rigid(sheets))
    return db


def main():
    import yaml
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook",type=Path)
    parser.add_argument("--yaml",type=Path,default=ROOT/"config/suppliers/pcb/pcb_capability_hongban.yaml")
    parser.add_argument("--out",type=Path,default=ROOT/"output/hongban/audit")
    parser.add_argument("--write",action="store_true")
    args=parser.parse_args()
    before=args.yaml.read_bytes();old=yaml.safe_load(before)
    new=convert(args.workbook,old)
    args.out.mkdir(parents=True,exist_ok=True)
    backup=args.out/"pcb_capability_hongban.before.yaml"
    if not backup.exists(): backup.write_bytes(before)
    report=dict(source_sha256=new["meta"]["rigid_source_sha256"],
        rules_per_level={level:len(new["board_types"]["rigid"][level]["inspection_rules"]) for level in LEVELS},
        flex_unchanged=old["board_types"]["flex"]==new["board_types"]["flex"],source_sheets=[s["title"] for s in new["meta"]["rigid_source_sheets"]])
    def diff(a,b,path=""):
        if a==b:return []
        if isinstance(a,dict) and isinstance(b,dict):
            return [v for k in sorted(set(a)|set(b)) for v in diff(a.get(k),b.get(k),path+"/"+k)]
        return [dict(path=path,before=a,after=b)]
    baseline=yaml.safe_load(backup.read_bytes())
    changes=diff(baseline["board_types"]["rigid"],new["board_types"]["rigid"])
    (args.out/"changes.json").write_text(json.dumps(dict(summary=report,changes=changes),ensure_ascii=False,indent=2),encoding="utf-8")
    if args.write:
        args.yaml.write_text("# 红板PCB能力库：硬板08-31逐行转录；软板保留旧来源。\n"+yaml.safe_dump(new,allow_unicode=True,sort_keys=False,width=120),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
