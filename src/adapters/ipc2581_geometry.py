"""Bounded IPC-2581 geometry subset; no guessed units, shapes or transforms."""
from math import isfinite

from shapely import affinity
from shapely.geometry import GeometryCollection, LineString, Point, Polygon, box
from shapely.ops import unary_union

from src.design_inputs.odb_features import arc_points


def tag(node):
    return node.tag.rsplit("}", 1)[-1]


def children(node, name):
    return [child for child in node if tag(child) == name]


def first(node, name):
    return next((child for child in node if tag(child) == name), None)


def number(value):
    result = float(value)
    if not isfinite(result):
        raise ValueError("IPC-2581 数值必须有限")
    return result


def unit_scale(unit):
    units = {"MM": 1.0, "MILLIMETER": 1.0, "INCH": 25.4, "MIL": .0254, "MICRON": .001}
    if str(unit).upper() not in units:
        raise ValueError("IPC-2581 缺少或不支持明确单位："+str(unit))
    return units[str(unit).upper()]


class GeometryDecoder:
    def __init__(self, scale, standard=None, user=None, lines=None, budget=None):
        self.scale = scale
        self.standard = standard if standard is not None else {}
        self.user = user if user is not None else {}
        self.lines = lines if lines is not None else {}
        self.active = set()
        self.budget = budget if budget is not None else [0, 0]

    def tick(self, count=1):
        self.budget[0] += count
        self.budget[1] += 1
        if self.budget[0] > 2_000_000 or self.budget[1] > 2_000_000:
            raise ValueError("IPC-2581图形/坐标超过预算")
        if self.budget[1] % 128 == 0:
            from src.infrastructure.cancellation import checkpoint
            checkpoint()

    def xy(self, node, x="x", y="y"):
        self.tick()
        return number(node.attrib[x])*self.scale, number(node.attrib[y])*self.scale

    def width(self, node):
        desc = first(node, "LineDesc")
        ref = first(node, "LineDescRef")
        if ref is not None:
            ident = ref.get("id")
            if ident not in self.lines:
                raise ValueError("未解析线型引用："+str(ident))
            return self.lines[ident]
        return number(desc.get("lineWidth"))*self.scale if desc is not None else None

    def path(self, node):
        points = []
        for child in node:
            kind = tag(child)
            if kind in ("PolyBegin", "PolyStepSegment"):
                points.append(self.xy(child))
            elif kind == "PolyStepCurve":
                if not points or child.get("clockwise") not in ("true", "false"):
                    raise ValueError("圆弧缺起点或明确方向")
                extra = arc_points(points[-1], self.xy(child), self.xy(child, "centerX", "centerY"), child.get("clockwise") == "true")
                self.tick(len(extra))
                points.extend(extra[1:])
            elif kind not in ("LineDesc", "LineDescRef", "FillDesc"):
                raise ValueError("未支持的轮廓节点："+kind)
        return points

    def transform(self, shape, node):
        form = first(node, "Xform")
        if form is not None:
            if set(form.attrib)-{"rotation", "mirror", "scale"}:
                raise ValueError("未支持Xform属性")
            factor = number(form.get("scale", "1"))
            if factor <= 0 or form.get("mirror", "false") not in ("true", "false"):
                raise ValueError("Xform缩放/镜像无效")
            shape = affinity.scale(shape, xfact=factor, yfact=factor, origin=(0, 0))
            shape = affinity.rotate(shape, number(form.get("rotation", "0")), origin=(0, 0))
            if form.get("mirror") == "true":
                shape = affinity.scale(shape, xfact=-1, yfact=1, origin=(0, 0))
        location = first(node, "Location")
        if location is not None:
            x, y = self.xy(location)
            shape = affinity.translate(shape, x, y)
        return shape

    def transformed_width(self, width, node):
        form = first(node, "Xform")
        return width * number(form.get("scale", "1")) if width is not None and form is not None else width

    def decode(self, node):
        self.tick()
        kind = tag(node)
        width = self.width(node)
        if kind in ("StandardPrimitiveRef", "UserPrimitiveRef"):
            ident = node.get("id")
            entries = self.standard if kind == "StandardPrimitiveRef" else self.user
            key = kind, ident
            if ident not in entries or key in self.active or len(self.active) >= 32:
                raise ValueError("缺少或循环图形引用："+str(ident))
            self.active.add(key)
            try:
                decoder, entry = entries[ident]
                decoder.active = self.active
                shape, referenced_width = decoder.decode(entry)
                return self.transform(shape, node), self.transformed_width(referenced_width, node)
            finally:
                self.active.remove(key)
        if kind in ("Circle", "RectCenter", "Oval", "RectRound", "RectCham"):
            if kind == "Circle":
                d = number(node.get("diameter"))*self.scale
                if d <= 0:
                    raise ValueError("圆直径必须为正数")
                shape = Point(0, 0).buffer(d/2, quad_segs=64)
            else:
                w, h = number(node.get("width"))*self.scale, number(node.get("height"))*self.scale
                if min(w, h) <= 0:
                    raise ValueError("矩形尺寸必须为正数")
                radius = min(w, h)/2 if kind == "Oval" else number(node.get("radius", "0"))*self.scale
                corners={"upperLeft":(-1,1),"upperRight":(1,1),"lowerLeft":(-1,-1),"lowerRight":(1,-1)}
                if kind in ("RectRound","RectCham") and any(node.get(key,"true") not in ("true","false") for key in corners):
                    raise ValueError("矩形圆角/倒角选择必须为明确布尔值")
                if radius < 0 or radius*2 > min(w, h):
                    raise ValueError("圆角半径无效")
                if radius:
                    if w==h and radius==w/2:
                        core=Point(0,0)
                    elif radius*2==h:
                        core=LineString([(-w/2+radius,0),(w/2-radius,0)])
                    elif radius*2==w:
                        core=LineString([(0,-h/2+radius),(0,h/2-radius)])
                    else:
                        core=box(-w/2+radius,-h/2+radius,w/2-radius,h/2-radius)
                    shape=core.buffer(radius,quad_segs=64)
                else:
                    shape=box(-w/2,-h/2,w/2,h/2)
                if kind=="RectRound" and radius:
                    shape=box(-w/2,-h/2,w/2,h/2)
                    for key,(sx,sy) in corners.items():
                        if node.get(key,"true")!="true":continue
                        x,y=sx*w/2,sy*h/2
                        cell=box(min(x,x-sx*radius),min(y,y-sy*radius),max(x,x-sx*radius),max(y,y-sy*radius))
                        disk=Point(x-sx*radius,y-sy*radius).buffer(radius,quad_segs=64)
                        shape=shape.difference(cell.difference(disk))
                if kind=="RectCham":
                    cut=number(node.get("chamfer"))*self.scale
                    if cut<=0 or cut*2>min(w,h):raise ValueError("倒角尺寸无效")
                    for key,(sx,sy) in corners.items():
                        if node.get(key,"true")!="true":continue
                        x,y=sx*w/2,sy*h/2
                        shape=shape.difference(Polygon([(x,y),(x-sx*cut,y),(x,y-sy*cut)]))
        elif kind in ("Polygon", "Polyline") or kind=="Cutout" and any(tag(c)=="PolyBegin" for c in node):
            points = self.path(node)
            if kind in ("Polygon","Cutout"):
                if len(points) < 4 or points[0] != points[-1]:
                    raise ValueError("Polygon未明确闭合")
                shape = Polygon(points)
            else:
                if len(points) < 2 or width is None or width <= 0:
                    raise ValueError("Polyline缺坐标或明确线宽")
                shape = LineString(points).buffer(width/2, quad_segs=32)
        elif kind in ("Line", "Arc"):
            a, b = self.xy(node, "startX", "startY"), self.xy(node, "endX", "endY")
            if width is None or width <= 0:
                raise ValueError("线/弧缺少正线宽")
            points = [a, b]
            if kind == "Arc":
                if node.get("clockwise") not in ("true", "false"):
                    raise ValueError("Arc方向未明确")
                points = arc_points(a, b, self.xy(node, "centerX", "centerY"), node.get("clockwise") == "true")
            shape = LineString(points).buffer(width/2, quad_segs=32)
        elif kind in ("Contour", "Outline", "Cutout", "UserSpecial", "EntryStandard", "EntryUser", "Features", "Pad", "PadstackPadDef", "Profile", "SlotCavity"):
            shapes, cuts = [], []
            for child in node:
                if tag(child) in ("Location", "Xform", "LineDesc", "LineDescRef", "FillDesc", "PinRef", "NonstandardAttribute"):
                    continue
                value, _ = self.decode(child)
                (cuts if tag(child) == "Cutout" else shapes).append(value)
            shape = unary_union(shapes) if shapes else GeometryCollection()
            if cuts:
                shape = shape.difference(unary_union(cuts))
            if kind == "Outline" and width is not None and width > 0:
                shape = shape.boundary.buffer(width/2)
        else:
            raise ValueError("未支持IPC-2581图形："+kind)
        fill = first(node, "FillDesc")
        if fill is not None and fill.get("fillProperty") == "HOLLOW" and kind not in ("Line", "Arc", "Polyline", "Outline"):
            if width is None or width <= 0:
                raise ValueError("空心图形缺少明确线宽")
            shape = shape.boundary.buffer(width/2)
        if not shape.is_empty and not shape.is_valid:
            raise ValueError("IPC-2581图形拓扑无效；未自动修补")
        return self.transform(shape, node), self.transformed_width(width, node)

    def strokes(self, node, active=None):
        """Preserve each declared stroke and its own located, transformed shape."""
        active=set() if active is None else active
        self.tick()
        kind=tag(node)
        if kind in ("Line","Arc","Polyline"):
            shape,width=self.decode(node)
            return [(shape,width)] if width is not None else []
        if kind in ("StandardPrimitiveRef","UserPrimitiveRef"):
            key=kind,node.get("id")
            entries=self.standard if kind=="StandardPrimitiveRef" else self.user
            if key in active or len(active)>=32 or key[1] not in entries:
                raise ValueError("描画字典引用无效/循环")
            decoder,entry=entries[key[1]]
            return [(self.transform(shape,node),self.transformed_width(width,node))
                    for shape,width in decoder.strokes(entry,active|{key})]
        if kind not in ("Features","Pad","EntryUser","EntryStandard","UserSpecial","Outline","Contour","Cutout"):
            return []
        rows=[]
        for child in node:
            rows.extend((self.transform(shape,node),self.transformed_width(width,node)) for shape,width in self.strokes(child,active))
        return rows

    def centerlines(self,node,active=None):
        """Located declared stroke paths, not a skeleton inferred from fills."""
        self.tick()
        active=set() if active is None else active
        kind=tag(node)
        if kind in ("Line","Arc","Polyline"):
            if kind=="Polyline":points=self.path(node)
            else:
                a,b=self.xy(node,"startX","startY"),self.xy(node,"endX","endY")
                points=[a,b] if kind=="Line" else arc_points(a,b,self.xy(node,"centerX","centerY"),node.get("clockwise")=="true")
            return [self.transform(LineString(points),node)]
        if kind in ("StandardPrimitiveRef","UserPrimitiveRef"):
            key=kind,node.get("id")
            entries=self.standard if kind=="StandardPrimitiveRef" else self.user
            if key in active or len(active)>=32 or key[1] not in entries:raise ValueError("描画中心线引用无效/循环")
            decoder,entry=entries[key[1]]
            return [self.transform(line,node) for line in decoder.centerlines(entry,active|{key})]
        if kind not in ("Features","Pad","EntryUser","EntryStandard","UserSpecial","Outline","Contour","Cutout"):return []
        return [self.transform(line,node) for child in node for line in self.centerlines(child,active)]
