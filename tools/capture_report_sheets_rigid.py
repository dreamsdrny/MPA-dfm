"""Capture report-sheet selection and Rigid CX stackup workbook evidence.

The workbook is synthetic/reference data, not a customer board acceptance.
"""
import hashlib
import json
import sys
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "output" / "report_sheets_rigid_20261130"
DEMO = Path(r"D:\Evan\Stack-up\PCB\release\examples\PCB-Unified-Demo.json")
PRIOR_EXE = ROOT / "delivery" / "MPA-DFM.0.0.2_BRD_Pipeline_20261130" / "MPA-DFM.0.0.2.exe"


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    from src.adapters.pcb_report import build_dfm_workbook
    from src.application.pcb_inputs import import_stackup
    from src.dfm_engine import analyze_design

    OUT.mkdir(parents=True, exist_ok=True)
    imported = import_stackup(str(DEMO), "10", "")
    result = analyze_design(dict(layer_count=imported["count"], stackup=imported["rows"],
                                 material_stackup=imported["material_stackup"],
                                 board_thickness=imported["board_thickness_mm"]), board_type="rigid")

    full_path = OUT / "rigid_cx_full.xlsx"
    selected_path = OUT / "rigid_cx_selected.xlsx"
    build_dfm_workbook(result).save(full_path)
    build_dfm_workbook(result, {"report_sheets": ["问题坐标"]}).save(selected_path)

    readback = {}
    for name, path in (("full", full_path), ("selected", selected_path)):
        wb = openpyxl.load_workbook(path)
        readback[name] = {
            "path": str(path),
            "sha256": sha256(path),
            "sheets": wb.sheetnames,
            "stackup_rows": [list(row) for row in wb["叠构图"].iter_rows(
                min_row=1, max_row=6, values_only=True)] if "叠构图" in wb.sheetnames else [],
            "main_links": sum(1 for row in wb["Main"].iter_rows() for cell in row
                              if cell.hyperlink) if "Main" in wb.sheetnames else 0,
        }
        wb.close()

    payload = {
        "note": "合成/参考 Stack-up 示例，不是客户板验收。",
        "source": str(DEMO),
        "source_sha256": sha256(DEMO),
        "imported": {"count": imported["count"], "board_type": imported["board_type"],
                     "board_thickness_mm": imported["board_thickness_mm"],
                     "warnings": imported["warnings"]},
        "readback": readback,
        "checks": {
            "full_has_both_stackup_sheets": all(name in readback["full"]["sheets"] for name in ("叠构剖面", "叠构图")),
            "selected_removes_main": "Main" not in readback["selected"]["sheets"],
            "selected_removes_stackup": not any(name in readback["selected"]["sheets"]
                                                for name in ("叠构剖面", "叠构图")),
            "selected_keeps_core": all(name in readback["selected"]["sheets"]
                                       for name in ("问题坐标", "Issue summary")),
        },
        "prior_exe": {"path": str(PRIOR_EXE), "sha256": sha256(PRIOR_EXE)} if PRIOR_EXE.is_file() else None,
    }
    (OUT / "acceptance.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["checks"], ensure_ascii=False))
    print(OUT)


if __name__ == "__main__":
    main()
