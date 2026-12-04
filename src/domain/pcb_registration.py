"""Hash-bound product identity and rigid registration, never nearest-object joins.

Coordinates entering this module have already been decoded into millimetres.
Three non-collinear named anchors determine handedness; every shared identity
is then checked, not just the three fitting points. Scale fitting is forbidden.
"""
from collections import defaultdict
from math import atan2, cos, degrees, hypot, isfinite, radians, sin

from shapely.affinity import affine_transform
from shapely import from_wkb


def finite(value):
    return type(value) in (int, float) and isfinite(value)


def matrix(transform):
    angle = transform.get("rotation_deg", 0)
    dx, dy = transform.get("dx_mm", 0), transform.get("dy_mm", 0)
    mirror = transform.get("mirror_x", False)
    if not all(finite(v) for v in (angle, dx, dy)) or type(mirror) is not bool:
        raise ValueError("配准需有限旋转/位移及布尔mirror_x；禁止缩放或非刚性变换")
    if set(transform) - {"rotation_deg", "dx_mm", "dy_mm", "mirror_x"}:
        raise ValueError("配准只允许旋转、平移及X镜像，不接受缩放或未知字段")
    c, s, sign = cos(radians(angle)), sin(radians(angle)), -1 if mirror else 1
    return [sign*c, -s, sign*s, c, dx, dy]


def point_xy(row, transform):
    if not finite(row.get("x_mm")) or not finite(row.get("y_mm")):
        return None
    a, b, d, e, x, y = matrix(transform)
    return (a*row["x_mm"]+b*row["y_mm"]+x, d*row["x_mm"]+e*row["y_mm"]+y)


def shape_wkb(value, transform):
    return affine_transform(from_wkb(value), matrix(transform)).wkb_hex


def anchor_index(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("refdes") and row.get("pin") and finite(row.get("x_mm")) and finite(row.get("y_mm")):
            groups[(str(row["refdes"]).strip().upper(), str(row["pin"]).strip())].append(row)
    # Duplicate pin records are not silently collapsed, including repeated XY.
    return {key: values[0] for key, values in groups.items() if len(values) == 1}


def register_points(moving, fixed, tolerance_mm=.004, declared=None):
    if not finite(tolerance_mm) or not 0 < tolerance_mm <= .02:
        raise ValueError("配准容差必须为(0,0.02]mm；不得用大容差掩盖版本差异")
    left, right = anchor_index(moving), anchor_index(fixed)
    keys = sorted(left.keys() & right.keys())
    if len(keys) < 3:
        return dict(status="review", transform=None, anchors=len(keys), note="少于3个唯一同身份引脚，不能验证原点/旋转/镜像")
    origin = keys[0]
    # Linear search, not combinatorial trial fitting on a favourable subset.
    second = next((k for k in keys[1:] if hypot(right[k]["x_mm"]-right[origin]["x_mm"], right[k]["y_mm"]-right[origin]["y_mm"]) > 10*tolerance_mm), None)
    if second is None:
        return dict(status="review", transform=None, anchors=len(keys), note="配准锚点重合或基线过短")
    p, q = right[origin], right[second]
    baseline = hypot(q["x_mm"]-p["x_mm"], q["y_mm"]-p["y_mm"])
    noncollinear = any(abs((q["x_mm"]-p["x_mm"])*(right[k]["y_mm"]-p["y_mm"])-(q["y_mm"]-p["y_mm"])*(right[k]["x_mm"]-p["x_mm"])) / baseline > 10*tolerance_mm for k in keys)
    if not noncollinear:
        return dict(status="review", transform=None, anchors=len(keys), note="锚点共线，不能唯一验证镜像关系")
    candidates = []
    if declared is not None:
        matrix(declared)
        candidates = [declared]
    else:
        for mirror in (False, True):
            a, b = left[origin], left[second]
            sign = -1 if mirror else 1
            angle = degrees(atan2(q["y_mm"]-p["y_mm"], q["x_mm"]-p["x_mm"])-atan2(b["y_mm"]-a["y_mm"], sign*(b["x_mm"]-a["x_mm"])))
            transform = dict(rotation_deg=angle, mirror_x=mirror, dx_mm=0, dy_mm=0)
            xy = point_xy(a, transform)
            transform.update(dx_mm=p["x_mm"]-xy[0], dy_mm=p["y_mm"]-xy[1])
            candidates.append(transform)
    verified = []
    best = None
    for transform in candidates:
        residuals = [hypot(point_xy(left[k], transform)[0]-right[k]["x_mm"], point_xy(left[k], transform)[1]-right[k]["y_mm"]) for k in keys]
        error = max(residuals)
        best = error if best is None else min(best, error)
        if error <= tolerance_mm:
            verified.append((transform, error))
    if len(verified) != 1:
        return dict(status="conflict" if not verified else "review", transform=None, anchors=len(keys), max_residual_mm=best,
                    note="所有同身份锚点不能由唯一刚性变换解释；保留冲突，不选择最近/部分锚点")
    transform, error = verified[0]
    return dict(status="verified", transform=transform, anchors=len(keys), max_residual_mm=error,
                note="唯一引脚身份、非共线锚点及全部共有引脚残差验证；不拟合单位或比例")


def product_identity(source, reference):
    a, b = source.get("declaration", {}), reference.get("declaration", {})
    for field in ("board_id", "revision"):
        if a.get(field) and b.get(field) and a[field] != b[field]:
            return dict(status="conflict", basis="板号/版本声明冲突："+field)
    if source.get("source_brd_sha256") and source.get("source_brd_sha256") == reference.get("source_brd_sha256"):
        return dict(status="verified", basis="本轮导出与原生提取绑定同一BRD SHA-256")
    if all(a.get(k) and a.get(k) == b.get(k) for k in ("board_id", "revision")):
        return dict(status="verified", basis="逐来源内容哈希绑定的板号/版本声明；声明不等同实物认证")
    return dict(status="review", basis="缺少逐来源哈希绑定的板号/版本；同名/同目录不是同版证据")


def validate_contract(document):
    if not isinstance(document, dict) or type(document.get("schema_version")) is not int or document.get("schema_version") != 1:
        raise ValueError("联合资料合同需要schema_version=1")
    if set(document)-{"schema_version", "sources", "tolerance_mm", "connectivity"}:
        raise ValueError("联合资料合同含未知字段")
    entries = document.get("sources", [])
    if not isinstance(entries, list) or len(entries) > 32:
        raise ValueError("联合合同sources须为最多32项数组")
    seen = set()
    for entry in entries:
        allowed = {"path", "sha256", "board_id", "revision", "step", "layer_map", "transform", "control_points", "logical_complete", "source", "access_layer_map"}
        if not isinstance(entry, dict) or set(entry)-allowed:
            raise ValueError("联合合同来源含未知字段")
        if any(not isinstance(entry.get(k), str) or not entry[k].strip() for k in ("path", "sha256", "board_id", "revision", "source")):
            raise ValueError("每个来源须明确path/sha256/board_id/revision/source")
        if any(len(entry[k]) > 4096 for k in ("path", "board_id", "revision", "source")):
            raise ValueError("联合来源声明文本超过4096字符")
        if len(entry["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in entry["sha256"]):
            raise ValueError("联合来源SHA-256无效")
        key = entry["path"].casefold()
        if key in seen:
            raise ValueError("联合合同来源重复")
        seen.add(key)
        if "logical_complete" in entry and type(entry["logical_complete"]) is not bool:
            raise ValueError("logical_complete须为布尔值")
        if "transform" in entry:
            if not isinstance(entry["transform"], dict):
                raise ValueError("transform须为对象")
            matrix(entry["transform"])
        for field in ("layer_map", "access_layer_map"):
            mapping = entry.get(field, {})
            if not isinstance(mapping, dict):
                raise ValueError(field+"须为对象")
            for key, value in mapping.items():
                values = value if field == "access_layer_map" and isinstance(value, list) else [value]
                if not isinstance(key, str) or not values or any(type(v) is not int or v < 1 for v in values):
                    raise ValueError(field+"须映射到正整数铜层序号")
            if field == "layer_map" and len(set(mapping.values())) != len(mapping):
                raise ValueError("层映射必须一一对应，禁止把两层合为一层")
        controls = entry.get("control_points", [])
        if not isinstance(controls, list) or len(controls) > 10000:
            raise ValueError("控制点数组超过预算")
        for row in controls:
            if not isinstance(row, dict) or not row.get("id") or any(not finite(row.get(k)) for k in ("x_mm", "y_mm", "target_x_mm", "target_y_mm")):
                raise ValueError("控制点需唯一id及明确毫米源/目标XY")
        if len({r["id"] for r in controls}) != len(controls):
            raise ValueError("控制点身份重复")
    tolerance = document.get("tolerance_mm", .004)
    if not finite(tolerance) or not 0 < tolerance <= .02:
        raise ValueError("联合容差须为(0,0.02]mm")
    connectivity = document.get("connectivity", {})
    if not isinstance(connectivity, dict) or set(connectivity)-{"source", "geometry_complete", "barrels_complete", "net_ties_complete"}:
        raise ValueError("联合网络完整性合同无效")
    for key, value in connectivity.items():
        if key != "source" and type(value) is not bool:
            raise ValueError("网络完整性必须为布尔值")
        if key != "source" and value and not connectivity.get("source"):
            raise ValueError("网络完整性确认需记录依据source")
    return document
