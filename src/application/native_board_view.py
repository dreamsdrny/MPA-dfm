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
    if not layers:return None
    model=build_view_model(layers,source=result.get("input_brd",""),notes=["BRD原生对象预览；不等于完整最终铜；不叠加其他制造来源问题"])
    model["input_fingerprints"]=result.get("input_fingerprints",[]);model["coordinate_frame_id"]="native-brd"
    return model
