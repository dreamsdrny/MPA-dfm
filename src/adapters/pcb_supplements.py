"""Strict PCB text inputs: explicit units, no nearby-file discovery or XY guessing."""
import csv
import io
import math
import re
import warnings
from pathlib import Path

from src.infrastructure.resources import read_bounded
from src.infrastructure.cancellation import checkpoint


def _number(value,label):
    try:number=float(value)
    except (TypeError,ValueError):raise ValueError(label+"缺少有效数值") from None
    if not math.isfinite(number):raise ValueError(label+"必须为有限数值")
    return number


def read_coordinates(path):
    """COMP_XY UUNITS + !, or named CSV/TSV columns with explicit mm units."""
    from src.net_locate import _UNIT_MM
    path=Path(path);raw=read_bounded(path,32*1024*1024)
    try:text=raw.decode("utf-8-sig")
    except UnicodeDecodeError:text=raw.decode("gb18030",errors="strict")
    lines=text.splitlines();rows=[];warnings_list=[]
    unit=re.search(r"(?im)^\s*(?:UUNITS|UNITS)\s*=\s*(\S+)\s*$",text)
    if unit and "!" in text:
        scale=_UNIT_MM.get(unit[1].lower())
        if scale is None:raise ValueError("器件坐标未知单位："+unit[1])
        for line in lines:
            checkpoint()
            if "!" not in line or line.lstrip().startswith(("#",";")):continue
            values=[v.strip() for v in line.split("!")]
            if len(values)<6:raise ValueError("COMP_XY行缺少位号/XY/旋转/镜像/封装")
            if len(rows)>=100_000:raise ValueError("器件坐标超过10万预算")
            ref,x,y,angle,mirror,package=values[:6]
            if mirror.lower() not in ("","m","n","yes","no","true","false","0","1"):
                raise ValueError("COMP_XY镜像/面别无效")
            rows.append(dict(refdes=ref,x_mm=_number(x,"X")*scale,y_mm=_number(y,"Y")*scale,
                rotation=_number(angle,"旋转"),side="BOTTOM" if mirror.lower() in ("m","yes","true","1") else "TOP",footprint=package,source=str(path.resolve())))
    else:
        body="\n".join(line for line in lines if line.strip() and not line.lstrip().startswith(("#",";")) and not re.match(r"\s*(?:UUNITS|UNITS)\s*=",line,re.I))
        header=body.splitlines()[0] if body else ""
        delimiter="\t" if "\t" in header else ","
        reader=csv.DictReader(io.StringIO(body),delimiter=delimiter)
        if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames):raise ValueError("器件坐标缺少表头或有重复列")
        fields={key.strip().upper():key for key in reader.fieldnames}
        if len(fields)!=len(reader.fieldnames):raise ValueError("坐标表规范化后列名重复")
        if "REFDES" not in fields:raise ValueError("器件坐标需要REFDES列")
        xkey,ykey=("X_MM","Y_MM") if {"X_MM","Y_MM"}<=fields.keys() else ("X","Y")
        if xkey not in fields or ykey not in fields:raise ValueError("器件坐标需要X_mm/Y_mm或声明UNITS的X/Y")
        scale=1.0 if xkey=="X_MM" else _UNIT_MM.get(unit[1].lower()) if unit else None
        if scale is None:raise ValueError("坐标未声明单位；不默认mils/mm")
        for record in reader:
            checkpoint()
            if None in record or any(value is None for value in record.values()):raise ValueError("器件坐标行列数不一致")
            if len(rows)>=100_000:raise ValueError("器件坐标超过10万预算")
            def value(key):return str(record.get(fields.get(key),"") or "").strip()
            side=value("SIDE").upper()
            side={"T":"TOP","B":"BOTTOM","BOT":"BOTTOM"}.get(side,side)
            if side not in ("","TOP","BOTTOM"):raise ValueError("坐标SIDE只能是TOP/BOTTOM或空")
            angle=value("ROTATION_DEG") or value("ROTATION")
            if not angle or not side:warnings_list.append(value("REFDES")+"旋转/面别未获取")
            rows.append(dict(refdes=value("REFDES"),x_mm=_number(value(xkey),"X")*scale,y_mm=_number(value(ykey),"Y")*scale,
                rotation=_number(angle,"旋转") if angle else None,side=side,footprint=value("FOOTPRINT"),source=str(path.resolve())))
    if not rows:raise ValueError("器件坐标文件无可读取对象")
    if len(rows)>100_000 or any(not row["refdes"] for row in rows):raise ValueError("器件坐标缺位号或超过预算")
    refs=[row["refdes"].upper() for row in rows]
    if len(refs)!=len(set(refs)):warnings_list.append("位号重复；核对时不选择其中一条")
    return dict(kind="coordinates",source=str(path.resolve()),rows=rows,warnings=list(dict.fromkeys(warnings_list)),
                complete=False,scope="仅坐标清单；文件未证明器件全集/版本或与制造资料原点一致")


def read_ipc356(path):
    from gerbonara.ipc356 import Netlist
    from gerbonara.utils import MM
    from src.adapters.net_inventory import inventory
    path=Path(path);text=read_bounded(path,64*1024*1024).decode("ascii",errors="strict")
    if not re.search(r"(?m)^P\s+UNITS\s+CUST\s+[01]\s*$",text):raise ValueError("IPC网表必须明确UNITS CUST 0/1")
    if not any(line.startswith("999") for line in text.splitlines()):raise ValueError("IPC网表缺999结束记录")
    aliases={}
    for line in text.splitlines():
        match=re.match(r"^P\s+NNAME(\S+)\s+(.+?)\s*$",line)
        if match:
            alias,value=match[1],match[2]
            if alias in aliases and aliases[alias]!=value:raise ValueError("IPC长网名别名声明冲突："+alias)
            aliases[alias]=value
    with warnings.catch_warnings(record=True) as caught:
        data=Netlist.from_string(text,str(path))
    rows=[]
    for record in data.test_records:
        checkpoint()
        if len(rows)>=500_000:raise ValueError("IPC网表记录超过预算")
        raw_net=record.net_name or ""
        resolved_net=aliases.get(raw_net,raw_net)
        rows.append(dict(kind="VIA" if record.is_via else "PIN",net=resolved_net,raw_net=raw_net,
            net_alias_source="IPC P NNAME" if raw_net in aliases else "",refdes=record.ref_des or "",pin=str(getattr(record,"pin",None) or record.pin_num or ""),
            x_mm=record.unit.convert_to(MM,record.x) if record.x is not None else None,
            y_mm=record.unit.convert_to(MM,record.y) if record.y is not None else None,
            access_layer=record.access_layer,plated=record.is_plated,
            hole_diameter_mm=record.unit.convert_to(MM,record.hole_dia) if record.hole_dia is not None else None,
            width_mm=record.unit.convert_to(MM,record.w) if record.w is not None else None,
            height_mm=record.unit.convert_to(MM,record.h) if record.h is not None else None,
            rotation_rad=record.rotation,original_unit=str(record.unit),
            connected=record.is_connected,pad_type=record.pad_type.name if record.pad_type else None,
            layer="IPC356",source=str(path.resolve())))
    if not rows:raise ValueError("IPC356没有可读取测试记录")
    notices=[str(w.message) for w in caught][:30]
    inv=inventory({r["net"] for r in rows if r["net"]},rows,"导入IPC-D-356网表："+path.name,warnings=notices+["独立电气测试点来源；不与其他底图按XY猜网"])
    return dict(kind="ipc356",source=str(path.resolve()),rows=rows,inventory=inv,warnings=notices,complete=False,net_aliases=aliases)
