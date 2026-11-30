"""Explicitly synthetic presentation model; never an analysis input/result."""
def demo_model():
    from shapely.geometry import LineString, Point, box
    from shapely.ops import unary_union
    from src.application.geometry_view import build_view_model

    pads, tracks, holes, silk = [], [], [], []
    for x in (16, 38, 60, 82):
        for y in (16, 32, 48):
            silk.append(box(x-7, y-5, x+7, y+5).boundary)
            for dx in (-5, 5):
                pads.append(box(x+dx-1.6, y-1.3, x+dx+1.6, y+1.3))
            tracks.append(LineString([(x+5, y), (x+10, y), (x+13, y+3)]).buffer(.45))
    for x in (7, 93):
        for y in (7, 57):
            hole = Point(x, y).buffer(1.6)
            holes.append(hole.boundary)
            pads.append(Point(x, y).buffer(2.6).difference(hole))
    for i in range(12):
        pads.append(box(30+i*3.2, 6, 31.8+i*3.2, 10))
    model = build_view_model([
        dict(name="TOP_COPPER", role="copper", geometry=unary_union(pads+tracks)),
        dict(name="BOTTOM_COPPER", role="copper", geometry=LineString([(10, 11), (25, 56), (75, 56), (90, 11)]).buffer(.6)),
        dict(name="TOP_SILK", role="silkscreen", geometry=unary_union(silk)),
        dict(name="NC_DRILL", role="drill", geometry=unary_union(holes)),
        dict(name="BOARD_OUTLINE", role="outline", geometry=box(0, 0, 100, 64).boundary),
    ], issues=[dict(item="演示 · 间距复核", x_mm=21, y_mm=16),
               dict(item="演示 · 丝印复核", x_mm=60, y_mm=48),
               dict(item="演示 · 孔边距复核", x_mm=93, y_mm=57)])
    model["notes"] = []  # the page supplies one explicit demo disclaimer
    return model
