"""Synthetic parser fixtures shared by source and packaged GUI acceptance."""
from pathlib import Path


def prepare_automatic_fixture(folder):
    from src.application.gerber_analysis import GerberAnalysisRequest, import_gerber, run_gerber_analysis
    from src.adapters.net_inventory import native_inventory, odb_inventory
    from src.adapters.odb_reader import parse_odb
    folder = Path(folder)
    films = folder / "films"
    films.mkdir()
    header = "%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,Copper,L1,Top*%\n%ADD10C,0.12*%\nD10*\n"
    (films / "top.gtl").write_text(header + "%TO.N,AUTO_GND*%\nX1000000Y2000000D02*\nX4000000Y2000000D01*\nM02*\n", encoding="utf-8")
    imported = import_gerber(films)
    result = run_gerber_analysis(GerberAnalysisRequest(str(films), tuple(imported["input_fingerprints"])))
    native = native_inventory(dict(objects=dict(pins=[dict(net="BRD_AUTO", x_mm=-1, y_mm=0)])))
    job = folder / "job"
    members = {
        "matrix/matrix": "STEP {\nNAME=pcb\n}\nLAYER {\nNAME=top\nTYPE=SIGNAL\nCONTEXT=BOARD\nPOLARITY=POSITIVE\n}\n",
        "steps/pcb/eda/data": "LYR top\nNET ODB_AUTO\nSNT VIA\nFID C 0 0\n",
        "steps/pcb/layers/top/features": "U MM\n$0 r1000\nP 1 2 0 P 0 8 0\n",
    }
    for member, text in members.items():
        target = job / member
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    odb = odb_inventory(parse_odb(job))
    return result, native, odb
