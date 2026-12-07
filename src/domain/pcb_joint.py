"""Joint PCB evidence graph and electrical/CAM reconciliation.

The graph retains observations, conflicts and source ownership. Geometry is
transformed into a *new* analysis frame only after both product identity and
registration pass; original views/coordinates are never overwritten.
"""
from collections import defaultdict
from copy import deepcopy
from math import hypot

from shapely import from_wkb, prepare
from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree

from src.domain.finding_identity import identity
from src.domain.feature_ownership import surviving_features
from src.domain.layout_geometry import ScanLimits, ScanBudgetExceeded
from src.domain.net_connectivity import check_connectivity
from src.domain.pcb_registration import finite, point_xy, product_identity, register_points, shape_wkb, matrix
from src.domain.bom_scope import nonplacement_reason

IDENTITY = dict(rotation_deg=0, mirror_x=False, dx_mm=0, dy_mm=0)


def pins(source):
    data = source["data"]
    if source["kind"] == "brd":
        return data.get("pins", [])
    if source["kind"] == "ipc356":
        return [r for r in data.get("rows", []) if r.get("kind") == "PIN"]
    if source["kind"] in ("odb", "ipc2581"):
        return [dict(p, refdes=c["refdes"]) for c in data.get("component_records", data.get("components", [])) for p in c.get("pins", [])]
    if source["kind"] == "gerber":
        rows = []
        for film in data.get("films", []):
            if not any(r.get("refdes") and r.get("pin") for r in film.get("records", [])):
                continue
            for record, shape in surviving_features(film, lambda r: bool(r.get("refdes") and r.get("pin"))):
                if record.get("refdes") and record.get("pin"):
                    center = shape.centroid
                    rows.append(dict(record, x_mm=center.x, y_mm=center.y))
        return rows
    return []


def layer_map(source):
    films = [f for f in source["data"].get("films", []) if f["role"].startswith("copper")]
    explicit = source.get("declaration", {}).get("layer_map", {})
    mapping, missing = {}, []
    for film in films:
        index = explicit.get(film["name"], film.get("copper_index"))
        if index is None and film["role"] == "copper_bottom":
            index = source["data"].get("layer_count") or source["data"].get("copper_layer_count")
        if type(index) is not int or index < 1:
            missing.append(film["name"]+"缺铜层序号")
        elif index in mapping.values():
            missing.append(film["name"]+"铜层序号重复")
        else:
            mapping[film["name"]] = index
    if set(explicit)-{f["name"] for f in films}:
        missing.append("合同层名不在当前铜层中")
    # Explicit mapping may name layers differently, but cannot silently reverse
    # a parser's already authoritative physical order.
    if any(f.get("copper_index") and explicit.get(f["name"], f["copper_index"]) != f["copper_index"] for f in films):
        missing.append("合同层序与文件明确层序冲突")
    return mapping, missing


def transformed_films(source, transform):
    mapping, missing = layer_map(source)
    if missing:
        return [], missing
    films = []
    for film in source["data"].get("films", []):
        if film["name"] in mapping and film.get("status") != "parsed":
            missing.append(film["name"]+"铜层未完整解析")
            continue
        if film["name"] not in mapping:
            continue
        converted = deepcopy(film)
        converted.update(name="L"+str(mapping[film["name"]]), role="copper", geometry_wkb=shape_wkb(film["geometry_wkb"], transform))
        for record in converted.get("records", []):
            if record.get("geometry_wkb"):
                record["geometry_wkb"] = shape_wkb(record["geometry_wkb"], transform)
        films.append(converted)
    return films, missing


def _controls(source):
    controls = source.get("declaration", {}).get("control_points", [])
    moving = [dict(refdes="CONTROL", pin=r["id"], x_mm=r["x_mm"], y_mm=r["y_mm"]) for r in controls]
    fixed = [dict(refdes="CONTROL", pin=r["id"], x_mm=r["target_x_mm"], y_mm=r["target_y_mm"]) for r in controls]
    return moving, fixed


def analyze_joint(sources, contract=None, limits=None, checkpoint=None):
    sources = deepcopy(sources)
    contract = contract or {}
    limits = limits or ScanLimits()
    checkpoint = checkpoint or (lambda: None)
    tolerance = contract.get("tolerance_mm", .004)
    checks, mappings, registrations, comparisons, electrical, gaps = [], [], [], [], [], []
    work = 0
    truncated = False

    def tick():
        nonlocal work
        work += 1
        if work % 128 == 0:
            checkpoint()
        if work > limits.max_candidates:
            raise ScanBudgetExceeded("联合映射/核对候选超过预算")

    def check(rule, status, note, source_ids=(), measured=None, required=None, unit="", scope=""):
        if len(checks) >= limits.max_findings:
            raise ScanBudgetExceeded("联合检查记录超过预算")
        row = dict(rule=rule, status=status, note=note, source_ids=list(source_ids), measured=measured, required=required,
                   unit=unit, scope=scope, complete=status in ("pass", "fail"))
        row["evidence_id"] = identity("joint-check-", row)
        checks.append(row)

    def object_row(kind, key, observations):
        tick()
        if len(mappings) >= limits.max_findings:
            raise ScanBudgetExceeded("联合对象映射记录超过预算")
        row = dict(object_id=identity("joint-object-", [kind, key]), kind=kind, key=key, observations=observations,
                   source_ids=sorted({o["source_id"] for o in observations}), status="mapped" if len({o["source_id"] for o in observations}) > 1 else "single_source")
        mappings.append(row)
        return row

    reference = next((s for s in sources if s["kind"] == "brd" and pins(s)), None)
    reference = reference or next((s for s in sources if s["kind"] in ("odb", "ipc2581") and pins(s)), None)
    reference = reference or next((s for s in sources if s["kind"] in ("brd", "odb", "ipc2581", "gerber")), None)
    if reference is None:
        return dict(status="review", checks=[], object_mappings=[], registrations=[], copper_comparisons=[], electrical=[],
                    gaps=["缺PCB几何/设计主来源"], complete=False, sources=sources, candidates=0)
    registered = {}
    products = {}
    try:
        for source in sources:
            checkpoint()
            sid = source["id"]
            if source is reference and source.get("declaration", {}).get("transform"):
                if any(abs(a-b) > 1e-9 for a,b in zip(matrix(source["declaration"]["transform"]), matrix(IDENTITY))):
                    raise ValueError("参考来源定义当前坐标系，不能设置非零变换；其它来源控制点须指向参考坐标")
            product = dict(status="verified", basis="当前参考来源自身") if source is reference else product_identity(source, reference)
            products[sid] = product
            if source["kind"] == "gerber" and product["status"] == "verified":
                reference_count = reference["data"].get("layer_count") or reference["data"].get("copper_layer_count")
                if reference_count and not source["data"].get("layer_count"):
                    source["data"]["layer_count"] = reference_count
                    source["data"]["layer_count_basis"] = dict(source_id=reference["id"], note="同版核验后的总铜层数仅用于Bottom角色映射，不补造缺少铜层")
            check("product_identity", "pass" if product["status"] == "verified" else "fail" if product["status"] == "conflict" else "review",
                  product["basis"], [reference["id"], sid], scope=source["path"])
            if source["kind"] in ("bom", "coordinates"):
                continue
            registration = dict(status="verified", transform=IDENTITY, anchors=0, note="参考坐标系自身；不宣称其它文件已对齐") if source is reference else None
            controls, fixed = _controls(source)
            if registration is None and controls:
                registration = register_points(controls, fixed, tolerance, source.get("declaration", {}).get("transform"))
                if registration["status"] == "verified" and len(pins(source)) >= 3 and len(pins(reference)) >= 3:
                    pin_check = register_points(pins(source), pins(reference), tolerance, registration["transform"])
                    if pin_check["status"] == "conflict":
                        registration = pin_check
                        registration["note"] = "控制点变换与全部同身份引脚冲突，不允许用人工控制点覆盖真实引脚："+pin_check["note"]
            if registration is None and pins(source) and pins(reference):
                registration = register_points(pins(source), pins(reference), tolerance, source.get("declaration", {}).get("transform"))
            if registration is None:
                registration = dict(status="review", transform=None, anchors=0, note="缺唯一同身份引脚/明确控制点；稍后仅尝试已验证同源铜的严格几何核对")
            registration.update(source_id=sid, reference_id=reference["id"], product_status=product["status"])
            registration["board_id"] = source.get("declaration", {}).get("board_id")
            registration["revision"] = source.get("declaration", {}).get("revision")
            registration["step"] = source["data"].get("selected_step")
            registrations.append(registration)
            if registration["status"] == "verified" and product["status"] == "verified":
                registered[sid] = registration["transform"]
                if source["kind"] != "brd" and source.get("native_run") and reference["kind"] == "brd":
                    transform = registration["transform"]
                    check("joint_native_export_transform", "info", "本轮同源导出实测坐标关系（非零关系已应用于派生分析，原文件不改）："+str(transform), [reference["id"], sid])
        # Gerber without X2 identities can be registered against a verified ODB
        # using the declared rigid transform (or proven native zero-origin),
        # only when ALL corresponding copper layers agree. No bbox fitting.
        for source in sources:
            if source["kind"] != "gerber" or source["id"] in registered or products[source["id"]]["status"] != "verified":
                continue
            previous_registration = next(r for r in registrations if r["source_id"] == source["id"])
            if previous_registration["status"] == "conflict":
                continue  # A fallback must not erase disagreeing named anchors.
            declaration = source.get("declaration", {})
            copper = [f for f in source["data"].get("films", []) if f["role"].startswith("copper")]
            native_zero = source.get("native_run") and copper and all(f.get("native_zero_transform") is True for f in copper)
            candidate = declaration.get("transform") or (IDENTITY if native_zero else None)
            if candidate is None:
                continue
            if native_zero and reference["kind"] == "brd":
                if any(abs(a-b)>1e-9 for a,b in zip(matrix(candidate),matrix(IDENTITY))):
                    previous_registration.update(status="conflict", note="本轮Gerber明确零变换与合同非零变换冲突；禁止覆盖")
                    continue
                # Hash-bound current export + decoded zero offset/no mirror/no
                # rotation is a coordinate contract, unlike an external file
                # merely claiming Cadence in a comment. Pad equality remains a
                # separate check and may fail without hiding that discrepancy.
                registered[source["id"]] = candidate
                row = next(r for r in registrations if r["source_id"] == source["id"])
                row.update(status="verified", transform=candidate, note="本轮同BRD哈希Gerber导出且各铜层明确零偏移/无旋转/无镜像；焊盘/铜差异另行核对")
                continue
            left, missing = transformed_films(source, candidate)
            if missing:
                continue
            for other in sources:
                if other["kind"] not in ("odb", "ipc2581") or other["id"] not in registered:
                    continue
                right, notices = transformed_films(other, registered[other["id"]])
                a, b = {f["name"]: f for f in left}, {f["name"]: f for f in right}
                if notices or len(a) < 2 or a.keys() != b.keys() or len(a) != other["data"].get("copper_layer_count", len(a)):
                    continue
                equal = True
                for name in a:
                    tick()
                    x, y = from_wkb(a[name]["geometry_wkb"]), from_wkb(b[name]["geometry_wkb"])
                    if x.is_empty or y.is_empty or not x.buffer(tolerance).covers(y) or not y.buffer(tolerance).covers(x):
                        equal = False
                        break
                if equal:
                    registered[source["id"]] = candidate
                    row = next(r for r in registrations if r["source_id"] == source["id"])
                    row.update(status="verified", transform=candidate, note="明确刚性变换/本轮原生零原点，全部对应铜层双向几何核验", geometry_reference_id=other["id"])
                    break
        for registration in registrations:
            check("coordinate_registration", "pass" if registration["source_id"] in registered else "review",
                  registration["note"], [registration["reference_id"], registration["source_id"]],
                  registration.get("max_residual_mm"), tolerance, "mm")
        for source in sources:
            unit_evidence = source["data"].get("unit") or sorted({str(f.get("original_unit")) for f in source["data"].get("films", []) if f.get("original_unit")})
            unit_evidence = unit_evidence or sorted({str(r.get("original_unit")) for r in source["data"].get("rows", []) if r.get("original_unit")})
            check("joint_units", "info", "解析器已按文件明确单位转换为mm；未做比例拟合；原单位记录="+str(unit_evidence or "见各解析器输入合同"), [source["id"]])
            for warning in source["data"].get("parse_warnings", []):
                check("joint_parse_scope", "review", str(warning), [source["id"]])
            if source["kind"] == "brd":
                for field in ("pins", "pads", "geometry"):
                    available = source["data"].get("object_completeness", {}).get(field) is True
                    check("joint_native_object_scope", "pass" if available else "review", "BRD原生"+field+("解析完整性已记录；几何/工艺检查范围独立" if available else "未完整取得，不能由其它来源自动填成原生全集"), [source["id"]])
        # Pin extraction can require polarity survival. Cache once per source,
        # not once for every registration/field/net pass through a large board.
        pin_cache = {s["id"]: pins(s) for s in sources}
        by_id = {s["id"]: s for s in sources}
        # Identity graphs include unmatched and conflicting records. Neither a
        # duplicate nor an absent attribute is reduced to a first/default value.
        for kind in ("component", "terminal"):
            grouped = defaultdict(list)
            participating = []
            for source in sources:
                data = source["data"]
                rows = pin_cache[source["id"]] if kind == "terminal" else data.get("rows", []) if source["kind"] in ("bom", "coordinates") else data.get("components", []) if source["kind"] == "brd" else data.get("component_records", data.get("components", []))
                if rows:
                    participating.append(source)
                for index, row in enumerate(rows):
                    tick()
                    if not row.get("refdes") or kind == "terminal" and not row.get("pin"):
                        continue
                    key = str(row["refdes"]).strip().upper() + ("."+str(row["pin"]).strip() if kind == "terminal" else "")
                    grouped[key].append(dict(source_id=source["id"], source_path=source["path"], record_index=index,
                                             product_verified=products[source["id"]]["status"] == "verified", record=deepcopy(row)))
            for key, observations in sorted(grouped.items()):
                obj = object_row(kind, key, observations)
                if kind == "component" and any(nonplacement_reason(o["record"]) for o in observations):
                    obj.update(status="not_applicable", placement_applicable=False,
                               location_status="无板上位置，不适用", conflicts=[],missing_sources=[],duplicate_sources=[])
                    continue
                grouped_source = defaultdict(list)
                for obs in observations:
                    grouped_source[obs["source_id"]].append(obs)
                conflicts = []
                for field in (("net",) if kind == "terminal" else ("footprint", "part_number", "customer_part_number", "manufacturer_part_number", "side", "dnp")):
                    values = {}
                    for obs in observations:
                        row = obs["record"]
                        value = row.get(field, row.get("package") if field == "footprint" else None)
                        if value is None or value == "" or field == "dnp" and row.get("dnp_explicit") is not True:
                            continue
                        canonical = str(value).strip() if field == "net" else str(value).strip().upper()
                        values.setdefault(canonical, []).append(obs["source_id"])
                        if kind == "component":
                            for property_row in row.get("property_observations", []):
                                property_value = property_row.get(field)
                                if property_value is not None and property_value != "":
                                    values.setdefault(str(property_value).strip().upper(), []).append(obs["source_id"])
                    if len(values) > 1:
                        conflicts.append(dict(field=field, values=values))
                obj["conflicts"] = conflicts
                obj["missing_sources"] = [s["id"] for s in participating if s["id"] not in grouped_source]
                obj["duplicate_sources"] = [sid for sid, rows in grouped_source.items() if len(rows) != 1]
                if kind == "component":
                    for obs in observations:
                        props = obs["record"].get("property_observations", [])
                        if len(props) > 1:
                            obj["duplicate_sources"].append(obs["source_id"])
                valid = all(o["product_verified"] for o in observations)
                if conflicts or obj["duplicate_sources"]:
                    obj["status"] = "conflict"
                    check("joint_"+kind+"_attributes", "fail" if valid else "review", key+"：字段冲突/重复；所有原始值保留，未覆盖", obj["source_ids"], scope=key)
                elif obj["missing_sources"]:
                    nonplacement = kind == "component" and any(nonplacement_reason(o["record"]) for o in observations)
                    check("joint_"+kind+"_inventory", "info" if nonplacement else "review", key+("：非贴装物料，不判漏件" if nonplacement else "：一侧清单未列；见来源完整性，不自动判漏件"), obj["source_ids"], scope=key)
                elif len(grouped_source) > 1:
                    check("joint_"+kind+"_attributes", "pass" if valid else "review", key+"：明确字段对照；缺属性仍保留未知，同版确认独立记录", obj["source_ids"], scope=key)
                if kind == "component" and len(grouped_source) > 1:
                    unknown = []
                    for field in ("footprint", "part_number", "side"):
                        if any(not (o["record"].get(field) or (o["record"].get("package") if field == "footprint" else None)) for o in observations):
                            unknown.append(field)
                    if any(o["record"].get("dnp_explicit") is not True for o in observations):
                        unknown.append("DNP")
                    if unknown:
                        obj["unverified_attributes"] = unknown
                        check("joint_component_unknown_attributes", "info", key+" 尚未验证属性："+", ".join(unknown)+"；不影响位号关联，不证明物理兼容或装配状态", obj["source_ids"], scope=key)
                    positioned = [o for o in observations if o["source_id"] in registered and point_xy(o["record"], registered[o["source_id"]])]
                    for obs in positioned[1:]:
                        a, b = positioned[0], obs
                        xy, uv = point_xy(a["record"], registered[a["source_id"]]), point_xy(b["record"], registered[b["source_id"]])
                        gap = hypot(xy[0]-uv[0], xy[1]-uv[1])
                        check("joint_component_xy", "pass" if gap <= tolerance else "fail", key+"：已配准器件原点，不用封装包围盒中心替代", [a["source_id"], b["source_id"]], gap, tolerance, "mm", key)
                if kind == "terminal":
                    normalized = []
                    for obs in observations:
                        if obs["source_id"] in registered:
                            xy = point_xy(obs["record"], registered[obs["source_id"]])
                            if xy:
                                normalized.append((obs["source_id"], xy))
                    for sid, xy in normalized[1:]:
                        gap = hypot(xy[0]-normalized[0][1][0], xy[1]-normalized[0][1][1])
                        check("joint_terminal_xy", "pass" if gap <= tolerance else "fail", key+"：已验证坐标系中的同身份引脚位置", [normalized[0][0], sid], gap, tolerance, "mm", key)
        geometries = {}
        for source in sources:
            if source["id"] not in registered:
                continue
            if source["kind"] == "brd":
                for pad in source["data"].get("pads", []):
                    if not pad.get("outline"):
                        check("joint_pad_scope", "review", "原生焊盘缺实际轮廓，不以中心/封装名字生成焊盘", [source["id"]])
            films, notices = transformed_films(source, registered[source["id"]])
            for note in notices:
                check("joint_layer_map", "review", note, [source["id"]])
            if not films:
                continue
            geometries[source["id"]] = films
            expected_count = source["data"].get("copper_layer_count") or source["data"].get("layer_count") or reference["data"].get("layer_count") or reference["data"].get("copper_layer_count")
            if expected_count and {int(f["name"][1:]) for f in films} != set(range(1, expected_count+1)):
                check("joint_layer_inventory", "review", "未取得完整1..N铜层集合，不用已解析子集证明全板", [source["id"]], len(films), expected_count, "count")
            for film in films:
                object_row("copper_layer", source["id"]+":"+film["name"], [dict(source_id=source["id"], record={k:v for k,v in film.items() if k not in ("records", "geometry_wkb")})])
                check("joint_layer_map", "pass", "已解析物理层序与规范铜层对应；Step="+str(source["data"].get("selected_step")), [source["id"]], scope=film["name"])
        _borrow_verified_barrels(sources, registered, geometries, check, tolerance, tick)
        ids = list(geometries)
        for i, left_id in enumerate(ids):
            for right_id in ids[i+1:]:
                a, b = ({f["name"]: f for f in geometries[sid]} for sid in (left_id, right_id))
                for name in sorted(a.keys() | b.keys()):
                    tick()
                    if name not in a or name not in b:
                        check("joint_copper_inventory", "review", "对应铜层缺失，不以其它文件覆盖该缺口", [left_id, right_id], scope=name)
                        continue
                    x, y = from_wkb(a[name]["geometry_wkb"]), from_wkb(b[name]["geometry_wkb"])
                    equivalent = (x.is_empty and y.is_empty) or (not x.is_empty and not y.is_empty and x.buffer(tolerance).covers(y) and y.buffer(tolerance).covers(x))
                    difference = x.symmetric_difference(y)
                    point = difference.representative_point() if not difference.is_empty else None
                    comparisons.append(dict(left_source_id=left_id, right_source_id=right_id, layer=name,
                        status="pass" if equivalent else "fail", tolerance_mm=tolerance, difference_area_mm2=difference.area,
                        x_mm=point.x if point is not None else None, y_mm=point.y if point is not None else None))
                    check("joint_copper_equivalence", "pass" if equivalent else "fail", "已验证同版/配准后的最终铜双向包含核对；原始差异面积="+str(difference.area)+"mm²，公差内不等于逐字节相同",
                          [left_id, right_id], x.hausdorff_distance(y) if not x.is_empty and not y.is_empty else None, tolerance, "mm", name)
        _compare_manufacturing_roles(sources, registered, check, tick, tolerance)
        # Profile and stackup comparisons stay separate from copper equality.
        profiles = []
        stacks = []
        for source in sources:
            if source["id"] not in registered:
                continue
            profile = source["data"].get("profile", {})
            if profile.get("status") == "parsed" and profile.get("geometry_wkb"):
                profiles.append((source["id"], from_wkb(shape_wkb(profile["geometry_wkb"], registered[source["id"]]))))
            if source["data"].get("stackup"):
                stacks.append(source)
                for layer in source["data"]["stackup"]:
                    object_row("stackup_layer", source["id"]+":"+str(layer.get("index", layer.get("name"))), [dict(source_id=source["id"], record=layer)])
        for sid, shape in profiles[1:]:
            base_id, base = profiles[0]
            equal = base.buffer(tolerance).covers(shape) and shape.buffer(tolerance).covers(base)
            check("joint_profile", "pass" if equal else "fail", "同版配准后板框双向包含核对", [base_id, sid], base.hausdorff_distance(shape), tolerance, "mm")
        for source in stacks[1:]:
            a = {r.get("index"): r for r in stacks[0]["data"]["stackup"]}
            b = {r.get("index"): r for r in source["data"]["stackup"]}
            for index in a.keys() | b.keys():
                for field in ("copper_um",):
                    x, y = a.get(index, {}).get(field), b.get(index, {}).get(field)
                    status = "review" if not finite(x) or not finite(y) else "fail" if abs(x-y) > max(5., abs(x)*.25) else "pass"
                    check("joint_stackup", status, "BRD结合stack-up基础核对；仅明显铜厚差异提示，微小换算/取整差不作复杂判断；非成品实测", [stacks[0]["id"], source["id"]], y, x, "um", "L"+str(index))
        # IPC point is a named electrical anchor, NOT an invented pad shape.
        # Exact containment in one final copper component is required. Layer
        # access comes from IPC or explicit contracts, not nearest XY guesses.
        for copper_id, films in geometries.items():
            source = by_id[copper_id]
            transformed_holes = _barrels(source, registered[copper_id], films)
            for ipc in sources:
                if ipc["kind"] != "ipc356" or ipc["id"] not in registered:
                    continue
                rows = [dict(r, refdes=str(r.get("refdes", "")).strip().upper(), pin=str(r.get("pin", "")).strip()) for r in ipc["data"].get("rows", [])]
                logical, terminals, terminal_mapping = defaultdict(list), [], []
                mapped_ipc_vias = set()
                physical_films = deepcopy(films)
                run_barrels = deepcopy(transformed_holes)
                vias_complete = True
                indices = {int(f["name"][1:]): f for f in physical_films}
                layer_count = source["data"].get("copper_layer_count") or source["data"].get("layer_count") or reference["data"].get("layer_count") or reference["data"].get("copper_layer_count")
                copper_shapes = {i: from_wkb(f["geometry_wkb"]) for i, f in indices.items()}
                for shape in copper_shapes.values():
                    prepare(shape)
                trees = {i: STRtree([shape]) for i, shape in copper_shapes.items()}
                for row in rows:
                    tick()
                    if row.get("kind") == "VIA":
                        xy = point_xy(row, registered[ipc["id"]])
                        diameter = row.get("hole_diameter_mm")
                        matches = []
                        for index, barrel in enumerate(run_barrels):
                            tick()
                            shape = from_wkb(barrel["geometry_wkb"])
                            if shape.is_empty:
                                continue
                            if xy and finite(diameter) and diameter > 0 and shape.contains(Point(xy)) and abs((shape.bounds[2]-shape.bounds[0])-diameter) <= tolerance and shape.centroid.distance(Point(xy)) <= tolerance:
                                matches.append(index)
                        matched = run_barrels[matches[0]] if len(matches) == 1 else None
                        status = "review"
                        if matched and matched.get("plated") is True and row.get("plated") is True and len(matched.get("layers", [])) >= 2 and row.get("net"):
                            if matched.get("net") and matched["net"] != row["net"]:
                                status = "fail"
                            else:
                                status = "pass"
                                matched["net"] = row["net"]
                                matched["ipc_source_id"] = ipc["id"]
                                logical.setdefault(row["net"], [])
                        if len(matches) == 1:
                            if matches[0] in mapped_ipc_vias:
                                status = "review"
                            mapped_ipc_vias.add(matches[0])
                        if status != "pass":
                            vias_complete = False
                        object_row("ipc_via_hole", ipc["id"]+":"+str(row.get("x_mm"))+":"+str(row.get("y_mm"))+":"+copper_id,
                            [dict(source_id=ipc["id"],record=row),dict(source_id=copper_id,record=dict(hole_ids=[run_barrels[i]["id"] for i in matches],status=status))])
                        check("joint_ipc_via_scope", status, "IPC过孔与实际孔中心/孔径/镀覆/跨度唯一核对；冲突不覆盖，不把匿名VIA当器件引脚", [ipc["id"],copper_id], len(matches), 1, "count")
                        continue
                    if row.get("connected") is False:
                        check("joint_ipc_unconnected", "review", "IPC明确不连接端子保留观察；尚未验证该端子与全部其它铜隔离，不将其归入普通网络", [ipc["id"]], scope=row.get("refdes", "")+"."+row.get("pin", ""))
                        continue
                    if not row.get("refdes") or not row.get("pin") or not row.get("net"):
                        continue
                    if str(row["net"]).strip().upper() == "N/C":
                        check("joint_ipc_unconnected", "review", "IPC保留不连接/未知网络标记，不把它当普通网络建立短路关系", [ipc["id"]])
                        continue
                    logical[row["net"]].append(dict(refdes=row["refdes"], pin=row["pin"]))
                    xy = point_xy(row, registered[ipc["id"]])
                    access = row.get("access_layer")
                    declared_layers = ipc.get("declaration", {}).get("access_layer_map", {}).get(str(access))
                    # IPC 00=both outer surfaces, 01=primary, 02=secondary.
                    outer = [1, layer_count] if type(layer_count) is int and layer_count > 0 else []
                    # IPC-D-356 A01..A(N) are physical access layer numbers;
                    # Cadence emits A06 for the bottom of a six-copper-layer
                    # board. A02 is not always the secondary outer surface.
                    layers = declared_layers or (outer if access == 0 else [access] if type(access) is int and 1 <= access <= (layer_count or 0) else [])
                    mapped = []
                    if xy:
                        point = Point(xy)
                        for index in set(layers):
                            if index not in indices:
                                continue
                            film = indices[index]
                            shape = copper_shapes[index]
                            if len(trees[index].query(point, predicate="intersects")) != 1 or not shape.contains(point):
                                continue
                            marker = point.buffer(1e-5)
                            if not shape.covers(marker):
                                continue
                            terminals.append(dict(id=row["refdes"]+"."+row["pin"],refdes=row["refdes"],pin=row["pin"],net=row["net"],layer=film["name"],geometry_wkb=marker.wkb_hex))
                            mapped.append(film["name"])
                    observation = dict(source_id=ipc["id"], record=row, copper_source_id=copper_id, layers=mapped,
                                       method="IPC明确面别＋已验证刚性变换＋最终铜严格点包含；点不是焊盘轮廓")
                    terminal_mapping.append(observation)
                    object_row("terminal_copper", ipc["id"]+":"+row["refdes"]+"."+row["pin"]+":"+copper_id, [observation, dict(source_id=copper_id, record=dict(layers=mapped))])
                    if not mapped:
                        check("joint_ipc_copper_anchor", "review", row["refdes"]+"."+row["pin"]+" 缺明确可访问铜/层/位置；不吸附到最近焊盘", [ipc["id"], copper_id])
                declarations = deepcopy(contract.get("connectivity", {}))
                terminal_ids = [(r.get("refdes"), r.get("pin")) for r in rows if r.get("kind") == "PIN"]
                terminal_unique = len(terminal_ids) == len(set(terminal_ids))
                native_logic = _native_logic_verified(ipc, reference)
                declarations["logical_complete"] = (ipc.get("declaration", {}).get("logical_complete") is True or native_logic) and not ipc["data"].get("warnings") and terminal_unique
                if any(r.get("connected") is False for r in rows):
                    declarations["logical_complete"] = False
                if not vias_complete:
                    declarations["barrels_complete"] = False
                layers_complete = bool(layer_count) and set(indices) == set(range(1, layer_count+1))
                declarations["geometry_complete"] = declarations.get("geometry_complete") is True and layers_complete and not any(f.get("status") != "parsed" for f in films) and not source["data"].get("parse_warnings")
                declarations["barrels_complete"] = declarations.get("barrels_complete") is True and all(h.get("plated") is not None and (h.get("plated") is False or len(h.get("layers", [])) >= 2) for h in transformed_holes)
                if len(films) > 1 and not transformed_holes:
                    declarations["barrels_complete"] = False
                if any(r.get("kind") == "VIA" or r.get("plated") is True and (r.get("hole_diameter_mm") or 0) > 0 for r in rows) and not transformed_holes:
                    declarations["barrels_complete"] = False
                connection = check_connectivity(physical_films, terminals, run_barrels, dict(logical), declarations=declarations,
                    limits=ScanLimits(max_candidates=max(1, limits.max_candidates-work), max_findings=max(1, limits.max_findings-len(checks))), checkpoint=checkpoint)
                work += connection["candidates"]
                if work > limits.max_candidates:
                    connection["complete"] = False
                    connection["gaps"].append("联合网络/对象共享候选预算耗尽")
                connection.update(copper_source_id=copper_id, ipc_source_id=ipc["id"], terminal_mapping=terminal_mapping,
                                  scope="已验证同版与坐标合同的IPC逻辑端子对照此来源最终铜；不证明模拟/数字电路功能")
                electrical.append(connection)
                for finding in connection["findings"]:
                    check("joint_"+finding["check_key"], "fail" if finding["status"] == "fail" else "review", finding["note"], [ipc["id"], copper_id], finding.get("measured"), finding.get("capability"), finding.get("unit", ""), finding.get("layer", ""))
                for gap in connection["gaps"]:
                    check("joint_electrical_scope", "review", gap, [ipc["id"], copper_id])
                if connection["complete"]:
                    check("joint_electrical_scope", "pass", "当前明确逻辑网表/铜/镀孔/例外合同范围检查完成", [ipc["id"], copper_id])
        if not electrical:
            check("joint_electrical_scope", "review", "缺已验证配准的IPC网表与制造铜；未执行联合物理开短路核对")
        _map_pads_holes(sources, registered, geometries, object_row, check, tick, tolerance)
        net_observations = defaultdict(list)
        for source in sources:
            for row in pin_cache[source["id"]]:
                if row.get("net"):
                    tick()
                    net_observations[row["net"]].append(dict(source_id=source["id"], record=dict(refdes=row.get("refdes"), pin=row.get("pin"))))
        for net, observations in sorted(net_observations.items()):
            object_row("net", net, observations)
    except ScanBudgetExceeded as exc:
        truncated = True
        gaps.append(str(exc))
    gaps.extend(r["note"] for r in checks if r["status"] == "review")
    if truncated:
        gaps.append("联合映射/规则检查未完成；已发现明确字段/几何差异保留，不作全板通过")
    return dict(schema_version=1, reference_source_id=reference["id"], status="fail" if any(r["status"] == "fail" for r in checks) else "review" if gaps else "pass",
                sources=[{k: v for k, v in s.items() if k != "data"} for s in sources], registrations=registrations,
                object_mappings=mappings, copper_comparisons=comparisons, electrical=electrical, checks=checks,
                gaps=list(dict.fromkeys(gaps)), complete=not truncated and not gaps, candidates=work,
                scope="同版声明/原生哈希、唯一刚性配准、明确对象身份与逐层最终铜；设计电气连通性，不是电路功能仿真或生产实测")


def _barrels(source, transform, films):
    mapping, _ = layer_map(source)
    layer_names = {f["name"] for f in films}
    holes = deepcopy(source["data"].get("holes", []))
    for film in source["data"].get("films", []):
        if film["role"] != "drill" or film.get("joint_holes_projected"):
            continue
        for record, shape in surviving_features(film):
            if record.get("polarity") == "P":
                plated = {"plated": True, "non_plated": False, "via": True}.get(str(record.get("attributes", {}).get(".drill", "")).lower())
                holes.append(dict(record, geometry_wkb=shape.wkb_hex, plated=plated,
                                  start_layer=film.get("start_layer"), end_layer=film.get("end_layer")))
    barrels = deepcopy(source.get("verified_barrels", []))
    for index, hole in enumerate(holes):
        if hole.get("joint_barrel_mapped"):
            continue
        value = hole.get("geometry_wkb")
        if not value:
            continue
        a, b = hole.get("start_layer"), hole.get("end_layer")
        a = mapping.get(a, a)
        b = mapping.get(b, b)
        span = ["L"+str(i) for i in range(a, b+1)] if type(a) is int and type(b) is int and 1 <= a < b else []
        barrels.append(dict(id=hole.get("id", source["id"]+":"+str(index)), geometry_wkb=shape_wkb(value, transform),
                            plated=hole.get("plated"), layers=span if all(n in layer_names for n in span) else [], net=hole.get("net", "")))
    return barrels


def _compare_manufacturing_roles(sources, registered, check, tick, tolerance):
    inventories = []
    for source in sources:
        if source["id"] not in registered:
            continue
        roles = defaultdict(list)
        for film in source["data"].get("films", []):
            role = film["role"]
            if role in ("mask", "paste", "silkscreen", "coverlay"):
                if film.get("side") not in ("TOP", "BOTTOM"):
                    check("joint_manufacturing_role", "review", "制造层缺明确面别："+film["name"], [source["id"]])
                    continue
                role += "_"+film["side"].lower()
            if role not in ("mask_top", "mask_bottom", "paste_top", "paste_bottom", "silkscreen_top", "silkscreen_bottom", "coverlay_top", "coverlay_bottom"):
                continue
            if film.get("status") != "parsed":
                check("joint_manufacturing_role", "review", "制造层未完整解析："+film["name"], [source["id"]])
                continue
            roles[role].append(film)
        if roles or source["kind"] in ("odb", "gerber", "ipc2581"):
            inventories.append((source, roles))
    for i, (source, left) in enumerate(inventories):
        for target, right in inventories[i+1:]:
            for role in left.keys() | right.keys():
                tick()
                if len(left.get(role, [])) != 1 or len(right.get(role, [])) != 1:
                    check("joint_manufacturing_role", "review", "阻焊/钢网/丝印/覆盖膜对应层缺失或重复；不借其它来源掩盖", [source["id"], target["id"]], scope=role)
                    continue
                a = from_wkb(shape_wkb(left[role][0]["geometry_wkb"], registered[source["id"]]))
                b = from_wkb(shape_wkb(right[role][0]["geometry_wkb"], registered[target["id"]]))
                equal = (a.is_empty and b.is_empty) or (not a.is_empty and not b.is_empty and a.buffer(tolerance).covers(b) and b.buffer(tolerance).covers(a))
                check("joint_manufacturing_equivalence", "pass" if equal else "fail", "同版配准后的制造层双向几何包含核对；不替代单层工艺规则检查", [source["id"], target["id"]], a.hausdorff_distance(b) if not a.is_empty and not b.is_empty else None, tolerance, "mm", role)


def _borrow_verified_barrels(sources, registered, geometries, check, tolerance, tick):
    """Native BRD hole semantics may enrich a matched NC hole, never create one."""
    donor = next((s for s in sources if s["kind"] == "brd" and s["id"] in registered), None)
    if donor is None:
        return
    stack = donor["data"].get("stackup", [])
    layer_indices = {str(r.get("name", "")).upper(): r.get("index") for r in stack}
    for source in sources:
        if source["id"] not in geometries or source["kind"] != "gerber" or not source.get("native_run") or source.get("source_brd_sha256") != donor.get("source_brd_sha256"):
            continue
        candidates = source["data"].get("holes", [])
        if not candidates:
            continue
        points = []
        for row in candidates:
            xy = point_xy(row, registered[source["id"]])
            points.append(Point(xy) if xy else Point())
        tree = STRtree(points)
        native_holes = donor["data"].get("holes", [])
        donor_points = [point_xy(h, registered[donor["id"]]) for h in native_holes]
        donor_tree = STRtree([Point(xy) if xy else Point() for xy in donor_points])
        for hole_index, hole in enumerate(native_holes):
            tick()
            diameter = hole.get("drill_mm")
            xy = point_xy(hole, registered[donor["id"]])
            if not xy or not finite(diameter) or type(hole.get("plated")) is not bool:
                continue
            matches = [int(i) for i in tree.query(Point(xy).buffer(tolerance))
                       if finite(candidates[int(i)].get("diameter_mm")) and abs(candidates[int(i)]["diameter_mm"]-diameter) <= tolerance
                       and points[int(i)].distance(Point(xy)) <= tolerance]
            if len(matches) != 1:
                continue
            row = candidates[matches[0]]
            reverse = [int(i) for i in donor_tree.query(points[matches[0]].buffer(tolerance))
                       if finite(native_holes[int(i)].get("drill_mm")) and abs(native_holes[int(i)]["drill_mm"]-row["diameter_mm"]) <= tolerance]
            if reverse != [hole_index]:
                continue
            a = layer_indices.get(str(hole.get("start_layer", "")).upper(), hole.get("start_layer"))
            b = layer_indices.get(str(hole.get("end_layer", "")).upper(), hole.get("end_layer"))
            if type(a) is not int or type(b) is not int or not 1 <= a < b:
                continue
            if row.get("plated") is not None and row["plated"] != hole["plated"]:
                check("joint_native_hole_plating", "fail", "本轮BRD/NC唯一孔镀覆冲突，禁止借用", [donor["id"], source["id"]])
                continue
            if any(row.get(k) is not None and row[k] != value for k, value in (("start_layer", a), ("end_layer", b))):
                check("joint_native_hole_span", "fail", "本轮BRD/NC唯一孔层段冲突，禁止借用", [donor["id"], source["id"]])
                continue
            if not row.get("geometry_wkb"):
                continue
            source.setdefault("verified_barrels", []).append(dict(id="mapped-native-"+str(row.get("id", matches[0])),
                geometry_wkb=shape_wkb(row["geometry_wkb"], registered[source["id"]]), plated=hole["plated"],
                layers=["L"+str(i) for i in range(a, b+1)], net=hole.get("net", ""),
                donor_source_id=donor["id"], nc_source_id=source["id"]))
            # Mark only this derived analysis record as superseded by its
            # verified graph edge. Original source bytes/records are retained.
            row["joint_barrel_mapped"] = True
            check("joint_native_hole_evidence", "pass", "同BRD哈希、已配准、唯一孔径/中心匹配后关联镀覆/层段；保留双方原始值", [donor["id"], source["id"]])


def _native_logic_verified(ipc, reference):
    """Only an exact complete native terminal/net inventory can certify export."""
    if not ipc.get("native_run") or reference["kind"] != "brd" or reference["data"].get("pins_complete") is not True:
        return False
    if not ipc.get("source_brd_sha256") or ipc.get("source_brd_sha256") != reference.get("source_brd_sha256"):
        return False
    def index(rows):
        result = defaultdict(list)
        for row in rows:
            if row.get("refdes") and row.get("pin") and row.get("net"):
                result[(str(row["refdes"]).upper(), str(row["pin"]))].append(row["net"])
        return result
    expected, actual = index(pins(reference)), index(pins(ipc))
    return bool(expected) and expected == actual and all(len(v) == 1 for v in expected.values())


def _map_pads_holes(sources, registered, geometries, object_row, check, tick, tolerance):
    """Preserve pad shapes and match holes bidirectionally, never fabricate copper."""
    pads = []
    for source in sources:
        if source["id"] not in registered:
            continue
        transform = registered[source["id"]]
        for row in source["data"].get("pads", []):
            if row.get("outline"):
                index = row.get("layer_index")
                if type(index) is int:
                    pads.append((source["id"], row, "L"+str(index), from_wkb(shape_wkb(Polygon(row["outline"]).wkb_hex, transform))))
        for film in source["data"].get("films", []):
            mapping, _ = layer_map(source)
            if film["name"] not in mapping:
                continue
            if not any(r.get("refdes") and r.get("pin") for r in film.get("records", [])):
                continue
            for row, shape in surviving_features(film, lambda r: bool(r.get("refdes") and r.get("pin"))):
                if row.get("refdes") and row.get("pin"):
                    pads.append((source["id"], row, "L"+str(mapping[film["name"]]), from_wkb(shape_wkb(shape.wkb_hex, transform))))
    copper_targets = {}
    for target_id, films in geometries.items():
        copper_targets[target_id] = {}
        for film in films:
            copper = from_wkb(film["geometry_wkb"]).buffer(tolerance)
            prepare(copper)
            copper_targets[target_id][film["name"]] = copper
    for sid, row, layer, shape in pads:
        for target_id, targets in copper_targets.items():
            tick()
            copper = targets.get(layer)
            if copper is None:
                continue
            inside = copper.covers(shape)
            key = str(row.get("refdes", ""))+"."+str(row.get("pin", ""))+":"+layer+":"+sid+":"+target_id
            object_row("pad_copper", key, [dict(source_id=sid, record=row, geometry_wkb=shape.wkb_hex), dict(source_id=target_id, record=dict(layer=layer, contains=inside))])
            native_projection = next(s for s in sources if s["id"] == sid)["kind"] == "brd"
            status = "pass" if inside else "review" if native_projection else "fail"
            check("joint_pad_copper", status, key+"：焊盘轮廓对照最终铜，不用中心点冒充焊盘"+
                  ("；extracta FULL_GEOMETRY方向/标准图元投影仍需独立验证，不把投影差异直接判为真实缺铜" if not inside and native_projection else ""), [sid, target_id], scope=layer)
    inventories = []
    for source in sources:
        if source["id"] not in registered:
            continue
        rows = []
        for row in source["data"].get("holes", []):
            xy = point_xy(row, registered[source["id"]])
            diameter = row.get("diameter_mm", row.get("drill_mm"))
            if xy and finite(diameter):
                layer_names = {str(r.get("name", "")).upper(): r.get("index") for r in source["data"].get("stackup", [])}
                start = row.get("start_layer")
                end = row.get("end_layer")
                start = layer_names.get(str(start).upper(), start)
                end = layer_names.get(str(end).upper(), end)
                rows.append(dict(row, x_mm=xy[0], y_mm=xy[1], diameter_mm=diameter,
                                 normalized_start_layer=start if type(start) is int else None,
                                 normalized_end_layer=end if type(end) is int else None))
        if rows:
            inventories.append((source["id"], rows))
    for i, (sid, left) in enumerate(inventories):
        for tid, right in inventories[i+1:]:
            trees = STRtree([Point(r["x_mm"], r["y_mm"]) for r in right])
            used = defaultdict(list)
            for index, row in enumerate(left):
                tick()
                hits = []
                for candidate in trees.query(Point(row["x_mm"], row["y_mm"]).buffer(tolerance)):
                    other = right[int(candidate)]
                    if abs(row["diameter_mm"]-other["diameter_mm"]) <= tolerance and hypot(row["x_mm"]-other["x_mm"], row["y_mm"]-other["y_mm"]) <= tolerance:
                        hits.append(int(candidate))
                if len(hits) == 1:
                    used[hits[0]].append(index)
                obj = object_row("hole", sid+":"+str(index)+":"+tid, [dict(source_id=sid, record=row)]+[dict(source_id=tid, record=right[h]) for h in hits])
                obj["status"] = "mapped" if len(hits) == 1 else "ambiguous" if hits else "unmatched"
                check("joint_hole_mapping", "pass" if len(hits) == 1 else "review", "逐孔中心/孔径有界唯一匹配；层段/镀覆/工艺保持原值", [sid, tid], len(hits), 1, "count")
                if len(hits) == 1:
                    other = right[hits[0]]
                    for field in ("plated", "process", "normalized_start_layer", "normalized_end_layer"):
                        a, b = row.get(field), other.get(field)
                        status = "review" if a is None or b is None else "pass" if a == b else "fail"
                        check("joint_hole_"+field, status, "唯一孔映射后的明确属性核对，不用孔径猜孔型/跨度", [sid, tid], b, a, scope=str(index))
            if any(len(v) != 1 for v in used.values()) or len(used) != len(right):
                check("joint_hole_inventory", "review", "存在反向重复或额外孔，不以单向匹配证明孔全集一致", [sid, tid])
