# Outcome: Opex Variance Agent: investigation tools, plus Flags (Plan Phase 1: Flux analysis, Control checks). Map: FP-01, AC-03.
"""Investigation tools. Python does every calculation; the AI only chooses which
tool to run next and writes the explanation. Each tool returns a ToolResult with
a compact text summary for the model, a table for the UI, and the voucher IDs it
surfaced (so the agent can only cite evidence that actually exists).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from opex_agent.pack import Pack


@dataclass
class ToolResult:
    text: str
    table: pd.DataFrame | None = None
    vouchers: set[str] = field(default_factory=set)


def money(x: float) -> str:
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x):,.0f}"


def _opex(pack: Pack) -> pd.DataFrame:
    return pack.transactions[pack.transactions["Section"].str.lower() == "opex"]


def _line_tx(pack: Pack, line: str, period: str | None = None) -> pd.DataFrame:
    df = _opex(pack)
    df = df[df["Report Line"] == line]
    if period:
        df = df[df["Period"] == period]
    return df


def voucher_id(value) -> str:
    """How a voucher is cited: 4013 -> "V4013"; a text document number such as "AP812" stays as it is."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    try:
        return f"V{int(float(value))}"
    except (TypeError, ValueError):
        return str(value).strip()


def _vid(row) -> str:
    return voucher_id(row.get("Voucher"))


# ---------------------------------------------------------------- tools

def list_variances(pack: Pack, basis: str = "month", min_dollars: float = 5000,
                   min_pct: float = 0.05) -> ToolResult:
    s = pack.summary.copy()
    v, pct = f"{basis}_var", f"{basis}_var_pct"
    s["material"] = (s[v].abs() >= min_dollars) & (s[pct].abs() >= min_pct)
    s = s.sort_values(v, key=lambda c: c.abs(), ascending=False)
    lines = []
    for _, r in s[s["material"]].iterrows():
        direction = "OVER budget" if r[v] < 0 else "under budget"
        lines.append(f"- {r['line']}: actual {money(r[f'{basis}_actual'])} vs budget "
                     f"{money(r[f'{basis}_budget'])}, {money(abs(r[v]))} {direction} ({r[pct]:+.0%})")
    text = (f"Material {basis} variances (|var| >= {money(min_dollars)} and >= {min_pct:.0%}):\n"
            + ("\n".join(lines) if lines else "None."))
    return ToolResult(text, s)


def line_trend(pack: Pack, line: str) -> ToolResult:
    df = _line_tx(pack, line)
    by_month = df.groupby("Period")["Amount"].sum().reindex(pack.periods, fill_value=0)
    cur = by_month.get(pack.period, 0.0)
    prior = by_month.drop(pack.period, errors="ignore")
    avg = prior.mean() if len(prior) else 0.0
    row = pack.summary.set_index("line").loc[line]
    text = (f"{line} monthly actuals: "
            + ", ".join(f"{p[-2:]}={money(a)}" for p, a in by_month.items())
            + f".\nThis month {money(cur)} vs prior-month average {money(avg)} "
              f"({(cur / avg - 1) if avg else 0:+.0%}). Monthly budget {money(row['month_budget'])}. "
              f"YTD {money(row['ytd_actual'])} vs YTD budget {money(row['ytd_budget'])}; "
              f"full-year budget remaining {money(row['fy_remaining'])}.")
    return ToolResult(text, by_month.rename("Actual").to_frame())


def supplier_drivers(pack: Pack, line: str, top_n: int = 6) -> ToolResult:
    df = _line_tx(pack, line)
    df = df.assign(Supplier=df["Supplier / source"].fillna("(no supplier)"))
    piv = df.pivot_table(index="Supplier", columns="Period", values="Amount", aggfunc="sum", fill_value=0)
    if pack.period not in piv:
        return ToolResult(f"No {line} activity this month.")
    prior_cols = [c for c in piv.columns if c != pack.period]
    out = pd.DataFrame({
        "This month": piv[pack.period],
        "Prior avg": piv[prior_cols].mean(axis=1) if prior_cols else 0,
        "Months active": (piv[prior_cols] != 0).sum(axis=1) if prior_cols else 0,
    })
    out["Change vs avg"] = out["This month"] - out["Prior avg"]
    out = out.sort_values("Change vs avg", key=lambda c: c.abs(), ascending=False)
    lines = []
    for name, r in out.head(top_n).iterrows():
        tag = " [NEW this year]" if r["Months active"] == 0 and r["This month"] != 0 else ""
        lines.append(f"- {name}: {money(r['This month'])} this month vs {money(r['Prior avg'])} avg "
                     f"({money(r['Change vs avg'])} change){tag}")
    return ToolResult(f"Biggest supplier movements on {line} vs prior-month average:\n" + "\n".join(lines),
                      out.round(0))


def top_transactions(pack: Pack, line: str, supplier: str | None = None, n: int = 8) -> ToolResult:
    df = _line_tx(pack, line, pack.period)
    if supplier:
        df = df[df["Supplier / source"].fillna("").str.contains(supplier, case=False, regex=False)]
    df = df.reindex(df["Amount"].abs().sort_values(ascending=False).index).head(n)
    vouchers, lines = set(), []
    for _, r in df.iterrows():
        vid = _vid(r)
        vouchers.add(vid)
        lines.append(f"- {vid} {r['Posting Date']:%m/%d} {money(r['Amount'])} | {r['Supplier / source']} | "
                     f"{str(r['Description'])[:60]} | {r['Daybook']}")
    cols = ["Voucher", "Posting Date", "Supplier / source", "Description", "Daybook", "Amount"]
    who = f" from {supplier}" if supplier else ""
    return ToolResult(f"Largest {line} transactions this month{who}:\n" + ("\n".join(lines) or "None."),
                      df[cols], vouchers)


def accruals_and_timing(pack: Pack, line: str) -> ToolResult:
    """Manual journals, accruals, reversals and negative lines: the usual timing suspects."""
    df = _line_tx(pack, line, pack.period)
    desc = (df["Description"].fillna("") + " " + df["Posting Description"].fillna("")).str.upper()
    mask = (df["Daybook"].eq("Manual Entry") & desc.str.contains("ACCR|REVERS|RECLASS|TRUE")) | (df["Amount"] < 0)
    hits = df[mask]
    manual_total = df.loc[df["Daybook"].eq("Manual Entry"), "Amount"].sum()
    vouchers = {_vid(r) for _, r in hits.iterrows()}
    lines = [f"- {_vid(r)} {money(r['Amount'])} | {str(r['Description'])[:60]}" for _, r in hits.head(8).iterrows()]
    text = (f"{line} this month: manual entries total {money(manual_total)} of "
            f"{money(df['Amount'].sum())}. Accrual/reversal/negative lines: {len(hits)}.\n"
            + ("\n".join(lines) if lines else "No accruals, reversals or credits found."))
    return ToolResult(text, hits[["Voucher", "Description", "Daybook", "Amount"]], vouchers)


def payroll_context(pack: Pack) -> ToolResult:
    """Headcount walk and payroll bridge for the current month (payroll has no budget in the pack)."""
    m = pack.month_label[:3]
    parts = []

    def col(df):
        if df.empty or m not in df.columns:
            return None
        s = pd.Series(df[m].values, index=df.iloc[:, 0].astype(str).str.strip())
        return s[[not k.startswith(("Check", "Per ", "Closing per")) for k in s.index]].dropna()

    hc = col(pack.headcount)
    if hc is not None:
        parts.append("Headcount this month: " + ", ".join(f"{k} {v}" for k, v in hc.items()))
    br = col(pack.payroll_bridge)
    if br is not None:
        parts.append("Payroll bridge: " + "; ".join(f"{k} {money(float(v))}" for k, v in br.items() if v))
    return ToolResult("\n".join(parts) or "No payroll context available.")


TOOLS = {
    "line_trend": (line_trend, "Monthly history for one report line vs its budget. args: {}"),
    "supplier_drivers": (supplier_drivers, "Which suppliers moved most this month vs their average; flags new suppliers. args: {}"),
    "top_transactions": (top_transactions, "Largest transactions this month on the line, optionally for one supplier. args: {\"supplier\": optional name}"),
    "accruals_and_timing": (accruals_and_timing, "Manual journals, accruals, reversals and credits this month (timing issues). args: {}"),
    "payroll_context": (payroll_context, "Headcount walk and payroll bridge this month. args: {}"),
}


def run_tool(pack: Pack, line: str, name: str, args: dict | None) -> ToolResult:
    if name not in TOOLS:
        return ToolResult(f"Unknown tool '{name}'. Choose one of: {', '.join(TOOLS)}.")
    fn = TOOLS[name][0]
    args = {k: v for k, v in (args or {}).items() if k in ("supplier",) and v}
    try:
        return fn(pack) if name == "payroll_context" else fn(pack, line, **args)
    except Exception as e:  # tool errors go back to the model, not to a crash
        return ToolResult(f"Tool error: {e}")


# ---------------------------------------------------------------- anomaly scan (no AI needed)

def anomaly_scan(pack: Pack) -> pd.DataFrame:
    df = _opex(pack)
    cur = df[df["Period"] == pack.period]
    flags = []

    # 1. Possible duplicate payments: same supplier + same amount, more than once in this month.
    #    (The same amount in different months is usually a normal recurring bill, such as rent.)
    inv = cur[cur["Daybook"].isin(["Supplier Invoice", "Purchase Order Receipt"]) & (cur["Amount"].abs() >= 500)]
    dup = inv.groupby(["Supplier / source", "Amount"]).filter(lambda g: g["Voucher"].nunique() > 1)
    for (sup, amt), g in dup.groupby(["Supplier / source", "Amount"]):
        flags.append({"Type": "Possible duplicate", "Report line": g["Report Line"].iloc[0], "Supplier": sup,
                      "Amount": amt, "Detail": f"{len(g)} invoices for the same amount: "
                      + ", ".join(f"{voucher_id(v)} ({p})" for v, p in zip(g["Voucher"], g["Period"]))})

    # 2. New supplier with a large first-time charge
    prior_sups = set(df[df["Period"] != pack.period]["Supplier / source"].dropna())
    new = cur[~cur["Supplier / source"].isin(prior_sups) & cur["Supplier / source"].notna()]
    for sup, g in new.groupby("Supplier / source"):
        if g["Amount"].sum() >= 2500 and not str(sup).startswith(("Accruals", "Inventory")):
            flags.append({"Type": "New supplier", "Report line": g["Report Line"].iloc[0], "Supplier": sup,
                          "Amount": g["Amount"].sum(), "Detail": f"First charge this year, {len(g)} line(s)"})

    # 3. Line spike: this month > 1.5x its prior-month average and > $5k above it
    by = df.groupby(["Report Line", "Period"])["Amount"].sum().unstack(fill_value=0)
    if pack.period in by:
        prior = by.drop(columns=pack.period)
        for line, r in by.iterrows():
            avg = prior.loc[line].mean()
            if avg > 0 and r[pack.period] > 1.5 * avg and r[pack.period] - avg > 5000:
                flags.append({"Type": "Spend spike", "Report line": line, "Supplier": "",
                              "Amount": r[pack.period] - avg,
                              "Detail": f"{money(r[pack.period])} vs {money(avg)} prior-month average"})

    # 4. Run-rate risk: on current pace the line exceeds its full-year budget
    months_done = len(pack.periods)
    for _, r in pack.summary.iterrows():
        pace = r["ytd_actual"] / months_done * 12
        if r["fy_budget"] > 0 and pace > r["fy_budget"] * 1.02:
            flags.append({"Type": "Full-year risk", "Report line": r["line"], "Supplier": "",
                          "Amount": pace - r["fy_budget"],
                          "Detail": f"Run rate {money(pace)} vs full-year budget {money(r['fy_budget'])}"
                          + (" (already over)" if r["fy_remaining"] < 0 else "")})
    return pd.DataFrame(flags, columns=["Type", "Report line", "Supplier", "Amount", "Detail"])
