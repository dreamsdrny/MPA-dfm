"""Packaged acceptance for report sheet selection and Rigid CX stackup import.

Uses a synthetic Rigid CX document written to a temporary folder. It never
touches a customer board or the reference Stack-up installation.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory


def _rigid_cx_document():
    return {
        "config": {"layers": 2, "core_count": 0, "symmetric": True, "family1": "S1170G",
                   "target_mm": 0.2, "measure": "SM-SM", "ink": "阻焊", "sm_um": 18,
                   "coppers": [{"layer": "L1", "customer_um": 35, "residual": 80},
                               {"layer": "L2", "customer_um": 35, "residual": 80}]},
        "catalogue": {"S1170G": [{"type": "PP", "code": "1037", "rc": 65, "nominal_mm": 0.1,
                                  "database_ply": 1}]},
    }


def check_packaged_report_sheets(output):
    """Build synthetic workbooks and assert sheet selection + stackup pages."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    from openpyxl import load_workbook

    from src.adapters.pcb_report import build_dfm_workbook
    from src.application.pcb_inputs import import_stackup
    from src.dfm_engine import analyze_design

    with TemporaryDirectory(prefix="evan-report-sheets-") as temp:
        folder = Path(temp)
        source = folder / "rigid_cx.json"
        source.write_text(json.dumps(_rigid_cx_document(), ensure_ascii=False), encoding="utf-8")
        imported = import_stackup(str(source), "2", "")
        result = analyze_design(dict(layer_count=imported["count"], stackup=imported["rows"],
                                     material_stackup=imported["material_stackup"],
                                     board_thickness=imported["board_thickness_mm"]), board_type="rigid")
        full = folder / "full.xlsx"
        selected = folder / "selected.xlsx"
        build_dfm_workbook(result).save(full)
        build_dfm_workbook(result, {"report_sheets": ["问题坐标"]}).save(selected)

        def read(path):
            wb = load_workbook(path)
            data = {"sheets": wb.sheetnames}
            if "叠构图" in wb.sheetnames:
                data["stackup_rows"] = [list(row) for row in wb["叠构图"].iter_rows(
                    min_row=1, max_row=6, values_only=True)]
            if "Main" in wb.sheetnames:
                data["main_links"] = sum(1 for row in wb["Main"].iter_rows() for cell in row
                                         if cell.hyperlink)
            wb.close()
            return data

        full_data, selected_data = read(full), read(selected)

    checks = {
        "rigid_cx_layers": imported["count"] == 2,
        "rigid_cx_source": str(imported.get("source_note") or "").startswith("Rigid CX"),
        "stackup_sheets_present": all(name in full_data["sheets"] for name in ("叠构剖面", "叠构图")),
        "stackup_has_explicit_copper": any("35" in str(cell) for row in full_data.get("stackup_rows", [])
                                          for cell in row),
        "main_directory_complete": full_data.get("main_links", 0) == len(full_data["sheets"]) - 1,
        "selected_removes_main": "Main" not in selected_data["sheets"],
        "selected_removes_stackup": not any(name in selected_data["sheets"]
                                            for name in ("叠构剖面", "叠构图")),
        "selected_keeps_core": all(name in selected_data["sheets"]
                                   for name in ("问题坐标", "Issue summary")),
    }
    return {"synthetic_data": True, "customer_board_tested": False,
            "rigid_cx": {"count": imported["count"], "board_type": imported["board_type"],
                         "warnings": imported.get("warnings") or []},
            "full_sheets": full_data["sheets"], "selected_sheets": selected_data["sheets"],
            "checks": checks, "valid": all(checks.values())}
