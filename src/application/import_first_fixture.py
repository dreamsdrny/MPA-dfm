"""Small, explicit synthetic BRD/BOM and network data for release acceptance."""
from pathlib import Path
import zipfile


def create_import_fixture(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    board = folder / "SYNTHETIC_IMPORT_ONLY.brd"
    with zipfile.ZipFile(board, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Header.xml", '<root physical="1"/>')
        archive.writestr("objects/SubClass.xml", '<root><o N="Etch/TOP"/><o N="Etch/BOTTOM"/></root>')
        archive.writestr("objects/Net.xml", '<root><o N="SYNTHETIC_GND"/><o N="SYNTHETIC_CLK"/></root>')
        archive.writestr("objects/PhysicalCSet.xml", '<root><o N="DEFAULT"><a N="MIN_LINE_WIDTH"><v V="0.12"/></a></o></root>')
    bom = folder / "synthetic_bom.csv"
    bom.write_text("refdes,part_number,footprint,side,dnp\nR1,A,CHIP,TOP,false\n", encoding="utf-8")
    return board, bom


def network_view_fixture():
    from src.adapters.net_inventory import inventory
    names = ["SYNTHETIC_GND", "SYNTHETIC_CLK_P", "SYNTHETIC_CLK_N"]
    items = []
    for index, name in enumerate(names):
        points = [[2, 3+index*3], [16, 3+index*3], [22, 17+index*3], [58, 17+index*3], [72, 30+index*3]]
        for a, b in zip(points, points[1:]):
            from math import dist
            items.append(dict(kind="TRACE", net=name, layer="ETCH/TOP", x1_mm=a[0], y1_mm=a[1],
                              x2_mm=b[0], y2_mm=b[1], length_mm=dist(a, b), width_mm=.12))
        for i in range(45):
            items.append(dict(kind="PIN", net=name, x_mm=3+i*1.5, y_mm=6+index*9, w_mm=.5, h_mm=.7,
                              refdes=f"TEST_R{i}", pin="1", layer="ETCH/TOP"))
        items.append(dict(kind="VIA", net=name, x_mm=22, y_mm=17+index*3, layer="ETCH/L02_GND"))
    board = dict(ok=True, width_mm=80, height_mm=45, outline=[[[0, 0], [80, 0], [80, 45], [0, 45], [0, 0]]])
    return inventory(names, items, "合成验收数据 · 非客户板", ["仅用于界面验收；不参与客户板判定"], board)
