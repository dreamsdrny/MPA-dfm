"""Read IPC-2581 B/C logical nets, layer features, padstacks and drill spans.

Unsupported constructs remain explicit gaps, not silently accepted geometry.
No network access, DTD/entities, nearby file discovery or component-name guesses.
"""
from collections import defaultdict
from pathlib import Path

from defusedxml.ElementTree import fromstring
from shapely.geometry import GeometryCollection, Point

from src.adapters.ipc2581_geometry import GeometryDecoder, children, first, number, tag, unit_scale
from src.infrastructure.resources import read_bounded
from src.infrastructure.cancellation import checkpoint


def parse_ipc2581(path, step=None):
    from src.infrastructure.isolated import isolated_call
    return isolated_call(__name__,"_parse_ipc2581",(path,step),timeout=180)


def _parse_ipc2581(path, step=None):
    root = fromstring(read_bounded(path, 128*1024*1024), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if tag(root) != "IPC-2581" or root.get("revision") not in ("B", "C"):
        raise ValueError("仅接受明确IPC-2581 B/C文档")
    if sum(1 for _ in root.iter()) > 2_000_000:
        raise ValueError("IPC-2581节点数超过预算")
    pending=[(root,0)]
    while pending:
        n,depth=pending.pop()
        if depth>80:
            raise ValueError("IPC-2581嵌套深度超预算")
        pending.extend((child,depth+1) for child in n)
    cad_nodes = [n for n in root.iter() if tag(n) == "CadData"]
    headers = [n for n in root.iter() if tag(n)=="CadHeader"]
    if len(cad_nodes)!=1 or len(headers)>1:
        raise ValueError("IPC-2581需唯一CadData和至多一个CadHeader")
    cad = cad_nodes[0]
    header = headers[0] if headers else None
    header_units=header.get("units") if header is not None else None
    if header_units and cad.get("units") and header_units.upper()!=cad.get("units").upper():
        raise ValueError("CadHeader与CadData单位冲突")
    scale = unit_scale(header_units or cad.get("units"))
    steps = children(cad, "Step")
    names = [n.get("name") for n in steps]
    if not names or any(not n for n in names) or len(set(names)) != len(names):
        raise ValueError("IPC-2581 Step名称缺失/重复")
    if step is None and len(steps) != 1:
        return dict(status="needs_step", steps=names, selected_step=None)
    selected = next((n for n in steps if n.get("name") == (step or names[0])), None)
    if selected is None:
        raise ValueError("IPC-2581 Step不存在")
    warnings, layers, stackup = [], [], []
    for n in children(cad, "Layer"):
        name, function = n.get("name"), n.get("layerFunction")
        if not name or any(r["name"] == name for r in layers):
            raise ValueError("IPC-2581层名缺失/重复")
        side = n.get("side", "").upper()
        role = {"CONDUCTOR":"copper", "SOLDERMASK":"mask", "SOLDERPASTE":"paste", "SILKSCREEN":"silkscreen",
                "DRILL":"drill", "ROUT":"drill", "BOARD_OUTLINE":"outline", "COVERLAY":"coverlay"}.get(function, "unknown")
        span = first(n, "Span")
        layers.append(dict(name=name, role=role, function=function, side=side, polarity=n.get("polarity","POSITIVE"),
                           from_layer=span.get("fromLayer") if span is not None else None,
                           to_layer=span.get("toLayer") if span is not None else None))
    if not layers:
        raise ValueError("IPC-2581缺层定义")
    stacks = [n for n in cad.iter() if tag(n) == "Stackup"]
    stack = stacks[0] if len(stacks) == 1 else None
    if len(stacks)>1:
        warnings.append("多区域Stackup尚未选择；不合并区域铜厚")
    ordered = [n.get("layerOrGroupRef") for n in stack.iter() if tag(n) == "StackupLayer"] if stack is not None else []
    # Stackup order is authoritative when supplied; CAD layer order otherwise is
    # only an inventory and cannot certify a multilayer Z connection.
    copper_names = [r["name"] for r in layers if r["role"] == "copper"]
    copper_order = [name for name in ordered if name in copper_names] if ordered else copper_names
    order_complete = len(copper_order) == len(copper_names) and len(set(copper_order)) == len(copper_order) and bool(ordered)
    if not order_complete:
        warnings.append("未取得完整唯一Stackup铜层顺序；跨层连接不声明完整")
        copper_order = copper_names
    copper_index = {name:i for i,name in enumerate(copper_order, 1)}
    for n in stack.iter() if stack is not None and order_complete else []:
        if tag(n) == "StackupLayer" and n.get("layerOrGroupRef") in copper_index:
            thickness = number(n.get("thickness"))*scale*1000 if n.get("thickness") is not None else None
            stackup.append(dict(index=copper_index[n.get("layerOrGroupRef")], name=n.get("layerOrGroupRef"),
                copper_um=thickness, source="IPC-2581 StackupLayer设计厚度，非成品实测", thickness_basis="design_stackup"))
    decoder = GeometryDecoder(scale)
    for dictionary in root.iter():
        kind = tag(dictionary)
        if kind not in ("DictionaryStandard", "DictionaryUser", "DictionaryLineDesc"):
            continue
        local = GeometryDecoder(unit_scale(dictionary.get("units")), decoder.standard, decoder.user, decoder.lines, decoder.budget)
        # Keep shared dictionaries even when initially empty.
        local.standard, local.user, local.lines = decoder.standard, decoder.user, decoder.lines
        for entry in dictionary:
            ident = entry.get("id")
            target = decoder.lines if kind == "DictionaryLineDesc" else decoder.standard if kind == "DictionaryStandard" else decoder.user
            if not ident or ident in target:
                raise ValueError("IPC-2581字典ID缺失/重复")
            if kind == "DictionaryLineDesc":
                desc = first(entry, "LineDesc")
                if desc is None:
                    raise ValueError("线型字典缺LineDesc")
                target[ident] = number(desc.get("lineWidth"))*local.scale
            else:
                target[ident] = local, entry
    nets, pin_net, terminals = {}, {}, []
    for net in children(selected, "LogicalNet"):
        name = net.get("name")
        if not name or name in nets:
            raise ValueError("LogicalNet名称缺失/重复")
        refs = []
        for pin in children(net, "PinRef"):
            key = pin.get("componentRef"), pin.get("pin")
            if not all(key) or key in pin_net:
                raise ValueError("LogicalNet引脚缺身份、重复或属于多个网络")
            pin_net[key] = name
            refs.append(dict(refdes=key[0], pin=key[1]))
        nets[name] = refs
    physical_nets = []
    for net in selected.iter():
        if tag(net) == "PhyNet":
            points=[]
            for p in children(net,"PhyNetPoint"):
                x,y=decoder.xy(p)
                points.append(dict(p.attrib,x_mm=x,y_mm=y))
            physical_nets.append(dict(name=net.get("name"), points=points))
    # Physical and logical names may intentionally differ (e.g. _PHY). Never
    # strip suffixes or combine them by proximity.
    padstacks = {}
    pad_nodes = {}
    for n in children(selected, "PadStackDef"):
        name = n.get("name")
        if not name or name in padstacks:
            raise ValueError("PadStackDef名称缺失/重复")
        padstacks[name] = dict(name=name, hole=[dict(h.attrib) for h in children(n, "PadstackHoleDef")],
                              layers=[p.get("layerRef") for p in children(n, "PadstackPadDef")])
        pad_nodes[name]=n
    features_by_layer = defaultdict(list)
    errors_by_layer = defaultdict(list)
    holes = []
    definitions = {r["name"]:r for r in layers}
    count = 0
    components=[]
    for component in children(selected,"Component"):
        loc=first(component,"Location")
        form=first(component,"Xform")
        components.append(dict(refdes=component.get("refDes"),package=component.get("packageRef"),
            layer=component.get("layerRef"),mount_type=component.get("mountType"),
            x_mm=decoder.xy(loc)[0] if loc is not None else None,
            y_mm=decoder.xy(loc)[1] if loc is not None else None,
            rotation=number(form.get("rotation","0")) if form is not None else 0))
    if any(not c["refdes"] for c in components) or len({c["refdes"] for c in components})!=len(components):
        warnings.append("Component位号缺失/重复；身份不认定完整")
    for lf in children(selected, "LayerFeature"):
        layer_name = lf.get("layerRef")
        if layer_name not in definitions:
            warnings.append("LayerFeature引用未知层："+str(layer_name))
            continue
        definition = definitions[layer_name]
        if definition["polarity"]!="POSITIVE":
            errors_by_layer[layer_name].append("负片层需明确有限裁切图幅；未猜测负片图幅")
            continue
        unknown=[tag(n) for n in lf if tag(n)!="Set"]
        if unknown:
            errors_by_layer[layer_name].append("未支持LayerFeature内容："+", ".join(unknown))
        for group in children(lf, "Set"):
            checkpoint()
            count += 1
            if count > 500_000:
                raise ValueError("IPC-2581 Set超过50万预算")
            net = group.get("net", "")
            polarity = group.get("polarity", "POSITIVE")
            if polarity not in ("POSITIVE", "NEGATIVE"):
                errors_by_layer[layer_name].append("Set极性不明确")
                continue
            for feature in group:
                count+=1
                if count>500_000:
                    raise ValueError("IPC-2581图元超过50万预算")
                kind = tag(feature)
                if kind in ("NonstandardAttribute","ColorRef"):
                    continue
                try:
                    if kind in ("Hole", "SlotCavity"):
                        if polarity!="POSITIVE":
                            raise ValueError("负极性Hole尚未支持")
                        if kind=="Hole":
                            x, y = decoder.xy(feature)
                            diameter = number(feature.get("diameter"))*scale
                            if diameter <= 0:
                                raise ValueError("Hole直径无效")
                            shape = Point(x,y).buffer(diameter/2, quad_segs=64)
                            slot_width=slot_length=None
                        else:
                            shape,_=decoder.decode(feature)
                            if shape.is_empty or shape.geom_type!="Polygon" or shape.interiors:
                                raise ValueError("槽孔需唯一无内孔的有效加工轮廓")
                            # Cavity dimensions are NOT an authoritative cutter
                            # diameter: retain the slot without guessing process.
                            from math import dist
                            rect=list(shape.minimum_rotated_rectangle.exterior.coords)
                            dimensions=sorted(dist(a,b) for a,b in zip(rect,rect[1:]))
                            slot_width,slot_length=dimensions[0],dimensions[-1]
                            diameter=None
                            x,y=shape.centroid.x,shape.centroid.y
                        plated = {"VIA":True,"PLATED":True,"NONPLATED":False}.get(feature.get("platingStatus"))
                        holes.append(dict(id=feature.get("name") or f"hole-{len(holes)}", geometry_wkb=shape.wkb_hex,
                            net=net, diameter_mm=diameter, plated=plated, process=None,
                            start_layer=copper_index.get(definition["from_layer"]), end_layer=copper_index.get(definition["to_layer"]),
                            alignment_confirmed=True, source=str(path), x_mm=x, y_mm=y,
                             kind="via" if feature.get("platingStatus") == "VIA" else "pin",
                             shape_kind="slot" if kind=="SlotCavity" else "round",slot_width_mm=slot_width,slot_length_mm=slot_length))
                        if any(tag(n) in ("SpecRef","NonstandardAttribute") for n in feature):
                            warnings.append("孔含未执行的附加工艺/背钻属性："+holes[-1]["id"])
                        continue
                    if kind not in ("Features", "Pad"):
                        raise ValueError("未支持Set内容："+kind)
                    shape, width = decoder.decode(feature)
                    if shape.is_empty and kind=="Pad" and feature.get("padstackDefRef") in pad_nodes:
                        definitions_pad=[n for n in children(pad_nodes[feature.get("padstackDefRef")],"PadstackPadDef")
                                         if n.get("layerRef")==layer_name and n.get("padUse")=="REGULAR"]
                        if len(definitions_pad)!=1:
                            raise ValueError("PadStack当前层REGULAR铜盘缺失或不唯一")
                        shape,width=decoder.decode(definitions_pad[0])
                        shape=decoder.transform(shape,feature)
                    strokes=decoder.strokes(feature)
                    centerlines=decoder.centerlines(feature)
                    if len(strokes)!=len(centerlines):raise ValueError("描画图形与中心线索引不一致")
                    widths = [w for _,w in strokes if w is not None and w > 0]
                    if widths:
                        width = min(widths)
                    if shape.is_empty:
                        raise ValueError("Set图形为空")
                    pin = first(feature, "PinRef")
                    key = (pin.get("componentRef"), pin.get("pin")) if pin is not None else None
                    if key and not all(key):
                        raise ValueError("PinRef缺componentRef或pin")
                    if feature.get("padstackDefRef") and feature.get("padstackDefRef") not in padstacks:
                        raise ValueError("Pad引用未知PadStackDef")
                    logical = pin_net.get(key, "")
                    if logical and net and logical != net:
                        raise ValueError("Set.net与LogicalNet引脚归属冲突")
                    actual_net = net or logical
                    if key and definition["role"] == "copper" and polarity=="POSITIVE":
                        terminals.append(dict(id=".".join(key), refdes=key[0], pin=key[1], net=actual_net,
                                              layer=layer_name, geometry_wkb=shape.wkb_hex))
                    features_by_layer[layer_name].append(dict(index=len(features_by_layer[layer_name]),
                        kind="PIN" if key else "SHAPE", net=actual_net, polarity="P" if polarity == "POSITIVE" else "N",
                        geometry_wkb=shape.wkb_hex, width_mm=width, refdes=key[0] if key else "", pin=key[1] if key else "",
                        padstack=feature.get("padstackDefRef", ""), source=str(path),
                         strokes=[dict(width_mm=w,geometry_wkb=s.wkb_hex,centerline_mm=list(line.coords))
                                  for (s,w),line in zip(strokes,centerlines)]))
                except (ValueError, KeyError, TypeError) as exc:
                    errors_by_layer[layer_name].append(str(exc))
    films = []
    from shapely import from_wkb
    for definition in layers:
        name = definition["name"]
        records = features_by_layer[name]
        if not records:
            continue
        solid = GeometryCollection()
        for record in records:
            shape = from_wkb(record["geometry_wkb"])
            solid = solid.union(shape) if record["polarity"] == "P" else solid.difference(shape)
        films.append(dict(definition, copper_index=copper_index.get(name), records=records,
            geometry_wkb=solid.wkb_hex, status="partial" if errors_by_layer[name] else "parsed", source=str(path),
            feature_count=len(records)))
    profile = first(selected, "Profile")
    outline = GeometryCollection()
    if profile is not None:
        try:
            outline, _ = decoder.decode(profile)
        except (ValueError, KeyError, TypeError) as exc:
            warnings.append("Profile: "+str(exc))
    for name, errors in errors_by_layer.items():
        warnings.extend(name+": "+error for error in errors)
    if any(tag(n) == "StepRepeat" for n in selected):
        warnings.append("StepRepeat尚未展开；不证明完整拼板")
    supported_step = {"PadStackDef", "Package", "Component", "LogicalNet", "PhyNetGroup", "LayerFeature", "Profile", "NonstandardAttribute"}
    warnings.extend("未处理Step元素："+tag(n) for n in selected if tag(n) not in supported_step)
    logical_complete = bool(nets) and all(nets.values())
    present={f["name"] for f in films if f["status"]=="parsed"}
    if set(copper_names)-present:
        warnings.append("缺少完整铜层图形："+", ".join(sorted(set(copper_names)-present)))
    hole_ids=[h["id"] for h in holes]
    if len(set(hole_ids))!=len(hole_ids):
        warnings.append("Hole名称重复；不能可靠指定逐孔策略")
    expected_drill_layers={r["name"] for r in layers if r["role"]=="drill"}
    present_drill_layers={lf.get("layerRef") for lf in children(selected,"LayerFeature")}
    if expected_drill_layers-present_drill_layers:
        warnings.append("缺少孔层LayerFeature："+", ".join(sorted(expected_drill_layers-present_drill_layers)))
    hole_centers={(round(h["x_mm"],6),round(h["y_mm"],6)) for h in holes}
    for f in films:
        for r in f["records"]:
            stack_def=padstacks.get(r.get("padstack"),{})
            if stack_def.get("hole"):
                p=from_wkb(r["geometry_wkb"]).centroid
                if (round(p.x,6),round(p.y,6)) not in hole_centers:
                    warnings.append("PadStack有孔但没有唯一实际Hole/跨度；不从焊盘中心补造镀孔")
    return dict(format="ipc2581", revision=root.get("revision"), status="partial" if warnings else "parsed",
        source_path=str(Path(path).resolve()), steps=names, selected_step=selected.get("name"), films=films,
        copper_layer_count=len(copper_names), stackup=sorted(stackup,key=lambda r:r["index"]),
        profile=dict(geometry_wkb=outline.wkb_hex, status="parsed" if not outline.is_empty else "missing"),
        logical_nets=nets, terminals=terminals, physical_nets=physical_nets, padstacks=padstacks, holes=holes, components=components,
        layer_order_complete=order_complete, logical_netlist_complete=logical_complete,
        warnings=list(dict.fromkeys(warnings)), geometry_complete=False)
