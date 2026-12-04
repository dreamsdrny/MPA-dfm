"""Complete, opt-in BOM ledger shared by review/delivery report layouts."""
import json


def append_bom_associations(wb, pcb=None, smt=None):
    analyses = (pcb or {}).get("source_bom_analyses") or [
        a for a in ((pcb or {}).get("bom_analysis"), (pcb or {}).get("manufacturing_bom_analysis"),
                    (smt or {}).get("bom_analysis")) if a]
    if not analyses:
        return
    ws = wb.create_sheet("BOM分层关联")
    ws.append(["核对来源", "位号", "原始行", "BOM料号", "BOM MPN", "CAD封装", "面别", "关联状态",
               "X mm", "Y mm", "定位状态", "分层验证", "明确问题", "尚未验证/范围", "物料关联", "器件实例", "物理模型"])
    for analysis in analyses:
        for row in analysis.get("rows", []):
            values = [analysis.get("input_source") or analysis.get("comparison_source") or analysis.get("input_brd"),
                      row.get("refdes"), row.get("source_row"), row.get("part_number"), row.get("manufacturer_part_number"),
                      row.get("footprint"), row.get("side"), row.get("status"), row.get("x_mm"), row.get("y_mm"),
                      row.get("location_status"), row.get("verification"), row.get("issues"),
                      row.get("note") or row.get("verification_notes"), row.get("material"), row.get("instance"), row.get("physical_model")]
            ws.append([json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (dict, list)) else v for v in values])
    # Untrusted customer strings are text, including values beginning with '='.
    for cells in ws:
        for cell in cells:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions
    ws._preserve_records = True
    from openpyxl.utils import get_column_letter
    for i in range(1, 18):
        ws.column_dimensions[get_column_letter(i)].width = 24 if i < 12 else 65
