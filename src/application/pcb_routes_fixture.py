"""Explicit synthetic route-two acceptance; never loaded during normal startup."""
from pathlib import Path


def create_pcb_routes_fixture(folder):
    root=Path(folder);job=root/"SYNTHETIC_ODB_ONLY";job.mkdir(parents=True,exist_ok=True)
    members={
        "misc/info":"ODB_VERSION_MAJOR=7\nODB_VERSION_MINOR=0\n",
        "matrix/matrix":"STEP {\nNAME=PCB\n}\nLAYER {\nNAME=comp_+_top\nTYPE=COMPONENT\nSIDE=TOP\n}\nLAYER {\nNAME=top\nTYPE=SIGNAL\nCONTEXT=BOARD\nPOLARITY=POSITIVE\n}\n",
        "steps/pcb/eda/data":"LYR top\nNET TEST_GND\nSNT TOP T 0 0\nFID C 0 0\nPKG CHIP 0.1 0 0 1 1\n",
        "steps/pcb/layers/comp_+_top/components":"CMP 0 0 0 0 N TEST_R1 PART\nTOP 0 0 0 0 N 0 0 1\n",
        "steps/pcb/layers/top/features":"U MM\n$0 r600\nP 0 0 0 P 0 8 0\n",
    }
    for name,text in members.items():
        p=job/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding="utf-8")
    bom=root/"SYNTHETIC_BOM.csv";bom.write_text("refdes,footprint,part_number,side\nTEST_R1,CHIP,TEST_PN,TOP\n",encoding="utf-8")
    coordinates=root/"SYNTHETIC_COORDINATES.txt";coordinates.write_text("REFDES,X_mm,Y_mm,ROTATION_deg,SIDE,FOOTPRINT\nTEST_R1,0,0,0,TOP,CHIP\n",encoding="utf-8")
    return job,bom,coordinates
