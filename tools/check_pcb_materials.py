"""Explicit independent-source PCB acceptance; no BRD/CAD required or invoked."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    from PySide6.QtWidgets import QApplication
    from src.ui.qt_workbench import QtWorkbench
    from src.infrastructure.snapshots import capture_sources,verify_sources
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--kind",choices=["odb","gerber","ipc2581"],required=True)
    parser.add_argument("--step")
    parser.add_argument("--bom",type=Path)
    parser.add_argument("--coordinates",type=Path)
    parser.add_argument("--ipc356",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    originals=capture_sources([args.source,args.bom,args.coordinates,args.ipc356]);start=time.monotonic()
    app=QApplication.instance() or QApplication([]);window=QtWorkbench();errors=[];window._error=errors.append
    window.output.setText(str(args.out.resolve()));window.show();app.processEvents()
    window.tasks.progress.connect(lambda key,text:print(key,text,flush=True))
    def wait():
        end=time.monotonic()+1200
        while window.tasks.pending and time.monotonic()<end:app.processEvents();time.sleep(.01)
        if window.tasks.pending:window.tasks.cancel();raise ValueError("PCB资料验收超时")
        if errors:raise ValueError(str(errors))
    try:
        window.load_source(str(args.source),args.kind,args.step);wait()
        if args.bom:
            from src.application.smt_bom import inspect_bom
            bom=inspect_bom(args.bom);window.bom=dict(bom,path=str(args.bom))
        for kind,path in [("coordinates",args.coordinates),("ipc356",args.ipc356)]:
            if path:window.load_supplement(str(path),kind);wait()
        assert window.result is None
        window.run_analysis();wait();verify_sources(originals)
        r=window.result;assert r and not r.get("input_brd") and window.model
        summary=dict(primary=args.source.name,kind=args.kind,step=r.get("selected_step"),seconds=time.monotonic()-start,
            source_unchanged=True,native_cad_invoked=False,smt_executed=False,verdict=r.get("verdict"),releasable=r.get("releasable"),
            checks=len(r.get("items",[])),locations=len(r.get("problem_locations",[])),layers=len(r.get("layer_measurements",[])),
            model_layers=len(window.model.get("layers",[])),material_ledger=r.get("pcb_material_ledger",[]),
            bom_kind=r.get("manufacturing_bom_analysis",{}).get("inventory_kind"),bom_rows=len(r.get("manufacturing_bom_analysis",{}).get("rows",[])),
            coordinate_rows=len(r.get("placement_comparison",[])),ipc_rows=len(r.get("ipc_terminal_comparison",[])),release_blockers=r.get("release_blockers",[]))
        for page,name in [(0,"sources"),(1,"checks"),(3,"board")]:
            window.pages.setCurrentIndex(page);app.processEvents()
            if page==3:window.board.view.fit();app.processEvents()
            window.grab().save(str(args.out/(name+".png")))
        from src.application.reports import export_report
        report=args.out/"pcb_review.xlsx"
        if not report.exists():export_report("pcb",report,pcb=r,board_meta={"report_layout":"concise"})
        (args.out/"acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(summary,ensure_ascii=False,indent=2))
    finally:verify_sources(originals);window.close();app.processEvents()


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support();main()
