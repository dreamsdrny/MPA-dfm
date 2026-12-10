"""ODB final copper + explicit hole manufacturing semantics, never nearest FID guesses."""
import json
import re
from shapely import from_wkb
from shapely.geometry import GeometryCollection


def odb_process_inputs(path, layout, overrides=None):
    from src.domain.feature_ownership import surviving_features
    from src.infrastructure.archives import InputContainer
    options = {}
    with InputContainer(path) as container:
        prefix = layout.get("root", "").rstrip("/")
        prefix = prefix+"/" if prefix else ""
        manifest = container.find(prefix+"dfm_geometry.json")
        if manifest:
            data = json.loads(container.text(manifest))
            if not isinstance(data, dict):
                raise ValueError("ODB++ dfm_geometry.json 必须为对象")
            options.update(data.get("geometry_options", data))
    options.update(overrides or {})
    holes, films = [], []
    metadata = options.get("odb_hole_attributes", {})
    if not isinstance(metadata, dict):
        raise ValueError("odb_hole_attributes 必须为 layer:index 到工艺属性映射")
    used = set()
    for film in layout["films"]:
        if film.get("status") != "parsed":
            continue
        if film["role"] == "copper":
            regions = [dict(net=f["net"],geometry=shape)
                       for f,shape in surviving_features(film,lambda r:bool(r.get("net")))]
            films.append(dict(role=f"copper_L{film['copper_index']}", copper_index=film["copper_index"],
                              path=film["source"], geometry=from_wkb(film["geometry_wkb"]),net_regions=regions))
        if film["role"] != "drill":
            continue
        for feature,shape in surviving_features(film):
            if feature.get("polarity") != "P" or not feature.get("geometry_wkb"):
                continue
            ident = f"{film['name']}:{feature['index']}"
            attrs = feature.get("attributes", {})
            explicit = metadata.get(ident, {})
            if not isinstance(explicit, dict):
                raise ValueError("ODB++ 逐孔工艺属性必须为对象")
            if ident in metadata: used.add(ident)
            # Only the explicit boolean tokens are recognized. Unknown ODB
            # attributes remain unknown; .pad_usage alone is not fill evidence.
            boolean = {True:True, False:False, "1":True, "0":False, "yes":True, "no":False}
            hole = dict(id=ident, geometry=shape, source=film["source"], kind="via" if feature.get("kind") == "VIA" else None,
                        net=feature.get("net", ""), start_layer=film.get("start_layer"),end_layer=film.get("end_layer"),
                        diameter_mm=feature.get("diameter_mm"), alignment_confirmed=True, brd_alignment=False,
                        resin_filled=boolean.get(attrs.get(".resin_filled")), is_large=boolean.get(attrs.get(".is_large")))
            if re.fullmatch(r"r\d+(?:\.\d+)?", feature.get("symbol", ""), re.I):
                hole["diameter_mm"] = shape.bounds[2]-shape.bounds[0]
            allowed = {"kind", "plated", "resin_filled", "is_large", "diameter_compensation_mm", "diameter_mm", "capped", "process_source"}
            if set(explicit)-allowed:
                raise ValueError("未知 ODB++ 孔工艺属性："+str(set(explicit)-allowed))
            hole.update(explicit)
            holes.append(hole)
    if set(metadata)-used:
        raise ValueError("ODB++ 孔工艺属性未命中原始孔ID："+", ".join(sorted(set(metadata)-used)))
    profile = layout.get("profile") or {}
    outline = from_wkb(profile["geometry_wkb"]) if profile.get("status") == "parsed" else GeometryCollection()
    return holes, films, outline, options
