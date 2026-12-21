"""Nine reference-report families, evaluated against this source's actual copper.

Reference workbook limits are NOT defaults. Datasheet requirements must identify
their source, revision and coordinate owner before they can authorize a decision.
"""
import math
import re
import hashlib
from collections import defaultdict

from shapely.geometry import Point, Polygon, box
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

CHECKS = {
    "package_match": ("零件与焊盘封装匹配", "同版BOM/数据手册明确封装及CAD封装身份"),
    "component_spacing": ("器件之间间距", "真实本体及当前工艺间距；既有内部本体/焊盘规则另行执行"),
    "gasket_pad_width": ("Gasket焊盘宽度", "逐焊盘数据手册推荐最小宽度及宽度方向"),
    "shield_registration": ("屏蔽框位置核对", "同版同坐标系参考轮廓、实际屏蔽框轮廓及容许偏差"),
    "heel_max": ("矩形引脚后跟过长", "实体焊端、对应铜盘、前趾轴向及数据手册后跟上限"),
    "shield_via": ("屏蔽罩焊盘内Via", "明确屏蔽罩焊盘/孔跨度及逐孔填孔盖铜工艺"),
    "panel_information": ("Panel资料完整性", "明确panel_declaration及来源；单板尺寸不能代替Panel信息"),
    "missing_pad": ("SMT焊盘缺失", "完整预期SMT引脚及期望焊盘区域、同源最终铜层"),
    "colay": ("Co-lay共焊盘与方向风险", "不同位号同面真实铜盘、互斥装配及方向确认记录"),
}
TOLERANCE = .004


class PCBABudgetExceeded(ValueError):
    """Resource exhaustion, distinct from invalid customer input."""


def geometry_digest(available):
    """Content binding, independent of staging paths; includes mask/paste/copper."""
    digest = hashlib.sha256()
    for role, film in sorted(available.items()):
        digest.update(role.encode("utf-8") + b"\0" + film["geometry"].normalize().wkb)
    return digest.hexdigest()


def _number(value, label, positive=False):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(label + " 需要有限数值") from None
    if isinstance(value, bool) or not math.isfinite(result) or positive and result <= 0:
        raise ValueError(label + " 数值无效")
    return result


def _shape(coords):
    if not isinstance(coords, (list, tuple)) or len(coords) < 3:
        raise ValueError("PCBA轮廓需要至少三个毫米坐标点")
    if any(not isinstance(p, (list, tuple)) or len(p) != 2 for p in coords):
        raise ValueError("PCBA轮廓坐标无效")
    shape = Polygon([[_number(v, "PCBA坐标") for v in p] for p in coords])
    if shape.is_empty or not shape.is_valid or shape.area <= 0:
        raise ValueError("PCBA轮廓无效")
    return shape


def _axis(values):
    if not isinstance(values, (list, tuple)) or len(values) != 2:
        raise ValueError("PCBA轴向需要二维向量")
    x, y = [_number(v, "PCBA轴向") for v in values]
    length = math.hypot(x, y)
    if length == 0:
        raise ValueError("PCBA轴向不能为零")
    return x / length, y / length


def _projection(shape, axis):
    return [x * axis[0] + y * axis[1] for x, y in shape.exterior.coords]


def _package(text):
    # Punctuation/case only: never infer package size from a manufacturer's MPN.
    return re.sub(r"[\s_-]+", "", str(text or "")).upper()


def scan_pcba_reference(available, hole_records, options, layers, emit, pairs, coverage, errors, limits=None):
    from src.domain.layout_geometry import polygons, ScanLimits
    limits = limits or ScanLimits()
    work = 0
    def spend():
        nonlocal work
        work += 1
        if work > limits.max_candidates:
            raise PCBABudgetExceeded("PCBA参考检查候选预算耗尽，未完成；不能作通过")
    copper_indices = {}
    def local_copper(film, shape):
        # Never buffer the whole board for each pin / every overlapping pair.
        role = film["role"]
        if role not in copper_indices:
            parts = polygons(film["geometry"])
            copper_indices[role] = parts, STRtree(parts)
        parts, tree = copper_indices[role]
        x0, y0, x1, y1 = shape.bounds
        window = box(x0-.01, y0-.01, x1+.01, y1+.01)
        nearby = []
        for index in tree.query(window):
            spend()
            nearby.append(parts[int(index)].intersection(window))
        return unary_union(nearby)
    raw = options.get("pcba_requirements", {})
    if not isinstance(raw, dict):
        raise ValueError("pcba_requirements 必须为对象")
    allowed = {"unit", "coordinate_system", "alignment_confirmed", "source", "revision",
               "components", "pads", "bodies", "shields", "complete", "geometry_sha256",
                "laser_regions", "thermal_pads", "test_pads", "traces", "panel", "silk_smd",
                "white_oil_regions", "silkscreen_inventory", "paste_via_policy"}
    if set(raw) - allowed:
        raise ValueError("pcba_requirements 存在未知字段：" + ",".join(sorted(set(raw)-allowed)))
    for key in ("components", "pads", "bodies", "shields"):
        if not isinstance(raw.get(key, []), list) or any(not isinstance(r, dict) for r in raw.get(key, [])):
            raise ValueError("pcba_requirements." + key + " 必须为对象数组")
    supplied = any(raw.get(key) for key in ("components", "pads", "bodies", "shields",
        "laser_regions", "thermal_pads", "test_pads", "traces", "panel", "silk_smd",
        "white_oil_regions", "silkscreen_inventory", "paste_via_policy"))
    current_digest = geometry_digest(available)
    aligned = (raw.get("unit") == "mm" and raw.get("coordinate_system") == "gerber"
               and raw.get("alignment_confirmed") is True and bool(str(raw.get("source") or "").strip())
               and raw.get("geometry_sha256") == current_digest)
    if supplied and not aligned:
        errors.append("PCBA参考资料缺毫米/当前制造坐标对齐/来源确认或几何SHA-256不符，未套用到本来源")
    checked, missing = defaultdict(int), defaultdict(int)
    count = max((r["index"] for r in layers), default=0)
    def film_for(side):
        return available.get("copper_" + side.lower()) if side in ("TOP", "BOTTOM") else None
    def ready(row):
        return aligned and row.get("confirmed") is True and bool(str(row.get("source") or raw.get("source") or "").strip())
    def report(key, row, film, shape, actual, required, note, status="warn_limit", **attrs):
        emit(film, shape.representative_point(), CHECKS[key][0], "pcba_" + key, actual, required, status,
             note, refdes=row.get("refdes", ""), pin=str(row.get("pin", "")),
             requirement_source=row.get("source") or raw.get("source", ""),
             requirement_revision=row.get("revision") or raw.get("revision", ""), **attrs)
    actual = options.get("pcba_actual", {})
    if not isinstance(actual, dict):
        raise ValueError("pcba_actual 必须为对象")
    packages = actual.get("packages", options.get("component_packages", {}))
    if not isinstance(packages, dict):
        raise ValueError("PCBA实际封装需要位号映射")
    packages = {str(k).upper(): v for k, v in packages.items()}
    for row in raw.get("components", []):
        spend()
        if not row.get("refdes"):
            raise ValueError("PCBA器件要求需要refdes")
        observed = packages.get(row["refdes"].upper())
        if not ready(row) or not row.get("expected_package") or not observed:
            missing["package_match"] += 1
            continue
        checked["package_match"] += 1
        if _package(observed) != _package(row["expected_package"]):
            # Package strings can use unrelated vendor naming conventions.
            # A discrepancy is review evidence, never a dimensional certificate.
            target = film_for(row.get("side"))
            if target and row.get("outline"):
                report("package_match", row, target, _shape(row["outline"]), 0, None,
                       f"明确零件封装 {row['expected_package']} 与CAD封装 {observed} 不一致；核对命名别名/数据手册，不能从MPN猜尺寸")
            else:
                coverage.append(dict(rule="pcba_package_match",label=CHECKS["package_match"][0],status="partial",finding_status="warn_limit",note=
                    f"{row['refdes']}：零件封装 {row['expected_package']} / CAD {observed} 不一致；缺可靠定位轮廓，需复核",
                    required_data=CHECKS["package_match"][1]))
    pad_data = options.get("pad_geometry", {})
    pads = []
    if (pad_data.get("unit") == "mm" and pad_data.get("coordinate_system") == "gerber"
            and pad_data.get("alignment_confirmed") is True):
        for row in pad_data.get("pads", []):
            spend()
            side = "TOP" if row.get("layer") == 1 else "BOTTOM" if count and row.get("layer") == count else None
            if side and row.get("refdes") and row.get("pin") is not None:
                pads.append((dict(row, side=side), _shape(row["outline"])))
    pad_map = defaultdict(list)
    for row, shape in pads:
        pad_map[(row["refdes"].upper(), str(row["pin"]), row["side"])].append((row, shape))
    hole_tree = STRtree([h["geometry"] for _, h in hole_records])
    for row in raw.get("pads", []):
        spend()
        if not row.get("refdes") or row.get("pin") is None or row.get("side") not in ("TOP", "BOTTOM"):
            raise ValueError("PCBA焊盘需要refdes/pin/TOP或BOTTOM面别")
        film = film_for(row["side"])
        targets = pad_map[(row["refdes"].upper(), str(row["pin"]), row["side"])]
        if not ready(row) or not film:
            for key in ("missing_pad", "gasket_pad_width", "heel_max", "shield_via"):
                missing[key] += 1
            continue
        if row.get("smd") is True and row.get("expected_outline"):
            expected = _shape(row["expected_outline"])
            checked["missing_pad"] += 1
            if local_copper(film, expected).intersection(expected).area <= .002 ** 2:
                report("missing_pad", row, film, expected, 0, 1,
                       "确认的预期SMT焊盘区域在同源最终铜层无铜；请核对位号/引脚、DNP与ODB输出", "fail", unit="count")
        if len(targets) != 1:
            for key in ("gasket_pad_width", "heel_max", "shield_via"):
                missing[key] += 1
            continue
        pad, shape = targets[0]
        # Requirement geometry must be backed by actual surviving copper.
        if not local_copper(film, shape).buffer(.002).covers(shape):
            errors.append(f"PCBA {row['refdes']}.{row['pin']} 铜盘与最终铜层不一致，未量测")
            continue
        if row.get("min_width_mm") is not None:
            required = _number(row["min_width_mm"], "推荐焊盘宽度", positive=True)
            axis = _axis(row.get("width_direction"))
            values = _projection(shape, axis)
            width = max(values)-min(values)
            # Projection width is valid for an explicitly rectangular pad only.
            perpendicular = _projection(shape, (-axis[1], axis[0]))
            projected_area = width * (max(perpendicular)-min(perpendicular))
            if abs(projected_area-shape.area) > .002 ** 2:
                missing["gasket_pad_width"] += 1
            else:
                checked["gasket_pad_width"] += 1
                if width < required + TOLERANCE:
                    report("gasket_pad_width", row, film, shape, width, required,
                           "沿明确宽度方向量测矩形铜盘；要求来自当前器件数据手册，非附件通用门槛",
                           "fail" if width < required-TOLERANCE else "warn_limit")
        if row.get("heel_max_mm") is not None:
            required = _number(row["heel_max_mm"], "后跟上限")
            if required < 0:
                raise ValueError("后跟上限不能为负")
            lead = _shape(row.get("lead_outline"))
            axis = _axis(row.get("toe_direction"))
            heel = min(_projection(lead, axis))-min(_projection(shape, axis))
            checked["heel_max"] += 1
            if heel > required-TOLERANCE:
                report("heel_max", row, film, shape, heel, required,
                        "实体焊端到铜盘内侧的轴向后跟延伸量；不是前趾余量",
                        "fail" if heel > required+TOLERANCE else "warn_limit", comparison="max",
                        evidence_geometry=[dict(role="smd_pad",geometry_wkb=shape.wkb_hex),dict(role="physical_lead",geometry_wkb=lead.wkb_hex)])
        if row.get('via_in_pad_policy') is not None:
            policy=row['via_in_pad_policy']
            if policy not in ('review','forbidden','filled_capped_only'):raise ValueError('逐Pin盘内孔策略无效')
            for index in hole_tree.query(shape,predicate='intersects'):
                spend();drill,hole=hole_records[int(index)]
                layer=1 if row['side']=='TOP' else count
                a,b=hole.get('start_layer'),hole.get('end_layer')
                if a is not None and b is not None and not a<=layer<=b:continue
                if shape.intersection(hole['geometry']).area<=.002**2:continue
                treatment=hole.get('resin_filled') is True and hole.get('capped') is True and bool(hole.get('process_source'))
                if policy=='filled_capped_only' and treatment:continue
                known=all(type(hole.get(k)) is bool for k in ('resin_filled','capped')) and bool(hole.get('process_source'))
                status='fail' if a is not None and b is not None and hole.get('alignment_confirmed') is True and (policy=='forbidden' or policy=='filled_capped_only' and known) else 'warn_limit'
                emit(film,hole['geometry'].representative_point(),'SMD焊盘内孔工艺核对','assembly_via_in_pad',hole.get('diameter_mm') or 0,0,status,
                    '明确位号/Pin盘内孔与当前批准策略核对；填孔盖铜/开孔排气按器件分别确认，不通用禁止Via',
                    refdes=row['refdes'],pin=str(row['pin']),other_object_id=hole.get('id',hole.get('index')),
                    pad_geometry_wkb=shape.wkb_hex,hole_geometry_wkb=hole['geometry'].wkb_hex,
                    requirement_source=row.get('source') or raw.get('source'),measurement_basis='explicit_pin_via_policy')
        if row.get("role") == "shield":
            for index in hole_tree.query(shape, predicate="intersects"):
                spend()
                drill, hole = hole_records[int(index)]
                if not hole.get("alignment_confirmed") or hole.get("start_layer") is None or hole.get("end_layer") is None:
                    missing["shield_via"] += 1
                    continue
                layer = 1 if row["side"] == "TOP" else count
                if not layer or not hole["start_layer"] <= layer <= hole["end_layer"]:
                    continue
                if hole.get("plated") is not True:
                    missing["shield_via"] += 1
                    if hole.get("plated") is False:
                        continue
                checked["shield_via"] += 1
                if shape.intersection(hole["geometry"]).area <= .002 ** 2:
                    continue
                protected = (hole.get("resin_filled") is True and hole.get("capped") is True
                             and bool(hole.get("process_source")))
                if not protected:
                    report("shield_via", row, film, shape.intersection(hole["geometry"]), 0, None,
                           "屏蔽罩焊盘与孔相交；镀覆未知时不能断言是Via。核对双面重叠/渗锡风险，移孔或取得逐孔填孔盖铜证据；未声明塞孔不等于未塞孔",
                           object_id=pad.get("id"), other_object_id=hole.get("id", hole.get("index")), drill_source=drill["path"])
    bodies = []
    for row in raw.get("bodies", []):
        if row.get("spacing_mm") is None:
            continue  # A body can be supplied solely for its board-edge check.
        spend()
        if not ready(row) or not row.get("refdes") or not film_for(row.get("side")):
            missing["component_spacing"] += 1
            continue
        required = _number(row.get("spacing_mm"), "本体间距")
        if required < 0:
            raise ValueError("本体间距不能为负")
        bodies.append((row, _shape(row.get("outline")), required))
    if bodies:
        for i, j in pairs([r[1] for r in bodies], max(r[2] for r in bodies)+TOLERANCE, "pcba_component_spacing"):
            a, sa, la = bodies[i]; b, sb, lb = bodies[j]
            if a["side"] != b["side"] or a["refdes"].upper() == b["refdes"].upper():
                continue
            checked["component_spacing"] += 1
            distance = sa.distance(sb); required = max(la, lb)
            if distance < required+TOLERANCE:
                p, q = nearest_points(sa, sb)
                report("component_spacing", a, film_for(a["side"]), Point((p.x+q.x)/2, (p.y+q.y)/2), distance, required,
                        "同面明确器件本体边沿间距；不将铜盘包络当作本体",
                        "fail" if distance < required-TOLERANCE else "warn_limit", other_refdes=b["refdes"],
                        witness_mm=[list(p.coords)[0],list(q.coords)[0]],
                        evidence_geometry=[dict(role="component_body",geometry_wkb=sa.wkb_hex),dict(role="component_body",geometry_wkb=sb.wkb_hex)])
    for row in raw.get("shields", []):
        spend()
        film = film_for(row.get("side"))
        if not ready(row) or not film or not row.get("reference_source"):
            missing["shield_registration"] += 1
            continue
        required = _number(row.get("max_offset_mm"), "屏蔽框偏差")
        if required < 0:
            raise ValueError("屏蔽框偏差不能为负")
        current = _shape(row.get("outline")); reference = _shape(row.get("reference_outline"))
        distance = current.hausdorff_distance(reference)
        checked["shield_registration"] += 1
        if distance > required+TOLERANCE:
            report("shield_registration", row, film, current, distance, required,
                   "已确认同源/配准的屏蔽框与同版参考轮廓Hausdorff偏差；不是仅看质心，需核对参考模型/旋转",
                   comparison="max", reference_source=row["reference_source"])
    # Co-lay is a review of mounting intent, not an automatic short-circuit claim.
    for i, j in pairs([s for _, s in pads], 0, "pcba_colay"):
        a, sa = pads[i]; b, sb = pads[j]
        if a["side"] != b["side"] or a["refdes"].upper() == b["refdes"].upper():
            continue
        overlap = sa.intersection(sb)
        if overlap.area <= .002 ** 2:
            continue
        film = film_for(a["side"])
        if not film or not local_copper(film, sa.union(sb)).buffer(.002).covers(sa.union(sb)):
            missing["colay"] += 1
            continue
        checked["colay"] += 1
        report("colay", a, film, overlap, overlap.area, None,
               "不同位号同面焊盘重叠；可能有意Co-lay/互斥装配。需核对BOM变体、Pin1/方向及共盘许可，不能因同网默认忽略",
               other_refdes=b["refdes"], other_pin=str(b["pin"]), unit="mm²")
    panel = options.get("panel_declaration")
    if isinstance(panel, dict) and type(panel.get("is_panel")) is bool and str(panel.get("source") or "").strip():
        checked["panel_information"] += 1
    else:
        missing["panel_information"] += 1
    for key, (label, need) in CHECKS.items():
        coverage.append(dict(rule="pcba_"+key, label=label,
            status="partial" if checked[key] else "missing", checked=checked[key], missing=missing[key],
            note=f"{label}：已核查{checked[key]}项；仅当前明确对象范围，非全板PCBA签核", required_data=need))
    from src.domain.pcba_assembly import scan_assembly_reference
    board = options.get("_pcba_board_outline")
    scan_assembly_reference(raw, available, hole_records, board, layers, pads, pad_map,
                             ready, spend, local_copper, emit, coverage)
    from src.domain.pcba_739 import scan_739
    scan_739(raw,available,hole_records,pads,pad_map,ready,spend,local_copper,layers,emit,coverage,actual=options.get('pcba_actual',{}))
    coverage.append(dict(rule="pcba_geometry_binding", status="partial", geometry_sha256=current_digest,
        note="PCBA参考对象的当前制造几何内容指纹；输入此指纹不代替工程师配准/版本确认", required_data="模板geometry_sha256必须与当前来源一致"))
