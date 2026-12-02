# Outcome: Flux analysis, Excel output (Plan Phase 1). Map: FP-01, FR-02.
"""Write the flux analysis to Excel: P&L Flux (every line, live variance formulas, flags and drafted
commentary), Account Detail (every account) and Drivers (the GL evidence behind the commentary).
write_flux_sheet also adds the P&L Flux tab to another workbook, such as the consolidated pack."""
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

FONT = "Arial"
MONEY = '#,##0;(#,##0);"-"'
PCT = '0.0%;(0.0%);"-"'
FILL = PatternFill("solid", fgColor="1F3864")
FLAG = PatternFill("solid", fgColor="FFF2CC")
TOP = Border(top=Side(style="thin"))
HEADS = ["Line id", "Line", "Actual", "Prior month", "Var", "Var %", "Prior year", "Var", "Var %",
         "Budget", "Var", "Var %", "YTD actual", "YTD budget", "Var", "Flagged vs", "Draft commentary"]


def _f(**kw):
    return Font(name=FONT, size=kw.pop("size", 10), **kw)


def _num(v):
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else round(float(v), 2)


def _var_block(ws, r, actual_col, comp_col, var_col, pct_col):
    ws[f"{var_col}{r}"] = f"=IF({comp_col}{r}=\"\",\"\",{actual_col}{r}-{comp_col}{r})"
    ws[f"{pct_col}{r}"] = f'=IF(OR({comp_col}{r}="",{comp_col}{r}=0),"-",{var_col}{r}/ABS({comp_col}{r}))'


def write_flux_sheet(wb, flux: dict, owner: str, title: str = "P&L Flux", index: int | None = None):
    L, names = flux["lines"], flux["names"]
    month = pd.Timestamp(flux["period"] + "-01").strftime("%b %Y")
    ws = wb.create_sheet(title, index)
    ws["A1"] = f"{owner} - P&L flux analysis, {month}"
    ws["A1"].font = _f(bold=True, size=14)
    ws["A2"] = (f"Each line vs prior month ({names['pm']}), prior year ({names['py']}) and budget. Var = actual - "
                "comparison. Flagged lines (shaded) pass the thresholds in settings.yaml; their commentary is a "
                "first draft from the GL, to review and edit.")
    ws["A2"].font = _f(italic=True, color="666666")
    for c, h in enumerate(HEADS, start=1):
        cell = ws.cell(4, c, h)
        cell.font = _f(bold=True, color="FFFFFF")
        cell.fill = FILL
        cell.alignment = Alignment(horizontal="left" if c in (1, 2, 17) else "center", wrap_text=True)
    for i, (lid, row) in enumerate(L.iterrows()):
        r = 5 + i
        bold = row["kind"] == "subtotal"
        values = {1: lid, 2: row["label"], 3: _num(row["actual"]), 4: _num(row["pm"]), 7: _num(row["py"]),
                  10: _num(row["bud"]), 13: _num(row["ytd_actual"]), 14: _num(row["ytd_bud"]),
                  16: row["flags"] or None, 17: row["commentary"] or None}
        for c, v in values.items():
            ws.cell(r, c, v)
        _var_block(ws, r, "C", "D", "E", "F")
        _var_block(ws, r, "C", "G", "H", "I")
        _var_block(ws, r, "C", "J", "K", "L")
        ws[f"O{r}"] = f'=IF(N{r}="","",M{r}-N{r})'
        for c in range(1, 18):
            cell = ws.cell(r, c)
            cell.font = _f(bold=bold, color="999999" if c == 1 else None, size=8 if c == 1 else 10)
            cell.number_format = PCT if c in (6, 9, 12) else MONEY
            cell.alignment = Alignment(wrap_text=c == 17, vertical="top")
            if row["flags"]:
                cell.fill = FLAG
            if bold and 2 <= c <= 15:
                cell.border = TOP
    for col, width in zip("ABCDEFGHIJKLMNOPQ", (12, 28, 12, 12, 11, 8, 12, 11, 8, 12, 11, 8, 13, 13, 11, 20, 90)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "C5"
    return ws


def write_flux_workbook(flux: dict, client: str, target) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    write_flux_sheet(wb, flux, client)

    wa = wb.create_sheet("Account Detail")
    wa["A1"] = f"{client} - Flux by GL account"
    wa["A1"].font = _f(bold=True, size=14)
    heads = ["GL account", "Account name", "P&L line", "Actual", "Prior month", "Var", "Prior year", "Var",
             "Budget", "Var"]
    for c, h in enumerate(heads, start=1):
        cell = wa.cell(3, c, h)
        cell.font = _f(bold=True, color="FFFFFF")
        cell.fill = FILL
    acc = flux["accounts"].sort_values(["pnl_line", "gl_account"])
    for i, row in enumerate(acc.itertuples(index=False), start=4):
        for c, v in ((1, row.gl_account), (2, row.account_name), (3, row.pnl_line), (4, _num(row.actual)),
                     (5, _num(row.pm)), (7, _num(row.py)), (9, _num(row.bud))):
            wa.cell(i, c, v).font = _f()
        wa[f"F{i}"] = f"=D{i}-E{i}"
        wa[f"H{i}"] = f"=D{i}-G{i}"
        wa[f"J{i}"] = f'=IF(I{i}="","",D{i}-I{i})'
        for c in range(4, 11):
            wa.cell(i, c).number_format = MONEY
    for col, width in zip("ABCDEFGHIJ", (11, 28, 14, 12, 12, 11, 12, 11, 12, 11)):
        wa.column_dimensions[col].width = width
    wa.freeze_panes = "D4"

    wd = wb.create_sheet("Drivers")
    wd["A1"] = f"{client} - GL evidence behind the commentary"
    wd["A1"].font = _f(bold=True, size=14)
    d = flux["drivers"]
    if len(d):
        cols = ["line", "account", "supplier", "this month", "compared with", "basis", "new", "vouchers"]
        for c, h in enumerate(cols, start=1):
            cell = wd.cell(3, c, h.capitalize())
            cell.font = _f(bold=True, color="FFFFFF")
            cell.fill = FILL
        for i, row in enumerate(d[cols].itertuples(index=False), start=4):
            for c, v in enumerate(row, start=1):
                wd.cell(i, c, "Yes" if v is True else ("" if v is False else v)).font = _f()
            wd.cell(i, 4).number_format = wd.cell(i, 5).number_format = MONEY
        for col, width in zip("ABCDEFGH", (26, 26, 30, 13, 14, 20, 12, 22)):
            wd.column_dimensions[col].width = width
    else:
        wd["A3"] = "No lines passed the thresholds this month."
    wb.save(target)
