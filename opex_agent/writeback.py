# Outcome: Opex Variance Agent: writes approved commentary into a pack (Plan Phase 1: Opex packs). Map: FP-01, FP-02.
"""Write approved commentary into the Summary tab's Commentary column and return a new .xlsx."""
from __future__ import annotations

import io

from openpyxl import load_workbook
from openpyxl.styles import Alignment


def write_commentary(pack_bytes: bytes, commentary: dict[str, str]) -> bytes:
    wb = load_workbook(io.BytesIO(pack_bytes))  # keeps the pack's formulas and formatting
    ws = wb["Summary"]
    col = None
    for row in ws.iter_rows(min_row=1, max_row=10):
        for c in row:
            if str(c.value).strip().lower() == "commentary":
                col = c.column
    if col is None:
        raise ValueError("No 'Commentary' column found on the Summary tab.")
    written = 0
    for r in range(1, ws.max_row + 1):
        label = str(ws.cell(r, 1).value or "").strip()
        if label in commentary and commentary[label].strip():
            cell = ws.cell(r, col, commentary[label].strip())
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            written += 1
    if written:
        ws.column_dimensions[ws.cell(1, col).column_letter].width = max(
            ws.column_dimensions[ws.cell(1, col).column_letter].width or 0, 70)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
