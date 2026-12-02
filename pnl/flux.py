# Outcome: Flux analysis (Plan Phase 1). Map: FP-01, FR-02, FR-03.
"""Flux analysis: every P&L line against prior month, prior year and budget, with drafted commentary.

For a chosen month, each line of pnl.yaml (and each GL account under it) is compared with:
  - prior month, the same month last year, and budget (month), plus year to date vs budget
A line is flagged when a variance passes both thresholds in settings.yaml (flux: min_dollars,
min_pct). Each flagged line gets first-draft commentary built from the GL: which accounts moved,
and within the biggest, which suppliers and vouchers. Python does all the arithmetic; a person
reviews and edits the commentary before it goes anywhere.
"""
import re

import pandas as pd

from pnl.builder import assign_lines, build_pnl, formula_ids, tokens

COMPARISONS = {"pm": "prior month", "py": "prior year", "bud": "budget"}


def _shift(period: str, months: int) -> str:
    return (pd.Period(period, "M") + months).strftime("%Y-%m")


def _money(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x):,.0f}"


def _signed(x: float) -> str:
    return f"{'+' if x >= 0 else '-'}${abs(x):,.0f}"


def line_directions(structure: dict) -> dict[str, str]:
    """'higher' if a bigger number is good (revenue, margins, profit), 'lower' if it's a cost.
    pnl.yaml can say favourable_when: higher|lower on any line to override."""
    out = {}
    for line in structure["lines"]:
        if "favourable_when" in line:
            out[line["id"]] = line["favourable_when"]
        elif "accounts" in line:
            out[line["id"]] = "higher" if line.get("sign", 1) == -1 else "lower"
        else:
            ids = formula_ids(line["formula"])
            ops = [t for t in tokens(line["formula"]) if t in "+-*/"]
            all_costs = ids and all(out.get(i) == "lower" for i in ids) and set(ops) <= {"+"}
            out[line["id"]] = "lower" if all_costs else "higher"
    return out


def budget_by_line(budget: pd.DataFrame, structure: dict) -> pd.DataFrame:
    """Budget by P&L line and month (budgets are positive, as the P&L shows them), formulas included."""
    b = assign_lines(budget.rename(columns={"budget": "amount"}), structure)
    b = b[b["in_pnl"]]
    periods = sorted(b["period"].unique())
    act = b.groupby(["pnl_line", "period"])["amount"].sum().unstack("period").reindex(columns=periods).fillna(0.0)
    values = {}
    for line in structure["lines"]:
        if "accounts" in line:
            values[line["id"]] = act.loc[line["id"]] if line["id"] in act.index else pd.Series(0.0, index=periods)
        else:
            expr = " ".join(f"values[{t!r}]" if re.fullmatch(r"[A-Za-z_]\w*", t) else t
                            for t in tokens(line["formula"]))
            values[line["id"]] = eval(expr, {"__builtins__": {}}, {"values": values})
    return pd.DataFrame(values).T


def compute_flux(gl: pd.DataFrame, structure: dict, budget: pd.DataFrame | None, period: str,
                 min_dollars: float, min_pct: float, card_sources: tuple = ()) -> dict:
    """gl: standard GL with in_pnl/pnl_line (assign_lines). Returns {'lines', 'accounts', 'drivers'}."""
    lines, _ = build_pnl(gl, structure)
    directions = line_directions(structure)
    pm, py = _shift(period, -1), _shift(period, -12)
    year = period[:4]
    bud = budget_by_line(budget, structure) if budget is not None and len(budget) else pd.DataFrame()

    def col(df, p, idx):
        return df[p] if p in df.columns else pd.Series(float("nan"), index=idx)

    ids = list(lines.index)
    out = pd.DataFrame({"label": lines["label"], "actual": col(lines, period, ids),
                        "pm": col(lines, pm, ids), "py": col(lines, py, ids)})
    out["bud"] = bud[period].reindex(ids) if period in bud.columns else float("nan")
    ytd_cols = [c for c in lines.columns if c != "label" and c[:4] == year and c <= period]
    out["ytd_actual"] = lines[ytd_cols].sum(axis=1)
    bud_ytd = [c for c in bud.columns if c[:4] == year and c <= period]
    out["ytd_bud"] = bud[bud_ytd].sum(axis=1).reindex(ids) if bud_ytd else float("nan")
    out["direction"] = [directions[i] for i in ids]
    out["kind"] = ["account" if "accounts" in l else "subtotal" for l in structure["lines"]]
    for c in ("pm", "py", "bud"):
        out[f"var_{c}"] = out["actual"] - out[c]
        out[f"pct_{c}"] = out[f"var_{c}"] / out[c].abs().where(out[c].abs() > 0)
    out["var_ytd_bud"] = out["ytd_actual"] - out["ytd_bud"]
    for c in ("pm", "py", "bud"):            # effect on profit: positive = favourable
        out[f"effect_{c}"] = out[f"var_{c}"].where(out["direction"] == "higher", -out[f"var_{c}"])

    def is_flag(row, c):
        v, p = row[f"var_{c}"], row[f"pct_{c}"]
        return pd.notna(v) and abs(v) >= min_dollars and (pd.isna(p) or abs(p) >= min_pct)

    out["flags"] = out.apply(lambda r: ", ".join(COMPARISONS[c] for c in COMPARISONS if is_flag(r, c)), axis=1)

    accounts = _account_flux(gl, budget, period, pm, py)
    drivers = []
    month_name = pd.Timestamp(period + "-01").strftime("%b %Y")
    names = {c: (pd.Timestamp(pm + "-01").strftime("%b %Y") if c == "pm" else
                 pd.Timestamp(py + "-01").strftime("%b %Y") if c == "py" else "budget") for c in COMPARISONS}
    commentary = []
    for lid, row in out.iterrows():
        flagged = [c for c in COMPARISONS if is_flag(row, c)]
        if not flagged:
            commentary.append("")
            continue
        parts = [f"{row['label']} was {_money(row['actual'])} in {month_name}: "
                 + ", ".join(f"{_signed(row[f'var_{c}'])} vs {names[c]} ("
                             + (f"{row[f'pct_{c}']:+.0%}, " if pd.notna(row[f'pct_{c}']) else "")
                             + ("favourable" if row[f"effect_{c}"] >= 0 else "unfavourable") + ")"
                             for c in flagged) + "."]
        main = max(flagged, key=lambda c: abs(row[f"var_{c}"]))
        if row["kind"] == "subtotal":
            parts.append(_subtotal_drivers(lid, structure, out, main, names[main], directions))
        else:
            text, ev = _account_drivers(lid, gl, accounts, period, main, names[main], pm, py, card_sources,
                                        "customer" if row["direction"] == "higher" else "supplier")
            parts.append(text)
            drivers += [dict(e, line=row["label"]) for e in ev]
        commentary.append(" ".join(p for p in parts if p))
    out["commentary"] = commentary
    return {"lines": out, "accounts": accounts, "drivers": pd.DataFrame(drivers), "period": period,
            "names": names}


def _account_flux(gl, budget, period, pm, py) -> pd.DataFrame:
    g = gl[gl["in_pnl"]]
    keys = g[["gl_account", "account_name", "pnl_line"]].drop_duplicates("gl_account")
    sums = g[g["period"].isin([period, pm, py])].pivot_table(
        index="gl_account", columns="period", values="amount", aggfunc="sum")
    sums = sums.reindex(index=keys["gl_account"], columns=[period, pm, py]).fillna(0.0)
    acct = keys.reset_index(drop=True).copy()
    acct["actual"], acct["pm"], acct["py"] = (sums[c].values for c in (period, pm, py))
    if budget is not None and len(budget):
        b = budget[budget["period"] == period].groupby("gl_account")["budget"].sum()
        acct["bud"] = acct["gl_account"].map(b).fillna(0.0)
    else:
        acct["bud"] = float("nan")
    # Show accounts the way the P&L does: revenue (credit) accounts flipped positive
    revenue_like = acct["actual"].where(acct["actual"] != 0, acct["pm"]) < 0
    for c in ("actual", "pm", "py"):
        acct.loc[revenue_like, c] = -acct.loc[revenue_like, c]
    for c in ("pm", "py", "bud"):
        acct[f"var_{c}"] = acct["actual"] - acct[c]
    return acct


def _account_drivers(lid, gl, accounts, period, comp, comp_name, pm, py, card_sources=(), party="supplier"):
    a = accounts[accounts["pnl_line"] == lid].copy()
    if a.empty:
        return "", []
    a = a.reindex(a[f"var_{comp}"].abs().sort_values(ascending=False).index)
    top = a.iloc[0]
    text = [f"Main driver: {top['gl_account']} {top['account_name']} ({_signed(top[f'var_{comp}'])} vs {comp_name})"]
    if len(a) > 1 and abs(a.iloc[1][f"var_{comp}"]) >= 0.25 * abs(top[f"var_{comp}"]):
        nxt = a.iloc[1]
        text.append(f", then {nxt['gl_account']} {nxt['account_name']} ({_signed(nxt[f'var_{comp}'])})")
    text = ["".join(text) + "."]

    # Within the top account: which suppliers moved, against the comparison month (or the
    # average of the prior 12 months when comparing with budget)
    g = gl[(gl["gl_account"] == top["gl_account"])]
    flip = -1 if top["actual"] > 0 and g.loc[g["period"] == period, "amount"].sum() < 0 else 1
    who = g["supplier"].fillna("").astype(str).str.strip()
    if card_sources and "source_type" in g:            # card charges: the cardholder starts the description
        card = g["source_type"].isin(card_sources) & (who == "")
        who = who.where(~card, "Card - " + g["description"].fillna("").str.split().str[:2].str.join(" ").str.title())
    g = g.assign(amount=g["amount"] * flip, who=who.replace("", f"(no {party})"))
    cur = g[g["period"] == period].groupby("who")["amount"].sum()
    if comp in ("pm", "py"):
        base = g[g["period"] == (pm if comp == "pm" else py)].groupby("who")["amount"].sum()
        base_name = comp_name
    else:
        prior = [_shift(period, -i) for i in range(1, 13)]
        base = g[g["period"].isin(prior)].groupby("who")["amount"].sum() / 12
        base_name = "its 12-month average"
    moves = (cur.reindex(cur.index.union(base.index)).fillna(0) - base.reindex(cur.index.union(base.index)).fillna(0))
    moves = moves[moves.abs() >= 1].sort_values(key=abs, ascending=False).head(2)
    seen_before = set(g[(g["period"] < period) & (g["period"] >= _shift(period, -12))]["who"])
    evidence = []
    for who, delta in moves.items():
        now = cur.get(who, 0.0)
        new = who not in seen_before and now != 0 and not who.startswith("(no ")
        lines_now = g[(g["period"] == period) & (g["who"] == who)].sort_values("amount", key=abs, ascending=False)
        vouchers = list(dict.fromkeys(str(v) for v in lines_now["voucher"].dropna()))[:2] if "voucher" in g else []
        detail = f"{who}: {_money(now)} this month vs {_money(base.get(who, 0.0))} {base_name}"
        if new:
            detail += f" (new {party}: none in the prior 12 months)"
        if vouchers:
            detail += f" [{', '.join(vouchers)}]"
        text.append(detail + ".")
        evidence.append({"account": f"{top['gl_account']} {top['account_name']}", "supplier": who,
                         "this month": round(now, 2), "compared with": round(base.get(who, 0.0), 2),
                         "basis": base_name, "new": new, "vouchers": ", ".join(vouchers)})
    return " ".join(text), evidence


def _account_line_weights(lid, structure, weight=1, acc=None) -> dict:
    """How a subtotal is built from account lines: gross_margin -> {revenue: +1, cogs: -1}.
    Nested subtotals are opened up, so EBITDA is explained by real lines, not other subtotals."""
    acc = {} if acc is None else acc
    line = next(l for l in structure["lines"] if l["id"] == lid)
    if "accounts" in line:
        acc[lid] = acc.get(lid, 0) + weight
        return acc
    sign = 1
    for t in tokens(line["formula"]):
        if t in "+-":
            sign = 1 if t == "+" else -1
        elif re.fullmatch(r"[A-Za-z_]\w*", t):
            _account_line_weights(t, structure, weight * sign, acc)
    return acc


def _subtotal_drivers(lid, structure, out, comp, comp_name, directions) -> str:
    if any(t in "*/" for t in tokens(next(l["formula"] for l in structure["lines"] if l["id"] == lid))):
        return ""
    effects = {t: w * out.loc[t, f"var_{comp}"] for t, w in _account_line_weights(lid, structure).items()}
    total = sum(v for v in effects.values() if pd.notna(v))
    same = sorted([kv for kv in effects.items() if pd.notna(kv[1]) and kv[1] * total > 0],
                  key=lambda kv: abs(kv[1]), reverse=True)[:2]
    against = sorted([kv for kv in effects.items() if pd.notna(kv[1]) and kv[1] * total < 0],
                     key=lambda kv: abs(kv[1]), reverse=True)[:1]
    def name(t):
        return f"{out.loc[t, 'label']} {_signed(out.loc[t, f'var_{comp}'])}"
    bits = [name(t) for t, v in same if abs(v) >= 1]
    if not bits:
        return ""
    text = f"Vs {comp_name}, driven by " + " and ".join(bits)
    if against and abs(against[0][1]) >= 0.2 * abs(total):
        text += f", partly offset by {name(against[0][0])}"
    return text + "."
