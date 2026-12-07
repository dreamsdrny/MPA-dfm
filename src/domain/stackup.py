"""逐铜层 DFM 输入合同：层序和铜厚必须来自叠构，不用外层值猜内层。"""
import re
import math

MAX_COPPER_LAYERS = 256


def layer_count(value):
    """Zero/None/blank denote unknown; declared counts are bounded integers."""
    if value is None or isinstance(value,str) and not value.strip():
        return 0
    if isinstance(value,bool):raise ValueError("layer_count不能为布尔值")
    try:number=float(value)
    except (TypeError,ValueError,OverflowError):raise ValueError("layer_count必须为非负整数") from None
    if not math.isfinite(number) or not number.is_integer() or not 0 <= number <= MAX_COPPER_LAYERS:
        raise ValueError(f"layer_count必须为0至{MAX_COPPER_LAYERS}的整数，超出铜层预算")
    return int(number)


def layer_number(name, layer_count=None):
    text = str(name or "").strip().upper()
    if text in ("TOP", "COPPER_TOP", "MASK_TOP"):
        return 1
    if text in ("BOTTOM", "BOT", "COPPER_BOTTOM", "MASK_BOTTOM"):
        return layer_count
    match = re.fullmatch(r"(?:L|LAYER|IN)[_-]?(\d+)(?:[_-].*)?", text)
    return int(match[1]) if match else None


def copper_layers(design, outer_copper_um=None):
    """stackup 是按层号的铜层表；layers/layer_count 只补待确认行，不补内层铜厚。"""
    from src.domain.pcb_rules import normalize_copper_um
    rows = design.get("stackup")
    if rows is None:rows=[]
    if isinstance(rows, dict):
        rows = rows.get("layers", [])
    if not isinstance(rows,(list,tuple)) or len(rows)>MAX_COPPER_LAYERS:
        raise ValueError(f"stackup必须为不超过{MAX_COPPER_LAYERS}条的铜层表")
    count = layer_count(design.get("layer_count"))
    if outer_copper_um is not None:outer_copper_um=normalize_copper_um(outer_copper_um)
    indexed = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("stackup 必须是含 index/name/copper_um 的铜层表")
        declared=row.get("index")
        if declared is None:declared=layer_number(row.get("name"), count)
        if isinstance(declared,bool):raise ValueError("叠构铜层index不能为布尔值")
        try:index_value=float(declared) if declared is not None else 0.
        except (TypeError,ValueError,OverflowError):raise ValueError("叠构铜层index必须为正整数") from None
        if not math.isfinite(index_value) or not index_value.is_integer():
            raise ValueError("叠构铜层 index 必须为整数")
        index = int(index_value)
        if index <= 0 or index in indexed:
            raise ValueError("叠构铜层 index 必须为不重复的正整数")
        if index>MAX_COPPER_LAYERS:raise ValueError(f"叠构index超出layer_count预算{MAX_COPPER_LAYERS}")
        indexed[index] = dict(row, index=index, name=row.get("name") or f"L{index}")
    if indexed and not count:
        count = max(indexed)
    if indexed and max(indexed) > count:
        raise ValueError("叠构铜层层号超出 layer_count")
    names=design.get("layers") or []
    if not isinstance(names,(list,tuple)) or len(names)>MAX_COPPER_LAYERS:
        raise ValueError(f"layers必须为不超过{MAX_COPPER_LAYERS}条的铜层名表")
    for name in names:
        name = name.get("name") if isinstance(name, dict) else name
        index = layer_number(name, count)
        if index and index <= count:
            indexed.setdefault(index, dict(index=index, name=name))
    for index in range(1, count + 1):
        indexed.setdefault(index, dict(index=index, name=f"L{index}"))
    result = []
    for index, row in sorted(indexed.items()):
        outer = index in (1, count)
        copper_um = row.get("copper_um")
        source = row.get("source") or "叠构输入"
        if copper_um is None and outer and outer_copper_um is not None:
            copper_um, source = outer_copper_um, "外层手工 copper_um"
        if copper_um is not None:
            copper_um = normalize_copper_um(copper_um)
        result.append(dict(row, copper_um=copper_um, outer=outer, source=source))
    return result


def match_layer(rows, name=None, index=None):
    if index:
        return next((row for row in rows if row["index"] == index), None)
    text = str(name or "").upper()
    return next((row for row in rows if str(row["name"]).upper() == text), None)
