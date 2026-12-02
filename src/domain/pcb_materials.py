"""Source-neutral manufacturing inventory comparisons; never claims BRD identity."""
from collections import defaultdict
import math


def compare_components(expected,actual,*,label,complete=False):
    """Exact refdes/explicit attributes; missing/duplicates remain review."""
    left=defaultdict(list);right=defaultdict(list)
    for row in expected:
        if row.get("refdes"):left[str(row["refdes"]).strip().upper()].append(row)
    for row in actual:
        if row.get("refdes"):right[str(row["refdes"]).strip().upper()].append(row)
    rows=[]
    for ref in sorted(left.keys()|right.keys()):
        a=left.get(ref,[]);b=right.get(ref,[]);notes=[];conflict=False
        if len(a)>1 or len(b)>1:notes.append("位号重复，不选择首条作为已核实对象")
        elif not a:notes.append("制造清单存在，补充资料未列；核对DNP/机构件/版本")
        elif not b:notes.append("补充资料存在，制造清单未列"+("（清单声明完整）" if complete else "（清单完整性未确认）"))
        else:
            first,second=a[0],b[0]
            for field,title in (("footprint","封装"),("part_number","料号"),("side","面别")):
                av=first.get(field);bv=second.get(field)
                if not av or not bv:notes.append(title+"在一侧缺失，未核实")
                elif str(av).strip().upper()!=str(bv).strip().upper():notes.append(title+"明确字段不一致");conflict=True
            if all(isinstance(r.get(k),(int,float)) and math.isfinite(r[k]) for r in (first,second) for k in ("x_mm","y_mm")):
                gap=math.hypot(first["x_mm"]-second["x_mm"],first["y_mm"]-second["y_mm"])
                notes.append(f"原始XY差 {gap:.6g} mm；仅比较未平移/镜像数值，不证明坐标配准")
            notes.append("跨文件同版身份未经证明，不代替BRD身份或制造签核")
            if "dnp" in first or "dnp" in second:
                if first.get("dnp_explicit") is not True or second.get("dnp_explicit") is not True:
                    notes.append("DNP未在两侧明确，未核实贴装状态")
                elif first.get("dnp")!=second.get("dnp"):
                    notes.append("DNP明确字段不一致");conflict=True
        obj=b[0] if len(b)==1 else {}
        supplied=a[0] if len(a)==1 else {}
        rows.append(dict(refdes=ref,status="conflict" if conflict else "review",item=label,issues=notes,
                         side=obj.get("side",""),x_mm=obj.get("x_mm"),y_mm=obj.get("y_mm"),
                         supplied_x_mm=supplied.get("x_mm"),supplied_y_mm=supplied.get("y_mm"),supplied_side=supplied.get("side",""),
                         footprint=obj.get("footprint",""),part_number=obj.get("part_number",""),
                         supplied_records=a,manufacturing_records=b))
    return rows


def compare_terminal_nets(supplied,manufacturing):
    def indexed(rows):
        out=defaultdict(set)
        for row in rows:
            if row.get("refdes") and row.get("pin") and row.get("net"):
                out[(str(row["refdes"]).upper(),str(row["pin"]))].add(row["net"])
        return out
    a,b=indexed(supplied),indexed(manufacturing);rows=[]
    for ref,pin in sorted(a.keys()|b.keys()):
        first=a.get((ref,pin),set());second=b.get((ref,pin),set())
        conflict=bool(first and second and first!=second)
        note=("端子网络名称不一致" if conflict else "端子网络字段一致（不等于物理连通证明）" if first and second else "一侧缺少明确端子网络")
        rows.append(dict(refdes=ref,pin=pin,supplied_net=" / ".join(sorted(first)),manufacturing_net=" / ".join(sorted(second)),
                         status="conflict" if conflict else "review",note=note))
    return rows
