# Outcome: Covenant calculator (Plan Phase 1). Map: FR-05.
"""Covenant tests from the P&L, balance sheet and cash flow, with definitions in covenants.yaml.

Each quarter end (test_months) with enough history: work out the measures (e.g. debt, trailing-
twelve-month EBITDA), then each test (e.g. debt / EBITDA), compare it with its limit, and show
pass or fail and the headroom: how far the figure could move before the test fails.
"""
import pandas as pd

from pnl.builder import _evaluate, formula_ids


def check_covenants(cov: dict, pnl_ids: set, bs_ids: set, cf_labels: set) -> list[str]:
    problems = []
    for name, m in cov["measures"].items():
        if "pnl" in m and m["pnl"] not in pnl_ids:
            problems.append(f"Measure '{name}' uses P&L line '{m['pnl']}', which isn't in pnl.yaml.")
        for b in m.get("bs", []):
            if b not in bs_ids:
                problems.append(f"Measure '{name}' uses balance sheet line '{b}', which isn't in bs.yaml.")
        if "cash_flow" in m and m["cash_flow"] not in cf_labels:
            problems.append(f"Measure '{name}' uses cash flow line '{m['cash_flow']}', which isn't on the cash flow.")
    for t in cov["tests"]:
        unknown = [i for i in formula_ids(t["formula"]) if i not in cov["measures"]]
        if unknown:
            problems.append(f"Test '{t['name']}' uses unknown measure(s): {', '.join(unknown)}.")
        if ("max" in t) == ("min" in t):
            problems.append(f"Test '{t['name']}' needs either max or min.")
    return problems


def compute_covenants(pnl_lines: pd.DataFrame, bs_lines: pd.DataFrame, cash_flow: pd.DataFrame,
                      cov: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (measures, tests): measures by test date; one row per test and test date."""
    periods = [c for c in pnl_lines.columns if c != "label"]
    longest = max([m.get("months", 1) for m in cov["measures"].values()] + [1])
    dates = [p for i, p in enumerate(periods) if int(p[5:]) in cov["test_months"] and i + 1 >= longest]
    measures = {}
    for name, m in cov["measures"].items():
        n = m.get("months", 1)
        row = {}
        for d in dates:
            window = periods[periods.index(d) - n + 1: periods.index(d) + 1]
            if "pnl" in m:
                v = pnl_lines.loc[m["pnl"], window].astype(float).sum()
            elif "bs" in m:
                v = sum(float(bs_lines.loc[b, d]) for b in m["bs"])
            else:
                v = cash_flow.loc[m["cash_flow"], window].astype(float).sum()
            row[d] = v * m.get("sign", 1)
        measures[name] = pd.Series(row, dtype=float)
    measures_df = pd.DataFrame(measures).T

    rows = []
    for t in cov["tests"]:
        values = _evaluate(t["formula"], {k: measures[k] for k in measures})
        for d in dates:
            v = float(values[d]) if pd.notna(values[d]) else float("nan")
            limit = t.get("max", t.get("min"))
            passes = (v <= t["max"]) if "max" in t else (v >= t["min"])
            headroom = ((t["max"] - v) / t["max"]) if "max" in t else ((v - t["min"]) / t["min"]) if t["min"] else float("nan")
            rows.append({"test date": d, "test": t["name"], "value": v, "limit": limit,
                         "type": "max" if "max" in t else "min", "unit": t.get("unit", ""),
                         "passes": bool(passes) if pd.notna(v) else False, "headroom": headroom})
    return measures_df, pd.DataFrame(rows)


def write_covenant_sheet(wb, measures: pd.DataFrame, tests: pd.DataFrame, cov: dict, client: str):
    """Covenants tab: measures as values (from the statements), tests as live formulas on them."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from pnl.builder import tokens
    f = lambda **kw: Font(name="Arial", size=kw.pop("size", 10), **kw)   # noqa: E731
    fill = PatternFill("solid", fgColor="1F3864")
    ws = wb.create_sheet("Covenants")
    ws["A1"] = f"{client} - {cov.get('name', 'Covenants')}"
    ws["A1"].font = f(bold=True, size=14)
    ws["A2"] = ("Measures come from the P&L, balance sheet and cash flow (definitions in covenants.yaml). "
                "Tests, pass/fail and headroom are live formulas on the measures.")
    ws["A2"].font = f(italic=True, color="666666")
    dates = list(measures.columns)
    cols = {d: get_column_letter(3 + i) for i, d in enumerate(dates)}
    heads = ["Measure / test", "Definition"] + [pd.Timestamp(d + "-01").strftime("%b %Y") for d in dates]
    for c, h in enumerate(heads, start=1):
        cell = ws.cell(4, c, h)
        cell.font = f(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(horizontal="left" if c <= 2 else "center")
    row_of, r = {}, 5
    for name, m in cov["measures"].items():
        what = (f"P&L {m['pnl']}" if "pnl" in m else f"Balance sheet {' + '.join(m['bs'])}" if "bs" in m
                else f"Cash flow: {m['cash_flow']}") + (f", {m['months']} months" if m.get("months", 1) > 1 else "")
        ws.cell(r, 1, name).font = f()
        ws.cell(r, 2, what).font = f(color="666666")
        for d in dates:
            cell = ws[f"{cols[d]}{r}"]
            cell.value = round(float(measures.loc[name, d]), 2)
            cell.number_format = '#,##0;(#,##0);"-"'
            cell.font = f(color="0000FF")
        row_of[name] = r
        r += 1
    r += 1
    for t in cov["tests"]:
        ws.cell(r, 1, t["name"]).font = f(bold=True)
        ws.cell(r, 2, t["formula"]).font = f(color="666666")
        limit_word = "Maximum" if "max" in t else "Minimum"
        ws.cell(r + 1, 1, limit_word).font = f()
        ws.cell(r + 2, 1, "Passes?").font = f()
        ws.cell(r + 3, 1, "Headroom").font = f(italic=True)
        fmt = '0.00"x"' if t.get("unit") == "x" else '#,##0;(#,##0);"-"'
        for d in dates:
            col = cols[d]
            expr = "".join(f"{col}{row_of[x]}" if x in row_of else x for x in tokens(t["formula"]))
            ws[f"{col}{r}"] = f'=IFERROR({expr},"")'
            ws[f"{col}{r}"].number_format = fmt
            ws[f"{col}{r}"].font = f(bold=True)
            ws[f"{col}{r + 1}"] = t.get("max", t.get("min"))
            ws[f"{col}{r + 1}"].number_format = fmt
            ws[f"{col}{r + 1}"].font = f(color="0000FF")
            op = "<=" if "max" in t else ">="
            ws[f"{col}{r + 2}"] = f'=IF({col}{r}="","",IF({col}{r}{op}{col}{r + 1},"Pass","FAIL"))'
            ws[f"{col}{r + 2}"].alignment = Alignment(horizontal="center")
            head = f"({col}{r + 1}-{col}{r})/{col}{r + 1}" if "max" in t else f"({col}{r}-{col}{r + 1})/{col}{r + 1}"
            ws[f"{col}{r + 3}"] = f'=IFERROR({head},"")'
            ws[f"{col}{r + 3}"].number_format = '0%;(0%);"-"'
        r += 5
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 46
    for col in cols.values():
        ws.column_dimensions[col].width = 14
    return ws
