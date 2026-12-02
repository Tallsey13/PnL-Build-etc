# Outcome: P&L Builder, Excel output with live formulas (Plan Phase 1). Map: FR-01, FR-02, FR-04.
"""Write the monthly P&L as an Excel workbook in which every figure is a formula.

Tabs:
  P&L             one row per line, one column per month, plus a total per year
  GL Activity     the GL's P&L activity by account and month: what the P&L sums
  vs Prior Year   Month, QTD and YTD to a chosen month against the same months a year earlier, with variances
  vs Budget       the same against budget (when a budget is chosen), with variances
  Budget          the budget by P&L line, account and month: what the vs Budget tab sums
  Tie-out         the bottom line against total GL P&L activity, every month
  Account Mapping which P&L line each GL account feeds

Python builds the workbook; Excel does the arithmetic, so any number can be traced.
"""
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from pnl.builder import tokens

FONT = "Arial"
MONEY = '#,##0;(#,##0);"-"'
PCT = '0.0%;(0.0%);"-"'
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
SUBTOTAL_BORDER = Border(top=Side(style="thin"))
GREEN = "008000"            # a link to another tab
BLUE = "0000FF"             # data typed in, not calculated


def _font(**kw) -> Font:
    return Font(name=FONT, size=kw.pop("size", 10), **kw)


def _header(ws, row: int, values: list, first_col: int = 1) -> None:
    for i, v in enumerate(values):
        c = ws.cell(row, first_col + i, v)
        c.font = _font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center" if i else "left", vertical="center", wrap_text=True)


def _to_excel(formula: str, rows: dict, col: str) -> str:
    """"revenue - cogs" in column C -> "C6-C7", using each line id's row."""
    return "".join(f"{col}{rows[t]}" if t in rows else t for t in tokens(formula))


def write_pnl_workbook(gl: pd.DataFrame, structure: dict, report: pd.DataFrame, client: str, target,
                       end: str | None = None, budget: pd.DataFrame | None = None, prior_year: bool = True,
                       spans: list[str] | None = None) -> None:
    """gl must have in_pnl and pnl_line (from assign_lines). target is a path or a BytesIO buffer.
    end (e.g. "2026-11") adds the Month / QTD / YTD comparison tabs: vs Prior Year (if prior_year) and,
    when a standard budget is given, vs Budget."""
    wb = Workbook()

    # ------------------------------------------------------------ GL Activity (the data)
    act = (gl[gl["in_pnl"]]
           .groupby(["pnl_line", "gl_account", "account_name", "period"], dropna=False)["amount"].sum()
           .round(2).reset_index())
    act["period"] = pd.to_datetime(act["period"] + "-01")
    ws_a = wb.active
    ws_a.title = "GL Activity"
    _header(ws_a, 1, ["P&L line", "GL account", "Account name", "Period", "Amount (GL sign)"])
    for r, row in enumerate(act.itertuples(index=False), start=2):
        line = row.pnl_line if isinstance(row.pnl_line, str) else "(not mapped)"
        values = [line, row.gl_account, row.account_name, row.period.to_pydatetime(), float(row.amount)]
        for c, v in enumerate(values, start=1):
            cell = ws_a.cell(r, c, v)
            cell.font = _font(color=BLUE if c == 5 else None)
        ws_a.cell(r, 4).number_format = "mmm-yy"
        ws_a.cell(r, 5).number_format = '#,##0.00;(#,##0.00);"-"'
    last = len(act) + 1
    note = ws_a.cell(last + 2, 1, "Amounts are as posted in the GL: expenses positive, revenue negative. "
                                   "The P&L flips revenue with each line's sign.")
    note.font = _font(italic=True, color="666666")
    for col, width in zip("ABCDE", (16, 12, 30, 10, 16)):
        ws_a.column_dimensions[col].width = width
    ws_a.freeze_panes = "A2"
    LINE = f"'GL Activity'!$A$2:$A${last}"
    PERIOD = f"'GL Activity'!$D$2:$D${last}"
    AMOUNT = f"'GL Activity'!$E$2:$E${last}"

    # ------------------------------------------------------------ P&L
    ws = wb.create_sheet("P&L", 0)
    periods = sorted(gl.loc[gl["in_pnl"], "period"].unique())
    years = sorted({p[:4] for p in periods})
    ws["A1"] = client
    ws["A1"].font = _font(bold=True, size=14)
    ws["A2"] = f"{structure.get('name', 'P&L')}, monthly, in dollars"
    ws["A2"].font = _font(size=11)
    ws["A3"] = ("Every figure is a formula: account lines add up the GL Activity tab, subtotals add the "
                "lines above them. The Tie-out tab checks the bottom line against the GL.")
    ws["A3"].font = _font(italic=True, color="666666")

    HEAD = 5
    month_cols = {p: get_column_letter(3 + i) for i, p in enumerate(periods)}
    year_cols = {}
    for j, y in enumerate(years):
        year_cols[y] = get_column_letter(3 + len(periods) + j)
    complete = {y: sum(p.startswith(y) for p in periods) == 12 for y in years}
    _header(ws, HEAD, ["Line id", "Line"]
            + [pd.Timestamp(p + "-01").to_pydatetime() for p in periods]
            + [y if complete[y] else f"{y} YTD" for y in years])
    for p, col in month_cols.items():
        ws[f"{col}{HEAD}"].number_format = "mmm-yy"

    rows, r = {}, HEAD + 1
    for line in structure["lines"]:
        rows[line["id"]] = r
        r += 1
    for line in structure["lines"]:
        r = rows[line["id"]]
        is_formula = "formula" in line
        ws.cell(r, 1, line["id"]).font = _font(color="999999", size=8)
        ws.cell(r, 2, line.get("label", line["id"])).font = _font(bold=is_formula)
        for p, col in month_cols.items():
            cell = ws[f"{col}{r}"]
            if is_formula:
                cell.value = "=" + _to_excel(line["formula"], rows, col)
                cell.font = _font(bold=True)
            else:
                sign = "-" if line.get("sign", 1) == -1 else ""
                cell.value = f'={sign}SUMIFS({AMOUNT},{LINE},$A{r},{PERIOD},{col}${HEAD})'
                cell.font = _font(color=GREEN)
            cell.number_format = MONEY
        for y, col in year_cols.items():
            cell = ws[f"{col}{r}"]
            if is_formula:
                cell.value = "=" + _to_excel(line["formula"], rows, col)
            else:
                in_year = [month_cols[p] for p in periods if p.startswith(y)]
                cell.value = f"=SUM({in_year[0]}{r}:{in_year[-1]}{r})"
            cell.font = _font(bold=True)
            cell.number_format = MONEY
        if is_formula:
            for c in range(2, 3 + len(periods) + len(years)):
                ws.cell(r, c).border = SUBTOTAL_BORDER

    r = max(rows.values()) + 2
    for ratio in structure.get("ratios", []):
        ws.cell(r, 1, ratio["id"]).font = _font(color="999999", size=8)
        ws.cell(r, 2, ratio.get("label", ratio["id"])).font = _font(italic=True)
        for col in list(month_cols.values()) + list(year_cols.values()):
            cell = ws[f"{col}{r}"]
            cell.value = f'=IFERROR({_to_excel(ratio["formula"], rows, col)},"")'
            cell.number_format = PCT
            cell.font = _font(italic=True)
        r += 1

    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 30
    for col in list(month_cols.values()) + list(year_cols.values()):
        ws.column_dimensions[col].width = 12
    ws.freeze_panes = f"C{HEAD + 1}"

    # ------------------------------------------------------------ Tie-out
    bottom = structure.get("bottom_line") or structure["lines"][-1]["id"]
    ws_t = wb.create_sheet("Tie-out", 1)
    ws_t["A1"] = "Does the P&L agree with the GL?"
    ws_t["A1"].font = _font(bold=True, size=14)
    ws_t["A2"] = (f"The bottom line ({bottom}) must equal total GL P&L activity every month. In the GL, "
                  "expenses are positive and revenue negative, so profit = minus the sum of P&L activity.")
    ws_t["A2"].font = _font(italic=True, color="666666")
    ws_t["A4"] = "All months tie?"
    ws_t["A4"].font = _font(bold=True)
    first_row, last_row = 7, 6 + len(periods)
    ws_t["B4"] = f'=IF(COUNTIF(E{first_row}:E{last_row},"NO")=0,"Yes","NO")'
    ws_t["B4"].font = _font(bold=True)
    _header(ws_t, 6, ["Period", "P&L bottom line", "GL P&L activity", "Difference", "Ties?"])
    for i, p in enumerate(periods):
        rr = first_row + i
        ws_t.cell(rr, 1, pd.Timestamp(p + "-01").to_pydatetime()).number_format = "mmm-yy"
        ws_t.cell(rr, 2, f"='P&L'!{month_cols[p]}{rows[bottom]}").font = _font(color=GREEN)
        ws_t.cell(rr, 3, f"=-SUMIFS({AMOUNT},{PERIOD},A{rr})").font = _font(color=GREEN)
        ws_t.cell(rr, 4, f"=ROUND(B{rr}-C{rr},2)")
        ws_t.cell(rr, 5, f'=IF(ABS(D{rr})<0.005,"Yes","NO")')
        for c in (2, 3, 4):
            ws_t.cell(rr, c).number_format = '#,##0.00;(#,##0.00);"-"'
        for c in (1, 4, 5):
            ws_t.cell(rr, c).font = _font()
    for col, width in zip("ABCDE", (14, 18, 18, 14, 8)):
        ws_t.column_dimensions[col].width = width

    # ------------------------------------------------------------ Month / QTD / YTD comparisons
    if end:
        from pnl.periods import budget_activity, compare
        res = compare(gl, structure, end, budget, prior_year, spans)
        gl_ranges = (LINE, PERIOD, AMOUNT)
        position = 1
        if prior_year:
            _comparison_sheet(wb, "vs Prior Year", "Prior year", client, structure, res, gl_ranges, gl_ranges,
                              set(gl.loc[gl["in_pnl"], "period"]), position)
            position += 1
        if budget is not None and not budget.empty:
            bud = budget_activity(budget, structure)
            ws_b = wb.create_sheet("Budget")
            _header(ws_b, 1, ["P&L line", "GL account", "Period", "Budget (P&L sign)"])
            for rr, row in enumerate(bud.itertuples(index=False), start=2):
                vals = [row.pnl_line, row.gl_account, pd.Timestamp(row.period + "-01").to_pydatetime(),
                        float(row.amount)]
                for c, v in enumerate(vals, start=1):
                    ws_b.cell(rr, c, v).font = _font(color=BLUE if c == 4 else None)
                ws_b.cell(rr, 3).number_format = "mmm-yy"
                ws_b.cell(rr, 4).number_format = MONEY
            bl = len(bud) + 1
            ws_b.cell(bl + 2, 1, "From the budget file in client.yaml. Revenue and costs are both positive, "
                                  "as on the P&L.").font = _font(italic=True, color="666666")
            for col, width in zip("ABCD", (16, 12, 10, 18)):
                ws_b.column_dimensions[col].width = width
            ws_b.freeze_panes = "A2"
            b_ranges = (f"Budget!$A$2:$A${bl}", f"Budget!$C$2:$C${bl}", f"Budget!$D$2:$D${bl}")
            _comparison_sheet(wb, "vs Budget", "Budget", client, structure, res, gl_ranges, b_ranges,
                              set(bud["period"]), position)

    # ------------------------------------------------------------ Account Mapping
    ws_m = wb.create_sheet("Account Mapping")
    cols = ["gl_account", "account_name", "pnl_line", "status", "gl_lines", "net_amount"]
    _header(ws_m, 1, ["GL account", "Account name", "P&L line", "Status", "GL lines", "Net amount"])
    for rr, row in enumerate(report[cols].itertuples(index=False), start=2):
        for c, v in enumerate(row, start=1):
            v = None if (isinstance(v, float) and pd.isna(v)) else v
            ws_m.cell(rr, c, v.item() if hasattr(v, "item") else v).font = _font()
        ws_m.cell(rr, 6).number_format = '#,##0.00;(#,##0.00);"-"'
    for col, width in zip("ABCDEF", (12, 30, 14, 22, 10, 16)):
        ws_m.column_dimensions[col].width = width

    wb.save(target)


def _comparison_sheet(wb, title, comp, client, structure, res, gl_ranges, comp_ranges, comp_periods, position):
    """One tab: Month, QTD and YTD blocks of Actual | comparison | Var $ | Var %. Every figure is a formula.
    Account lines sum the GL Activity tab (actual) or the comparison's data tab between the From and To dates
    shown above each column; subtotals use pnl.yaml formulas; variances are signed favourable-positive."""
    from pnl.periods import shift, span_label
    short = "PY" if comp == "Prior year" else "Bud"
    ws = wb.create_sheet(title, position)
    spans, directions = res["spans"], res["directions"]
    end_label = span_label("Month", [list(spans.values())[0][-1]])
    ws["A1"] = client
    ws["A1"].font = _font(bold=True, size=14)
    picked = {"Month": "month", "QTD": "quarter to date", "YTD": "year to date"}
    names = [picked[k] for k in spans]
    ws["A2"] = f"{structure.get('name', 'P&L')}: {', '.join(names[:-1]) + ' and ' if len(names) > 1 else ''}" \
               f"{names[-1]} to {end_label}, vs " \
               f"{'the same months a year earlier' if short == 'PY' else 'budget'}"
    ws["A2"].font = _font(size=11)
    ws["A3"] = ("Variances: positive = favourable (more revenue or profit, less cost). Var % is the variance "
                "over the comparison. Each column adds up the months between its From and To dates.")
    ws["A3"].font = _font(italic=True, color="666666")
    SPAN_ROW, FROM_ROW, TO_ROW, HEAD = 5, 6, 7, 8
    ws.cell(FROM_ROW, 2, "From").font = _font(italic=True, color="666666")
    ws.cell(TO_ROW, 2, "To").font = _font(italic=True, color="666666")
    rows, r = {}, HEAD + 1
    for line in structure["lines"]:
        rows[line["id"]] = r
        r += 1
    header = ["Line id", "Line"]
    blocks = {}
    col = 3
    for span, months in spans.items():
        cmonths = [shift(m, -12) for m in months] if short == "PY" else months
        available = set(cmonths) <= comp_periods
        a, c, v, vp = (get_column_letter(col + i) for i in range(4))
        blocks[span] = (a, c, v, vp, months, cmonths, available)
        ws.merge_cells(f"{a}{SPAN_ROW}:{vp}{SPAN_ROW}")
        ws[f"{a}{SPAN_ROW}"] = span_label(span, months)
        ws[f"{a}{SPAN_ROW}"].font = _font(bold=True)
        ws[f"{a}{SPAN_ROW}"].alignment = Alignment(horizontal="center")
        for letter, mths in ((a, months), (c, cmonths)):
            ws[f"{letter}{FROM_ROW}"] = pd.Timestamp(mths[0] + "-01").to_pydatetime()
            ws[f"{letter}{TO_ROW}"] = pd.Timestamp(mths[-1] + "-01").to_pydatetime()
            for rr in (FROM_ROW, TO_ROW):
                ws[f"{letter}{rr}"].number_format = "mmm-yy"
                ws[f"{letter}{rr}"].font = _font(color=BLUE)
                ws[f"{letter}{rr}"].alignment = Alignment(horizontal="center")
        if not available:
            ws[f"{v}{FROM_ROW}"] = f"No {comp.lower()} data"
            ws[f"{v}{FROM_ROW}"].font = _font(italic=True, color="C00000")
        header += ["Actual", comp, f"Var $ vs {short}", f"Var % vs {short}", ""]
        col += 5
    _header(ws, HEAD, header[:-1])
    for span, (a, c, v, vp, *_rest) in blocks.items():
        gap = get_column_letter(ws[f"{vp}1"].column + 1)
        ws.column_dimensions[gap].width = 2

    def account_sum(ranges, letter, r, sign):
        line_r, per_r, amt_r = ranges
        s = "-" if sign == -1 else ""
        return f'={s}SUMIFS({amt_r},{line_r},$A{r},{per_r},">="&{letter}${FROM_ROW},{per_r},"<="&{letter}${TO_ROW})'

    for line in structure["lines"]:
        r = rows[line["id"]]
        is_formula = "formula" in line
        ws.cell(r, 1, line["id"]).font = _font(color="999999", size=8)
        ws.cell(r, 2, line.get("label", line["id"])).font = _font(bold=is_formula)
        higher = directions[line["id"]] == "higher"
        for span, (a, c, v, vp, months, cmonths, available) in blocks.items():
            for letter, ranges, sign, on in ((a, gl_ranges, line.get("sign", 1), True),
                                             (c, comp_ranges, line.get("sign", 1) if short == "PY" else 1, available)):
                cell = ws[f"{letter}{r}"]
                if on:
                    if is_formula:
                        cell.value = "=" + _to_excel(line["formula"], rows, letter)
                        cell.font = _font(bold=True)
                    else:
                        cell.value = account_sum(ranges, letter, r, sign)
                        cell.font = _font(color=GREEN)
                cell.number_format = MONEY
            if available:
                ws[f"{v}{r}"] = f"={a}{r}-{c}{r}" if higher else f"={c}{r}-{a}{r}"
                ws[f"{vp}{r}"] = f'=IFERROR({v}{r}/ABS({c}{r}),"")'
            ws[f"{v}{r}"].number_format = MONEY
            ws[f"{vp}{r}"].number_format = PCT
            ws[f"{v}{r}"].font = ws[f"{vp}{r}"].font = _font(bold=is_formula)
        if is_formula:
            for cc in range(2, col - 1):
                ws.cell(r, cc).border = SUBTOTAL_BORDER

    r = max(rows.values()) + 2
    for ratio in structure.get("ratios", []):
        ws.cell(r, 1, ratio["id"]).font = _font(color="999999", size=8)
        ws.cell(r, 2, ratio.get("label", ratio["id"])).font = _font(italic=True)
        for span, (a, c, v, vp, months, cmonths, available) in blocks.items():
            for letter, on in ((a, True), (c, available)):
                if on:
                    ws[f"{letter}{r}"] = f'=IFERROR({_to_excel(ratio["formula"], rows, letter)},"")'
                ws[f"{letter}{r}"].number_format = PCT
                ws[f"{letter}{r}"].font = _font(italic=True)
            if available:
                ws[f"{v}{r}"] = f'=IFERROR({a}{r}-{c}{r},"")'
                ws[f"{v}{r}"].number_format = '0.0%;(0.0%);"-"'
                ws[f"{v}{r}"].font = _font(italic=True)
        r += 1
    ws.cell(r, 2, "Margin variances are in percentage points.").font = _font(italic=True, color="666666")
    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 30
    for span, (a, c, v, vp, *_rest) in blocks.items():
        for letter in (a, c, v):
            ws.column_dimensions[letter].width = 13
        ws.column_dimensions[vp].width = 9
    ws.freeze_panes = f"C{HEAD + 1}"
