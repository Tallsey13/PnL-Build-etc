# Outcome: Opex packs (Plan Phase 1). Map: FP-02, FP-01, FP-05. Built from the GL, budget and HR file, never uploaded.
"""Build one Opex pack per department, plus a consolidated pack for finance, in the house format.

Tabs (each with check cells that tie back to the Summary):
  Summary           budget categories: month, year to date and full year, actual vs budget, variances,
                    commentary (pre-filled for material variances); memo lines for payroll and BTL
  By Department     (consolidated) each department vs budget        P&L Flux  (consolidated) the whole P&L
  Top Suppliers     top 20 this month and year to date, other suppliers, and spend with no supplier by type
  All Suppliers     every supplier, then spend with no supplier
  T&E Detail        who is spending what: by report line, by person across all T&E lines, and line by line
  T&E Vendors       spend by vendor type; top 20 vendors (grouped by brand) with their top spenders
  Payroll           actuals by GL account and month, by component, by cost center
  Headcount, People Moves, Payroll Bridge   from the HR file (see opex_pack/hr_tabs.py)
  BTL               below-the-line projects by account, project and supplier
  Monthly Trend     actuals by report line and month, total budget, variance
  YTD Transactions  every above-the-line opex GL line behind the Summary
  T&E Transactions  every T&E line with person, merchant, vendor and vendor type

Set up in client.yaml under opex_packs (sections, payroll_accounts, btl_projects, daybooks, te) and hr.
"""
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from opex_pack.te import NO_MERCHANT, _clean_merchant, classify
from pnl.builder import parse_ranges

FONT = "Arial"
MONEY = '#,##0;[Red](#,##0);"-"'
MONEY2 = '#,##0.00;[Red](#,##0.00);"-"'
PCT = '0.0%;[Red](0.0%);"-"'
FILL = PatternFill("solid", fgColor="1F3864")
SECTION_FILL = PatternFill("solid", fgColor="E8EEF7")
TOP = Border(top=Side(style="thin"))
SUPPLIER_DAYBOOKS = ("Supplier Invoice", "Purchase Order Receipt")
NO_SUPPLIER = {"Manual Entry": "Accruals & manual journals (no supplier)",
               "Inventory Issue": "Inventory issues (no supplier)"}
OTHER_NO_SUPPLIER = "Other entries - banking/adjustments (no supplier)"
NO_SUPPLIER_ORDER = list(NO_SUPPLIER.values()) + [OTHER_NO_SUPPLIER]
TAB_ORDER = ["Summary", "By Department", "P&L Flux", "Top Suppliers", "All Suppliers", "T&E Detail",
             "T&E Vendors", "Payroll", "Headcount", "Employees", "People Moves", "Payroll Bridge", "BTL", "Monthly Trend",
             "YTD Transactions", "T&E Transactions"]
CHECK = '"Ties","DOES NOT TIE"'


def _f(**kw):
    return Font(name=FONT, size=kw.pop("size", 10), **kw)


def _x(v):
    """A value Excel can hold: missing values (NaN, NA, NaT) become blank, numpy numbers plain numbers."""
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v.item() if hasattr(v, "item") else v


def _in(accounts: pd.Series, specs) -> pd.Series:
    nums = pd.to_numeric(accounts, errors="coerce")
    mask = pd.Series(False, index=accounts.index)
    for low, high in parse_ranges(specs or []):
        mask |= nums.between(low, high)
    return mask


# ---------------------------------------------------------------- preparing the data

def prepare(gl: pd.DataFrame, cfg: dict, period: str, cardholders: list[str] | None = None) -> pd.DataFrame:
    """Year-to-date GL lines in pack scope (sections + payroll), tagged with what the pack needs."""
    op = cfg["opex_packs"]
    year = period[:4]
    g = gl[(gl["period"] >= f"{year}-01") & (gl["period"] <= period)].copy()
    g["section"] = None
    g["te"] = False
    for sec in op["sections"]:
        m = _in(g["gl_account"], sec["accounts"])
        g.loc[m, "section"] = sec["name"]
        g.loc[m, "te"] = bool(sec.get("te"))
    g["payroll"] = _in(g["gl_account"], op.get("payroll_accounts"))
    g = g[g["section"].notna() | g["payroll"]].copy()
    btl = set(op.get("btl_projects") or [])
    g["btl"] = g["project"].isin(btl) if "project" in g else False
    daybooks = op.get("daybooks") or {}
    g["daybook"] = g["source_type"].map(lambda s: daybooks.get(s, s)) if "source_type" in g else ""
    for c in ("supplier", "supplier_id", "supplier_class", "project", "description", "voucher"):
        if c not in g:
            g[c] = None
    g["supplier"] = g["supplier"].fillna("").astype(str).str.strip()
    has_supplier = g["daybook"].isin(SUPPLIER_DAYBOOKS) & (g["supplier"] != "")
    g["who"] = g["supplier"].where(has_supplier, g["daybook"].map(lambda d: NO_SUPPLIER.get(d, OTHER_NO_SUPPLIER)))
    g["has_supplier"] = has_supplier
    te_rows = g["te"] & ~g["payroll"]
    if te_rows.any():
        line_types = {l: ("Meals" if "MEAL" in l.upper() else "Travel - other") for l in g.loc[te_rows, "report_line"]}
        t = classify(g[te_rows], cfg, cardholders or [], line_types)
        for c in ("person", "merchant", "te_source", "vendor", "vendor_type"):
            g.loc[te_rows, c] = t[c]
    return g


def build_packs(cfg: dict, structure: dict, gl: pd.DataFrame, budget: pd.DataFrame, period: str,
                out_dir: Path, flux: dict | None = None, hr: dict | None = None,
                materiality: tuple[float, float] = (1500, 0.05)) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Write one pack per department and the consolidated pack into out_dir. Returns (packs, checks)."""
    from opex_pack import hr_tabs
    out_dir.mkdir(parents=True, exist_ok=True)
    op = cfg["opex_packs"]
    cardholders = list(hr["employees"]["Name"]) if hr and "employees" in hr else []
    data = prepare(gl, cfg, period, cardholders)
    year = period[:4]
    sec_mask = pd.Series(False, index=budget.index)
    for sec in op["sections"]:
        sec_mask |= _in(budget["gl_account"], sec["accounts"])
    bud = budget[sec_mask & budget["period"].str.startswith(year)].copy()
    bud["section"] = None
    for sec in op["sections"]:
        bud.loc[_in(bud["gl_account"], sec["accounts"]), "section"] = sec["name"]
    depts = {str(k): v for k, v in (cfg.get("departments") or {}).items()}
    dept_names = {k: v["name"] for k, v in depts.items()}
    written = []
    for code, dept in depts.items():
        d, b = data[data["cost_center"] == code], bud[bud["cost_center"] == code]
        if d.empty and b.empty:
            continue
        path = out_dir / f"{dept['name']} - Opex Pack - {period}.xlsx"
        totals = write_pack(path, cfg, dept["owner"], dept["name"], period, d, b, dept_names,
                            hr_tabs.for_departments(hr, [code]) if hr else None, materiality)
        written.append({"department": dept["name"], "owner": dept["owner"], "file": path.name, **totals})
    cons = op.get("consolidated") or {}
    name, owner = cons.get("name", "All departments"), cons.get("owner", "Finance")
    path = out_dir / f"Consolidated - Opex Pack - {period}.xlsx"
    totals = write_pack(path, cfg, owner, name, period, data, bud, dept_names,
                        hr_tabs.for_departments(hr, list(depts)) if hr else None, materiality,
                        consolidated=True, flux=flux)
    consolidated = {"department": f"Consolidated ({name})", "owner": owner, "file": path.name, **totals}

    month = data[data["period"] == period]
    gl_opex = round(float(month.loc[~month["payroll"], "amount"].sum()), 2)
    gl_payroll = round(float(month.loc[month["payroll"], "amount"].sum()), 2)
    checks = pd.DataFrame([
        {"check": "Consolidated: above-the-line opex + BTL opex = GL", "packs": consolidated["month_actual"]
         + consolidated["btl_opex_month"], "compared with": gl_opex},
        {"check": "Consolidated: payroll above the line + BTL payroll = GL payroll",
         "packs": consolidated["payroll_month"] + consolidated["btl_payroll_month"], "compared with": gl_payroll},
        {"check": "Department packs add up to the consolidated pack",
         "packs": round(sum(w["month_actual"] for w in written), 2), "compared with": consolidated["month_actual"]},
    ])
    checks["difference"] = (checks["packs"] - checks["compared with"]).round(2)
    checks["ties"] = checks["difference"].abs() < 0.005
    return pd.DataFrame([consolidated] + written), checks


# ---------------------------------------------------------------- one pack

def write_pack(path: Path, cfg: dict, owner: str, category: str, period: str, data: pd.DataFrame,
               bud: pd.DataFrame, dept_names: dict, hr: dict | None, materiality,
               consolidated: bool = False, flux: dict | None = None) -> dict:
    op = cfg["opex_packs"]
    month_label = pd.Timestamp(period + "-01").strftime("%b %Y")
    ytd_label = f"Jan-{month_label}"
    subtitle = f"Budget category: {category}  |  Month: {month_label}  |  YTD: {ytd_label}  |  Whole dollars"
    if cfg.get("entities"):                       # say which entity (or the consolidated group) this pack is
        from core.entity import label
        subtitle = f"Entity: {label(cfg)}  |  " + subtitle
    opex = data[~data["payroll"] & ~data["btl"]]
    payroll = data[data["payroll"] & ~data["btl"]]
    btl = data[data["btl"]]
    sections = [s["name"] for s in op["sections"]]
    te_sections = [s["name"] for s in op["sections"] if s.get("te")]
    lines = {}
    for sec in sections:
        lines[sec] = sorted(set(opex.loc[opex["section"] == sec, "report_line"])
                            | set(bud.loc[bud["section"] == sec, "report_line"]))
    ctx = dict(owner=owner, category=category, subtitle=subtitle, period=period, month_label=month_label,
               ytd_label=ytd_label, months=[f"{period[:4]}-{m:02d}" for m in range(1, int(period[5:]) + 1)])

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    pay = _payroll_tab(wb, ctx, payroll, dept_names, op.get("payroll_accounts"))
    btl_ref = _btl_tab(wb, ctx, btl, op.get("btl_projects"))
    summ = _summary_tab(ws_sum, ctx, opex, bud, sections, lines, pay, btl_ref, bool(len(bud)))
    _suppliers_tabs(wb, ctx, opex, summ)
    te_lines = [l for s in te_sections for l in lines[s]]
    _te_tabs(wb, ctx, opex[opex["te"]], te_lines, summ, te_sections)
    _trend_tab(wb, ctx, opex, bud, [l for s in sections for l in lines[s]])
    _ytd_transactions(wb, ctx, opex, dept_names)
    _te_transactions(wb, ctx, opex[opex["te"]], dept_names)
    if hr:
        from opex_pack import hr_tabs
        hr_tabs.write(wb, ctx, hr, payroll, pay)
        hr_tabs.employees_tab(wb, dict(ctx, dept_names=dept_names), hr,
                              hr_tabs.detail_level(cfg, owner, consolidated))   # per-owner setting
    if consolidated:
        _by_department(wb, ctx, opex, bud, dept_names, summ["total_row"])
        if flux is not None:
            from pnl.flux_excel import write_flux_sheet
            write_flux_sheet(wb, flux, owner)
    wb._sheets.sort(key=lambda s: TAB_ORDER.index(s.title) if s.title in TAB_ORDER else len(TAB_ORDER))
    wb.save(path)
    _prefill_commentary(path, materiality)

    m = data["period"] == period
    return {"lines": sum(len(v) for v in lines.values()),
            "month_actual": round(float(opex.loc[opex["period"] == period, "amount"].sum()), 2),
            "month_budget": round(float(bud.loc[bud["period"] == period, "budget"].sum()), 2),
            "ytd_actual": round(float(opex["amount"].sum()), 2),
            "ytd_budget": round(float(bud.loc[bud["period"] <= period, "budget"].sum()), 2),
            "payroll_month": round(float(data.loc[m & data["payroll"] & ~data["btl"], "amount"].sum()), 2),
            "btl_opex_month": round(float(data.loc[m & data["btl"] & ~data["payroll"], "amount"].sum()), 2),
            "btl_payroll_month": round(float(data.loc[m & data["btl"] & data["payroll"], "amount"].sum()), 2)}


def _title(ws, title, subtitle, notes=()):
    ws["A1"] = title
    ws["A1"].font = _f(bold=True, size=14)
    ws["A2"] = subtitle
    ws["A2"].font = _f(color="444444")
    for i, n in enumerate(notes, start=3):
        ws.cell(i, 1, n).font = _f(italic=True, color="666666")
    return 4 + len(notes)


def _head(ws, r, heads, wrap=False):
    for c, h in enumerate(heads, start=1):
        cell = ws.cell(r, c, h)
        cell.font = _f(bold=True, color="FFFFFF")
        cell.fill = FILL
        cell.alignment = Alignment(horizontal="left" if c <= 2 else "center", wrap_text=wrap, vertical="center")


def _label(ws, r, text, bold=True):
    ws.cell(r, 1, text).font = _f(bold=bold)


def _num(ws, r, c, v, fmt=MONEY, bold=False, color=None):
    cell = ws.cell(r, c, round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
    cell.number_format = fmt
    cell.font = _f(bold=bold, color=color)
    return cell


def _total_row(ws, r, label_col, label, cols, first, last, fmt=MONEY):
    ws.cell(r, label_col, label).font = _f(bold=True)
    for c in cols:
        col = ws.cell(r, c).column_letter
        _num(ws, r, c, f"=SUM({col}{first}:{col}{last})" if last >= first else 0, fmt, bold=True)
    for c in range(1, max(cols) + 1):
        ws.cell(r, c).border = TOP


def _check(ws, r, text, formula):
    ws.cell(r, 1, text).font = _f(italic=True, color="666666")
    cell = ws.cell(r, 3, f"=IF({formula},{CHECK})")
    cell.font = _f(bold=True, color="006100")


def _widths(ws, widths):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w


def _month_sum(df, period):
    return float(df.loc[df["period"] == period, "amount"].sum())


# ---------------------------------------------------------------- Summary

def _summary_tab(ws, ctx, opex, bud, sections, lines, pay, btl_ref, has_budget) -> dict:
    p = ctx["period"]
    ws["A1"] = f"{ctx['owner']} - Operating Expense Pack (non-payroll)"
    ws["A1"].font = _f(bold=True, size=14)
    ws["A2"] = ctx["subtitle"]
    ws["A3"] = "Variance = Budget - Actual. Positive = under budget (favourable); red brackets = over budget."
    ws["A3"].font = _f(italic=True, color="666666")
    for cell, text in (("B5", f"Month - {ctx['month_label']}"), ("F5", f"Year to date - {ctx['ytd_label']}"),
                       ("J5", f"Full year {p[:4]}")):
        ws[cell] = text
        ws[cell].font = _f(bold=True)
        ws[cell].alignment = Alignment(horizontal="center")
    ws.merge_cells("B5:E5")
    ws.merge_cells("F5:I5")
    ws.merge_cells("J5:K5")
    _head(ws, 6, ["Account / report line", "Actual", "Budget", "Variance", "Var %", "Actual", "Budget", "Variance",
                  "Var %", "Budget", "Budget remaining", "Commentary"])
    m_act = opex[opex["period"] == p].groupby("report_line")["amount"].sum()
    y_act = opex.groupby("report_line")["amount"].sum()
    m_bud = bud[bud["period"] == p].groupby("report_line")["budget"].sum()
    y_bud = bud[bud["period"] <= p].groupby("report_line")["budget"].sum()
    fy = bud.groupby("report_line")["budget"].sum()
    r, totals, sec_rows = 7, [], {}
    for sec in sections:
        if not lines[sec]:
            continue
        ws.cell(r, 1, sec).font = _f(bold=True)
        ws.cell(r, 1).fill = SECTION_FILL
        r += 1
        first = r
        for line in lines[sec]:
            ws.cell(r, 1, f"    {line}").font = _f()
            for c, v in ((2, m_act.get(line, 0)), (3, m_bud.get(line, 0)), (6, y_act.get(line, 0)),
                         (7, y_bud.get(line, 0)), (10, fy.get(line, 0))):
                _num(ws, r, c, float(v))
            _var(ws, r)
            r += 1
        ws.cell(r, 1, f"Total {sec}").font = _f(bold=True)
        for c in (2, 3, 6, 7, 10):
            col = ws.cell(r, c).column_letter
            _num(ws, r, c, f"=SUM({col}{first}:{col}{r - 1})", bold=True)
        _var(ws, r, bold=True)
        for c in range(1, 12):
            ws.cell(r, c).border = TOP
        totals.append(r)
        sec_rows[sec] = r
        r += 2
    total_row = r
    ws.cell(r, 1, "Total non-payroll opex").font = _f(bold=True)
    for c in (2, 3, 6, 7, 10):
        col = ws.cell(r, c).column_letter
        _num(ws, r, c, ("=" + "+".join(f"{col}{t}" for t in totals)) if totals else 0, bold=True)
    _var(ws, r, bold=True)
    for c in range(1, 12):
        ws.cell(r, c).border = TOP
    r += 2
    ws.cell(r, 1, "Memo - actuals only, not in the budget comparison above").font = _f(bold=True, italic=True)
    r += 1
    pay_row = r
    ws.cell(r, 1, "    Payroll - above the line (see Payroll tab)").font = _f()
    _num(ws, r, 2, f"=Payroll!{pay['month_cell']}")
    _num(ws, r, 6, f"=Payroll!{pay['ytd_cell']}")
    ws.cell(r, 12, "No payroll budget in the budget file" if has_budget else "No budget file").font = \
        _f(italic=True, color="666666")
    r += 1
    ws.cell(r, 1, "Total opex incl. payroll - above the line").font = _f(bold=True)
    _num(ws, r, 2, f"=B{total_row}+B{pay_row}", bold=True)
    _num(ws, r, 6, f"=F{total_row}+F{pay_row}", bold=True)
    r += 2
    ws.cell(r, 1, "    Below the line - all accounts (see BTL tab)").font = _f()
    _num(ws, r, 2, f"=BTL!{btl_ref['month_cell']}")
    _num(ws, r, 6, f"=BTL!{btl_ref['ytd_cell']}")
    for row in ws.iter_rows(min_row=7, max_row=r):
        for cell in row[1:11]:
            if cell.column in (5, 9):
                cell.number_format = PCT
        row[11].alignment = Alignment(wrap_text=True, vertical="top")
    _widths(ws, [44, 12, 12, 12, 9, 12, 12, 12, 9, 12, 16, 80])
    ws.freeze_panes = "B7"
    return {"total_row": total_row, "sections": sec_rows}


def _var(ws, r, bold=False):
    for c, f, fmt in ((4, f"=C{r}-B{r}", MONEY), (5, f'=IF(C{r}=0,"-",D{r}/C{r})', PCT),
                      (8, f"=G{r}-F{r}", MONEY), (9, f'=IF(G{r}=0,"-",H{r}/G{r})', PCT), (11, f"=J{r}-F{r}", MONEY)):
        _num(ws, r, c, f, fmt, bold=bold)


# ---------------------------------------------------------------- Suppliers

def _supplier_stats(df: pd.DataFrame, key="who"):
    if df.empty:
        return pd.DataFrame(columns=["spend", "lines", "main_line", "supplier_id"])
    g = df.groupby(key)
    stats = pd.DataFrame({"spend": g["amount"].sum(), "lines": g["amount"].size()})
    main = df.groupby([key, "report_line"])["amount"].sum().reset_index().sort_values("amount", ascending=False) \
        .drop_duplicates(key).set_index(key)["report_line"]
    stats["main_line"] = main
    stats["supplier_id"] = df.groupby(key)["supplier_id"].first()
    return stats


def _suppliers_tabs(wb, ctx, opex, summ):
    p, total = ctx["period"], summ["total_row"]
    ws = wb.create_sheet("Top Suppliers")
    r = _title(ws, f"{ctx['owner']} - Top 20 suppliers - above the line", ctx["subtitle"], [
        "ABOVE THE LINE ONLY: non-payroll opex - the same population as the Summary tab. Below-the-line spend is on "
        "the BTL tab; payroll on the Payroll tab.",
        "Suppliers come from supplier invoices. Accruals, manual journals (including card statements), inventory "
        "issues and banking entries have no supplier and are shown separately."])
    for label, window, summary_col in ((f"Month - {ctx['month_label']} (above the line)", opex[opex["period"] == p], "B"),
                                       (f"Year to date - {ctx['ytd_label']} (above the line)", opex, "F")):
        ws.cell(r, 1, label).font = _f(bold=True)
        r += 1
        _head(ws, r, ["Rank", "Supplier", "Supplier ID", "Spend", "% of total", "GL lines", "Main report line"])
        r += 1
        first = r
        sup = _supplier_stats(window[window["has_supplier"]])
        sup = sup[sup["spend"].round(2) != 0].sort_values("spend", ascending=False)
        top, rest = sup.head(20), sup.iloc[20:]
        n_rows = len(top) + 1 + len(NO_SUPPLIER_ORDER)
        tot_r = first + n_rows
        for rank, (name, row) in enumerate(top.iterrows(), start=1):
            for c, v in ((1, rank), (2, name), (3, row["supplier_id"]), (6, int(row["lines"])), (7, row["main_line"])):
                ws.cell(r, c, _x(v)).font = _f()
            _num(ws, r, 4, row["spend"])
            _num(ws, r, 5, f'=IF($D${tot_r}=0,"-",D{r}/$D${tot_r})', PCT)
            r += 1
        ws.cell(r, 2, f"All other suppliers ({len(rest)})").font = _f()
        _num(ws, r, 4, rest["spend"].sum() if len(rest) else 0)
        _num(ws, r, 5, f'=IF($D${tot_r}=0,"-",D{r}/$D${tot_r})', PCT)
        ws.cell(r, 6, int(rest["lines"].sum()) if len(rest) else 0)
        r += 1
        nos = window[~window["has_supplier"]].groupby("who")["amount"].agg(["sum", "size"])
        for name in NO_SUPPLIER_ORDER:
            ws.cell(r, 2, name).font = _f()
            _num(ws, r, 4, nos["sum"].get(name, 0.0))
            _num(ws, r, 5, f'=IF($D${tot_r}=0,"-",D{r}/$D${tot_r})', PCT)
            ws.cell(r, 6, int(nos["size"].get(name, 0)))
            r += 1
        _total_row(ws, r, 2, "Total", [4, 6], first, r - 1)
        _num(ws, r, 5, f"=SUM(E{first}:E{r - 1})", PCT, bold=True)
        r += 1
        ws.cell(r, 2, "Check: total ties to Summary tab").font = _f(italic=True, color="666666")
        ws.cell(r, 4, f"=IF(ABS(D{r - 1}-Summary!{summary_col}{total})<0.01,{CHECK})").font = \
            _f(bold=True, color="006100")
        r += 3
    _widths(ws, [7, 40, 12, 14, 11, 10, 34])
    ws.freeze_panes = "A6"

    wa = wb.create_sheet("All Suppliers")
    _title(wa, f"{ctx['owner']} - All suppliers - above the line", ctx["subtitle"],
           ["ABOVE THE LINE ONLY: non-payroll opex - the same population as the Summary and Top Suppliers tabs. "
            "Sorted by year-to-date spend."])
    ytd = _supplier_stats(opex[opex["has_supplier"]])
    month = opex[(opex["period"] == p) & opex["has_supplier"]].groupby("who")["amount"].sum()
    ytd = ytd.sort_values("spend", ascending=False)
    wa["A5"] = f"{len(ytd)} suppliers"
    wa["A5"].font = _f(bold=True)
    _head(wa, 6, ["Supplier", "Supplier ID", "Main report line", "Month", "YTD", "GL lines (YTD)"])
    r = 7
    for name, row in ytd.iterrows():
        for c, v in ((1, name), (2, row["supplier_id"]), (3, row["main_line"]), (6, int(row["lines"]))):
            wa.cell(r, c, _x(v)).font = _f()
        _num(wa, r, 4, month.get(name, 0.0))
        _num(wa, r, 5, row["spend"])
        r += 1
    nos_y = opex[~opex["has_supplier"]].groupby("who")["amount"].agg(["sum", "size"])
    nos_m = opex[(opex["period"] == p) & ~opex["has_supplier"]].groupby("who")["amount"].sum()
    for name in NO_SUPPLIER_ORDER:
        if name not in nos_y.index:
            continue
        wa.cell(r, 1, f"({name})").font = _f(italic=True)
        _num(wa, r, 4, nos_m.get(name, 0.0))
        _num(wa, r, 5, nos_y.loc[name, "sum"])
        wa.cell(r, 6, int(nos_y.loc[name, "size"]))
        r += 1
    _total_row(wa, r, 1, "Total", [4, 5, 6], 7, r - 1)
    wa.cell(r, 6).number_format = "0"
    _check(wa, r + 1, "Check: month ties to Summary tab", f"ABS(D{r}-Summary!B{total})<0.01")
    _check(wa, r + 2, "Check: YTD ties to Summary tab", f"ABS(E{r}-Summary!F{total})<0.01")
    _widths(wa, [42, 12, 32, 14, 14, 13])
    wa.freeze_panes = "A7"


# ---------------------------------------------------------------- T&E

def _short(line: str) -> str:
    return line.split("-", 1)[1].strip() if "-" in line else line


def _top_items(df, key, n=3, label="merchant_label"):
    s = df.groupby(label)["amount"].sum()
    s = s.reindex(s.abs().sort_values(ascending=False).index).head(n)
    return "; ".join(f"{k} ({v:,.0f})" for k, v in s.items())


def _te_tabs(wb, ctx, te, te_lines, summ, te_sections):
    p = ctx["period"]
    ws = wb.create_sheet("T&E Detail")
    notes = ["Names: the cardholder at the start of corporate-card lines (matched to the HR employee list), or the "
             "payee on expense reports and invoices.",
             "Amounts are net: card credits and refunds carry the same name and offset, so a month can be negative."]
    r = _title(ws, f"{ctx['owner']} - Travel, meals & entertainment - who is spending what (above the line)",
               ctx["subtitle"], notes)
    te_total_row = summ["sections"].get(te_sections[0]) if te_sections else None
    if te.empty or te_total_row is None:
        ws.cell(r, 1, "No travel, meals or entertainment spend in this pack.").font = _f(italic=True)
        _vendors_tab(wb, ctx, te, None)
        return
    te = te.copy()
    te["merchant_label"] = [(v if src == "Corporate card" else str(m))      # card: the grouped vendor name
                            for m, v, src in zip(te["merchant"], te["vendor"], te["te_source"])]
    ws.cell(r, 1, "Subtotal by report line").font = _f(bold=True)
    r += 1
    _head(ws, r, ["Report line", "", "", "Month", "YTD", "GL lines (YTD)"])
    r += 1
    first, line_row = r, {}
    for line in te_lines:
        d = te[te["report_line"] == line]
        ws.cell(r, 1, line).font = _f()
        _num(ws, r, 4, _month_sum(d, p))
        _num(ws, r, 5, d["amount"].sum())
        ws.cell(r, 6, len(d))
        line_row[line] = r
        r += 1
    sub_total = r
    _total_row(ws, r, 1, "Total Travel, meals & entertainment", [4, 5, 6], first, r - 1)
    ws.cell(r, 6).number_format = "0"
    _check(ws, r + 1, "Check: month ties to Summary tab", f"ABS(D{sub_total}-Summary!B{te_total_row})<0.01")
    _check(ws, r + 2, "Check: YTD ties to Summary tab", f"ABS(E{sub_total}-Summary!F{te_total_row})<0.01")
    r += 4

    def source_of(d):
        kinds = sorted(set(d["te_source"]))
        return " + ".join(kinds)

    ws.cell(r, 1, "By person / payee - all T&E lines (filter T&E Transactions by Person / payee for the detail)") \
        .font = _f(bold=True)
    r += 1
    heads = ["Person / payee", "Source", "Top merchants / details YTD (all T&E)"] + [_short(l) for l in te_lines] + \
            ["YTD total", "Month", "GL lines (YTD)"]
    _head(ws, r, heads, wrap=True)
    ws.row_dimensions[r].height = 30
    r += 1
    first = r
    people = te.groupby("person")["amount"].sum().sort_values(ascending=False).index
    n = len(te_lines)
    for person in people:
        d = te[te["person"] == person]
        ws.cell(r, 1, person).font = _f()
        ws.cell(r, 2, source_of(d)).font = _f()
        ws.cell(r, 3, _top_items(d, "person")).font = _f()
        for j, line in enumerate(te_lines):
            _num(ws, r, 4 + j, d.loc[d["report_line"] == line, "amount"].sum())
        a, b = ws.cell(r, 4).column_letter, ws.cell(r, 3 + n).column_letter
        _num(ws, r, 4 + n, f"=SUM({a}{r}:{b}{r})", bold=True)
        _num(ws, r, 5 + n, _month_sum(d, p))
        ws.cell(r, 6 + n, len(d))
        r += 1
    _total_row(ws, r, 1, "Total", list(range(4, 7 + n)), first, r - 1)
    ws.cell(r, 6 + n).number_format = "0"
    ytd_col, m_col = ws.cell(r, 4 + n).column_letter, ws.cell(r, 5 + n).column_letter
    _check(ws, r + 1, "Check: YTD ties to subtotal by report line", f"ABS({ytd_col}{r}-E{sub_total})<0.01")
    _check(ws, r + 2, "Check: month ties to subtotal by report line", f"ABS({m_col}{r}-D{sub_total})<0.01")
    r += 4
    ws.cell(r, 1, "Detail by report line").font = _f(bold=True, size=12)
    r += 2
    for line in te_lines:
        d = te[te["report_line"] == line]
        ppl = d.groupby("person")["amount"].sum().sort_values(ascending=False).index
        ws.cell(r, 1, f"{line} - {len(ppl)} people / payees (whole dollars)").font = _f(bold=True)
        r += 1
        _head(ws, r, ["Person / payee", "Source", "Top merchants / details YTD", "Month", "YTD", "GL lines (YTD)"])
        r += 1
        first = r
        for person in ppl:
            x = d[d["person"] == person]
            ws.cell(r, 1, person).font = _f()
            ws.cell(r, 2, source_of(x)).font = _f()
            ws.cell(r, 3, _top_items(x, "person")).font = _f()
            _num(ws, r, 4, _month_sum(x, p))
            _num(ws, r, 5, x["amount"].sum())
            ws.cell(r, 6, len(x))
            r += 1
        _total_row(ws, r, 1, "Total", [4, 5, 6], first, r - 1)
        ws.cell(r, 6).number_format = "0"
        _check(ws, r + 1, "Check: ties to subtotal above", f"ABS(E{r}-E{line_row[line]})<0.01")
        r += 3
    _widths(ws, [26, 30, 58] + [13] * n + [13, 12, 12])
    ws.freeze_panes = "A6"
    _vendors_tab(wb, ctx, te, te_total_row)


def _vendors_tab(wb, ctx, te, te_total_row):
    p = ctx["period"]
    ws = wb.create_sheet("T&E Vendors")
    r = _title(ws, f"{ctx['owner']} - T&E - top 20 vendors (above the line)", ctx["subtitle"], [
        "Vendors are grouped by brand (e.g. all Delta tickets, all Hilton stays). Grouping rules: core/te_vendors.yaml; "
        "a client can add its own in client.yaml (opex_packs: te_vendor_rules).",
        "Rows in brackets have no merchant in the data. 'Top spenders' are the people behind each vendor - see the "
        "T&E Detail tab for the reverse view."])
    if te.empty or te_total_row is None:
        ws.cell(r, 1, "No travel, meals or entertainment spend in this pack.").font = _f(italic=True)
        return
    ws.cell(r, 1, "Spend by type").font = _f(bold=True)
    r += 1
    _head(ws, r, ["Vendor type", "", "", "Month", "YTD", "GL lines (YTD)"])
    r += 1
    first = r
    types = te.groupby("vendor_type")["amount"].agg(["sum", "size"]).sort_values("sum", ascending=False)
    for t, row in types.iterrows():
        ws.cell(r, 1, t).font = _f()
        _num(ws, r, 4, _month_sum(te[te["vendor_type"] == t], p))
        _num(ws, r, 5, row["sum"])
        ws.cell(r, 6, int(row["size"]))
        r += 1
    _total_row(ws, r, 1, "Total", [4, 5, 6], first, r - 1)
    ws.cell(r, 6).number_format = "0"
    _check(ws, r + 1, "Check: YTD ties to Summary tab", f"ABS(E{r}-Summary!F{te_total_row})<0.01")
    r += 3
    for label, window, summary_col in ((f"Month - {ctx['month_label']}", te[te["period"] == p], "B"),
                                       (f"Year to date - {ctx['ytd_label']}", te, "F")):
        ws.cell(r, 1, label).font = _f(bold=True)
        r += 1
        _head(ws, r, ["Rank", "Vendor", "Type", "Spend", "% of total", "GL lines", "Top spenders"])
        r += 1
        first = r
        named = window[window["vendor"] != NO_MERCHANT]
        v = named.groupby(["vendor", "vendor_type"])["amount"].agg(["sum", "size"]).reset_index() \
            .sort_values("sum", ascending=False)
        v = v[v["sum"].round(2) != 0]
        top, rest = v.head(20), v.iloc[20:]
        tot_r = first + len(top) + 2
        for rank, row in enumerate(top.itertuples(index=False), start=1):
            d = named[named["vendor"] == row.vendor]
            s = d.groupby("person")["amount"].sum().sort_values(ascending=False).head(3)
            spenders = "; ".join(f"{k} ({x:,.0f})" for k, x in s.items())
            for c, val in ((1, rank), (2, row.vendor), (3, row.vendor_type), (6, int(row.size)), (7, spenders)):
                ws.cell(r, c, val).font = _f()
            _num(ws, r, 4, row.sum, MONEY2)
            _num(ws, r, 5, f'=IF($D${tot_r}=0,"-",D{r}/$D${tot_r})', PCT)
            r += 1
        ws.cell(r, 2, f"All other vendors ({len(rest)})").font = _f()
        _num(ws, r, 4, rest["sum"].sum() if len(rest) else 0, MONEY2)
        _num(ws, r, 5, f'=IF($D${tot_r}=0,"-",D{r}/$D${tot_r})', PCT)
        ws.cell(r, 6, int(rest["size"].sum()) if len(rest) else 0)
        r += 1
        nm = window[window["vendor"] == NO_MERCHANT]
        ws.cell(r, 2, NO_MERCHANT).font = _f(italic=True)
        ws.cell(r, 3, "Expense reimbursement").font = _f()
        _num(ws, r, 4, nm["amount"].sum(), MONEY2)
        _num(ws, r, 5, f'=IF($D${tot_r}=0,"-",D{r}/$D${tot_r})', PCT)
        ws.cell(r, 6, len(nm))
        r += 1
        _total_row(ws, r, 2, "Total", [4, 6], first, r - 1, MONEY2)
        ws.cell(r, 6).number_format = "0"
        _num(ws, r, 5, f"=SUM(E{first}:E{r - 1})", PCT, bold=True)
        r += 1
        ws.cell(r, 2, "Check: total ties to Summary tab").font = _f(italic=True, color="666666")
        ws.cell(r, 4, f"=IF(ABS(D{r - 1}-Summary!{summary_col}{te_total_row})<0.01,{CHECK})").font = \
            _f(bold=True, color="006100")
        r += 3
    _widths(ws, [7, 34, 18, 14, 11, 14, 60])
    ws.freeze_panes = "A6"


# ---------------------------------------------------------------- Payroll and BTL

def _payroll_component(row) -> str:
    kind = {"Payroll": "payroll run", "Supplier Invoice": "supplier invoice", "Manual Entry": "manual journal"}
    return f"{row['account_name']} - {kind.get(row['daybook'], str(row['daybook']).lower())}"


def _payroll_tab(wb, ctx, payroll, dept_names, accounts) -> dict:
    p, months = ctx["period"], ctx["months"]
    ws = wb.create_sheet("Payroll")
    _title(ws, f"{ctx['owner']} - Payroll (actuals) - above the line", ctx["subtitle"], [
        f"Payroll = GL accounts {', '.join(accounts or [])} (client.yaml: opex_packs payroll_accounts), above the line. "
        "Actuals only - the budget has no payroll. Below-the-line payroll is on the BTL tab."])
    ws["A5"] = "Monthly by GL account"
    ws["A5"].font = _f(bold=True)
    names = [pd.Timestamp(m + "-01").strftime("%b") for m in months]
    _head(ws, 6, ["GL Account", "Description"] + names + ["YTD"])
    accts = payroll.groupby(["gl_account", "account_name"])["amount"].sum().reset_index().sort_values("gl_account") \
        if len(payroll) else pd.DataFrame(columns=["gl_account", "account_name"])
    r = 7
    for a in accts.itertuples(index=False):
        ws.cell(r, 1, _x(a.gl_account)).font = _f()
        ws.cell(r, 2, a.account_name).font = _f()
        d = payroll[payroll["gl_account"] == a.gl_account]
        for j, m in enumerate(months):
            _num(ws, r, 3 + j, _month_sum(d, m))
        last = ws.cell(r, 2 + len(months)).column_letter
        _num(ws, r, 3 + len(months), f"=SUM(C{r}:{last}{r})", bold=True)
        r += 1
    tot = r
    _total_row(ws, r, 1, "Total payroll", list(range(3, 4 + len(months))), 7, r - 1)
    r += 1
    ws.cell(r, 1, "Cumulative YTD").font = _f(italic=True)
    for j in range(len(months)):
        col = ws.cell(r, 3 + j).column_letter
        _num(ws, r, 3 + j, f"=SUM($C{tot}:{col}{tot})")
    ytd_col = ws.cell(tot, 3 + len(months)).column_letter
    r += 3
    ws.cell(r, 1, f"By GL account - {ctx['month_label']} and YTD").font = _f(bold=True)
    r += 1
    _head(ws, r, ["GL Account", "Description", "Month", "YTD", "GL lines (YTD)"])
    r += 1
    first = r
    for a in accts.itertuples(index=False):
        d = payroll[payroll["gl_account"] == a.gl_account]
        ws.cell(r, 1, _x(a.gl_account)).font = _f()
        ws.cell(r, 2, a.account_name).font = _f()
        _num(ws, r, 3, _month_sum(d, p))
        _num(ws, r, 4, d["amount"].sum())
        ws.cell(r, 5, len(d))
        r += 1
    acct_total = r
    _total_row(ws, r, 1, "Total", [3, 4, 5], first, r - 1)
    ws.cell(r, 5).number_format = "0"
    _check(ws, r + 1, "Check: ties to monthly table", f"ABS(D{acct_total}-{ytd_col}{tot})<0.01")
    r += 4
    ws.cell(r, 1, "By payroll component (GL account and how it was posted)").font = _f(bold=True)
    r += 1
    _head(ws, r, ["Component", "", "Month", "YTD", "GL lines (YTD)"])
    r += 1
    first = r
    if len(payroll):
        comp = payroll.assign(component=payroll.apply(_payroll_component, axis=1))
        for name, d in comp.groupby("component"):
            ws.cell(r, 1, name).font = _f()
            _num(ws, r, 3, _month_sum(d, p))
            _num(ws, r, 4, d["amount"].sum())
            ws.cell(r, 5, len(d))
            r += 1
    _total_row(ws, r, 1, "Total", [3, 4, 5], first, r - 1)
    ws.cell(r, 5).number_format = "0"
    _check(ws, r + 1, "Check: ties to GL account total", f"ABS(D{r}-D{acct_total})<0.01")
    r += 4
    ws.cell(r, 1, "By cost center").font = _f(bold=True)
    r += 1
    _head(ws, r, ["Cost Center", "Description", "Month", "YTD", "GL lines (YTD)"])
    r += 1
    first = r
    for cc, d in payroll.groupby("cost_center") if len(payroll) else []:
        ws.cell(r, 1, _x(cc)).font = _f()
        ws.cell(r, 2, dept_names.get(str(cc), "")).font = _f()
        _num(ws, r, 3, _month_sum(d, p))
        _num(ws, r, 4, d["amount"].sum())
        ws.cell(r, 5, len(d))
        r += 1
    _total_row(ws, r, 1, "Total", [3, 4, 5], first, r - 1)
    ws.cell(r, 5).number_format = "0"
    _check(ws, r + 1, "Check: ties to GL account total", f"ABS(D{r}-D{acct_total})<0.01")
    _widths(ws, [16, 34] + [12] * (len(months) + 1))
    ws.freeze_panes = "C7"
    return {"month_cell": f"C{acct_total}", "ytd_cell": f"D{acct_total}", "monthly_total_row": tot}


def _btl_tab(wb, ctx, btl, projects) -> dict:
    p = ctx["period"]
    ws = wb.create_sheet("BTL")
    _title(ws, f"{ctx['owner']} - Below the line (projects flagged BTL)", ctx["subtitle"], [
        f"BTL = lines whose project is in client.yaml opex_packs btl_projects ({', '.join(projects or []) or 'none'}). "
        "Excluded from the Summary, Top Suppliers, Payroll and YTD Transactions tabs. All accounts and suppliers shown."])
    ws["A5"] = "By GL account"
    ws["A5"].font = _f(bold=True)
    _head(ws, 6, ["GL Account", "Description", "Type", "Month", "YTD", "GL lines (YTD)"])
    r = 7
    for (acct, name), d in btl.groupby(["gl_account", "account_name"]) if len(btl) else []:
        for c, v in ((1, acct), (2, name), (3, "Payroll" if d["payroll"].iloc[0] else "Opex"), (6, len(d))):
            ws.cell(r, c, _x(v)).font = _f()
        _num(ws, r, 4, _month_sum(d, p))
        _num(ws, r, 5, d["amount"].sum())
        r += 1
    acct_total = r
    _total_row(ws, r, 1, "Total", [4, 5, 6], 7, r - 1)
    ws.cell(r, 6).number_format = "0"
    if btl.empty:
        ws.cell(r + 1, 1, "No below-the-line lines in this pack.").font = _f(italic=True)
    r += 3
    ws.cell(r, 1, "By project").font = _f(bold=True)
    r += 1
    _head(ws, r, ["Project", "Report lines", "", "Month", "YTD", "GL lines (YTD)"])
    r += 1
    first = r
    for proj, d in btl.groupby("project") if len(btl) else []:
        ws.cell(r, 1, _x(proj)).font = _f()
        ws.cell(r, 2, ", ".join(sorted(d["report_line"].unique()))).font = _f()
        _num(ws, r, 4, _month_sum(d, p))
        _num(ws, r, 5, d["amount"].sum())
        ws.cell(r, 6, len(d))
        r += 1
    _total_row(ws, r, 1, "Total", [4, 5, 6], first, r - 1)
    ws.cell(r, 6).number_format = "0"
    _check(ws, r + 1, "Check: ties to GL account total", f"ABS(E{r}-E{acct_total})<0.01")
    r += 4
    sup = _supplier_stats(btl[btl["has_supplier"]]) if len(btl) else pd.DataFrame()
    ws.cell(r, 1, f"By supplier - all {len(sup)} suppliers").font = _f(bold=True)
    r += 1
    _head(ws, r, ["Supplier", "Supplier ID", "", "Month", "YTD", "GL lines (YTD)"])
    r += 1
    first = r
    month = btl[btl["period"] == p].groupby("who")["amount"].sum() if len(btl) else pd.Series(dtype=float)
    for name, row in sup.sort_values("spend", ascending=False).iterrows() if len(sup) else []:
        ws.cell(r, 1, name).font = _f()
        ws.cell(r, 2, _x(row["supplier_id"])).font = _f()
        _num(ws, r, 4, month.get(name, 0.0))
        _num(ws, r, 5, row["spend"])
        ws.cell(r, 6, int(row["lines"]))
        r += 1
    if len(btl):
        nos = btl[~btl["has_supplier"]].groupby("who")["amount"].agg(["sum", "size"])
        for name in NO_SUPPLIER_ORDER:
            if name in nos.index:
                ws.cell(r, 1, f"({name})").font = _f(italic=True)
                _num(ws, r, 4, month.get(name, 0.0))
                _num(ws, r, 5, nos.loc[name, "sum"])
                ws.cell(r, 6, int(nos.loc[name, "size"]))
                r += 1
    _total_row(ws, r, 1, "Total", [4, 5, 6], first, r - 1)
    ws.cell(r, 6).number_format = "0"
    _check(ws, r + 1, "Check: ties to GL account total", f"ABS(E{r}-E{acct_total})<0.01")
    _widths(ws, [36, 40, 10, 13, 13, 13])
    return {"month_cell": f"D{acct_total}", "ytd_cell": f"E{acct_total}"}


# ---------------------------------------------------------------- Trend and transactions

def _trend_tab(wb, ctx, opex, bud, lines):
    months = ctx["months"]
    ws = wb.create_sheet("Monthly Trend")
    _title(ws, f"{ctx['owner']} - Monthly actuals by report line", ctx["subtitle"])
    _head(ws, 4, ["Report line"] + [pd.Timestamp(m + "-01").strftime("%b") for m in months] + ["YTD"])
    r = 5
    for line in lines:
        d = opex[opex["report_line"] == line]
        ws.cell(r, 1, line).font = _f()
        for j, m in enumerate(months):
            _num(ws, r, 2 + j, _month_sum(d, m))
        last = ws.cell(r, 1 + len(months)).column_letter
        _num(ws, r, 2 + len(months), f"=SUM(B{r}:{last}{r})", bold=True)
        r += 1
    _total_row(ws, r, 1, "Total actual", list(range(2, 3 + len(months))), 5, r - 1)
    act = r
    r += 1
    ws.cell(r, 1, "Total budget").font = _f(bold=True)
    for j, m in enumerate(months):
        _num(ws, r, 2 + j, float(bud.loc[bud["period"] == m, "budget"].sum()), bold=True)
    last = ws.cell(r, 1 + len(months)).column_letter
    _num(ws, r, 2 + len(months), f"=SUM(B{r}:{last}{r})", bold=True)
    r += 1
    ws.cell(r, 1, "Variance (budget - actual)").font = _f(bold=True)
    for j in range(len(months) + 1):
        col = ws.cell(r, 2 + j).column_letter
        _num(ws, r, 2 + j, f"={col}{r - 1}-{col}{act}", bold=True)
    _widths(ws, [36] + [12] * (len(months) + 1))
    ws.freeze_panes = "B5"


TX_COLUMNS = ["Section", "ELT Owner", "Budget Category", "Period", "Posting Date", "Cost Center",
              "Cost Center Description", "Report Line", "GL Account", "Supplier / source", "Supplier ID",
              "Description", "Posting Description", "Daybook", "Voucher", "Supplier Classification", "Project",
              "Amount ($)"]


def _ytd_transactions(wb, ctx, opex, dept_names):
    ws = wb.create_sheet("YTD Transactions")
    _head(ws, 1, TX_COLUMNS)
    tx = opex.sort_values(["period", "posting_date", "report_line"])
    for i, t in enumerate(tx.itertuples(index=False), start=2):
        posted = pd.to_datetime(t.posting_date, errors="coerce")
        # card charges have no supplier; naming the cardholder lets the agent explain T&E by person
        source = f"Corporate card - {t.person}" if getattr(t, "te_source", None) == "Corporate card" else t.who
        vals = ["Opex", ctx["owner"], ctx["category"], t.period, posted.to_pydatetime() if pd.notna(posted) else None,
                t.cost_center, dept_names.get(str(t.cost_center), ""), t.report_line, t.gl_account, source,
                t.supplier_id, t.description, t.description, t.daybook, t.voucher, t.supplier_class, t.project,
                round(float(t.amount), 2)]
        for c, v in enumerate(vals, start=1):
            ws.cell(i, c, _x(v))
        ws.cell(i, 5).number_format = "mm/dd/yyyy"
        ws.cell(i, 18).number_format = MONEY2
    _widths(ws, [7, 14, 22, 9, 12, 9, 22, 30, 10, 34, 11, 40, 40, 16, 13, 16, 10, 12])
    ws.freeze_panes = "A2"


TE_COLUMNS = ["ELT Owner", "Period", "Posting Date", "Report Line", "Person / payee", "Source", "Merchant / detail",
              "Vendor (grouped)", "Vendor type", "Event code", "Program (Project Description)", "Project",
              "Posting batch", "Line Description", "Cost Center", "Voucher", "Amount ($)"]


def _te_transactions(wb, ctx, te, dept_names):
    ws = wb.create_sheet("T&E Transactions")
    _head(ws, 1, TE_COLUMNS)
    tx = te.sort_values(["person", "posting_date"]) if len(te) else te
    for i, t in enumerate(tx.itertuples(index=False), start=2):
        posted = pd.to_datetime(t.posting_date, errors="coerce")
        merchant = _clean_merchant(str(t.merchant)) if t.te_source == "Corporate card" else t.merchant
        vals = [ctx["owner"], t.period, posted.to_pydatetime() if pd.notna(posted) else None, t.report_line, t.person,
                "Corporate card" if t.te_source == "Corporate card" else "Expense report / invoice", merchant,
                t.vendor, t.vendor_type, None, None, t.project, t.voucher, t.description, t.cost_center, t.voucher,
                round(float(t.amount), 2)]
        for c, v in enumerate(vals, start=1):
            ws.cell(i, c, _x(v))
        ws.cell(i, 3).number_format = "mm/dd/yyyy"
        ws.cell(i, 17).number_format = MONEY2
    _widths(ws, [14, 9, 12, 28, 20, 22, 30, 24, 16, 10, 14, 10, 14, 40, 10, 13, 12])
    ws.freeze_panes = "A2"


# ---------------------------------------------------------------- consolidated extras

def _by_department(wb, ctx, opex, bud, dept_names, summary_total_row):
    p = ctx["period"]
    ws = wb.create_sheet("By Department")
    _title(ws, f"{ctx['owner']} - Operating expenses by department (non-payroll, above the line)", ctx["subtitle"])
    _head(ws, 4, ["Department", "Month actual", "Month budget", "Variance", "Var %", "YTD actual", "YTD budget",
                  "Variance", "Var %", "Full-year budget", "Budget remaining"], wrap=True)
    codes = sorted(set(opex["cost_center"].dropna().astype(str)) | set(bud["cost_center"].dropna().astype(str)))
    r = 5
    for code in codes:
        t, b = opex[opex["cost_center"].astype(str) == code], bud[bud["cost_center"].astype(str) == code]
        ws.cell(r, 1, f"{code} {dept_names.get(code, '(no department)')}").font = _f()
        for c, v in ((2, _month_sum(t, p)), (3, b.loc[b["period"] == p, "budget"].sum()), (6, t["amount"].sum()),
                     (7, b.loc[b["period"] <= p, "budget"].sum()), (10, b["budget"].sum())):
            _num(ws, r, c, float(v))
        _var(ws, r)
        r += 1
    ws.cell(r, 1, "Total").font = _f(bold=True)
    for c in (2, 3, 6, 7, 10):
        col = ws.cell(r, c).column_letter
        _num(ws, r, c, f"=SUM({col}5:{col}{r - 1})", bold=True)
    _var(ws, r, bold=True)
    for c in range(1, 12):
        ws.cell(r, c).border = TOP
    _check(ws, r + 2, "Check: ties to the Summary tab",
           f"AND(ABS(B{r}-Summary!B{summary_total_row})<0.01,ABS(F{r}-Summary!F{summary_total_row})<0.01)")
    _widths(ws, [30] + [13] * 10)
    ws.freeze_panes = "B5"


def _prefill_commentary(path: Path, materiality) -> None:
    """Draft commentary for each material variance, by the agent in Rules mode (no AI needed)."""
    from opex_agent.agent import investigate
    from opex_agent.llm import RulesBackend
    from opex_agent.pack import load_pack
    from opex_agent.tools import list_variances
    from opex_agent.writeback import write_commentary
    pack = load_pack(path, "label")
    table = list_variances(pack, "month", *materiality).table
    material = table[table["material"]]
    if material.empty:
        return
    notes = {row["line"]: investigate(pack, row["line"], RulesBackend()).explanation for _, row in material.iterrows()}
    path.write_bytes(write_commentary(path.read_bytes(), notes))
