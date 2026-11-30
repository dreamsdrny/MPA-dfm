"""Synthetic acceptance files only; never reads customer designs."""
from pathlib import Path
import zipfile


def create_source_bundle_fixture(folder):
    folder = Path(folder)
    odb = folder / "job.zip"
    matrix = "STEP {\nNAME=PCB\n}\n" + "".join(
        f"LAYER {{\nROW={i}\nCONTEXT=BOARD\nTYPE={kind}\nNAME={name}\nPOLARITY=POSITIVE\n}}\n"
        for i, (kind, name) in enumerate((("COMPONENT", "comp_+_top"), ("SOLDER_PASTE", "spt"),
            ("SOLDER_MASK", "smt"), ("SIGNAL", "top"), ("SIGNAL", "bottom")), 1))
    files = {
        "job/matrix/matrix": matrix,
        "job/misc/info": "ODB_VERSION_MAJOR=7\nODB_VERSION_MINOR=0\n",
        "job/steps/pcb/eda/data": "LYR top\nNET VCC\nSNT TOP T 0 0\nFID C 0 0\nNET GND\nSNT TOP T 1 0\nFID C 0 1\nPKG CHIP 0.1 0 0 1 1\n",
        "job/steps/pcb/layers/comp_+_top/components": "CMP 0 0 0 0 N R1 PART\nTOP 0 0 0 0 N 0 0 1\nCMP 0 .045 0 0 N R2 PART\nTOP 0 .045 0 0 N 1 0 1\n",
        "job/steps/pcb/layers/top/features": "U INCH\n$0 rect40x40\n@0 .smd\n@1 .pad_usage\nP 0 0 0 P 0 8 0;0,1=0\nP .045 0 0 P 0 8 0;0,1=0\n",
        "job/steps/pcb/layers/bottom/features": "U INCH\n$0 r10\nP 0 0 0 P 0 8 0\n",
        "job/steps/pcb/layers/smt/features": "U INCH\n$0 rect50x50\nP 0 0 0 P 0 8 0\nP .045 0 0 P 0 8 0\n",
        "job/steps/pcb/layers/spt/features": "U INCH\n$0 rect90x30\nP .0225 0 0 P 0 8 0\n",
    }
    with zipfile.ZipFile(odb, "x", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    bom = folder / "bom.csv"
    bom.write_text("refdes,part_number,footprint,side,dnp\nR1,PN1,WRONG,BOTTOM,false\nR2,PN2,CHIP,TOP,false\n", encoding="utf-8")
    films = folder / "films"
    films.mkdir()
    for name, role in (("board.gtl", "Copper,L1,Top"), ("board.gbl", "Copper,L2,Bot")):
        (films / name).write_text(f"%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,{role}*%\n%ADD10C,0.6*%\nD10*\nX1000000Y1000000D03*\nM02*\n", encoding="ascii")
    return odb, bom, films
