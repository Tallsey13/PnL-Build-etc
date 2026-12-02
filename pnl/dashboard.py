# Outcome: KPI dashboard (Plan Phase 5: KPI dashboard). Map: FP-03.
"""The numbers behind the Dashboard screen, from the same GL, budget and opening balances as every tool.

Uses line ids common to every P&L setup in the toolkit: revenue, gross_margin, opex, ebitda, the
structure's bottom_line, and cash on the balance sheet. Any that a setup lacks are simply left out.
"""
import re

import pandas as pd

from pnl.builder import assign_lines, build_pnl
from pnl.flux import line_directions
from pnl.periods import _span_totals, _values, budget_activity, compare, shift


def _opex_ids(structure: dict) -> list[str]:
    """The account lines that make up operating expenses: the ids in the opex line's formula."""
    line = next((l for l in structure["lines"] if l["id"] == "opex" and "formula" in l), None)
    if not line:
        return [l["id"] for l in structure["lines"] if "accounts" in l and l.get("sign", 1) == 1][1:]
    return re.findall(r"[A-Za-z_]\w*", line["formula"])


def _monthly(data: pd.DataFrame, structure: dict, months: list[str], signs: dict) -> pd.DataFrame:
    """Every line's value for each month (formula lines and ratios included)."""
    rows = {}
    for m in months:
        vals, ratios = _values(_span_totals(data, [m], signs), structure)
        rows[m] = {**vals, **ratios}
    return pd.DataFrame(rows)


def build(gl: pd.DataFrame, structure: dict, end: str, budget: pd.DataFrame | None = None,
          bs_lines: pd.DataFrame | None = None, departments: dict | None = None) -> dict:
    gl = gl if "in_pnl" in gl else assign_lines(gl, structure)
    gl_pnl = gl[gl["in_pnl"] & gl["pnl_line"].notna()]
    signs = {l["id"]: l.get("sign", 1) for l in structure["lines"] if "accounts" in l}
    have = sorted(p for p in gl_pnl["period"].unique() if p <= end)
    months = have[-24:]
    actual = _monthly(gl_pnl, structure, months, signs)
    bud = budget_activity(budget, structure) if budget is not None and not budget.empty else None
    bud_months = [m for m in months if bud is not None and m in set(bud["period"])]
    planned = _monthly(bud, structure, bud_months, {}) if bud_months else None

    comp = compare(gl, structure, end, budget, True, ["Month", "YTD"])
    t = comp["lines"]
    labels = {l["id"]: l.get("label", l["id"]) for l in structure["lines"]}
    directions = line_directions(structure)
    bottom = structure.get("bottom_line", "net_income")

    # ---- bridges: last year's (or budget) YTD profit to this year's, one step per account line
    def bridge(kind: str):
        col = ("YTD", "Prior year" if kind == "py" else "Budget")
        var = ("YTD", "Var $ vs PY" if kind == "py" else "Var $ vs Bud")
        if col not in t.columns or t[col].isna().all():
            return None
        steps = [{"step": labels[l["id"]], "value": float(t.loc[l["id"], var])}
                 for l in structure["lines"] if "accounts" in l and abs(t.loc[l["id"], var]) >= 0.5]
        return {"start": float(t.loc[bottom, col]), "end": float(t.loc[bottom, ("YTD", "Actual")]),
                "start_label": f"{'Prior year' if kind == 'py' else 'Budget'} YTD", "steps": steps,
                "bottom_label": labels[bottom]}

    # ---- opex by department and by line, YTD, actual vs budget
    ytd = comp["spans"]["YTD"]
    opex_ids = [i for i in _opex_ids(structure) if i in signs]
    names = {str(k): v.get("name", str(k)) for k, v in (departments or {}).items()}
    o = gl_pnl[gl_pnl["pnl_line"].isin(opex_ids) & gl_pnl["period"].isin(ytd)]
    o = o.assign(value=o["amount"] * o["pnl_line"].map(signs))
    dept = o.groupby(o["cost_center"].fillna("(none)").astype(str))["value"].sum().rename("Actual").to_frame() \
        if "cost_center" in o else pd.DataFrame(columns=["Actual"])
    by_line = o.groupby("pnl_line")["value"].sum().rename("Actual").to_frame()
    if budget is not None and not budget.empty:
        b = assign_lines(budget, structure)
        b = b[b["in_pnl"] & b["pnl_line"].isin(opex_ids) & b["period"].isin(ytd)]
        if "cost_center" in b:
            dept["Budget"] = b.groupby(b["cost_center"].fillna("(none)").astype(str))["budget"].sum()
        by_line["Budget"] = b.groupby("pnl_line")["budget"].sum()
    dept.index = [names.get(i, i) for i in dept.index]
    by_line.index = [labels[i] for i in by_line.index]

    cash = None
    if bs_lines is not None and "cash" in bs_lines.index:
        cash = bs_lines.loc["cash", [m for m in months if m in bs_lines.columns]].astype(float)

    return {"end": end, "months": months, "actual": actual, "budget": planned, "compare": comp,
            "labels": labels, "directions": directions, "bottom": bottom,
            "bridge_py": bridge("py"), "bridge_bud": bridge("bud"),
            "dept": dept.fillna(0.0).sort_values("Actual", ascending=False),
            "opex_lines": by_line.fillna(0.0).sort_values("Actual", ascending=False), "cash": cash}
