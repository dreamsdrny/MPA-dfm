"""Basic BRD stackup screening; no SI/impedance/laminate optimization guesses."""
from copy import deepcopy
import math
from src.domain.stackup import MAX_COPPER_LAYERS


def basic_stackup(design):
    rows = design.get("stackup") or []
    if isinstance(rows, dict):
        rows = rows.get("layers") or []
    count = design.get("layer_count")
    if count in (None, 0) and rows:
        count = len(rows)
    if type(count) is not int or not 1 <= count <= MAX_COPPER_LAYERS:
        return dict(status="missing", count=None, stackup=[], note="BRD未提供明确铜层数，保留未获取，不按默认层数猜测")
    if not rows:
        return dict(status="partial", count=count, stackup=[], note="已取得BRD铜层数；逐层铜厚未提供，不开展复杂叠构判断")
    if (len(rows) != count or any(not isinstance(r, dict) or type(r.get("index")) is not int for r in rows)
            or {r["index"] for r in rows} != set(range(1, count+1))):
        return dict(status="conflict", count=count, stackup=[], note="BRD层数与stack-up铜层数量/层序明确不一致")
    names = [str(r.get("name") or "").strip().upper() for r in rows]
    if any(not n for n in names) or len(set(names)) != count:
        return dict(status="conflict", count=count, stackup=[], note="BRD stack-up铜层名缺失/重复，不能唯一对应")
    for row in rows:
        value = row.get("copper_um")
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value <= 0):
            return dict(status="conflict", count=count, stackup=[], note="BRD stack-up存在非正数/无效铜厚")
    complete = all(r.get("copper_um") is not None for r in rows)
    return dict(status="consistent" if complete else "partial", count=count,
        stackup=sorted(deepcopy(rows), key=lambda r: r["index"]),
        note="BRD层数与stack-up层序一致；只做基础检查，不推断阻抗/介质搭配/压合对称性或成品实测" if complete else
             "BRD层数与层序可对应；部分铜厚未提供，不补默认值、不开展复杂叠构判断")


def map_reference(reference, layout):
    """Transfer only a layer-index relation, never XY or product approval."""
    from src.domain.stackup import layer_number
    films = [f for f in layout.get("films", []) if str(f.get("role", "")).startswith("copper")]
    count = reference["layer_count"]
    declared = layout.get("copper_layer_count") or layout.get("layer_count")
    if declared and declared != count:
        return dict(status="conflict", note=f"制造资料明确铜层数 {declared} 与BRD {count} 不一致", stackup=[])
    if len(films) != count:
        return dict(status="conflict" if len(films) > count else "partial",
            note=f"制造资料解析铜层 {len(films)} / BRD {count}；层数不齐，不强行补齐或套用铜厚", stackup=[])
    indices = []
    for film in films:
        index = film.get("copper_index") or layer_number(str(film.get("role", "")).removeprefix("copper_"), count)
        indices.append(index)
    if any(type(i) is not int for i in indices) or set(indices) != set(range(1, count+1)):
        return dict(status="conflict", note="制造资料铜层序号重复/不明确，不按文件排序猜层序", stackup=[])
    rows = deepcopy(reference["stackup"])
    own = layout.get("stackup") or []
    if own:
        checked = basic_stackup(dict(layer_count=count, stackup=own))
        if checked["status"] == "conflict":
            return dict(status="conflict", note=checked["note"], stackup=[])
        # A tiny unit conversion/rounding difference is not a laminate defect.
        differences = []
        ref = {r["index"]: r for r in rows}
        for row in own:
            x, y = ref[row["index"]].get("copper_um"), row.get("copper_um")
            if x is not None and y is not None and abs(x-y) > max(5., abs(x)*.25):
                differences.append(row["index"])
        return dict(status="conflict" if differences else "consistent",
            note="制造资料与BRD铜厚存在明显差异："+str(differences) if differences else
                 "层数/层序基础核对一致；保留制造资料自身stack-up，不做微小铜厚差异复杂判断", stackup=[])
    return dict(status="reference", stackup=rows,
        note="使用本次所选BRD层数/stack-up作设计参考；未证明外部资料同版或坐标配准，不作为成品实测/制造放行")
