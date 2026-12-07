"""Normalize explicit BRD/ODB/X2 network identities; never infer nets from copper."""
import math

from src.net_locate import _aggregate


def inventory(names=(), items=(), source="", warnings=(), board=None):
    nets = _aggregate(sorted(set(names)), items, [])
    return dict(ok=bool(nets), nets=nets, net_count=len(nets),
                geometry_net_count=sum(bool(n["bbox"]) for n in nets),
                has_geometry=any(n["bbox"] for n in nets), name_source=source,
                sources=[dict(file=source, kind="自动提取", count=len(items), nets=len(nets))] if source else [],
                warnings=list(warnings), board=board or dict(ok=False, outline=[]))


def native_inventory(payload, brd_path=""):
    from src.net_locate import _archive_net_names, _board_info
    names, _ = _archive_net_names(brd_path)
    objects = payload.get("objects") or {}
    items = []
    seen = set()
    for collection, kind in (("pins", "PIN"), ("vias", "VIA"), ("traces", "TRACE")):
        for row in objects.get(collection, []):
            if not row.get("net"):
                continue
            if kind == "TRACE":
                points = row.get("points") or row.get("endpoints_mm") or []
                for a, b in zip(points, points[1:]):
                    items.append(dict(kind=kind, net=row["net"], layer=row.get("layer", ""),
                        x1_mm=a[0], y1_mm=a[1], x2_mm=b[0], y2_mm=b[1],
                        x_mm=(a[0]+b[0])/2, y_mm=(a[1]+b[1])/2,
                        length_mm=math.dist(a, b), width_mm=row.get("width_mm"), source=row.get("source", "")))
            elif row.get("x_mm") is not None and row.get("y_mm") is not None:
                key = (kind, row["net"], row.get("refdes"), row.get("pin"), row["x_mm"], row["y_mm"])
                if key not in seen:
                    items.append(dict(row, kind=kind))
                    seen.add(key)
    warnings = ["仅显示明确网络归属的已提取对象；不等于完整跨层连通性检查"]
    if not items:
        warnings.append("未取得带网络的原生坐标；网络名可显示，坐标不猜测。请查看本轮提取状态")
    return inventory(names, items, "BRD objects/Net.xml + 本轮 extracta", warnings,
                     _board_info(brd_path) if brd_path else None)


def gerber_inventory(films):
    from src.domain.feature_ownership import surviving_features
    items, names = [], set()
    for film in films:
        if not film["role"].startswith("copper"):
            continue
        normalized=dict(geometry_wkb=film["geometry"].wkb_hex, records=[dict(obj,
            geometry_wkb=obj["geometry"].wkb_hex,polarity="P" if obj.get("dark") else "N") for obj in film.get("objects",[])])
        for obj,shape in surviving_features(normalized,lambda r:bool(r.get("net"))):
            net = obj.get("net", "")
            if not net:
                continue
            names.add(net)
            x0, y0, x1, y1 = shape.bounds
            # SHAPE is deliberately not classified as a pin/via/trace.
            items.append(dict(kind="SHAPE", net=net, layer=film["role"],
                x_mm=(x0+x1)/2, y_mm=(y0+y1)/2, w_mm=x1-x0, h_mm=y1-y0,
                source=film["path"]))
    return inventory(names, items, "Gerber X2/X3 .N 网络属性",
        ["普通 Gerber 不含网络名；无 .N 属性时不能凭铜图形猜网络"] if not names else
        ["位置为明确 .N 属性图元在最终铜中的包络；不证明跨层连通性"])


def odb_inventory(layout):
    from src.domain.feature_ownership import surviving_features
    items, names = [], set(layout.get("net_names", []))
    for film in layout.get("films", []):
        if film.get("role") != "copper":
            continue
        for feature,shape in surviving_features(film,lambda r:bool(r.get("net"))):
            net = feature.get("net")
            if not net:
                continue
            names.add(net)
            x0, y0, x1, y1 = shape.bounds
            items.append(dict(kind="PIN" if feature.get("refdes") else "SHAPE", net=net,
                layer=film["name"], refdes=feature.get("refdes", ""), pin=feature.get("pin", ""),
                x_mm=(x0+x1)/2, y_mm=(y0+y1)/2, w_mm=x1-x0, h_mm=y1-y0, source=film["source"]))
    for component in layout.get("component_records", []):
        for pin in component.get("pins", []):
            if pin.get("net"):
                names.add(pin["net"])
    return inventory(names, items, "ODB++ EDA NET / FID（step: " + str(layout.get("selected_step")) + "）",
                     ["仅当前 step 的明确 EDA/FID 网络归属；不混合不同来源原点"])
