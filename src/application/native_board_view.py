"""Show actual native objects when no manufacturing bottom view is available."""
from shapely.geometry import Polygon,LineString
from shapely.ops import unary_union


def native_board_model(result):
    from src.domain.geometry_view import build_view_model
    from src.infrastructure.cancellation import checkpoint
    objects=(result.get("native_extraction") or {}).get("objects") or {}
    layers=[]
    for key,role in (("bounds","component"),("pads","copper")):
        shapes=[]
        for row in objects.get(key,[]):
            checkpoint()
            if row.get("outline"):shapes.append(Polygon(row["outline"]))
        if shapes:layers.append(dict(name="原生 "+key,role=role,geometry=unary_union(shapes)))
    traces=[LineString(row["points"]) for row in objects.get("traces",[]) if row.get("points")]
    if traces:layers.append(dict(name="原生走线中心线",role="copper",geometry=unary_union(traces)))
    if objects.get("board_outline"):layers.append(dict(name="原生板框",role="outline",geometry=Polygon(objects["board_outline"])))
    # Location glyphs indicate actual instance origins, not invented body sizes.
    import math
    origins=[]
    for row in (result.get("native_extraction") or {}).get("components",[]):
        if all(type(row.get(k)) in (int,float) and math.isfinite(row[k]) for k in ("x_mm","y_mm")):
            x,y=row["x_mm"],row["y_mm"]
            origins.extend((LineString([(x-.1,y),(x+.1,y)]),LineString([(x,y-.1),(x,y+.1)])))
    if origins:layers.append(dict(name="器件原点标记（非本体轮廓）",role="component",geometry=unary_union(origins)))
    if not layers:return None
    model=build_view_model(layers,source=result.get("input_brd",""),notes=["BRD原生对象预览；不等于完整最终铜；不叠加其他制造来源问题"])
    from src.application.source_identity import geometry_identity
    model["input_fingerprints"]=result.get("input_fingerprints",[])
    model["coordinate_frame_id"]=geometry_identity(result["input_brd"],"brd") if result.get("input_brd") else "native-brd"
    return model
