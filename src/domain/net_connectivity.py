"""Physical copper graph against explicit logical terminals and plated barrels.

No distance-based joining: XY touching is exact on parsed geometry; Z joins
require explicit plated spans. Never infer logical nets from disconnected copper.
"""
from collections import defaultdict
from shapely import from_wkb
from shapely.strtree import STRtree
from shapely.ops import nearest_points

from src.domain.layout_geometry import polygons, ScanLimits, ScanBudgetExceeded
from src.domain.feature_ownership import surviving_features


def check_connectivity(films, terminals=(), barrels=(), logical_nets=None, *, declarations=None, net_ties=(), limits=None, checkpoint=None):
    limits=limits or ScanLimits()
    declarations=declarations or {}
    logical_nets=logical_nets or {}
    parent, nodes, layer_nodes, trees = [], [], defaultdict(list), {}
    findings, gaps, terminal_nodes = [], [], defaultdict(set)
    work=0
    complete=False
    truncated=False
    summaries=[]
    checkpoint=checkpoint or (lambda:None)
    def count():
        nonlocal work
        work+=1
        if work % 256 == 0:
            checkpoint()
        if work>limits.max_candidates:
            raise ScanBudgetExceeded("网络关联候选超过预算")
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    def join(a,b):
        parent[root(a)]=root(b)
    def mark(key,net,shape,layer,note,status="fail",other="",components=None, witness=None):
        if len(findings)>=limits.max_findings:
            raise ScanBudgetExceeded("网络问题数超过预算")
        p=shape.representative_point()
        findings.append(dict(check_key=key,item="网络开路" if key=="net_open" else "网络短路" if key=="net_short" else "网络归属待核实",
            net=net,other_net=other,layer=layer,x_mm=p.x,y_mm=p.y,status=status,note=note,
            measured=components,capability=1,unit="count",witness_mm=witness or []))
    try:
        for key in ("logical_complete","geometry_complete","barrels_complete","net_ties_complete"):
            if key in declarations and type(declarations[key]) is not bool:
                raise ValueError("网络完整性标识必须为明确布尔值："+key)
        for film in films:
            checkpoint()
            if not str(film.get("role","")).startswith("copper"):
                continue
            layer=film["name"]
            if layer in trees:
                raise ValueError("网络检查层名重复")
            shapes=polygons(from_wkb(film["geometry_wkb"]))
            for shape in shapes:
                count()
                idx=len(nodes)
                parent.append(idx)
                nodes.append(dict(layer=layer,geometry=shape,nets=set()))
                layer_nodes[layer].append(idx)
            trees[layer]=STRtree(shapes)
            for i,shape in enumerate(shapes):
                for j in trees[layer].query(shape,predicate="touches"):
                    if int(j)>i:
                        count()
                        # Point-only corner contact is not a manufacturable
                        # connection proof; retain it as an explicit gap.
                        contact=shape.intersection(shapes[int(j)])
                        if contact.length>0:
                            join(layer_nodes[layer][i],layer_nodes[layer][int(j)])
                        else:
                            gaps.append(layer+"存在仅点接触铜；连接可靠性需复核")
            if film.get("status") not in (None,"parsed"):
                gaps.append(layer+"含未完整解析图元")
            attributed = any(r.get("net") and r.get("polarity") == "P" for r in film.get("records", []))
            for feature,shape in surviving_features(film, lambda r: bool(r.get("net"))) if attributed else ():
                if not feature.get("net"):
                    continue
                for index in trees[layer].query(shape,predicate="intersects"):
                    count()
                    node=nodes[layer_nodes[layer][int(index)]]
                    if node["geometry"].intersection(shape).area>1e-12:
                        node["nets"].add(feature["net"])
        for barrel in barrels:
            count()
            if barrel.get("plated") is not None and type(barrel["plated"]) is not bool:
                raise ValueError("镀孔属性必须为明确布尔值")
            shape=from_wkb(barrel["geometry_wkb"])
            layers=barrel.get("layers") or []
            if len(layers)!=len(set(layers)):
                raise ValueError("镀孔跨度层名重复，不建立循环跨度")
            if barrel.get("plated") is not True:
                if barrel.get("plated") is None:
                    gaps.append("孔镀覆未知："+str(barrel.get("id")))
                continue
            if barrel.get("missing_span_layers",0):
                gaps.append("镀孔跨度缺少铜层图形："+str(barrel.get("id")))
            if len(layers)<2 or any(layer not in trees for layer in layers):
                gaps.append("镀孔缺完整跨度铜层："+str(barrel.get("id")))
                continue
            hits=[]
            for layer in layers:
                # Contact with a parsed copper boundary, not a center/proximity
                # guess. A barrel must actually touch a land on that layer.
                for index in trees[layer].query(shape,predicate="intersects"):
                    count()
                    node_index=layer_nodes[layer][int(index)]
                    contact=nodes[node_index]["geometry"].intersection(shape.boundary)
                    if contact.length<=1e-10:
                        gaps.append("孔内铜不接触孔壁，未建立镀孔连接："+str(barrel.get("id")))
                        continue
                    hits.append(node_index)
                    if not nodes[node_index]["geometry"].covers(shape.boundary):
                        gaps.append("镀孔铜接触不完整，孔环/连接需复核："+str(barrel.get("id")))
            if not hits:
                gaps.append("镀孔未接触明确铜盘："+str(barrel.get("id")))
            hit_layers={nodes[i]["layer"] for i in hits}
            if layers[0] not in hit_layers or layers[-1] not in hit_layers:
                gaps.append("镀孔缺跨度端点铜接触："+str(barrel.get("id")))
            for index in hits[1:]:
                join(hits[0],index)
            for index in hits:
                if barrel.get("net"):
                    nodes[index]["nets"].add(barrel["net"])
        anchors={}
        for terminal in terminals:
            layer=terminal.get("layer")
            ident=terminal.get("id") or str((terminal.get("refdes"),terminal.get("pin")))
            shape=from_wkb(terminal["geometry_wkb"])
            hits=[]
            if layer in trees:
                hits=[layer_nodes[layer][int(j)] for j in trees[layer].query(shape,predicate="intersects")
                      if nodes[layer_nodes[layer][int(j)]]["geometry"].intersection(shape).area>1e-12]
            for j in hits:
                count()
                if not nodes[j]["geometry"].covers(shape):
                    gaps.append("端子轮廓与最终铜不完全一致："+ident)
            if not hits:
                gaps.append("逻辑端子没有接触实际铜："+ident)
                continue
            net=terminal.get("net","")
            if net:
                for j in hits:
                    nodes[j]["nets"].add(net)
                terminal_nodes[(terminal.get("refdes"),terminal.get("pin"),net)].update(hits)
                anchors.setdefault(net,shape)
        groups=defaultdict(list)
        for i,node in enumerate(nodes):
            groups[root(i)].append(node)
        for parts in groups.values():
            nets=set().union(*(n["nets"] for n in parts))
            if len(nets)<=1:
                continue
            # A net-tie exception is local, not a global allow-list of net pairs.
            # Only a directly intersecting, explicitly named region is eligible.
            allowed=False
            for tie in net_ties:
                if set(tie.get("nets",[]))!=nets or not tie.get("source"):
                    continue
                region=from_wkb(tie["geometry_wkb"])
                local=[p for p in parts if p["layer"]==tie.get("layer") and region.covers(p["geometry"])]
                allowed=bool(local) and len(local)==len(parts)
                if allowed:
                    break
            if not allowed:
                sample=parts[0]
                mark("net_short"," / ".join(sorted(nets)),sample["geometry"],sample["layer"],
                     "同一实际铜连通分量包含多个明确网络；未命中局部net-tie例外",
                     "fail" if declarations.get("net_ties_complete") is True and not gaps else "warn_limit",components=len(nets))
        if declarations.get("logical_complete") is True:
            expected={(r.get("refdes"),r.get("pin"),net) for net,refs in logical_nets.items() for r in refs}
            actual=set(terminal_nodes)
            if actual-expected:
                gaps.append("物理端子不在所提供逻辑网表中；不能声明全网覆盖")
            assigned=set().union(*(n["nets"] for n in nodes)) if nodes else set()
            if assigned-set(logical_nets):
                gaps.append("物理铜网络不在逻辑网表中；不能声明全网覆盖")
        if any(not n["nets"] for n in nodes):
            gaps.append("存在没有明确网络归属的铜分量，未证明应保留/删除/不连接策略")
        for net,refs in logical_nets.items():
            if not refs or any(not terminal_nodes.get((ref.get("refdes"),ref.get("pin"),net)) for ref in refs):
                gaps.append("逻辑网表存在缺失物理端子："+net)
        complete=bool(nodes) and all(declarations.get(key) is True for key in ("logical_complete","geometry_complete","barrels_complete","net_ties_complete"))
        net_roots=defaultdict(dict)
        for i,node in enumerate(nodes):
            for net in node["nets"]:
                count()
                net_roots[net].setdefault(root(i),node)
        summaries=[]
        for net,refs in logical_nets.items():
            checkpoint()
            roots=set()
            missing=[]
            for ref in refs:
                key=ref.get("refdes"),ref.get("pin"),net
                hits=terminal_nodes.get(key,set())
                if not hits:
                    missing.append(".".join(str(v) for v in key[:2]))
                roots.update(root(i) for i in hits)
            # Same-net assigned copper islands count too, not just terminal
            # groups: dangling/disconnected source copper must remain visible.
            roots.update(net_roots.get(net,{}))
            if missing:
                gaps.append(net+"缺终端几何："+", ".join(missing[:20]))
            if len(roots)>1:
                parts=list(net_roots.get(net,{}).values())
                sample=parts[0] if parts else None
                shape=anchors.get(net,sample["geometry"] if sample else None)
                if shape is not None:
                    witness=[]
                    witness_layers=[]
                    if len(parts)>1:
                        a,b=nearest_points(parts[0]["geometry"],parts[1]["geometry"])
                        witness=[[a.x,a.y],[b.x,b.y]]
                        witness_layers=[parts[0]["layer"],parts[1]["layer"]]
                        shape=a
                    mark("net_open",net,shape,sample["layer"] if sample else "跨层","逻辑同网终端/明确同网铜分属不同物理分量；缺完整性时仅列候选",
                         "fail" if complete and not gaps and not missing else "warn_limit",components=len(roots),witness=witness)
                    findings[-1]["witness_layers"]=witness_layers
            summaries.append(dict(net=net,expected_terminals=len(refs),matched_terminals=len(refs)-len(missing),
                physical_components=len(roots),missing_terminals=missing))
        if not logical_nets:
            gaps.append("缺明确逻辑网表；铜属性不能证明应连接的全部终端")
        if not nodes:
            gaps.append("缺可检查铜几何")
        for key in ("logical_complete","geometry_complete","barrels_complete","net_ties_complete"):
            if declarations.get(key) is not True:
                gaps.append("未确认完整性："+key)
    except ScanBudgetExceeded as exc:
        gaps.append(str(exc))
        complete=False
        truncated=True
    if truncated:
        for finding in findings:
            if finding["status"]=="fail":
                finding["status"]="warn_limit"
                finding["note"]+="；本轮存在未完成/身份缺口，按候选复核，不声明完整网表缺陷证明"
    return dict(findings=findings,gaps=list(dict.fromkeys(gaps)),complete=complete and not gaps,
        net_summaries=summaries if not truncated else [],
        nodes=len(nodes),candidates=work,net_count=len(logical_nets),
        scope="当前来源明确铜分量/镀孔跨度/逻辑终端图；不跨来源原点合并，不证明制造实测或全格式解析")
