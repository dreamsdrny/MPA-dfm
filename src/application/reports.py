"""Report use cases: snapshot first, verify sources, delegate format writing."""
from pathlib import Path
from tempfile import mkdtemp

from src.adapters import reports
from src.application.manufacturing import require_project_sources
from src.infrastructure.snapshots import copy_request, verify_sources
from src.adapters.workbench_report import REPORT_FORMATS, REPORT_LABELS, default_report_name
from src.domain.report_sheets import (OPTIONAL_SHEETS, OPTIONAL_SHEET_TITLES, excluded_sheets,
                                      normalize_selection)
from src.domain.report_content import (CONTENT_OPTIONS, DEFAULT_CONTENT, describe_content, full_content,
                                       normalize_content)
from src.domain.verdict import VERDICT_LABELS
from src.adapters.coordination_report import STATUS_LABELS
from src.domain.report_naming import delivery_report_name, report_source

__all__ = ["OPTIONAL_SHEETS", "OPTIONAL_SHEET_TITLES", "REPORT_FORMATS", "REPORT_LABELS", "STATUS_LABELS",
           "VERDICT_LABELS", "CONTENT_OPTIONS", "DEFAULT_CONTENT", "describe_content", "full_content",
           "normalize_content", "default_report_name", "excluded_sheets", "export_brd_report",
            "export_coordination", "export_report", "normalize_selection", "preview_coordination",
            "delivery_report_name", "report_source"]


def export_report(kind, path, pcb=None, smt=None, board_meta=None):
    pcb, smt, board_meta = copy_request((pcb, smt, board_meta))
    if kind=="pcb":smt=None
    if kind=="smt":pcb=None
    meta = board_meta or {}
    if pcb and pcb.get("analysis_mode") in ("gerber_only", "odb_only", "gerber_odb", "ipc2581_only"):
        target = Path(path).resolve()
        for source in pcb.get("input_fingerprints", []):
            original = Path(source["path"])
            if target == original or (original.is_dir() and target.is_relative_to(original)):
                raise ValueError("Gerber 报告不能覆盖输入文件或写入输入底片目录")
    if meta.get("brd_path"):
        from src.application.board_inputs import content_sha256
        actual = content_sha256(meta["brd_path"])
        for name, result in (("pcb", pcb), ("smt", smt)):
            if kind in (name, "dfm") and result and result.get("input_brd_sha256") != actual:
                raise ValueError("当前 BRD 与分析快照不一致，请重新分析")
    return reports.export_workbench(kind, path, pcb=pcb, smt=smt, board_meta=board_meta)


def export_brd_report(bundle, out_dir, base_name="BRD分析报告", formats=None):
    bundle = copy_request(bundle)
    verify_sources(bundle.get("input_fingerprints") or [])
    from src.infrastructure.staging import stage_outputs
    from src.adapters.staged_workbooks import prepare_workbooks
    return stage_outputs(out_dir, lambda temp: reports.export_brd(bundle, temp, base_name, formats),
                         lambda: verify_sources(bundle.get("input_fingerprints") or []), prepare=prepare_workbooks)


def export_coordination(project, path):
    project = copy_request(project)
    require_project_sources(project)
    from src.infrastructure.staging import stage_outputs
    from src.adapters.staged_workbooks import prepare_workbooks
    target = Path(path).resolve()
    return stage_outputs(target.parent, lambda temp: reports.export_manufacturing(project, Path(temp) / target.name),
                         lambda: require_project_sources(project), prepare=prepare_workbooks)


def preview_coordination(project, refdes=""):
    project = copy_request(project)
    require_project_sources(project)
    folder = Path(mkdtemp(prefix="evan-manufacturing-preview-"))
    return reports.preview_manufacturing(project, folder / "preview.html", refdes)


def write_geometry_template(board_path, directory, path):
    import json
    from src.pcb_geometry_data import geometry_template
    from src.infrastructure.publication import publish_files
    from tempfile import TemporaryDirectory
    data = geometry_template(board_path, directory)
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".geometry-template-", dir=target.parent) as temp:
        staged = Path(temp) / target.name
        staged.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        publish_files([(staged, target)])
    return str(target)


def export_store_report(bundle, out_dir):
    from src.adapters.store_report import write_report
    bundle = copy_request(bundle)
    verify_sources(bundle.get("input_fingerprints", []))
    from src.infrastructure.staging import stage_outputs
    return stage_outputs(out_dir, lambda temp: write_report(bundle, temp),
                         lambda: verify_sources(bundle.get("input_fingerprints", [])))


def write_smt_template(brd_path, path):
    import json
    from src.application.smt_workflow import evidence_template
    from src.infrastructure.staging import stage_outputs
    sources = capture_template_sources(brd_path)
    data = evidence_template(brd_path)
    target = Path(path).resolve()
    def generate(temp):
        staged = Path(temp) / target.name
        staged.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(staged)
    return stage_outputs(target.parent, generate, lambda: verify_sources(sources))


def capture_template_sources(brd_path):
    from src.infrastructure.snapshots import capture_sources
    return capture_sources([brd_path])


def export_design_reports(design_path, result, directory, board_meta=None, sources=()):
    """Legacy CLI output set with the same exclusive publication as the GUI."""
    import json
    from src.infrastructure.snapshots import capture_sources
    from src.infrastructure.staging import stage_outputs
    from src.adapters.pcb_report import generate_dfm_excel, generate_dfm_text
    result,board_meta=copy_request((result,board_meta or {}))
    sources=list(sources) or capture_sources([design_path])
    verify_sources(sources)
    names=("dfm_analysis.json","dfm_report.xlsx","dfm_report.txt")
    targets=[Path(directory).resolve()/name for name in names]
    if Path(design_path).resolve() in targets:raise ValueError("报告输出不能覆盖设计输入")
    if any(path.exists() for path in targets):
        raise FileExistsError("报告目标已存在，未覆盖；请选择新的输出目录")
    def generate(folder):
        paths=[Path(folder)/name for name in names]
        paths[0].write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2,default=str),encoding="utf-8")
        generate_dfm_excel(result,str(paths[1]),board_meta)
        generate_dfm_text(result,str(paths[2]),board_meta)
        return tuple(map(str,paths))
    return stage_outputs(directory,generate,lambda:verify_sources(sources))


def write_assembly_rule_template(path):
    import json
    from src.infrastructure.publication import publish_files
    from tempfile import TemporaryDirectory
    from src.domain.smt_multireport import NUMERIC_RULES, OTHER_RULES
    from src.domain.smt_pad_integrity import NUMERIC_RULES as PAD_RULES
    from src.domain.smt_report_extensions import NUMERIC_RULES as EXT_RULES, OTHER_RULES as EXT_OTHER
    data={"schema_version":1,"assembly_rules":{"source":"","revision":"","via_in_pad_policy":"review",
        "wave_solder_applicable":None,"transport_axis":None,
        **{key:None for key in ("toe_max_mm","paste_spacing_mm","test_to_silk_mm","mark_like_pad_mm",
            "mark_mask_clearance_mm","opposite_side_clearance_mm","board_width_min_mm","board_width_max_mm","edge_gap_max_mm",
            "pth_to_opposite_smd_mm","mounting_clearance_mm","heel_min_mm","thermal_halo_mm","thermal_copper_ratio_max",
            "thermal_imbalance_max","panel_rib_min_mm")}, **{key:None for key in sorted(NUMERIC_RULES | OTHER_RULES | PAD_RULES | EXT_RULES | EXT_OTHER)}}}
    target=Path(path).resolve()
    target.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix=".assembly-template-",dir=target.parent) as temp:
        staged=Path(temp)/target.name
        staged.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        publish_files([(staged,target)])
    return str(target)


def write_step_model_template(brd_path,step_path,path):
    """Hash-bind empty confirmation template, never invent a mechanical body."""
    import json
    from tempfile import TemporaryDirectory
    from src.adapters.smt_evidence import sha256_file
    from src.infrastructure.publication import publish_files
    from src.adapters.step_reader import parse_step
    inventory=parse_step(step_path)
    data=dict(schema_version=1,unit="mm",coordinate_system="brd",alignment_confirmed=False,
              brd_sha256=sha256_file(brd_path),step_sha256=sha256_file(step_path),components=[],
              note="经CAD/工程确认填refdes、side、step_product、outline、height_mm、source、confirmed；不能用STP点集合外接盒代替本体",
              available_step_products=inventory["products"])
    target=Path(path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix=".step-template-",dir=target.parent) as folder:
        staged=Path(folder)/target.name;staged.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        publish_files([(staged,target)])
    return str(target)


def write_pcba_reference_template(path, result=None):
    """Blank requirements, hash-bound to the analyzed geometry when available."""
    import json
    from tempfile import TemporaryDirectory
    from src.infrastructure.publication import publish_files
    binding = next((r.get("geometry_sha256", "") for r in (result or {}).get("geometry_coverage", [])
                    if r.get("rule") == "pcba_geometry_binding"), "")
    data = dict(pcba_requirements=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False,
        geometry_sha256=binding, source="", revision="", components=[], pads=[], bodies=[], shields=[],
        laser_regions=[],thermal_pads=[],test_pads=[],traces=[],panel=None,silk_smd={},
        white_oil_regions=[],silkscreen_inventory=dict(confirmed=False,source='',complete=dict(TOP=False,BOTTOM=False),records=[]),
        paste_via_policy={},complete=dict(holes=False,traces=False,test_pads=False)))
    data["_instructions"] = [
        "从当前来源分析结果导出模板；geometry_sha256绑定几何，仍需人工确认同版/毫米坐标对齐，再设alignment_confirmed:true。",
        "components: refdes,side,confirmed:true,expected_package,source；可选outline用于定位。不得把MPN当封装。",
        "pads: refdes,pin,side,confirmed:true,source；smd:true+expected_outline检查缺铜盘。",
        "Gasket: min_width_mm,width_direction:[x,y]；后跟: heel_max_mm,lead_outline,toe_direction:[x,y]。均须真实Datasheet依据。",
        "屏蔽罩焊盘: pads中role:shield；工艺证据仍需逐孔resin_filled/capped/process_source。",
        "bodies: refdes,side,outline,spacing_mm,confirmed:true,source；shields: refdes,side,outline,reference_outline,max_offset_mm,reference_source,confirmed:true,source。",
        "side为TOP/BOTTOM；不填假数据；当前PCB仍显示缺失项。通过工艺/对象配置导入后重新分析。",
        "0.0.3: laser_regions需outline/min_size_mm/no_via/no_trace/test_clearance_mm；flatness_assessment:{confirmed,source,conforms}，无孔不证明表面平整。",
        "thermal_pads需refdes/pin/side/ground_net/via_policy(required_open/required_filled_capped/forbidden)/min_via_diameter_mm；void_ratio_max用0..1；void_evidence:{method:xray,value,confirmed,source}。",
        "test_pads需outline/net/measurement_basis(copper_edge或mask_opening_edge)/same_net_min_mm/different_net_min_mm；开窗口径需opening_outline；component_height_max_mm限定时，components要height_mm和height_source。",
        "bodies可填写edge_min_mm检查本体到当前实际板框；spacing_mm是本体间距，均需confirmed/source。",
        "panel:{is_panel,outline,assembly_sides,marks_complete,min_count,center_to_edge_mm,asymmetric_required,confirmed,source,marks:[{id,side,x_mm,y_mm,confirmed,source}]}；单板Mark不代替Panel。",
        "silk_smd:{min_clearance_mm,confirmed,source}检查丝印到明确SMD铜盘；未配置限值时仅报实际重叠候选；不能用阻焊开窗替代铜盘。",
        "complete仅在已确认完整清单时设true；hole_attributes逐孔ID可填kind:via/plated/resin_filled/capped/process_source；不凭Via名字猜孔径或塞孔工艺。"]
    data['_instructions'] += [
        '0.0.4: test_pads.min_contact_mm逐点审核实际开窗铜的保守可接触直径；所有点的通过/失败/缺资料列于测试点尺寸审核。',
        '0.0.5: 层数参考范围通过改为资料提示；BRD孔壁约束只保留一条“约束设置/需复核”；joint_ipc_unconnected/joint_pad_copper/joint_hole_process的review记录聚合为分析依据观察项；Excellon精确刀具直径按刀具聚合，不再按每孔重复。',
        '0.0.6: 按BRD对象START_LAYER_NAME/END_LAYER_NAME区分通孔L1-LN、盲孔一端到外层、埋孔两端内层；新增“孔类型与信号连接”表，按孔型/跨层/刀具/网络汇总；VIA_LIST焊盘栈定义不当作已放置过孔。',
        '0.0.7: evan_holes.csv 补写 IS_THROUGH 与 HOLE_TYPE（through/blind/buried），不再输出空字段；孔型仍以对象起止层为准。',
        '0.0.8: 修复导出的 HOLE_TYPE 在回读时被历史 VIA/PIN 兼容逻辑丢弃；显式 through/blind/buried 现在参与孔型判定，冲突值保持 unknown；层数缺失时用层名数补齐。',
        '0.0.9: 独立 Gerber 分析默认不读取/不要求 Excellon；未提供钻孔时钻孔覆盖记为 not_applicable，钻孔能力占位不进入报告；仅显式 drill_directory/drills 或 drill_checks=true 才执行。BRD原生NC和显式钻孔仍保留检查。',
        '0.1.0: 新增SMD焊盘锡膏覆盖检查 smd_paste_coverage；按同面最终锡膏与SMD铜盘面积覆盖比例，未配置阈值只出复核候选，smd_paste_coverage_min配置后才按不符合。',
        '0.1.1: assembly_rules 模板补上 smd_paste_coverage_min 空位，保证导出的模板与校验字段一致；规则行为不变。',
        'components可填silkscreen_required/dnp/outline或x_mm/y_mm；silkscreen_inventory:{confirmed,source,complete:{TOP,BOTTOM},records:[{text,side,confirmed}]}，Gerber描画不等于完整文字。',
        'white_oil_regions:[{id,side,process:white_oil,outline,min_clearance_mm,confirmed,source}]，同面本体bodies和真实traces分别检查，不凭白色矩形猜用途。',
        'pads可填width_min_mm/width_max_mm/length_min_mm/length_max_mm及width_direction；paste_via_policy:{forbidden,confirmed,source}需当前批准策略。']
    data['_instructions'].append('pads.via_in_pad_policy可为review/forbidden/filled_capped_only；当前位号Pin批准策略，不与thermal_pads.required_open混用。')
    # Instructions live outside the options object and are not interpreted.
    document = dict(geometry_options={"pcba_requirements": data["pcba_requirements"]}, instructions=data["_instructions"])
    target = Path(path).resolve()
    for source in (result or {}).get("input_fingerprints", []):
        original = Path(source["path"]).resolve()
        if target == original or original.is_dir() and target.is_relative_to(original):
            raise ValueError("PCBA模板不能覆盖输入资料")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pcba-template-", dir=target.parent) as temp:
        staged = Path(temp)/target.name
        staged.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        publish_files([(staged, target)])
    return str(target)
