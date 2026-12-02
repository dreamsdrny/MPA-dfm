"""Additional native exports and traceable coordinate inventory for BRD runs."""
from pathlib import Path
from tempfile import mkdtemp
import json

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.snapshots import capture_sources,verify_sources,fingerprint


def export_brd_auxiliary(path,output_dir,native,editor_path="",timeout=180,progress=None):
    from src.adapters.native_ipc_export import export_native_ipc
    from src.csv_safety import SafeCSVWriter
    sources=capture_sources([path]);digest=sources[0]["sha256"]
    if native.get("source_brd_sha256")!=digest:raise ValueError("器件坐标提取与当前BRD不一致")
    folder=Path(mkdtemp(prefix="brd-auxiliary-",dir=output_dir))
    progress=progress or (lambda _:None);progress("ipc_export")
    bundle=export_native_ipc(path,folder,editor_path,timeout)
    coords=folder/"component_coordinates_mm.csv"
    # Coordinates are existing native component origins, never inferred from
    # Gerber flash centers or generated package-envelope centers.
    with coords.open("w",encoding="utf-8-sig",newline="") as handle:
        writer=SafeCSVWriter(handle);writer.writerow(["REFDES","X_mm","Y_mm","ROTATION_deg","SIDE","FOOTPRINT","SOURCE_BRD_SHA256"])
        for row in native.get("components",[]):
            checkpoint();writer.writerow([row.get("refdes"),row.get("x_mm"),row.get("y_mm"),row.get("rotation"),row.get("side"),row.get("footprint"),digest])
    bundle["stages"]["component_coordinates"]=dict(status="exported" if native.get("components_complete") else "partial",
        files=[str(coords)],path=str(coords),source_brd_sha256=digest,count=len(native.get("components",[])),
        note="原生器件原点，毫米；"+("器件清单完整" if native.get("components_complete") else "器件清单未确认完整"))
    bundle["artifacts"].append(fingerprint(coords));bundle["directory"]=str(folder)
    from src.infrastructure.resources import read_bounded
    txt=folder/"component_coordinates_mm.txt"
    txt.write_bytes(read_bounded(coords,32*1024*1024))
    bundle["stages"]["component_coordinates"]["files"].append(str(txt))
    bundle["stages"]["component_coordinates"]["path"]=str(txt)
    bundle["artifacts"].append(fingerprint(txt))
    bundle["artifacts"].append(fingerprint(folder/"ipc_manifest.json"))
    verify_sources(sources);verify_sources(bundle["artifacts"])
    checkpoint();manifest=folder/"auxiliary_manifest.json"
    manifest.write_text(json.dumps(bundle,ensure_ascii=False,indent=2),encoding="utf-8")
    bundle["artifacts"].append(fingerprint(manifest))
    return bundle
