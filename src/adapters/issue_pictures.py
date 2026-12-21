"""Rasterized issue crops from actual Gerber/object snapshots, never synthetic boards."""
import io
import math
from collections import defaultdict
from pathlib import Path

from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import Polygon, box

PICTURE_WIDTH, PICTURE_HEIGHT = 320, 220
MAX_PICTURES = 200


def finite(value):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return None
    return value if math.isfinite(value) else None


def pcb_entries(pcb, grouped=None):
    from src.domain.pcb_issues import issue_locations

    entries = []
    locations = pcb.get("problem_locations", [])
    for issue in (grouped if grouped is not None else pcb.get("issues", [])):
        matches = issue_locations(issue, locations)
        point = next((p for p in matches if finite(p.get("x_mm")) is not None and finite(p.get("y_mm")) is not None), {})
        entries.append(dict(issue, scope="PCB", label=issue.get("rule", ""), description=issue.get("description", ""),
            x_mm=point.get("x_mm", issue.get("x")), y_mm=point.get("y_mm", issue.get("y")),
            refdes=point.get("refdes", issue.get("from", "")), other_refdes=point.get("other_refdes", ""),
            source=point.get("source") or issue.get("source", ""), layer=point.get("layer") or issue.get("layer", ""),
            source_id=point.get("source_id") or issue.get("source_id"),
            coordinate_frame_id=point.get("coordinate_frame_id") or issue.get("coordinate_frame_id"),
            coordinate_system="gerber" if point.get("brd_alignment") is False or issue.get("category") in ("Gerber", "NC Drill") else "brd",
            caption="代表位置 1 / " + str(len(matches) or issue.get("count", 1)),
            coordinate_count=len(matches),
            # 缺数据/未接入没有实测图形，不再重复截图占位
            picture=bool(matches) and issue.get("picture") is not False and issue.get("status") != "info",
            display_status=issue.get("display_status") or issue.get("status", "")))
    return entries


def smt_entries(smt):
    from src.domain.finding_identity import value_key
    groups = defaultdict(list)
    for finding in smt.get("object_findings", []) + smt.get("bom_findings", []) + smt.get("assembly_findings",[]):
        if finding.get("status") not in ("pass", "not_applicable"):
            groups[(finding.get("field") or finding.get("rule") or finding.get("id"), finding.get("side", ""),
                    value_key(finding.get("applied_limit", finding.get("requirement"))), finding.get("unit", ""))].append(finding)
    entries = []
    represented = set()
    for (key, side, _limit, _unit), rows in groups.items():
        represented.add(key)
        candidates=sorted(rows,key=lambda row:0 if row.get("status")=="fail" else 1)
        representative = next((row for row in candidates if finite(row.get("x_mm")) is not None and finite(row.get("y_mm")) is not None), candidates[0])
        failed = any(row.get("status") == "fail" for row in rows)
        entries.append(dict(representative, scope="SMT", label=representative.get("label") or str(key),
            code=representative.get("id") or str(key), description=representative.get("reason", ""),
            suggestion=representative.get("advice", ""), status="fail" if failed else "review", layer=side,
            count=len(rows), coordinate_system="brd", caption=f"代表位置 1 / {len(rows)}", members=rows))
    for item in smt.get("items", []):
        if item.get("status") not in ("pass", "not_applicable") and item.get("field") not in represented:
            entries.append(dict(item, scope="SMT", code=item.get("id"), label=item.get("label", ""),
                description=item.get("reason", ""), suggestion=item.get("advice", ""), count=1,
                coordinate_system="brd", caption="无对象坐标"))
    for state in smt.get("assembly_coverage",[]):
        if state["check_key"] not in represented and state.get("phase") in ("unavailable","partial"):
            entries.append(dict(scope="SMT",code="ASM-"+state["check_key"],label=state["label"],description="未完成："+state["required_data"],
                suggestion="补充确认资料/规则后重新检查",count=1,severity="medium",status="review",coordinate_system="brd",caption="无可靠坐标"))
    return entries


class IssuePictureContext:
    def __init__(self, pcb=None, smt=None):
        self.pcb, self.smt = pcb or {}, smt or {}
        self.cache = {}
        self.rendered = 0
        self.geometry = self.smt.get("picture_geometry", {})
        self.path_roles = {}
        if not self.geometry and self.smt.get("object_evidence_path"):
            from src.adapters.smt_evidence import load_evidence
            data = load_evidence(self.smt["object_evidence_path"], self.smt.get("input_brd", ""))
            self.geometry = dict(data, alignment_confirmed=True)

    def _film(self, path):
        path = Path(path)
        if path not in self.cache:
            if len(self.cache) >= 24:
                raise ValueError("图片图层预算超限")
            from src.adapters.gerber_analysis import read_film
            self.cache[path] = read_film(path)
        return self.cache[path]

    def _layers(self, entry):
        if entry.get('picture_owner')=='pcb_source' and self.smt.get('picture_pcb_sources'):
            context=IssuePictureContext(self.smt['picture_pcb_sources'])
            return context._layers(dict(entry,scope='PCB'))
        from src.adapters.gerber_analysis import identify_layer
        from src.adapters.report_geometry import select_picture_layers
        target = str(entry.get("layer", "")).lower()
        side = "bottom" if "bottom" in target or target == "bot" else "top"
        if entry["scope"]=="PCB" and self.pcb.get("geometry_sources"):
            owner=self.pcb["geometry_sources"].get(entry.get("source_id"))
            if not owner or entry.get("coordinate_frame_id")!=owner.get("coordinate_frame_id"):return []
            snapshots=self.pcb.get("report_geometry_sources",{})
            snapshot=snapshots.get(entry.get("source_id"))
            if snapshot and snapshot.get("coordinate_frame_id")==entry.get("coordinate_frame_id"):
                from shapely import from_wkb
                candidates=[dict(role=r["role"],name=r["name"],side=r.get("side"),copper_index=r.get("copper_index"),
                    start_layer=r.get("start_layer"),end_layer=r.get("end_layer"),path=r.get("source",owner["path"]),
                    geometry=from_wkb(r["geometry_wkb"]),objects=[]) for r in snapshot.get("layers",[])]
                selected=select_picture_layers(candidates,entry)
                if selected:return selected
                # Old saved snapshots may omit layer metadata; reread only the
                # same owner/step, never another file's coordinate frame.
            if owner["kind"] in ("odb","ipc2581"):
                key=(owner["kind"],owner["path"],owner.get("step"))
                if key not in self.cache:
                    if len(self.cache)>=24:raise ValueError("图片来源数量超预算")
                    if owner["kind"]=="odb":
                        from src.adapters.odb_reader import parse_odb
                        parsed=parse_odb(owner["path"],owner.get("step"))
                    else:
                        from src.adapters.ipc2581_reader import parse_ipc2581
                        parsed=parse_ipc2581(owner["path"],owner.get("step"))
                    from shapely import from_wkb
                    self.cache[key]=[dict(role=r["role"],name=r["name"],side=r.get("side"),copper_index=r.get("copper_index"),
                        start_layer=r.get("start_layer"),end_layer=r.get("end_layer"),path=r.get("source",owner["path"]),
                        geometry=from_wkb(r["geometry_wkb"]),objects=[]) for r in parsed.get("films",[])]
                return select_picture_layers(self.cache[key],entry)
        # Component-coordinate/BOM comparisons are not geometry findings. Never
        # draw their unrelated coordinates on a manufacturing source's copper.
        if entry["scope"]=="SMT" and self.smt.get("picture_odb_layers"):
            from shapely import from_wkb
            return [dict(role=r["role"],path=r["source"],geometry=from_wkb(r["geometry_wkb"]),objects=[]) for r in self.smt["picture_odb_layers"]
                    if r["role"].endswith("_"+side)]
        paths = []
        source = entry.get("source", "")
        if isinstance(source, str) and source and Path(source).is_file():
            if entry.get("coordinate_system") == "brd" and entry["scope"] == "SMT" and self.smt.get("picture_gerber_alignment") is not True:
                source = ""
            # A CSV/JSON source is not a Gerber layer.
            if source and Path(source).suffix.lower() in (".art", ".gbr", ".gts", ".gbs", ".gtl", ".gbl", ".gto", ".gbo"):
                paths.append(Path(source))
        folder = self.smt.get("picture_gerber_dir") if entry["scope"] == "SMT" else self.pcb.get("gerber_folder")
        if entry["scope"] == "PCB" and self.pcb.get("geometry_sources"):
            selected = self.pcb["geometry_sources"].get(entry.get("source_id"))
            if not selected or entry.get("coordinate_frame_id") != selected.get("coordinate_frame_id"):
                return []
            if selected["kind"] != "gerber":
                return []  # Never draw another source's copper underneath an ODB/NC marker.
            folder = selected["path"]
        if folder and Path(folder).is_dir():
            if entry["scope"] == "SMT" and self.smt.get("picture_gerber_alignment") is not True:
                return []
            from src.adapters.gerber_export import gerber_files
            if folder not in self.path_roles:
                identified=[]
                for path in gerber_files(folder):
                    with path.open(encoding="ascii", errors="replace") as f:
                        identified.append((path,identify_layer(path,f.read(20000))))
                self.path_roles[folder]=identified
            for path,role in self.path_roles[folder]:
                if role in ("copper_"+side, "mask_"+side, "silkscreen_"+side, "paste_"+side, "outline") or role.lower() == target:
                    paths.append(path)
        # For PCB crops prefer the exact problem layer; other unverified origins
        # are not overlaid. SMT uses only its verified/aligned geometry sources.
        if entry["scope"] == "PCB":
            exact = [p for p in paths if str(p) == source]
            if exact:
                return [self._film(exact[0])]
            candidates = [self._film(p) for p in dict.fromkeys(paths)]
            return [f for f in candidates if f["role"].lower() == target or
                    entry.get("coordinate_system") == "brd" and f.get("brd_alignment") and f["role"] == "copper_"+side]
        return [self._film(p) for p in dict.fromkeys(paths)]

    def render(self, entry, *, mode="detail", size=None):
        """Render a source-bound crop; overview never imports another XY frame."""
        from src.infrastructure.cancellation import checkpoint
        checkpoint()
        if self.rendered >= MAX_PICTURES:
            return None, "图片数量超过 200；其余坐标/问题仍完整保留"
        x, y = finite(entry.get("x_mm")), finite(entry.get("y_mm"))
        if x is None or y is None:
            return None, "未生成图片：没有可验证的问题 X/Y"
        try:
            layers = self._layers(entry)
        except (OSError, ValueError, SyntaxError, ArithmeticError) as exc:
            layers = []
            error = str(exc)
        else:
            error = ""
        geometry = self.geometry if entry["scope"] == "SMT" else {}
        if not geometry and entry["scope"] == "PCB":
            geometry = (self.pcb.get("native_extraction") or {}).get("objects", {})
        use_objects = bool(geometry) and (geometry.get("alignment_confirmed") is True or entry["scope"] == "PCB" and entry.get("coordinate_system") == "brd")
        if entry.get('picture_owner')=='pcb_source':
            geometry={};use_objects=False  # Never overlay native BRD objects on an independent CAM owner.
        hole_pair = entry.get("hole_pair", []) if entry.get("measurement_basis") == "round_hole_wall" else []
        if hole_pair and entry["scope"] == "PCB":
            owner = self.pcb.get("geometry_sources", {}).get(entry.get("source_id"), {})
            if owner.get("kind") != "brd" or owner.get("coordinate_frame_id") != entry.get("coordinate_frame_id"):
                return None, "未生成图片：孔对来源/坐标系未验证"
            if entry.get("coordinate_system")!="brd":
                return None,"未生成图片：孔对不是BRD原生坐标"
        if not layers and not use_objects:
            return None, "未生成图片：缺少对应 Gerber/已确认对象轮廓" + ("；"+error if error else "")
        if layers and all(film["role"] == "outline" for film in layers) and not use_objects:
            return None, "未生成问题图片：仅取得板框，缺少该问题对应铜层/焊盘/孔轮廓，不用板框代替缺陷图"
        pad_hole = []
        evidence_shapes = []
        evidence_labels = {}
        if layers or entry['scope']=='SMT' and use_objects:
            from shapely import from_wkb
            for record in entry.get("evidence_geometry", []):
                shape=from_wkb(record["geometry_wkb"])
                if not shape.is_empty and shape.is_valid:
                    evidence_shapes.append((record.get("role", "object"),shape))
                    if record.get("refdes"):
                        evidence_labels[id(shape)]=str(record["refdes"])+":"+str(record.get("pin") or "")
        if entry.get("pad_geometry_wkb") and entry.get("hole_geometry_wkb"):
            # These are exact scan witnesses in this finding's coordinate owner.
            # A valid owner/frame and matching layer are required above.
            if layers or entry['scope']=='SMT' and use_objects:
                from shapely import from_wkb
                pad_hole = [from_wkb(entry[key]) for key in ("pad_geometry_wkb", "hole_geometry_wkb")]
        width,height=size or (PICTURE_WIDTH,PICTURE_HEIGHT)
        high_resolution=width>=1000
        font=None
        if high_resolution:
            try:font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",20)
            except OSError:font=ImageFont.load_default(size=20)
        if mode not in ("detail","overview") or not 100<=width<=1600 or not 100<=height<=1000:
            raise ValueError("图片模式/尺寸超出范围")
        radius = 2.5
        refs = {str(entry.get("refdes", "")).upper(), str(entry.get("other_refdes", "")).upper()} - {""}
        selected = [row for row in geometry.get("components", []) if str(row.get("refdes", "")).upper() in refs and row.get("outline")] if use_objects else []
        pin_targets={(str(entry.get("refdes", "")).upper(),str(entry.get("pin", ""))),
                     (str(entry.get("other_refdes", "")).upper(),str(entry.get("other_pin", "")))}
        pin_selected=[row for row in geometry.get("pads", []) if row.get("outline") and
                      (str(row.get("refdes", "")).upper(),str(row.get("pin", ""))) in pin_targets and
                       row.get("side")==entry.get("side",entry.get("layer"))] if entry.get("pin") and use_objects else []
        if pin_selected:radius=.6
        points=[(x,y)]
        for shape in pad_hole:
            a,b,c,d=shape.bounds
            points.extend([(a,b),(c,d)])
        for role,shape in evidence_shapes:
            a,b,c,d=shape.bounds;points.extend([(a,b),(c,d)])
        for hole in hole_pair:
            hx,hy,d = (finite(hole.get(k)) for k in ("x_mm","y_mm","diameter_mm"))
            if hx is not None and hy is not None and d is not None and d>0:
                points.extend([(hx-d/2,hy-d/2),(hx+d/2,hy+d/2)])
        for row in pin_selected or selected:points.extend(row["outline"])
        witness=entry.get("witness_mm",[]) if len(set(entry.get("witness_layers",[])))<=1 else []
        for point in witness:
            if len(point)==2 and all(finite(v) is not None for v in point):points.append(tuple(point))
        if mode=="overview":
            bounds=[film["geometry"].bounds for film in layers if not film["geometry"].is_empty]
            if use_objects:
                if geometry.get("board_outline"):bounds.append(Polygon(geometry["board_outline"]).bounds)
                else:bounds.extend(Polygon(r["outline"]).bounds for r in geometry.get("components",[]) if r.get("outline"))
                if hole_pair:
                    bounds.extend((h["x_mm"]-h["drill_mm"]/2,h["y_mm"]-h["drill_mm"]/2,
                                   h["x_mm"]+h["drill_mm"]/2,h["y_mm"]+h["drill_mm"]/2)
                        for h in geometry.get("holes",[]) if all(finite(h.get(k)) is not None for k in ("x_mm","y_mm","drill_mm")) and h["drill_mm"]>0)
            for a,b,c,d in bounds:points.extend([(a,b),(c,d)])
        if len(points)>1:
            x0=min(p[0] for p in points);x1=max(p[0] for p in points)
            y0=min(p[1] for p in points);y1=max(p[1] for p in points)
            pad=max(.12,max(x1-x0,y1-y0)*.12)
            x0-=pad;x1+=pad;y0-=pad;y1+=pad
        else:x0,y0,x1,y1=x-radius,y-radius,x+radius,y+radius
        center_x,center_y=(x0+x1)/2,(y0+y1)/2
        scale=min((width-24)/max(x1-x0,.01),(height-48)/max(y1-y0,.01))
        cx, cy = width/2, (height-24)/2
        # Use precisely the same rectangular viewport for clipping and paint.
        # Formerly a square crop clipped data that should fit a wide image.
        window=box(center_x-(width-24)/scale/2,center_y-(height-48)/scale/2,
                   center_x+(width-24)/scale/2,center_y+(height-48)/scale/2)
        def transform(px, py):
            return (cx+(px-center_x)*scale, cy-(py-center_y)*scale)
        image = Image.new("RGB", (width,height), "#101820")
        draw = ImageDraw.Draw(image)
        def paint(shape, fill, outline=None):
            if shape.is_empty:
                return
            if shape.geom_type == "Polygon":
                draw.polygon([transform(a,b) for a,b in shape.exterior.coords], fill=fill, outline=outline)
                for hole in shape.interiors:
                    draw.polygon([transform(a,b) for a,b in hole.coords], fill="#101820")
            elif shape.geom_type in ("LineString", "LinearRing"):
                draw.line([transform(a,b) for a,b in shape.coords], fill=outline or fill, width=2 if high_resolution else 1)
            elif hasattr(shape, "geoms"):
                for part in shape.geoms:
                    paint(part, fill, outline)
        sources = []
        visible_geometry = False
        visible_primary = False
        colors = {"copper": "#d79529", "mask": "#236f3d", "silkscreen": "#eeeecc", "paste": "#7d91af", "outline": "#ffffff"}
        # Aperture overlays are outlines, not opaque paint covering the copper.
        for film in sorted(layers,key=lambda f:0 if f["role"].startswith("copper") else 2 if f["role"]=="drill" else 1):
            checkpoint()
            part = (film["geometry"].boundary if film["role"]=="outline" else film["geometry"]).intersection(window)
            visible_geometry |= not part.is_empty
            if film["role"] != "outline":visible_primary |= not part.is_empty
            role=film["role"].split("_")[0]
            if role in ("mask","paste") and len(layers)>1:
                paint(part.boundary,None,colors[role])
            elif role=="drill":paint(part,"#101820","#70ccec")
            else:paint(part, colors.get(role, "#999999"))
            if film["role"] == "outline":
                for obj in film["objects"]:
                    if obj.get("centerline") is not None:
                        local = obj["centerline"].intersection(window)
                        visible_geometry |= not local.is_empty
                        paint(local, "#ffffff")
            sources.append(film["path"])
        object_count = 0
        evidence_colors={"laser_region":"#dd80ff","thermal_pad":"#ffe18c","smd_pad":"#ffe18c",
            "test_pad":"#70ccec","silkscreen":"#eeeecc","component_body":"#ad91d5","panel_outline":"#ffffff",
            "trace":"#ff9999","hole":"#70ccec","physical_lead":"#dd80ff"}
        for role,shape in evidence_shapes:
            paint(shape.boundary.intersection(window),None,evidence_colors.get(role,"#70ccec"))
            object_count+=1
            if entry.get("refdes") and role in ("thermal_pad","component_body","laser_region","test_pad","smd_pad"):
                a,b,c,d=shape.bounds
                draw.text(transform(a,d),evidence_labels.get(id(shape),str(entry["refdes"])+":"+str(entry.get("pin") or "")),fill="white",font=font)
        if pad_hole:
            pad_shape, hole_shape = pad_hole
            paint(pad_shape.intersection(window), "#d79529", "#ffe18c")
            paint(hole_shape.intersection(window), "#101820", "#70ccec")
            overlap=pad_shape.intersection(hole_shape)
            paint(overlap.intersection(window), "#521c27", "#ff5555")
            paint(hole_shape.boundary.intersection(window), None, "#70ccec")
            if entry.get("refdes"):
                a,b,c,d=pad_shape.bounds
                draw.text(transform(a,d), str(entry["refdes"])+":"+str(entry.get("pin") or "?"),fill="#ffffff",font=font)
            visible_primary = True
            object_count += 2
        if hole_pair:
            from shapely.geometry import Point
            if mode=="overview":
                for hole in geometry.get("holes",[]):
                    hx,hy,d=(finite(hole.get(k)) for k in ("x_mm","y_mm","drill_mm"))
                    if hx is None or hy is None or d is None or d<=0:continue
                    paint(Point(hx,hy).buffer(d/2,quad_segs=16).boundary.intersection(window),None,"#7b8793")
            for hole in hole_pair:
                hx,hy,d = (finite(hole.get(k)) for k in ("x_mm","y_mm","diameter_mm"))
                if hx is None or hy is None or d is None or d<=0:continue
                shape=Point(hx,hy).buffer(d/2,quad_segs=64)
                paint(shape.intersection(window),"#14202c","#70ccec")
                object_count+=1
                sources.append(str(entry.get("source") or "BRD原生逐孔资料"))
        if use_objects:
            side = str(entry.get("layer", entry.get("side", ""))).upper()
            for row in sum((geometry.get(k, []) for k in ("components","bounds","pads","via_pads","shields","laser_regions","thermal_pads","mask_openings","paste_openings")), []):
                checkpoint()
                if not row.get("outline") or side in ("TOP", "BOTTOM") and row.get("side") != side:
                    continue
                poly = Polygon(row["outline"])
                if not poly.intersects(window):
                    continue
                selected_ref = str(row.get("refdes", "")).upper() in refs
                paint(poly.boundary.intersection(window), None, "#53b267" if row.get("boundary")=="native_mask_opening" else "#ad91d5" if row.get("boundary")=="native_paste_opening" else "#ff5b58" if selected_ref else "#70ccec")
                object_count += 1
                if row.get("refdes") and row in selected:
                    px,py = poly.representative_point().coords[0]
                    draw.text(transform(px,py), str(row["refdes"]), fill="white",font=font)
            if geometry.get("board_outline"):
                paint(Polygon(geometry["board_outline"]).boundary.intersection(window), None, "#ffffff")
            for hole in geometry.get("mounting_holes", []):
                if hole.get("diameter_mm") is not None and finite(hole.get("x_mm")) is not None and finite(hole.get("y_mm")) is not None:
                    from shapely.geometry import Point
                    h=Point(hole["x_mm"],hole["y_mm"]).buffer(hole["diameter_mm"]/2)
                    if h.intersects(window):
                        paint(h.boundary.intersection(window),None,"#d47cff")
                        object_count+=1
            for rib in geometry.get("panel_support_ribs", []):
                if rib.get("outline"):
                    h=Polygon(rib["outline"])
                    if h.intersects(window):
                        paint(h.boundary.intersection(window),None,"#d47cff")
                        object_count+=1
            from shapely.geometry import LineString
            for edge in geometry.get("conveyed_edges", []):
                if edge.get("points") and (side not in ("TOP","BOTTOM") or side in edge.get("assembly_sides", [])):
                    line=LineString(edge["points"]).intersection(window)
                    if not line.is_empty:
                        paint(line,None,"#d47cff")
                        object_count+=1
            sources.append(str(geometry.get("source") or geometry.get("_source") or "BRD extracta 对象轮廓"))
            for row in pin_selected:
                poly=Polygon(row["outline"])
                if poly.intersects(window):
                    px,py=poly.intersection(window).representative_point().coords[0]
                    draw.text(transform(px,py),str(row.get("refdes",""))+":"+str(row.get("pin","")),fill="white",font=font)
        if not visible_geometry and not object_count:
            return None, "未生成图片：此位置未取得对象轮廓"
        if not visible_primary and not object_count and entry.get("layer") != "outline":
            return None, "未生成问题图片：该位置只有板框，没有对应问题图形"
        mx,my=transform(x,y)
        draw.rectangle((mx-10,my-10,mx+10,my+10), outline="#ff3333", width=2)
        draw.line((mx-16,my,mx+16,my), fill="#ff3333", width=1)
        draw.line((mx,my-16,mx,my+16), fill="#ff3333", width=1)
        if len(witness)==2:draw.line([transform(*p) for p in witness],fill="#ff5555",width=3 if high_resolution else 2)
        if hole_pair:
            measured=finite(entry.get("measured"));required=finite(entry.get("required",entry.get("capability")))
            label=f"WALL {measured:.6f} mm" if measured is not None else "WALL unknown"
            if required is not None:label+=f" / MIN {required:g} mm"
            draw.rectangle((0,0,width,25),fill="#203040")
            draw.text((5,3),label,fill="#ffffff",font=font)
        draw.rectangle((0,height-25,width,height), fill="#203040")
        layer_label=(f"L{entry.get('start_layer')}-L{entry.get('end_layer')} THRU" if hole_pair else str(entry.get('layer',''))[:16])
        draw.text((5,height-24 if high_resolution else height-20), f"{mode.upper()} X={x:.4f} Y={y:.4f} mm {layer_label}"+ (f" pins {entry.get('pin')}/{entry.get('other_pin')}" if pin_selected else ""), fill="white",font=font)
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        stream.seek(0)
        self.rendered += 1
        boundary_note = "；PLACE_BOUND 为占位边界，非本体认证" if any(row.get("boundary") == "place_bound" for row in selected) else ""
        if mode=="overview":boundary_note+="；总览仅表示当前同源已提供轮廓范围，无板框不证明完整板外形"
        measurement_note = "；红线为两圆孔壁最近点；数值来自圆孔几何解析测量，图形非CAD屏幕截图" if hole_pair else ""
        if pad_hole:measurement_note += "；金色为实际SMD铜盘，青色边界为实际孔，暗红色为盘孔交叠区域；不是示意孔"
        return stream, "真实资料局部图；红框为问题位置（非尺寸标尺）；保持原点轴向，不自动镜像底面；" + str(entry.get("caption", "代表位置")) + boundary_note + measurement_note + "\n来源：" + "；".join(dict.fromkeys(sources))


def embed_picture(sheet, row, col, entry, context, note_col):
    if not entry.get("picture", True):
        sheet.cell(row, col, "—")
        sheet.cell(row, note_col, "未生成图片：该项为缺数据/未接入提示，没有可截取的实测图形")
        return False
    try:
        stream, note = context.render(entry)
    except (OSError, ValueError, TypeError, ArithmeticError) as exc:
        stream,note=None,"未生成图片：图形/图片解析失败；"+str(exc)
    sheet.cell(row, note_col, note)
    if stream is None:
        sheet.cell(row, col, "未生成图片（见图片来源/状态）")
        return False
    picture = ExcelImage(stream)
    picture.width, picture.height = PICTURE_WIDTH, PICTURE_HEIGHT
    sheet.add_image(picture, f"{sheet.cell(row, col).column_letter}{row}")
    sheet.row_dimensions[row].height = max(sheet.row_dimensions[row].height or 24, PICTURE_HEIGHT*.75+8)
    # Layout may insert continuation rows; keep image anchors tied to their issue.
    sheet._issue_picture_rows = getattr(sheet, "_issue_picture_rows", []) + [(picture, row, col)]
    return True


def add_issue_summary(wb, entries, pcb=None, smt=None, name="Issue summary", pictures=True):
    if name in wb.sheetnames:
        raise ValueError("问题汇总页名称重复：" + name)
    sheet = wb.create_sheet(name)
    headers = ["序号", "范围", "问题点(code)", "问题图片", "问题描述", "改善建议", "数量", "优先级", "状态",
               "面/层", "X mm", "Y mm", "位号", "相邻位号", "图片来源/状态"]
    sheet.append(headers)
    widths = [8,8,28,47,48,44,8,10,12,18,12,12,14,14,52]
    for i,width in enumerate(widths,1):
        sheet.column_dimensions[sheet.cell(1,i).column_letter].width=width
        sheet.cell(1,i).font=Font(bold=True,color="FFFFFF")
        sheet.cell(1,i).fill=PatternFill("solid",fgColor="24486A")
    context=IssuePictureContext(pcb,smt)
    for index, entry in enumerate(entries,1):
        sheet.append([index,entry.get("scope"),f"{entry.get('label','')} [{entry.get('code','')}]", "",
            entry.get("description"),entry.get("suggestion"),entry.get("count",1),entry.get("severity"),entry.get("status"),
            entry.get("layer"),finite(entry.get("x_mm")),finite(entry.get("y_mm")),entry.get("refdes"),entry.get("other_refdes"),""])
        if pictures:
            embed_picture(sheet,index+1,4,entry,context,15)
        if entry.get("detail_sheet"):
            sheet.cell(index+1,3).hyperlink = f"#'{entry['detail_sheet']}'!A1"
        elif entry.get("members") and pictures:
            # One owner for the representative crop; detail pages contain all
            # members without drawing a duplicate image (also for combined SMT).
            title = ("SMT_Detail" if entry.get("scope") == "SMT" else "Detail") + str(index)
            if title in wb.sheetnames:
                title = "Detail_" + str(len(wb.sheetnames))
            detail = wb.create_sheet(title)
            detail.append([entry.get("label"), "全部成员坐标；未取得位号/坐标保持空白，不猜最近器件"])
            detail.cell(3,1,"代表图片见问题汇总对应行，每组仅一张")
            detail.cell(3,1).hyperlink=f"#'{name}'!D{index+1}"
            columns = ["序号", "层/面", "位号", "引脚", "另一位号", "另一引脚", "X(mm)", "Y(mm)",
                       "实测", "要求", "单位", "来源", "原因"]
            detail.append([])
            detail.append(columns)
            for number, member in enumerate(entry["members"],1):
                detail.append([number, member.get("side") or member.get("layer"), member.get("refdes"), member.get("pin"),
                    member.get("other_refdes"), member.get("other_pin"), finite(member.get("x_mm")), finite(member.get("y_mm")),
                    member.get("actual"), member.get("applied_limit",member.get("requirement")), member.get("unit"),
                    member.get("source"), member.get("reason")])
            for col in range(1,len(columns)+1):detail.column_dimensions[detail.cell(5,col).column_letter].width=22
            detail._report_header_row=5
            detail._preserve_records=True
            detail.freeze_panes="A6"
            detail.auto_filter.ref=f"A5:M{detail.max_row}"
            for cells in detail:
                for cell in cells:
                    if isinstance(cell.value,str):cell.data_type="s"
            entry["detail_sheet"]=title
            sheet.cell(index+1,3).hyperlink=f"#'{title}'!A1"
    for row in sheet:
        for cell in row:
            cell.alignment=Alignment(vertical="top",wrap_text=True)
            if isinstance(cell.value,str):
                cell.data_type="s"
    sheet.freeze_panes="A2"
    sheet.auto_filter.ref=sheet.dimensions
    return sheet
