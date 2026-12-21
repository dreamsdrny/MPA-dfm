"""Cadence 孔类型与制造工艺分开处理；未知、冲突不能当作通孔。"""
import re


def is_through_span(span):
    parts = re.split(r"\s+to\s+", span or "", flags=re.I)
    return len(parts) == 2 and parts[0].strip().upper() == "TOP" and parts[1].strip().upper() == "BOTTOM"


def unverified_hole_inputs(design, sources):
    """旧版名称/孔径推算值不能作为已确认的机械或激光孔能力输入。

    只检查带来源的孔能力字段；人工确认值和实际几何测量值不受影响。
    返回被拒绝的字段及来源，供判定层保留待确认说明。
    """
    fields = ("min_mech_drill", "max_mech_drill", "min_laser_via",
              "min_annular_ring", "min_annular_ring_laser")
    hints = ("焊盘栈命名", "按孔径", "同孔径下焊盘", "启发", "推算")
    rejected = {}
    for field in fields:
        detail = (sources.get(field) or {}).get("source") or ""
        if design.get(field) is not None and any(hint in detail for hint in hints):
            rejected[field] = detail
    return rejected


def cadence_hole_kind(value):
    """Cadence 类型：Thru Pin/Via 为通孔，BBVia/Microvia 为盲埋孔。"""
    token = re.sub(r"[\s_-]+", "", str(value or "")).upper()
    return {"THRUPIN": "through", "THROUGHPIN": "through", "THRUVIA": "through",
            "THROUGH": "through", "BBVIA": "blind", "MICROVIA": "blind",
            "UVIA": "blind"}.get(token, "unknown")


def classify_span(start, end, layer_count):
    """Classify an explicit copper-layer span, never from a padstack name.

    Cadence names such as VIA8-16 describe pad/drill sizes, not the layer span.
    Only the object's START_LAYER_NAME / END_LAYER_NAME (or drill-chart span)
    can distinguish through, blind and buried holes.
    """
    if (layer_count is None or isinstance(layer_count, bool) or not isinstance(layer_count, int)
            or layer_count < 2 or isinstance(start, bool) or isinstance(end, bool)
            or not isinstance(start, int) or not isinstance(end, int)):
        return {"hole_type": "unknown", "reason": "缺明确起止层或总铜层数"}
    if not 1 <= start < end <= layer_count:
        return {"hole_type": "unknown", "reason": f"跨层 L{start}-L{end}/{layer_count} 无效"}
    if start == 1 and end == layer_count:
        return {"hole_type": "through", "reason": f"跨层 L1-L{layer_count}，贯穿全板"}
    if start == 1 or end == layer_count:
        return {"hole_type": "blind", "reason": f"跨层 L{start}-L{end}/{layer_count}，一端到外层"}
    return {"hole_type": "buried", "reason": f"跨层 L{start}-L{end}/{layer_count}，两端均在内层"}


def hole_type_label(value):
    return {"through": "通孔", "blind": "盲孔", "buried": "埋孔",
            "unknown": "待确认"}.get(str(value or ""), str(value or "待确认"))


def summarize_holes(rows):
    """Aggregate explicit hole spans and nets for report/UI.

    The result is one row per object kind/span/diameter/net so a 960-hole net
    does not become 960 report lines, while every net remains visible.
    """
    groups = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind", "")).upper()
        object_kind = "via" if kind in ("VIA", "VIA CLASS") else "pin" if kind in ("PIN", "PIN CLASS") else "hole"
        span = row.get("span_layers") or []
        start = span[0] if len(span) == 2 else row.get("start_layer")
        end = span[1] if len(span) == 2 else row.get("end_layer")
        diameter = row.get("drill_mm")
        if diameter is None:
            diameter = row.get("diameter_mm")
        try:
            diameter = round(float(diameter), 4) if diameter is not None else None
        except (TypeError, ValueError):
            diameter = None
        net = str(row.get("net") or "未获取")
        hole_type = row.get("hole_type") or classify_span(start, end, row.get("layer_count"))["hole_type"]
        key = (object_kind, hole_type, start, end, diameter, net)
        group = groups.get(key)
        if group is None:
            group = groups[key] = dict(object_kind=object_kind, hole_type=hole_type,
                start_layer=start, end_layer=end, diameter_mm=diameter, net=net, count=0,
                span_label=row.get("span_label") or "", padstacks=[])
        group["count"] += 1
        padstack = str(row.get("padstack") or "").strip()
        if padstack and padstack not in group["padstacks"]:
            group["padstacks"].append(padstack)
    return sorted(groups.values(), key=lambda r: (
        {"through": 0, "blind": 1, "buried": 2}.get(r["hole_type"], 3),
        r["start_layer"] if isinstance(r["start_layer"], int) else 99,
        r["end_layer"] if isinstance(r["end_layer"], int) else 99,
        r["diameter_mm"] if r["diameter_mm"] is not None else 99,
        r["net"]))


def padstack_kind(name):
    """返回名称前缀的非权威提示；绝不能用于认定实际 Cadence 类型。"""
    text = str(name or "").strip()
    match = re.match(r"^(THRU[ _-]?PIN|BBVIA|MICROVIA|VIA)(?=$|[0-9_ .-])", text, re.I)
    if not match:
        return "unknown"
    return cadence_hole_kind(match.group(1))


def classify_hole(name="", cadence_type="", is_through=None, span=None, layer_count=None):
    """Return kind/reason from explicit object attributes, never a padstack name.

    An Allegro generic VIA/PIN object with isThrough is classified using that
    attribute, not the generic object's label. Process is deliberately separate.
    """
    evidence = []
    token = re.sub(r"[\s_-]+", "", str(cadence_type or "")).upper()
    if is_through is True:
        evidence.append(("through", "Cadence isThrough"))
    elif is_through is False and token in ("VIA", "THRUVIA", "BBVIA", "MICROVIA"):
        evidence.append(("blind", "Cadence isThrough=false：非贯通 Via"))
    if token not in ("VIA", "PIN"):
        kind = cadence_hole_kind(cadence_type)
        if kind != "unknown":
            evidence.append((kind, f"Cadence 类型 {cadence_type}"))
    # Padstack names and VIA_LIST entries are user-defined. A suffix like
    # _1-2 is a hint only; it does not prove the database's actual span.
    span_unresolved = False
    span_type = None
    if span and layer_count and len(span) == 2:
        if not all(isinstance(part, int) and not isinstance(part, bool) for part in span):
            span_unresolved = True
        else:
            first, last = sorted(span)
            span_class = classify_span(first, last, layer_count)
            if span_class["hole_type"] != "unknown":
                span_type = span_class["hole_type"]
                evidence.append(("through" if span_type == "through" else "blind",
                                 span_class["reason"]))
            else:
                span_unresolved = True
    elif span:
        span_unresolved = True
    kinds = {kind for kind, _ in evidence}
    if span_unresolved and not evidence:
        return {"kind": "unknown", "hole_type": "unknown",
                "reason": "名称标有跨层，但总层数未知或跨层无效，需确认"}
    if is_through is False and evidence and all(kind == "through" for kind, _ in evidence):
        return {"kind": "unknown", "hole_type": "unknown",
                "reason": "孔型证据冲突：Cadence isThrough=false 与通孔类型不一致"}
    if len(kinds) == 1:
        kind = evidence[0][0]
        hole_type = span_type if span_type else ("through" if kind == "through" else "blind")
        return {"kind": kind, "hole_type": hole_type,
                "reason": "；".join(source for _, source in evidence)}
    if len(kinds) > 1:
        return {"kind": "unknown", "hole_type": "unknown",
                "reason": "孔型证据冲突：" + "；".join(source for _, source in evidence)}
    return {"kind": "unknown", "hole_type": "unknown",
            "reason": "缺少已验证的 Cadence 类型或跨层；焊盘栈名称和孔径不证明孔型"}
