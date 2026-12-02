# Outcome: P&L Builder, period comparisons (Plan Phase 1). Map: FR-01, FR-02.
"""Month, QTD and YTD for a chosen month, against the same months a year earlier and against budget.

The prior-year comparison always covers the same months: YTD Nov-2026 (11 months) is compared with
YTD Nov-2025 (11 months), never the whole of 2025. Quarters and years are calendar.

Variances are signed so that favourable is positive: for revenue and profit lines actual minus
comparison, for cost lines comparison minus actual (pnl/flux.py line_directions decides which).
"""
import pandas as pd

from pnl.builder import _evaluate, assign_lines
from pnl.flux import line_directions

SPANS = ["Month", "QTD", "YTD"]


def shift(period: str, months: int) -> str:
    return (pd.Period(period, "M") + months).strftime("%Y-%m")


def span_months(end: str) -> dict[str, list[str]]:
    """{"Month": [...], "QTD": [...], "YTD": [...]} for a month such as "2026-11"."""
    p = pd.Period(end, "M")
    q_start = pd.Period(f"{p.year}-{3 * ((p.month - 1) // 3) + 1:02d}", "M")
    rng = lambda a: [x.strftime("%Y-%m") for x in pd.period_range(a, p, freq="M")]
    return {"Month": [end], "QTD": rng(q_start), "YTD": rng(pd.Period(f"{p.year}-01", "M"))}


def span_label(span: str, months: list[str]) -> str:
    """'Nov-26', 'QTD Oct-Nov 26', 'YTD Jan-Nov 26 (11 months)'."""
    first, last = (pd.Timestamp(m + "-01") for m in (months[0], months[-1]))
    if span == "Month":
        return last.strftime("%b-%y")
    n = len(months)
    if n == 1:
        return f"{span} {last.strftime('%b %y')} (1 month)"
    return f"{span} {first.strftime('%b')}-{last.strftime('%b %y')} ({n} months)"


def budget_activity(budget: pd.DataFrame, structure: dict) -> pd.DataFrame:
    """The budget by P&L line and month, in P&L signs (the standard budget is already positive = normal)."""
    if budget is None or budget.empty:
        return pd.DataFrame(columns=["pnl_line", "gl_account", "period", "amount"])
    b = assign_lines(budget, structure)
    b = b[b["in_pnl"] & b["pnl_line"].notna()]
    return b.groupby(["pnl_line", "gl_account", "period"])["budget"].sum().rename("amount").reset_index()


def _values(account_totals: dict, structure: dict) -> tuple[dict, dict]:
    """Line and ratio values for one span, from each account line's total (in P&L signs)."""
    vals = {}
    for line in structure["lines"]:
        if "accounts" in line:
            vals[line["id"]] = pd.Series([account_totals.get(line["id"], 0.0)])
        else:
            vals[line["id"]] = _evaluate(line["formula"], vals)
    ratios = {r["id"]: _evaluate(r["formula"], vals) for r in structure.get("ratios", [])}
    return ({k: float(v.iloc[0]) for k, v in vals.items()},
            {k: float(v.iloc[0]) if pd.notna(v.iloc[0]) else float("nan") for k, v in ratios.items()})


def _span_totals(data: pd.DataFrame, months: list[str], signs: dict) -> dict:
    d = data[data["period"].isin(months)]
    return {k: v * signs.get(k, 1) for k, v in d.groupby("pnl_line")["amount"].sum().items()}


def file_name(client: str, end: str, spans: list[str]) -> str:
    """'Brightwater Software - P&L - QTD Nov-26.xlsx', or '... - Month+QTD+YTD Nov-26.xlsx'."""
    picked = "+".join(s for s in SPANS if s in spans) or "Monthly"
    return f"{client} - P&L - {picked} {pd.Timestamp(end + '-01').strftime('%b-%y')}.xlsx"


def compare(gl: pd.DataFrame, structure: dict, end: str, budget: pd.DataFrame | None = None,
            prior_year: bool = True, spans: list[str] | None = None) -> dict:
    """Month, QTD and YTD to `end`, with prior year and/or budget and their variances.

    Returns {"lines": table, "ratios": table, "spans": {span: months}, "notes": [...]}. Each table has
    one row per line and columns (span, measure); a comparison with no data is left blank and noted.
    """
    gl_pnl = gl[gl["in_pnl"] & gl["pnl_line"].notna()]
    have = set(gl_pnl["period"])
    signs = {l["id"]: l.get("sign", 1) for l in structure["lines"] if "accounts" in l}
    bud = budget_activity(budget, structure) if budget is not None else None
    bud_have = set(bud["period"]) if bud is not None else set()
    directions = line_directions(structure)
    spans = {k: v for k, v in span_months(end).items() if spans is None or k in spans}
    lines, ratios, notes = {}, {}, []
    for span, months in spans.items():
        act_v, act_r = _values(_span_totals(gl_pnl, months, signs), structure)
        lines[(span, "Actual")], ratios[(span, "Actual")] = act_v, act_r
        comps = []
        if prior_year:
            py = [shift(m, -12) for m in months]
            comps.append(("Prior year", py, gl_pnl, have, signs))
        if bud is not None:
            comps.append(("Budget", months, bud, bud_have, {}))
        for name, mths, data, avail, sg in comps:
            if not set(mths) <= avail:
                notes.append(f"{span}: no {name.lower()} for {span_label(span, mths)}"
                             f"{' in the GL' if name == 'Prior year' else ' in the budget'}, so it is left blank.")
                cv, cr = {k: float("nan") for k in act_v}, {k: float("nan") for k in act_r}
            else:
                cv, cr = _values(_span_totals(data, mths, sg), structure)
            short = "PY" if name == "Prior year" else "Bud"
            lines[(span, name)] = cv
            lines[(span, f"Var $ vs {short}")] = {
                k: (act_v[k] - cv[k]) * (1 if directions[k] == "higher" else -1) for k in act_v}
            lines[(span, f"Var % vs {short}")] = {
                k: (lines[(span, f"Var $ vs {short}")][k] / abs(cv[k])) if cv[k] not in (0,) and pd.notna(cv[k])
                else float("nan") for k in act_v}
            ratios[(span, name)] = cr
            ratios[(span, f"Var $ vs {short}")] = {k: act_r[k] - cr[k] for k in act_r}   # percentage points
    labels = {l["id"]: l.get("label", l["id"]) for l in structure["lines"]}
    t = pd.DataFrame(lines)
    t.columns = pd.MultiIndex.from_tuples(t.columns)
    t.insert(0, ("", "Line"), [labels[i] for i in t.index])
    r = pd.DataFrame(ratios)
    if not r.empty:
        r.columns = pd.MultiIndex.from_tuples(r.columns)
        r.insert(0, ("", "Line"), [x.get("label", x["id"]) for x in structure["ratios"]])
    return {"lines": t, "ratios": r, "spans": spans, "notes": notes, "directions": directions}
