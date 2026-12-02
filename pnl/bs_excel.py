# Outcome: Balance sheet and cash flow, Excel output with live formulas (Plan Phase 1). Map: FR-01, FR-03, CT-01.
"""Write the monthly balance sheet and indirect cash flow as one Excel workbook, every figure a formula.

Tabs:
  Balance Sheet  opening balance, then each month end; balances add up the BS Activity tab
  Cash Flow      indirect method: net income, non-cash items, then each line's monthly GL activity;
                 ends with a tie to balance sheet cash
  Checks         assets = liabilities + equity, and cash flow ties, every month
  BS Activity    opening balances and monthly GL activity by account, plus net P&L activity
"""
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from pnl.excel import _to_excel

FONT = "Arial"
MONEY = '#,##0;(#,##0);"-"'
FILL = PatternFill("solid", fgColor="1F3864")
TOP = Border(top=Side(style="thin"))
DOUBLE = Border(top=Side(style="thin"), bottom=Side(style="double"))
GREEN = "008000"
PNL = "(P&L)"


def _f(**kw):
    return Font(name=FONT, size=kw.pop("size", 10), **kw)


def _header_row(ws, row, values):
    for c, v in enumerate(values, start=1):
        cell = ws.cell(row, c, v)
        cell.font = _f(bold=True, color="FFFFFF")
        cell.fill = FILL
        cell.alignment = Alignment(horizontal="left" if c <= 2 else "center")


def write_bs_workbook(gl: pd.DataFrame, result: dict, bs: dict, as_of: str, client: str, target) -> None:
    lines_df, balances, line_of = result["lines"], result["balances"], result["line_of_account"]
    periods = [c for c in lines_df.columns if c not in ("label", "opening")]
    wb = Workbook()

    # ------------------------------------------------------------ BS Activity (the data)
    wa = wb.active
    wa.title = "BS Activity"
    _header_row(wa, 1, ["Line", "GL account", "Account name", "Date", "Amount (debit +)"])
    names = gl.drop_duplicates("gl_account").set_index("gl_account")["account_name"].to_dict()
    rows = []
    opening = balances["opening"]
    as_of_date = pd.Timestamp(as_of)
    for acct, amount in opening.items():
        if abs(amount) >= 0.005:
            rows.append((line_of.get(acct) or "(not mapped)", acct, names.get(acct, ""), as_of_date, float(amount)))
    acts = balances[periods].diff(axis=1)
    acts[periods[0]] = balances[periods[0]] - balances["opening"]
    for acct in balances.index:
        for p in periods:
            v = round(float(acts.loc[acct, p]), 2)
            if abs(v) >= 0.005:
                rows.append((line_of.get(acct) or "(not mapped)", acct, names.get(acct, ""),
                             pd.Timestamp(p + "-01"), v))
    pnl = gl[gl["in_pnl"]].groupby("period")["amount"].sum()
    for p in periods:
        rows.append((PNL, "", "Net P&L activity (expenses +, revenue -)", pd.Timestamp(p + "-01"),
                     round(float(pnl.get(p, 0.0)), 2)))
    for r, row in enumerate(rows, start=2):
        for c, v in enumerate(row, start=1):
            cell = wa.cell(r, c, v.to_pydatetime() if isinstance(v, pd.Timestamp) else v)
            cell.font = _f(color="0000FF" if c == 5 else None)
        wa.cell(r, 4).number_format = "mm/dd/yyyy"
        wa.cell(r, 5).number_format = '#,##0.00;(#,##0.00);"-"'
    last = len(rows) + 1
    for col, width in zip("ABCDE", (20, 11, 40, 12, 16)):
        wa.column_dimensions[col].width = width
    wa.freeze_panes = "A2"
    LINE, DATE, AMT = (f"'BS Activity'!${c}$2:${c}${last}" for c in "ADE")

    # ------------------------------------------------------------ Balance Sheet
    ws = wb.create_sheet("Balance Sheet", 0)
    ws["A1"] = client
    ws["A1"].font = _f(bold=True, size=14)
    ws["A2"] = f"{bs.get('name', 'Balance Sheet')}, month end, in dollars"
    ws["A3"] = ("Every figure is a formula: each line adds up its accounts' opening balance and activity on the "
                "BS Activity tab up to the month end. Earnings come from net P&L activity.")
    ws["A3"].font = _f(italic=True, color="666666")
    HEAD = 5
    cols = {"opening": "C"} | {p: get_column_letter(4 + i) for i, p in enumerate(periods)}
    _header_row(ws, HEAD, ["Line id", "Line", as_of_date.to_pydatetime()]
                + [pd.Timestamp(p + "-01").to_pydatetime() for p in periods])
    ws.cell(HEAD, 3).number_format = "mm/dd/yyyy"
    for p in periods:
        ws[f"{cols[p]}{HEAD}"].number_format = "mmm-yy"
    rows_of = {line["id"]: HEAD + 1 + i for i, line in enumerate(bs["lines"])}
    for line in bs["lines"]:
        r, lid = rows_of[line["id"]], line["id"]
        bold = "formula" in line
        ws.cell(r, 1, lid).font = _f(color="999999", size=8)
        ws.cell(r, 2, line.get("label", lid)).font = _f(bold=bold)
        for key, col in cols.items():
            end = f"{col}${HEAD}" if key == "opening" else f"EOMONTH({col}${HEAD},0)"
            year_start = f"DATE(YEAR({col}${HEAD}),1,1)"
            sign = "-" if line.get("sign", 1) == -1 else ""
            if "accounts" in line:
                f = f'{sign}SUMIFS({AMT},{LINE},$A{r},{DATE},"<="&{end})'
                if line.get("add") == "prior_year_earnings" and key != "opening":
                    f += f'-SUMIFS({AMT},{LINE},"{PNL}",{DATE},"<"&{year_start})'
                cell = ws.cell(r, int(ws[f"{col}1"].column), "=" + f)
                cell.font = _f(color=GREEN)
            elif line.get("special") == "current_year_earnings":
                f = "0" if key == "opening" else (
                    f'-SUMIFS({AMT},{LINE},"{PNL}",{DATE},">="&{year_start},{DATE},"<="&{end})')
                cell = ws.cell(r, int(ws[f"{col}1"].column), "=" + f)
                cell.font = _f(color=GREEN)
            else:
                cell = ws.cell(r, int(ws[f"{col}1"].column), "=" + _to_excel(line["formula"], rows_of, col))
                cell.font = _f(bold=True)
            cell.number_format = MONEY
        if bold:
            for c in range(2, 4 + len(periods)):
                ws.cell(r, c).border = DOUBLE if lid in bs["balance_check"] else TOP
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 32
    for col in cols.values():
        ws.column_dimensions[col].width = 12
    ws.freeze_panes = f"C{HEAD + 1}"

    # ------------------------------------------------------------ Cash Flow
    wc = wb.create_sheet("Cash Flow", 1)
    wc["A1"] = client
    wc["A1"].font = _f(bold=True, size=14)
    wc["A2"] = "Cash flow statement (indirect method), monthly, in dollars"
    wc["A3"] = ("Net income comes from P&L activity; every other line is the month's GL activity on a balance "
                "sheet line (BS Activity tab), with its sign flipped. The last rows tie the result to balance sheet cash.")
    wc["A3"].font = _f(italic=True, color="666666")
    _header_row(wc, HEAD, ["", "Line", ""] + [pd.Timestamp(p + "-01").to_pydatetime() for p in periods])
    for p in periods:
        wc[f"{cols[p]}{HEAD}"].number_format = "mmm-yy"
    month_cols = [cols[p] for p in periods]
    prev = {cols[p]: (cols[periods[i - 1]] if i else "C") for i, p in enumerate(periods)}
    by_kind = {k: [l for l in bs["lines"] if l.get("cash_flow") == k] for k in ("operating", "investing", "financing")}
    noncash = [l for l in bs["lines"] if l.get("cash_flow") == "noncash"]
    r = HEAD + 1
    subtotal_rows = []

    def change(line, col):
        """Cash effect of a line in a month = minus that month's GL activity on its accounts (debit +).
        Using activity, not the change in the displayed balance, keeps the year-end move of earnings
        into retained earnings out of the cash flow."""
        return f'-SUMIFS({AMT},{LINE},"{line["id"]}",{DATE},{col}${HEAD})'

    for kind, title in (("operating", "Operating activities"), ("investing", "Investing activities"),
                        ("financing", "Financing activities")):
        wc.cell(r, 2, title).font = _f(bold=True)
        r += 1
        first = r
        if kind == "operating":
            wc.cell(r, 2, "Net income").font = _f()
            for col in month_cols:
                wc[f"{col}{r}"] = f'=-SUMIFS({AMT},{LINE},"{PNL}",{DATE},{col}${HEAD})'
                wc[f"{col}{r}"].font = _f(color=GREEN)
            r += 1
            if noncash:
                wc.cell(r, 2, "Depreciation & amortization (non-cash)").font = _f()
                for col in month_cols:
                    wc[f"{col}{r}"] = "=" + "+".join(change(l, col) for l in noncash)
                    wc[f"{col}{r}"].font = _f(color=GREEN)
                r += 1
        for line in by_kind[kind]:
            label = line.get("cf_label") or f"Change in {line.get('label', line['id']).lower()}"
            wc.cell(r, 2, label).font = _f()
            for col in month_cols:
                wc[f"{col}{r}"] = "=" + change(line, col)
                wc[f"{col}{r}"].font = _f(color=GREEN)
            r += 1
        wc.cell(r, 2, f"Net cash from {kind} activities").font = _f(bold=True)
        for col in month_cols:
            wc[f"{col}{r}"] = f"=SUM({col}{first}:{col}{r - 1})" if r > first else "=0"
            wc[f"{col}{r}"].font = _f(bold=True)
            wc[f"{col}{r}"].border = TOP
        subtotal_rows.append(r)
        r += 2
    net_row, begin_row, end_row, tie_row = r, r + 1, r + 2, r + 4
    cash_rows = [rows_of[l["id"]] for l in bs["lines"] if l.get("cash_flow") == "cash"]
    labels = ["Net change in cash", "Cash at beginning of month", "Cash at end of month"]
    for i, label in enumerate(labels):
        wc.cell(r + i, 2, label).font = _f(bold=True)
    wc.cell(tie_row, 2, "Ties to balance sheet cash?").font = _f(bold=True)
    for col in month_cols:
        wc[f"{col}{net_row}"] = "=" + "+".join(f"{col}{s}" for s in subtotal_rows)
        wc[f"{col}{begin_row}"] = "=" + "+".join(f"'Balance Sheet'!{prev[col]}{c}" for c in cash_rows)
        wc[f"{col}{end_row}"] = f"={col}{begin_row}+{col}{net_row}"
        bs_cash = "+".join(f"'Balance Sheet'!{col}{c}" for c in cash_rows)
        wc[f"{col}{tie_row}"] = f'=IF(ABS({col}{end_row}-({bs_cash}))<0.005,"Yes","NO")'
        for rr in (net_row, begin_row, end_row):
            wc[f"{col}{rr}"].font = _f(bold=True)
        wc[f"{col}{end_row}"].border = DOUBLE
        wc[f"{col}{tie_row}"].alignment = Alignment(horizontal="center")
    for row in wc.iter_rows(min_row=HEAD + 1, max_row=end_row, min_col=4):
        for cell in row:
            cell.number_format = MONEY
    wc.column_dimensions["A"].width = 2
    wc.column_dimensions["B"].width = 40
    wc.column_dimensions["C"].width = 2
    for col in month_cols:
        wc.column_dimensions[col].width = 12
    wc.freeze_panes = f"D{HEAD + 1}"

    # ------------------------------------------------------------ Checks
    wk = wb.create_sheet("Checks", 2)
    wk["A1"] = "Does it all agree?"
    wk["A1"].font = _f(bold=True, size=14)
    a, b = bs["balance_check"]
    wk["A3"] = "Balances every month?"
    wk["A4"] = "Cash flow ties every month?"
    _header_row(wk, 6, ["Month", "Total assets", "Total liabilities & equity", "Balances?", "Cash flow ties?"])
    for i, p in enumerate(periods):
        rr, col = 7 + i, cols[p]
        wk.cell(rr, 1, pd.Timestamp(p + "-01").to_pydatetime()).number_format = "mmm-yy"
        wk.cell(rr, 2, f"='Balance Sheet'!{col}{rows_of[a]}").font = _f(color=GREEN)
        wk.cell(rr, 3, f"='Balance Sheet'!{col}{rows_of[b]}").font = _f(color=GREEN)
        wk.cell(rr, 4, f'=IF(ABS(B{rr}-C{rr})<0.005,"Yes","NO")')
        wk.cell(rr, 5, f"='Cash Flow'!{col}{tie_row}").font = _f(color=GREEN)
        for c in (2, 3):
            wk.cell(rr, c).number_format = MONEY
    last_rr = 6 + len(periods)
    wk["B3"] = f'=IF(COUNTIF(D7:D{last_rr},"NO")=0,"Yes","NO")'
    wk["B4"] = f'=IF(COUNTIF(E7:E{last_rr},"NO")=0,"Yes","NO")'
    for cell in ("A3", "A4", "B3", "B4"):
        wk[cell].font = _f(bold=True)
    for col, width in zip("ABCDE", (28, 16, 24, 11, 15)):
        wk.column_dimensions[col].width = width

    wb.save(target)
