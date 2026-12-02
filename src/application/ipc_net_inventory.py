"""Expose native IPC356 as an independent net source, never XY-merge guesses."""
from pathlib import Path
import warnings


def attach_ipc_net_inventory(result):
    from gerbonara.ipc356 import Netlist
    from gerbonara.utils import MM
    from src.adapters.net_inventory import inventory
    from src.infrastructure.resources import read_bounded
    stage=result.get("brd_auxiliary_export",{}).get("stages",{}).get("ipc356",{})
    if stage.get("status")!="exported":return result
    try:
        path=Path(stage["path"])
        with warnings.catch_warnings(record=True) as caught:
            data=Netlist.from_string(read_bounded(path,128*1024*1024).decode("ascii"),str(path))
        rows=[]
        for record in data.test_records:
            if record.x is None or record.y is None:continue
            rows.append(dict(kind="VIA" if record.is_via else "PIN",net=record.net_name or "",refdes=record.ref_des or "",pin=getattr(record,"pin",None) or record.pin_num or "",
                x_mm=record.unit.convert_to(MM,record.x),y_mm=record.unit.convert_to(MM,record.y),layer="IPC356",source=str(path)))
        inv=inventory(data.net_names(),rows,"当前BRD原生 IPC-D-356A 网表",warnings=[str(w.message) for w in caught][:20])
        inv.setdefault("warnings",[]).append("电气测试点坐标；不代表铜轮廓或完整走线/跨层DRC，不与Gerber按接近位置猜网")
        current=result.get("net_inventory")
        if current:
            current.setdefault("alternatives",[]).append(inv)
        else:result["net_inventory"]=inv
    except (ValueError,OSError,TypeError,AttributeError) as exc:
        result.setdefault("release_blockers",[]).append("IPC356网表读取未完成："+str(exc))
    return result
