"""Documented Cadence IPC exporters on private BRD copies; no fake files."""
import json
from pathlib import Path
import shutil
import tempfile
import os

from src.infrastructure.resources import read_bounded
from src.infrastructure.snapshots import fingerprint
from src.infrastructure.cancellation import checkpoint


def export_native_ipc(board,output,editor_path="",timeout=180):
    from src.adapters.allegro_bridge import discover_editor
    from src.adapters.manufacturing_export import _run
    from defusedxml.ElementTree import fromstring
    from src.adapters.ipc2581_geometry import tag
    board=Path(board).resolve();output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    original=fingerprint(board);editor=discover_editor(editor_path)
    tool_bin=Path(editor).parent if editor else None
    stages={};artifacts=[]
    for kind,exe_name in (("ipc356","ipc356_out.exe"),("ipc2581","ipc2581_out.exe")):
        checkpoint()
        dest=output/kind;dest.mkdir()
        entry=dict(status="unavailable",files=[],source_brd_sha256=original["sha256"])
        exe=tool_bin/exe_name if tool_bin else None
        try:
            if exe is None or not exe.is_file():raise ValueError("未找到 "+exe_name+"；请安装/设置BRD原生工具")
            approved=Path(os.environ["LOCALAPPDATA"])/"Temp"/"opencode" if os.environ.get("LOCALAPPDATA") else Path(tempfile.gettempdir())/"opencode"
            approved.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="mpa-ipc-export-",dir=approved) as temp:
                work=Path(temp);copy=work/"board.brd";shutil.copy2(board,copy)
                if fingerprint(copy)["sha256"]!=original["sha256"]:raise ValueError("复制期间BRD变化")
                if kind=="ipc356":command=[str(exe),"-A",str(copy),str(work/"netlist.ipc")]
                else:command=[str(exe),"-$","-f","1.04","-u","MILLIMETER","-n","-l","-R","-p","-c","-k","-U","-o",str(work/"board.xml"),str(copy)]
                code,log=_run(command,work,timeout)
                (dest/"export.log").write_text(log,encoding="utf-8")
                file=work/("netlist.ipc" if kind=="ipc356" else "board.xml")
                if not file.is_file() or not file.stat().st_size:raise ValueError("原生IPC导出未生成有效文件；返回码 "+str(code))
                data=read_bounded(file,128*1024*1024)
                if kind=="ipc356":
                    text=data.decode("ascii",errors="strict")
                    records=text.splitlines()
                    if not any(line.startswith(("317","327","367")) for line in records) or not any(line.startswith("999") for line in records):
                        raise ValueError("IPC-356缺电气记录/结束记录，不接受空网表")
                    # Cadence returns 1 for warnings while producing a valid file.
                    if code not in (0,1) or code==1 and "warning" not in log.lower():raise ValueError("IPC-356导出失败 "+str(code))
                    details=dict(record_count=sum(line.startswith(("317","327","367")) for line in records),
                                 format="IPC-D-356A",note="原生电气测试网表；并非IPC-2581制造几何，也不等于全网DRC证明")
                else:
                    root=fromstring(data,forbid_dtd=True,forbid_entities=True,forbid_external=True)
                    if tag(root)!="IPC-2581" or code:raise ValueError("IPC-2581导出无效/返回非零")
                    details=dict(format="IPC-2581",note="原生网表/叠构/封装/轮廓；铜/阻焊仍由本轮Gerber提供，不伪装完整IPC制造层")
                if fingerprint(copy)["sha256"]!=original["sha256"]:raise ValueError("导出器修改了BRD副本，拒绝产物")
                target=dest/file.name;shutil.copy2(file,target)
                entry.update(status="exported",path=str(target),files=[str(target)],returncode=code,warnings=bool(code or "warning" in log.lower()),**details)
                artifacts.append(fingerprint(target))
        except (OSError,ValueError,TimeoutError) as exc:entry.update(error=str(exc))
        if fingerprint(board)!=original:raise ValueError("IPC导出期间原始BRD变化")
        stages[kind]=entry
    result=dict(source_brd=str(board),source_brd_sha256=original["sha256"],stages=stages,artifacts=artifacts)
    checkpoint();(output/"ipc_manifest.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result
