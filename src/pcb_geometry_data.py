"""PCB 制造补充资料：显式路径、BRD 版本和坐标合同，不推测孔型/网络。"""
import hashlib
import json
import subprocess
from pathlib import Path


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_geometry_data(path, brd_path):
    """独立 JSON 可位于任意资料目录；相对路径相对于 JSON，而非程序目录。"""
    from src.resource_limits import read_bounded
    path = Path(path).resolve()
    data = json.loads(read_bounded(path, 16 * 1024 * 1024).decode("utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("PCB 几何补充资料需要 schema_version: 1")
    if data.get("brd_sha256", "").lower() != file_sha256(brd_path):
        raise ValueError("PCB 几何资料的 BRD SHA-256 与当前 BRD 不一致，请重新导出/确认资料")
    options = data.get("geometry_options", {})
    if not isinstance(options, dict):
        raise ValueError("geometry_options 必须为对象")
    options = dict(options)
    for key in ("drill_directory",):
        if options.get(key):
            target = Path(options[key])
            options[key] = str((target if target.is_absolute() else path.parent / target).resolve())
            if not Path(options[key]).is_dir():
                raise ValueError(f"{key}: 目录不存在")
    options["data_source"] = str(path)
    return options


def geometry_template(brd_path, drill_directory=""):
    """填写真实版本哈希，但绝不自动确认孔型、跨度、坐标或制程能力。"""
    from src.layout_drill import drill_files
    directory = Path(drill_directory).resolve() if drill_directory else None
    drills = {}
    if directory and directory.is_dir():
        drills = {p.relative_to(directory).as_posix(): dict(plated=None, process=None,
                  start_layer=None, end_layer=None, alignment_confirmed=False, nets={},
                  hole_attributes={})
                  for p in drill_files(directory)}
    return dict(schema_version=1, brd_sha256=file_sha256(brd_path),
                geometry_options=dict(drill_directory=str(directory) if directory else "",
                    drills=drills, hole_process_rules=dict(source="", large_hole_min_mm=None,
                        large_hole_diameter_compensation_mm=None, inner_copper_min_mm=None,
                        profile_copper_min_mm=None, overlap_policy=None, allow_stacked=None,
                        stacked_connection_layers=[]),
                    limits=dict(npth_to_copper_mm=None, pad_to_mask_clearance_mm=None),
                    copper_balance=dict(cell_mm=10, max_delta_percent=None),
                    object_rules=dict(pad_to_pad_mm=None, via_to_pad_mm=None, via_to_mask_mm=None,
                                      hole_to_unconnected_copper_mm=None, pad_to_mask_mm=None, paste_bridge=True),
                    pad_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False,
                                      complete=False, pads=[]),
                    via_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False,
                                      complete=False, vias=[]),
                     layer_roles={}, outline_role=None, native_odb_step=None, native_odb_alignment_confirmed=False, manufacturing_measurements=[], capability_inputs=[],
                    test_pad_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False, pads=[]),
                    trace_geometry=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False, traces=[]),
                    design_rules={},
                    component_bounds=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False,
                                          complete=False, bounds=[]),
                    component_packages={},
                    protective_tape=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False,
                                         critical_pads=[], regions=[]),
                    laser_mark_regions=dict(unit="mm", coordinate_system="gerber", alignment_confirmed=False, regions=[]),
                    panel_declaration=None),
                 _measurement_instructions=[
                     "capability_inputs支持能力库所有路径：capability_path/values/context/confirmed:true/source/scope；values每个字段均需{value,unit}。",
                     "参考项需supplier_confirmed:true及approval_source才可按板厂数值硬判；证据类需assessment:{conforms,acceptance_criteria,report_id}，始终保留人工复核。",
                    "manufacturing_measurements每条需capability_path/value/unit/source/scope/confirmed:true，来源应为真实文件/量测报告；不是软件默认值。",
                    "例如panel/max_set二维mm值、plug_hole/resin_plug_depth百分比、routing/min_routing_width毫米；不得把该示例当客户测量。",
                    "Coverlay仅接受X2 Coverlay面别，或layer_roles按相对文件名明确映射coverlay_top/coverlay_bottom，不能将普通阻焊改名冒充。",
                    "pad_geometry/trace_geometry用于Coverlay时需毫米/对齐确认及逐对象coverlay_open_required:true；测试点需明确2wire/4wire方式，不从锡膏圆形猜测。",
                    "内部设计规则(pcb_design_rules.yaml)默认执行；design_rules仅覆盖明确键，内部基线为建议复核，显式覆盖才硬判。",
                    "component_bounds需逐器件refdes/side/outline及明确ic/chip类别；component_packages为位号到封装字符串映射，不从焊盘尺寸猜封装。",
                    "protective_tape需关键焊盘id清单critical_pads与同面胶带覆盖区域regions；laser_mark_regions仅接受显式T面(top)白油块区域。",
                    "panel_declaration需布尔is_panel与flow_marks清单及来源；未声明拼版状态不从板框尺寸猜测。",
                    "缺数据时仍未获取/待复核；层偏、塞孔深度等需要生产实测，不从BRD/Gerber自动推算。"])


def ensure_geometry_folder(brd_path, gerber_dir="", editor_path="", force_export=False):
    """几何检查不可关闭。没有指定底片时必从当前 BRD 重新导出，不复用旧目录。"""
    if gerber_dir and not force_export:
        folder = Path(gerber_dir).resolve()
        if not folder.is_dir():
            raise ValueError("Gerber 目录不存在；请选择同版本资料或清空目录后自动导出")
        # Native exports carry a version marker; reject stale exports of this BRD.
        marker = folder / "source.json"
        if marker.is_file():
            source = json.loads(marker.read_text(encoding="utf-8-sig"))
            board = Path(brd_path).resolve()
            if source.get("brd") and Path(source["brd"]).resolve() != board:
                raise ValueError("Gerber 导出记录来自另一份 BRD，请重新导出")
            stat = board.stat()
            if source.get("size") != stat.st_size or source.get("modified_ns") != stat.st_mtime_ns:
                raise ValueError("Gerber 导出记录已过期，当前 BRD 已修改，请重新导出")
            if not source.get("brd_sha256") or source["brd_sha256"] != file_sha256(board):
                raise ValueError("Gerber 导出记录缺 BRD 内容哈希或与当前 BRD 不符，请重新导出")
        return dict(directory=str(folder), warnings=False, source="已有 Gerber")
    from src.gerber_export import export_brd_gerbers
    try:
        bundle = export_brd_gerbers(brd_path, str(Path(brd_path).resolve().parent / "Gerber_DFM"), editor_path)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("实际几何检查必须执行，无法获取 Gerber。请设置 Cadence PCB Editor/Artwork，"
                         "或选择同版本 Gerber；不会退回仅参数比对。\n" + str(exc)) from exc
    return dict(bundle, source="当前 BRD 自动导出")
