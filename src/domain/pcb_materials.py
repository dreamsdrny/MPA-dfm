"""Source-neutral manufacturing inventory comparisons; never claims BRD identity."""
from collections import defaultdict
import math
from src.domain.bom_scope import nonplacement_reason
from src.domain.bom_association import associate_material, nonplacement_association


def compare_components(expected,actual,*,label,complete=False):
    """Exact refdes/explicit attributes; missing/duplicates remain review."""
    left=defaultdict(list);right=defaultdict(list)
    for row in expected:
        if row.get("refdes"):left[str(row["refdes"]).strip().upper()].append(row)
    for row in actual:
        if row.get("refdes"):right[str(row["refdes"]).strip().upper()].append(row)
    rows=[]
    for ref in sorted(left.keys()|right.keys()):
        a=left.get(ref,[]);b=right.get(ref,[]);notes=[];conflict=False;coordinate_review=False
        if len(a)==1 and nonplacement_reason(a[0]):
            rows.append(dict(nonplacement_association(a[0]),item=label,supplied_records=a,manufacturing_records=b))
            continue
        obj=b[0] if len(b)==1 else {}
        supplied=a[0] if len(a)==1 else {}
        link=associate_material(supplied,obj)
        duplicate = len(a)>1 or len(b)>1 or supplied.get("duplicate_refdes") is True
        if duplicate:notes.append("位号重复，不选择首条作为已核实对象")
        elif not a:notes.append("制造清单存在，补充资料未列；核对DNP/机构件/版本")
        elif not b:
            scope=nonplacement_reason(a[0])
            notes.append(scope+"；不适用Layout贴装位号存在性检查" if scope else "补充资料存在，制造清单未列"+("（清单声明完整）" if complete else "（清单完整性未确认）"))
        else:
            first,second=a[0],b[0]
            notes.extend(link["conflicts"]+link["verification_gaps"])
            conflict=bool(link["conflicts"])
            if all(isinstance(r.get(k),(int,float)) and math.isfinite(r[k]) for r in (first,second) for k in ("x_mm","y_mm")):
                gap=math.hypot(first["x_mm"]-second["x_mm"],first["y_mm"]-second["y_mm"])
                notes.append(f"原始XY差 {gap:.6g} mm；仅比较未平移/镜像数值，不证明坐标配准")
                coordinate_review=True
        status="conflict" if conflict else "review" if duplicate or len(a)!=1 or len(b)!=1 or link["verification_gaps"] or coordinate_review else "matched"
        rows.append(dict(refdes=ref,status=status,item=label,issues=notes,
                         **{k:v for k,v in link.items() if k!="conflicts"},
                         refdes_status="ambiguous" if duplicate else "associated" if len(a)==len(b)==1 else "missing",
                         source_identity_note="跨文件同版身份未经证明，不代替BRD身份或制造签核",
                         side=obj.get("side",""),
                         supplied_x_mm=supplied.get("x_mm"),supplied_y_mm=supplied.get("y_mm"),supplied_side=supplied.get("side",""),
                         footprint=obj.get("footprint",""),bom_footprint=supplied.get("footprint",""),
                         part_number=supplied.get("part_number",""),cad_part_number=obj.get("part_number",""),
                         manufacturer_part_number=supplied.get("manufacturer_part_number",""),
                         source_row=supplied.get("source_row"),bom_side=supplied.get("side",""),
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
