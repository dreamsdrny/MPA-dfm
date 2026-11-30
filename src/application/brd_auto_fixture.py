"""Synthetic native exporters for licensed automatic-flow acceptance, not CAD."""
from pathlib import Path


def create_fixture(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    board = root / "synthetic.brd"
    board.write_bytes(b"SYNTHETIC AUTO BRD ACCEPTANCE ONLY")
    for name in ("allegro.exe", "nctape.exe", "ncroute.exe"):
        (root / name).write_bytes(b"synthetic tool placeholder; not executable")
    return board, root / "allegro.exe"


def simulated_artwork(board, output, editor_path, timeout):
    """Only the file producer is simulated; parsers/rules/workers remain real."""
    folder = Path(output) / "synthetic_films"
    folder.mkdir()
    for name, function in (("top.gtl", "Copper,L1,Top"), ("bottom.gbl", "Copper,L2,Bot"),
                           ("mask.gts", "Soldermask,Top"), ("mask.gbs", "Soldermask,Bot")):
        (folder / name).write_text("%FSLAX46Y46*%\n%MOMM*%\n" + f"%TF.FileFunction,{function}*%\n"
            "%ADD10C,0.6*%\nD10*\nX5000000Y5000000D03*\nX5500000Y5000000D03*\nM02*\n", encoding="ascii")
    return dict(directory=str(folder), files=[str(p) for p in folder.iterdir()],
                warnings=False, log="Synthetic Artwork export, no real CAD executed")


def simulated_nc(command, work, timeout, environment=None):
    if Path(command[-1]).read_bytes() != b"SYNTHETIC AUTO BRD ACCEPTANCE ONLY":
        raise ValueError("Acceptance may only process its synthetic BRD")
    if Path(command[0]).name == "nctape.exe":
        (work / "drill-1-2.drl").write_text("M48\nMETRIC\nT02C.3\n"
            ";T02 Holesize 1. = 0.300000 Tolerance = +0/-0 PLATED MM Quantity = 1\n"
            "%\nG90\nT02\nX00500000Y00500000\nM30\n", encoding="ascii")
        (work / "ncdrill.log").write_text("FORMAT 3.5\nOUTPUT-UNITS METRIC\nENHANCED_EXCELLON YES\n"
                                          "MACHINE-OFFSET x:0.00000 y:0.00000\n", encoding="ascii")
    return 0, "Synthetic native NC, no real process executed"


def simulated_extracta(board, output, *args):
    from src.brd_input import content_sha256
    folder = Path(output) / "synthetic_extracta"
    folder.mkdir(parents=True, exist_ok=True)
    return dict(status="unavailable", directory=str(folder), source_brd_sha256=content_sha256(board),
        components=[], updates={}, stackup=[], warnings=["Synthetic extracta unavailable; do not infer objects"])
