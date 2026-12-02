"""Explicit real-board read-only acceptance; no mock CAD, no license bypass EXE."""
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
    parser.add_argument("--board",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--timeout",type=int,default=1200)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    sources=capture_sources([args.board]);started=time.monotonic()
    app=QApplication.instance() or QApplication([]);window=QtWorkbench();errors=[]
    window._error=errors.append;window.tasks.progress.connect(lambda key,text:print(key,text,flush=True))
    window.output.setText(str(args.out.resolve()));window.show();app.processEvents()
    def wait():
        end=time.monotonic()+args.timeout
        while window.tasks.pending and time.monotonic()<end:
            app.processEvents();time.sleep(.01)
        app.processEvents()
        if window.tasks.pending:
            window.tasks.cancel()
            cleanup=time.monotonic()+30
            while window.tasks.pending and time.monotonic()<cleanup:app.processEvents();time.sleep(.01)
            raise ValueError("BRD验收超过时间预算")
        if errors:raise ValueError(str(errors))
    try:
        window.load_source(str(args.board),"brd");wait()
        assert window.imported and not window.result
        window.run_analysis();wait();verify_sources(sources)
        result=window.result;assert result and not result.get("releasable")
        summary=dict(board=args.board.name,seconds=time.monotonic()-started,source_unchanged=True,
            native_cad_executed=True,verdict=result.get("verdict"),releasable=result.get("releasable"),
            items=len(result.get("items",[])),located_findings=len(result.get("problem_locations",[])),
            native_objects={key:len(value) for key,value in result.get("native_extraction",{}).get("objects",{}).items() if isinstance(value,list)},
            exports=window.export_model.rows,network_sources=[i.get("name_source") for i in result.get("net_inventory",{}).get("alternatives",[])],
            model_layers=len((window.model or {}).get("layers",[])),indicator=window.analysis_indicator.state,
            release_blockers=result.get("release_blockers",[]))
        assert summary["model_layers"]>0 and summary["indicator"]=="complete"
        for page,name in [(0,"sources"),(1,"checks"),(3,"board")]:
            window.pages.setCurrentIndex(page);app.processEvents()
            if page==3:window.board.view.fit();app.processEvents()
            window.grab().save(str(args.out/(name+".png")))
        (args.out/"acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(summary,ensure_ascii=False,indent=2))
    finally:
        verify_sources(sources);window.close();app.processEvents()


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support();main()
