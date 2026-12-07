"""Dump the Sihui rigid/flex capability workbooks to UTF-8 text for auditing."""
import openpyxl
from pathlib import Path

files = [
    r"D:\Evan\总结知识\制程能力\邮件问四会\硬板-关于四会制程能力初步评估-02-10.xlsx",
    r"D:\Evan\总结知识\制程能力\邮件问四会\软板-关于四会制程能力初步评估-02-10.xlsx",
]
out = Path("output/sihui/excel_dump.txt")
out.parent.mkdir(parents=True, exist_ok=True)
lines = []
for f in files:
    lines.append("=" * 30 + " " + f)
    wb = openpyxl.load_workbook(f, data_only=True)
    for ws in wb.worksheets:
        lines.append(f"--- SHEET: {ws.title} ({ws.max_row}x{ws.max_column}) merged={[str(r) for r in ws.merged_cells.ranges]}")
        for row in ws.iter_rows():
            cells = [(c.coordinate, str(c.value).replace("\n", "\\n")) for c in row if c.value is not None]
            if cells:
                lines.append(" | ".join(f"{k}={v}" for k, v in cells))
out.write_text("\n".join(lines), encoding="utf-8")
print("written", out, len(lines), "lines")
