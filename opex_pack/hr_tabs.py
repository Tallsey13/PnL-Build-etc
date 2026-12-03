# Outcome: Opex packs, HR tabs (Plan: Data beyond the GL - payroll register). Map: FP-05, LD-01.
"""Headcount, People Moves and Payroll Bridge tabs, from the client's HR workbook (client.yaml: hr).

  Headcount       month-end headcount walk (hires, leavers, transfers), plan and open roles, turnover,
                  payroll cost per head, closing headcount by department
  People Moves    moves by month, their annual salary run-rate impact, merit increases, every move listed
  Payroll Bridge  month-on-month payroll walk: hires, leavers, transfers, promotions, merit, employer taxes,
                  other pay changes and GL journals not in the register; ties to the Payroll tab; and the
                  register vs the GL

The register is matched to the GL by department (Charged Department) and month. Headcount uses each
employee's home department at month end, applying hires, transfers and leavers from the Events tab.
"""
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

FONT = "Arial"
MONEY = '#,##0;[Red](#,##0);"-"'
FILL = PatternFill("solid", fgColor="1F3864")
TOP = Border(top=Side(style="thin"))
CHECK = '"Ties","DOES NOT TIE"'
MOVES = ["Hire", "Leaver - Voluntary", "Leaver - Involuntary", "Promotion", "Transfer in", "Transfer out",
         "Merit increase"]


def _f(**kw):
    return Font(name=FONT, size=kw.pop("size", 10), **kw)


def _code(v):
    try:
        return str(int(float(v)))
    except (TypeError, ValueError):
        return None


def for_departments(hr: dict | None, codes: list) -> dict | None:
    """The HR tables, with the pack's department codes attached."""
    if not hr or "employees" not in hr:
        return None
    return dict(hr, codes={str(c) for c in codes})


# ---------------------------------------------------------------- who is where

def _home_department(hr: dict, date: pd.Timestamp) -> pd.DataFrame:
    """Each employee employed at `date` (month end), with their department and salary then."""
    emp = hr["employees"]
    ev = hr.get("events", pd.DataFrame(columns=["Effective Date", "Employee ID"])).copy()
    ev["Effective Date"] = pd.to_datetime(ev["Effective Date"])
    rows = []
    for e in emp.to_dict("records"):
        hire = pd.to_datetime(e["Hire Date"])
        term = pd.to_datetime(e["Termination Date"]) if pd.notna(e.get("Termination Date")) else None
        if hire > date or (term is not None and term <= date):
            continue
        mine = ev[ev["Employee ID"] == e["Employee ID"]].sort_values("Effective Date")
        if len(mine) and pd.notna(mine.iloc[0]["From Department"]):
            dept, sal = _code(mine.iloc[0]["From Department"]), mine.iloc[0]["From Salary"]
        else:
            dept, sal = _code(e["Department"]), e["Annual Salary"]
        done = mine[mine["Effective Date"] <= date]
        if len(done):
            last = done.iloc[-1]
            dept = _code(last["To Department"]) or dept
            sal = last["To Salary"] if pd.notna(last["To Salary"]) else sal
        rows.append({"Employee ID": e["Employee ID"], "Name": e["Name"], "dept": dept, "salary": float(sal)})
    return pd.DataFrame(rows, columns=["Employee ID", "Name", "dept", "salary"])


def _moves(hr: dict, year: str, period: str) -> pd.DataFrame:
    """This year's moves touching the pack's departments, from the pack's point of view."""
    ev = hr.get("events", pd.DataFrame()).copy()
    if ev.empty:
        return pd.DataFrame(columns=["date", "month", "move", "employee", "from_title", "to_title", "from_dept",
                                     "to_dept", "from_salary", "to_salary", "change"])
    ev["Effective Date"] = pd.to_datetime(ev["Effective Date"])
    ev = ev[(ev["Effective Date"] >= f"{year}-01-01")
            & (ev["Effective Date"] < pd.Period(period, "M").end_time)]
    codes = hr["codes"]
    out = []
    for e in ev.to_dict("records"):
        fd, td = _code(e["From Department"]), _code(e["To Department"])
        move = e["Move"]
        if fd and td and fd != td:                      # a transfer, seen from this pack's side
            if (fd in codes) == (td in codes):          # both inside the pack, or neither: not a move for it
                continue
            move = "Transfer out" if fd in codes else "Transfer in"
        elif not ((fd and fd in codes) or (td and td in codes)):
            continue
        fs = float(e["From Salary"]) if pd.notna(e["From Salary"]) else 0.0
        ts = float(e["To Salary"]) if pd.notna(e["To Salary"]) else 0.0
        change = {"Hire": ts, "Transfer in": ts, "Transfer out": -fs}.get(move, -fs if move.startswith("Leaver")
                                                                      else ts - fs)
        out.append({"date": e["Effective Date"], "month": e["Effective Date"].strftime("%Y-%m"), "move": move,
                    "employee": e["Employee"], "from_title": e["From Title"], "to_title": e["To Title"],
                    "from_dept": fd, "to_dept": td, "from_salary": fs or None, "to_salary": ts or None,
                    "change": change})
    return pd.DataFrame(out)


# ---------------------------------------------------------------- writing

def _head(ws, r, heads):
    for c, h in enumerate(heads, start=1):
        cell = ws.cell(r, c, h)
        cell.font = _f(bold=True, color="FFFFFF")
        cell.fill = FILL
        cell.alignment = Alignment(horizontal="left" if c == 1 else "center", wrap_text=True)


def _title(ws, title, subtitle, note):
    ws["A1"] = title
    ws["A1"].font = _f(bold=True, size=14)
    ws["A2"] = subtitle
    ws["A3"] = note
    ws["A3"].font = _f(italic=True, color="666666")


def write(wb, ctx, hr: dict, payroll: pd.DataFrame, pay: dict) -> None:
    months, period = ctx["months"], ctx["period"]
    year = period[:4]
    codes = hr["codes"]
    names = [pd.Timestamp(m + "-01").strftime("%b") for m in months]
    ends = [pd.Period(m, "M").end_time.normalize() for m in months]
    opening_date = pd.Timestamp(f"{int(year) - 1}-12-31")
    rosters = {d: _home_department(hr, d) for d in [opening_date] + ends}

    def headcount(d, dept=None):
        r = rosters[d]
        r = r[r["dept"].isin(codes)] if dept is None else r[r["dept"] == dept]
        return len(r)

    moves = _moves(hr, year, period)
    count = lambda move, m: int(((moves["move"] == move) & (moves["month"] == m)).sum()) if len(moves) else 0  # noqa: E731
    leaver = lambda m: int((moves["move"].str.startswith("Leaver") & (moves["month"] == m)).sum()) if len(moves) else 0  # noqa: E731

    # ------------------------------------------------------------ Headcount
    ws = wb.create_sheet("Headcount")
    _title(ws, f"{ctx['owner']} - Headcount", ctx["subtitle"],
           "Headcount at month end (leavers drop off in the month of their last day). Built from the HR "
           "workbook's Employees and Events tabs; plan from its Headcount Plan tab; cost from the Payroll tab.")
    ws["A5"] = "Headcount walk"
    ws["A5"].font = _f(bold=True)
    _head(ws, 6, [""] + names + ["YTD"])
    n = len(months)
    last = ws.cell(6, 1 + n).column_letter
    ytd = ws.cell(6, 2 + n).column_letter
    walk = [("Opening headcount", None), ("+ Hires", "Hire"), ("- Leavers", "leaver"),
            ("+ Transfers in", "Transfer in"), ("- Transfers out", "Transfer out")]
    for i, (label, key) in enumerate(walk):
        r = 7 + i
        ws.cell(r, 1, label).font = _f()
        for j, m in enumerate(months):
            col = ws.cell(r, 2 + j).column_letter
            if key is None:
                v = headcount(opening_date) if j == 0 else f"={ws.cell(12, 1 + j).column_letter}12"
            elif key == "leaver":
                v = -leaver(m)
            else:
                v = count(key, m) * (-1 if label.startswith("-") else 1)
            ws.cell(r, 2 + j, v).font = _f()
        ws.cell(r, 2 + n, "=B7" if key is None else f"=SUM(B{r}:{last}{r})").font = _f(bold=True)
    ws.cell(12, 1, "Closing headcount").font = _f(bold=True)
    for j in range(n + 1):
        col = ws.cell(12, 2 + j).column_letter
        ws.cell(12, 2 + j, f"=SUM({col}7:{col}11)").font = _f(bold=True)
        ws.cell(12, 2 + j).border = TOP
    ws.cell(13, 1, "Closing per HR file (Employees / Events)").font = _f(italic=True)
    for j, d in enumerate(ends):
        ws.cell(13, 2 + j, headcount(d)).font = _f(italic=True)
    ws.cell(13, 2 + n, f"={last}13")
    ws.cell(14, 1, "Check").font = _f(italic=True, color="666666")
    for j in range(n + 1):
        col = ws.cell(14, 2 + j).column_letter
        ws.cell(14, 2 + j, f"=IF({col}12={col}13,{CHECK})").font = _f(bold=True, color="006100")
    plan = hr.get("headcount_plan", pd.DataFrame(columns=["Period", "Department", "Planned Headcount"]))
    plan = plan.assign(code=plan["Department"].map(_code))
    plan_for = lambda m, dept=None: int(plan[(plan["Period"].astype(str) == m) & (  # noqa: E731
        plan["code"].isin(codes) if dept is None else plan["code"] == dept)]["Planned Headcount"].sum())
    ws.cell(16, 1, "Headcount plan").font = _f()
    ws.cell(17, 1, "Open roles vs plan (plan - closing)").font = _f()
    for j, m in enumerate(months):
        col = ws.cell(16, 2 + j).column_letter
        ws.cell(16, 2 + j, plan_for(m))
        ws.cell(17, 2 + j, f"={col}16-{col}12")
    ws.cell(16, 2 + n, f"={last}16")
    ws.cell(17, 2 + n, f"={last}17")
    ws.cell(19, 1, "Leavers - voluntary").font = _f()
    ws.cell(20, 1, "Leavers - involuntary / other").font = _f()
    ws.cell(21, 1, "Turnover, annualised").font = _f()
    for j, m in enumerate(months):
        col = ws.cell(19, 2 + j).column_letter
        ws.cell(19, 2 + j, count("Leaver - Voluntary", m))
        ws.cell(20, 2 + j, f"=-{col}9-{col}19")
        ws.cell(21, 2 + j, f'=IF(AVERAGE({col}7,{col}12)=0,"-",-{col}9/AVERAGE({col}7,{col}12)*12)').number_format \
            = "0.0%"
    ws.cell(19, 2 + n, f"=SUM(B19:{last}19)")
    ws.cell(20, 2 + n, f"=SUM(B20:{last}20)")
    ws.cell(21, 2 + n, f'=IF(AVERAGE(B7,{last}12)=0,"-",-{ytd}9/AVERAGE(B7,{last}12)*12/{n})').number_format = "0.0%"
    ws.cell(23, 1, "Payroll cost - above the line (Payroll tab)").font = _f()
    ws.cell(24, 1, "Payroll cost per head, monthly").font = _f()
    for j in range(n):
        col = ws.cell(23, 2 + j).column_letter
        pcol = ws.cell(1, 3 + j).column_letter                     # Payroll tab months start in column C
        ws.cell(23, 2 + j, f"=Payroll!{pcol}{pay['monthly_total_row']}").number_format = MONEY
        ws.cell(24, 2 + j, f'=IF(AVERAGE({col}7,{col}12)=0,"-",{col}23/AVERAGE({col}7,{col}12))').number_format = MONEY
    ws.cell(23, 2 + n, f"=SUM(B23:{last}23)").number_format = MONEY
    ws.cell(24, 2 + n, f'=IF(AVERAGE(B7,{last}12)=0,"-",{ytd}23/AVERAGE(B7,{last}12)/{n})').number_format = MONEY
    ws.cell(26, 1, "Closing headcount by department").font = _f(bold=True)
    _head(ws, 27, ["Department"] + names + [f"Plan {names[-1]}", "Open roles"])
    r = 28
    depts = sorted(codes)
    for dept in depts:
        ws.cell(r, 1, dept).font = _f()
        for j, d in enumerate(ends):
            ws.cell(r, 2 + j, headcount(d, dept))
        ws.cell(r, 2 + n, plan_for(months[-1], dept))
        ws.cell(r, 3 + n, f"={ws.cell(r, 2 + n).column_letter}{r}-{last}{r}")
        r += 1
    ws.cell(r, 1, "Total").font = _f(bold=True)
    for j in range(n + 2):
        col = ws.cell(r, 2 + j).column_letter
        ws.cell(r, 2 + j, f"=SUM({col}28:{col}{r - 1})").font = _f(bold=True)
        ws.cell(r, 2 + j).border = TOP
    ws.cell(r + 1, 1, "Check: total ties to the headcount walk").font = _f(italic=True, color="666666")
    ws.cell(r + 1, 3, f"=IF(ABS({last}{r}-{last}12)<0.01,{CHECK})").font = _f(bold=True, color="006100")
    ws.cell(r + 2, 1, "Check: plan ties to the headcount plan row").font = _f(italic=True, color="666666")
    ws.cell(r + 2, 3, f"=IF(ABS({ws.cell(r, 2 + n).column_letter}{r}-{last}16)<0.01,{CHECK})").font = \
        _f(bold=True, color="006100")
    ws.column_dimensions["A"].width = 40
    ws.freeze_panes = "B7"

    # ------------------------------------------------------------ People Moves
    wm = wb.create_sheet("People Moves")
    _title(wm, f"{ctx['owner']} - People Moves", ctx["subtitle"],
           "From the HR workbook's Events tab. Run-rate = annual salary added (+) or removed (-), before taxes and "
           "benefits. Transfers count only when someone moves into or out of this pack's departments.")
    wm["A5"] = "Moves by month (count)"
    wm["A5"].font = _f(bold=True)
    _head(wm, 6, [""] + names + ["YTD"])
    for i, move in enumerate(MOVES):
        r = 7 + i
        wm.cell(r, 1, move).font = _f()
        for j, m in enumerate(months):
            wm.cell(r, 2 + j, count(move, m))
        wm.cell(r, 2 + n, f"=SUM(B{r}:{last}{r})").font = _f(bold=True)
    r = 8 + len(MOVES)
    wm.cell(r, 1, "Annualised salary run-rate impact").font = _f(bold=True)
    _head(wm, r + 1, [""] + names + ["YTD"])
    first = r + 2
    for i, move in enumerate(MOVES):
        rr = first + i
        wm.cell(rr, 1, move).font = _f()
        for j, m in enumerate(months):
            v = float(moves.loc[(moves["move"] == move) & (moves["month"] == m), "change"].sum()) if len(moves) else 0
            wm.cell(rr, 2 + j, round(v, 2)).number_format = MONEY
        wm.cell(rr, 2 + n, f"=SUM(B{rr}:{last}{rr})").number_format = MONEY
    net = first + len(MOVES)
    wm.cell(net, 1, "Net change in salary run-rate").font = _f(bold=True)
    for j in range(n + 1):
        col = wm.cell(net, 2 + j).column_letter
        c = wm.cell(net, 2 + j, f"=SUM({col}{first}:{col}{net - 1})")
        c.number_format, c.font, c.border = MONEY, _f(bold=True), TOP
    r = net + 2
    wm.cell(r, 1, "Merit increases").font = _f(bold=True)
    _head(wm, r + 1, ["Month", "Employees", "Annual increase", "Average %"])
    r += 2
    merit = moves[moves["move"] == "Merit increase"] if len(moves) else moves
    for m, d in merit.groupby("month") if len(merit) else []:
        wm.cell(r, 1, pd.Timestamp(m + "-01").strftime("%b %Y"))
        wm.cell(r, 2, len(d))
        wm.cell(r, 3, round(float(d["change"].sum()), 2)).number_format = MONEY
        wm.cell(r, 4, float((d["change"] / d["from_salary"]).mean())).number_format = "0.0%"
        r += 1
    r += 1
    listed = moves[moves["move"] != "Merit increase"] if len(moves) else moves
    wm.cell(r, 1, f"Every move this year (excluding merit increases) - {len(listed)}").font = _f(bold=True)
    _head(wm, r + 1, ["Effective date", "Move", "Employee", "From title", "To title", "From dept", "To dept",
                      "From salary", "To salary", "Annual change", "Monthly run-rate"])
    r += 2
    for e in listed.sort_values("date").itertuples(index=False) if len(listed) else []:
        vals = [e.date.to_pydatetime(), e.move, e.employee, e.from_title, e.to_title, e.from_dept, e.to_dept,
                e.from_salary, e.to_salary]
        for c, v in enumerate(vals, start=1):
            wm.cell(r, c, None if (v is None or (isinstance(v, float) and pd.isna(v))) else v).font = _f()
        wm.cell(r, 1).number_format = "mm/dd/yyyy"
        fs, ts = f"N(H{r})", f"N(I{r})"
        formula = {"Hire": f"={ts}", "Transfer in": f"={ts}", "Transfer out": f"=-{fs}"}.get(
            e.move, f"=-{fs}" if e.move.startswith("Leaver") else f"={ts}-{fs}")
        wm.cell(r, 10, formula).number_format = MONEY
        wm.cell(r, 11, f"=J{r}/12").number_format = MONEY
        for c in (8, 9):
            wm.cell(r, c).number_format = MONEY
        r += 1
    for col, w in zip("ABCDEFGHIJK", (16, 20, 22, 26, 26, 10, 10, 13, 13, 13, 14)):
        wm.column_dimensions[col].width = w

    # ------------------------------------------------------------ Payroll Bridge
    _bridge(wb, ctx, hr, payroll, pay, moves, months, names)


def _bridge(wb, ctx, hr, payroll, pay, moves, months, names):
    codes = hr["codes"]
    reg = hr.get("payroll_register", pd.DataFrame())
    reg = reg[reg["Charged Department"].map(_code).isin(codes)] if len(reg) else reg
    reg = reg.assign(month=reg["Period"].astype(str)) if len(reg) else reg
    cost = reg.groupby(["Employee ID", "month", "Component"])["Amount"].sum().unstack(["month"]).fillna(0) \
        if len(reg) else pd.DataFrame()
    gl_total = {m: float(payroll.loc[payroll["period"] == m, "amount"].sum()) for m in months}
    runs = {m: float(payroll.loc[(payroll["period"] == m) & (payroll["daybook"] == "Payroll"), "amount"].sum())
            for m in months}
    register = {m: float(reg.loc[reg["month"] == m, "Amount"].sum()) if len(reg) else 0.0 for m in months}
    journals = {m: gl_total[m] - runs[m] for m in months}

    def emp_cost(emp, m, comp=None):
        if cost.empty or m not in cost.columns:
            return 0.0
        rows = cost.loc[emp] if emp in cost.index.get_level_values(0) else None
        if rows is None:
            return 0.0
        return float(rows[m].sum() if comp is None else rows[m].get(comp, 0.0))

    employees = sorted(set(reg["Employee ID"])) if len(reg) else []
    emp_moves = hr.get("events", pd.DataFrame())
    emp_moves = emp_moves.assign(month=pd.to_datetime(emp_moves["Effective Date"]).dt.strftime("%Y-%m")) \
        if len(emp_moves) else emp_moves
    labels = ["Hires (incl. full-month effect of last month's hires)", "Leavers (incl. final part-month)",
              "Transfers in / (out)", "Promotions", "Merit increases", "Bonus", "Overtime", "Severance",
              "Employer taxes & benefits", "Other pay changes (proration, FTE, timing)",
              "Payroll journals & allocations (not in register)", "Unreconciled (GL vs HR register)"]
    walk = {l: {} for l in labels}
    for i in range(1, len(months)):
        m, prev = months[i], months[i - 1]
        parts = dict.fromkeys(labels, 0.0)
        for emp in employees:
            now, before = emp_cost(emp, m), emp_cost(emp, prev)
            if now == 0 and before == 0:
                continue
            ev = emp_moves[(emp_moves["Employee ID"] == emp) & emp_moves["month"].isin([m, prev])] \
                if len(emp_moves) else emp_moves
            kinds = set(ev["Move"]) if len(ev) else set()
            if before == 0 or "Hire" in kinds:
                parts[labels[0]] += now - before
                continue
            if now == 0 or any(k.startswith("Leaver") for k in kinds):
                parts[labels[1]] += now - before
                continue
            if any(k.startswith("Transfer") for k in kinds):
                parts[labels[2]] += now - before
                continue
            pay_change = sum(emp_cost(emp, m, c) - emp_cost(emp, prev, c) for c in hr.get("pay_components", ["Pay"]))
            tax_change = (now - before) - pay_change
            this_month = set(ev.loc[ev["month"] == m, "Move"]) if len(ev) else set()
            target = labels[3] if "Promotion" in this_month else labels[4] if "Merit increase" in this_month \
                else labels[9]
            parts[target] += pay_change
            parts[labels[8]] += tax_change
        parts[labels[10]] = journals[m] - journals[prev]
        parts[labels[11]] = (gl_total[m] - gl_total[prev]) - sum(v for k, v in parts.items() if k != labels[11])
        for k, v in parts.items():
            walk[k][m] = round(v, 2)

    ws = wb.create_sheet("Payroll Bridge")
    _title(ws, f"{ctx['owner']} - Payroll Bridge - month on month (above the line)", ctx["subtitle"],
           "Hires and leavers take their whole change (pay + employer taxes); for everyone else base pay goes to "
           "promotions / merit / other and employer taxes to their own line. Journals = payroll GL entries not in "
           "the HR register (e.g. benefit invoices, commission accruals).")
    ws["A5"] = "Payroll walk"
    ws["A5"].font = _f(bold=True)
    bmonths = months[1:]
    if not bmonths:
        ws["A7"] = "The bridge starts in the second month of the year."
        return
    n = len(bmonths)
    _head(ws, 6, [""] + names[1:] + [f"{names[1]}-YTD"])
    last = ws.cell(6, 1 + n).column_letter
    ws.cell(7, 1, "Prior month payroll").font = _f(bold=True)
    for j, m in enumerate(bmonths):
        ws.cell(7, 2 + j, round(gl_total[months[j]], 2)).number_format = MONEY
    ws.cell(7, 2 + n, "=B7").number_format = MONEY
    for i, label in enumerate(labels):
        r = 8 + i
        ws.cell(r, 1, f"    {label}").font = _f()
        for j, m in enumerate(bmonths):
            ws.cell(r, 2 + j, walk[label].get(m, 0.0)).number_format = MONEY
        ws.cell(r, 2 + n, f"=SUM(B{r}:{last}{r})").number_format = MONEY
    tot = 8 + len(labels)
    ws.cell(tot, 1, "This month's payroll").font = _f(bold=True)
    ws.cell(tot + 1, 1, "Per Payroll tab").font = _f(italic=True)
    ws.cell(tot + 2, 1, "Check").font = _f(italic=True, color="666666")
    for j in range(n + 1):
        col = ws.cell(tot, 2 + j).column_letter
        c = ws.cell(tot, 2 + j, f"=SUM({col}7:{col}{tot - 1})")
        c.number_format, c.font, c.border = MONEY, _f(bold=True), TOP
        if j < n:
            pcol = ws.cell(1, 4 + j).column_letter                 # Payroll tab: Feb is column D
            ws.cell(tot + 1, 2 + j, f"=Payroll!{pcol}{pay['monthly_total_row']}").number_format = MONEY
        else:
            ws.cell(tot + 1, 2 + j, f"={last}{tot + 1}").number_format = MONEY
        ws.cell(tot + 2, 2 + j, f"=IF(ABS({col}{tot}-{col}{tot + 1})<0.01,{CHECK})").font = _f(bold=True, color="006100")
    r = tot + 4
    ws.cell(r, 1, "HR register vs GL payroll").font = _f(bold=True)
    _head(ws, r + 1, [""] + names + ["YTD"])
    nn = len(months)
    lastm = ws.cell(r + 1, 1 + nn).column_letter
    rows = [("Payroll register - employer cost", register), ("GL payroll runs", runs)]
    base = r + 2
    for i, (label, vals) in enumerate(rows):
        ws.cell(base + i, 1, label).font = _f()
        for j, m in enumerate(months):
            ws.cell(base + i, 2 + j, round(vals[m], 2)).number_format = MONEY
        ws.cell(base + i, 2 + nn, f"=SUM(B{base + i}:{lastm}{base + i})").number_format = MONEY
    d = base + 2
    ws.cell(d, 1, "Difference (should be zero)").font = _f(italic=True)
    ws.cell(d + 1, 1, "GL payroll journals & allocations").font = _f()
    ws.cell(d + 2, 1, "GL payroll total (Payroll tab)").font = _f(bold=True)
    for j, m in enumerate(months):
        col = ws.cell(d, 2 + j).column_letter
        ws.cell(d, 2 + j, f"={col}{base}-{col}{base + 1}").number_format = MONEY
        ws.cell(d + 1, 2 + j, round(journals[m], 2)).number_format = MONEY
        ws.cell(d + 2, 2 + j, f"={col}{base + 1}+{col}{d + 1}").number_format = MONEY
    for rr in (d, d + 1, d + 2):
        ws.cell(rr, 2 + nn, f"=SUM(B{rr}:{lastm}{rr})").number_format = MONEY
    ws.cell(d + 3, 1, "Check: GL payroll total ties to the Payroll tab (YTD)").font = _f(italic=True, color="666666")
    ytd_col = ws.cell(1, 3 + nn).column_letter
    ws.cell(d + 3, 3, f"=IF(ABS({ws.cell(d + 2, 2 + nn).column_letter}{d + 2}-Payroll!{ytd_col}"
                      f"{pay['monthly_total_row']})<0.01,{CHECK})").font = _f(bold=True, color="006100")
    ws.column_dimensions["A"].width = 52
    for j in range(nn + 1):
        ws.column_dimensions[ws.cell(1, 2 + j).column_letter].width = 12
    ws.freeze_panes = "B7"


# ---------------------------------------------------------------- Employees (optional, per owner)

DETAIL_LEVELS = ("none", "names", "pay")        # no tab | names, titles, dates | plus salary and payroll cost
DETAIL_LABELS = {"none": "No employee tab", "names": "Names and titles", "pay": "Names and pay"}


def detail_level(cfg: dict, owner: str, consolidated: bool = False) -> str:
    """How much of the Employees tab this owner's pack shows, from client.yaml:
        hr:
          employee_detail:
            default: names                 # none | names | pay
            consolidated: pay              # the finance pack (optional)
            owners: {Marcus Lee: none}     # per budget owner (optional)
    """
    spec = (cfg.get("hr") or {}).get("employee_detail") or {}
    owners = {str(k): v for k, v in (spec.get("owners") or {}).items()}
    level = owners.get(str(owner)) or (spec.get("consolidated") if consolidated else None) or spec.get("default", "names")
    return level if level in DETAIL_LEVELS else "names"


def employees_tab(wb, ctx, hr: dict, level: str) -> None:
    """One row per person in the pack's departments at any point this year: name, title, department, dates,
    status, and (level 'pay') annual salary and this month's and YTD payroll cost charged to the pack."""
    if level == "none" or not hr or "employees" not in hr:
        return
    months, period = ctx["months"], ctx["period"]
    codes = hr["codes"]
    ends = [pd.Period(m, "M").end_time.normalize() for m in months]
    opening = pd.Timestamp(f"{period[:4]}-01-01") - pd.Timedelta(days=1)
    seen, last_dept = {}, {}
    for d in [opening] + ends:
        r = _home_department(hr, d)
        for x in r[r["dept"].isin(codes)].to_dict("records"):
            seen[x["Employee ID"]] = x
    end_roster = _home_department(hr, ends[-1]).set_index("Employee ID")
    reg = hr.get("payroll_register", pd.DataFrame())
    if len(reg):
        reg = reg.assign(_dept=reg["Charged Department"].map(_code), _period=reg["Period"].astype(str).str[:7])
        reg = reg[reg["_dept"].isin(codes) & reg["_period"].isin(months)]
        for eid in reg["Employee ID"].unique():           # paid from the pack without being based in it
            seen.setdefault(eid, None)
    emp = hr["employees"].set_index("Employee ID")
    dept_names = ctx.get("dept_names", {})
    rows = []
    for eid in seen:
        e = emp.loc[eid] if eid in emp.index else None
        if isinstance(e, pd.DataFrame):
            e = e.iloc[0]
        hire = pd.to_datetime(e["Hire Date"]) if e is not None else pd.NaT
        term = pd.to_datetime(e.get("Termination Date")) if e is not None and pd.notna(e.get("Termination Date")) else pd.NaT
        now = end_roster.loc[eid] if eid in end_roster.index else None
        if now is not None and isinstance(now, pd.DataFrame):
            now = now.iloc[0]
        if now is None:
            status = f"Left {term:%b %Y}" if pd.notna(term) else "Not employed at month end"
            dept = (seen[eid] or {}).get("dept") if seen[eid] is not None else None
        elif now["dept"] in codes:
            status = f"Joined {hire:%b %Y}" if pd.notna(hire) and hire >= pd.Timestamp(f"{period[:4]}-01-01") else "Active"
            dept = now["dept"]
        else:
            status = f"Moved to {dept_names.get(now['dept'], now['dept'])}"
            dept = (seen[eid] or {}).get("dept") if seen[eid] is not None else now["dept"]
        mine = reg[reg["Employee ID"] == eid] if len(reg) else reg
        rows.append({"name": (e["Name"] if e is not None else (mine["Employee"].iloc[0] if len(mine) and "Employee" in mine else eid)),
                     "id": eid, "title": e.get("Title") if e is not None else None,
                     "dept": dept_names.get(dept, dept), "hire": hire, "term": term, "status": status,
                     "salary": float(now["salary"]) if now is not None else (float(seen[eid]["salary"]) if seen[eid] else None),
                     "month": float(mine.loc[mine["_period"] == period, "Amount"].sum()) if len(mine) else 0.0,
                     "ytd": float(mine["Amount"].sum()) if len(mine) else 0.0,
                     "active": now is not None and now["dept"] in codes})
    rows.sort(key=lambda x: (not x["active"], str(x["dept"]), str(x["name"])))

    ws = wb.create_sheet("Employees")
    pay = level == "pay"
    _title(ws, f"{ctx['owner']} - Employees", ctx["subtitle"],
           "Everyone in this pack's departments at any month end this year, or paid from them. From the HR "
           "workbook's Employees and Events tabs" + ("; pay from its Payroll tab (employer cost charged to these "
           "departments)." if pay else ". Pay is not shown in this pack (setting: names and titles)."))
    heads = ["Name", "Employee ID", "Title", "Department", "Hire date", "Leave date", "Status"]
    if pay:
        heads += ["Annual salary", f"Pay {ctx['month_label']}", "Pay YTD"]
    _head(ws, 5, heads)
    r = 6
    for x in rows:
        vals = [x["name"], x["id"], x["title"], x["dept"],
                x["hire"].to_pydatetime() if pd.notna(x["hire"]) else None,
                x["term"].to_pydatetime() if pd.notna(x["term"]) else None, x["status"]]
        if pay:
            vals += [x["salary"], round(x["month"], 2), round(x["ytd"], 2)]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(r, c, None if (isinstance(v, float) and pd.isna(v)) else v)
            cell.font = _f(italic=not x["active"], color=None if x["active"] else "666666")
        ws.cell(r, 5).number_format = ws.cell(r, 6).number_format = "mmm d, yyyy"
        if pay:
            for c in (8, 9, 10):
                ws.cell(r, c).number_format = MONEY
        r += 1
    first, last = 6, r - 1
    ws.cell(r, 1, "Total").font = _f(bold=True)
    ws.cell(r, 7, f'=COUNTIF(G{first}:G{last},"Active")+COUNTIF(G{first}:G{last},"Joined*")' if rows else 0).font = _f(bold=True)
    ws.cell(r, 7).number_format = '0" active"'
    if pay:
        for c in (9, 10):
            col = ws.cell(r, c).column_letter
            cell = ws.cell(r, c, f"=SUM({col}{first}:{col}{last})" if rows else 0)
            cell.font, cell.number_format, cell.border = _f(bold=True), MONEY, TOP
        total_ytd = round(float(reg["Amount"].sum()) if len(reg) else 0.0, 2)
        ws.cell(r + 1, 9, "Payroll register YTD").font = _f(italic=True, color="666666")
        ws.cell(r + 1, 10, total_ytd).number_format = MONEY
        ws.cell(r + 2, 9, "Check").font = _f(italic=True, color="666666")
        ws.cell(r + 2, 10, f"=IF(ABS(J{r}-J{r + 1})<0.01,{CHECK})").font = _f(bold=True, color="006100")
    for col, width in zip("ABCDEFGHIJ", (24, 12, 26, 20, 13, 13, 22, 14, 14, 14)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "B6"
