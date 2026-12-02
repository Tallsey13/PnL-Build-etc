# Outcome: Control checks (Plan Phase 1). Map: AC-03, AC-04, CA-01.
"""Control checks across the whole GL for one month. Each finding says what was found and why.

  1. Possible duplicate invoices: same supplier and amount on two or more supplier invoices in the month
  2. Unusual manual journals: a large manual entry whose description hasn't appeared in the prior 3 months
  3. Unreversed accruals: an accrual posted last month that nothing cleared this month (no reversal
     or payment of the same amount on the same account)
  4. Round-dollar entries: a large, exactly round charge on an invoice or manual entry that isn't
     a recurring charge (same supplier or description and amount in the prior 12 months); runs once
     the GL has 12 months of history

Thresholds live in client.yaml under `controls:`; journal source names come from opex_packs.daybooks
(e.g. "AP Invoice: Supplier Invoice"). The checks only flag: a person decides.
"""
import pandas as pd

DEFAULTS = {"duplicate_min": 500, "manual_min": 10_000, "round_min": 10_000, "round_to": 1_000,
            "accrual_words": ["ACCRUAL", "ACCRUE"], "reversal_words": ["REVERSAL", "REVERSE"]}


MONTH_WORDS = r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|july|" \
              r"august|september|october|november|december)\b"


def _pattern(text: pd.Series) -> pd.Series:
    """A description with dates, month names and numbers taken out, so 'AMEX statement Nov 2026' and
    'AMEX statement Oct 2026' count as the same recurring entry."""
    t = text.fillna("").astype(str).str.lower()
    t = t.str.replace(MONTH_WORDS, " ", regex=True).str.replace(r"[\d/.\-#:]+", " ", regex=True)
    return t.str.replace(r"\s+", " ", regex=True).str.strip()


def _shift(period: str, months: int) -> str:
    return (pd.Period(period, "M") + months).strftime("%Y-%m")


def run_controls(gl: pd.DataFrame, cfg: dict, period: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (findings, summary). findings has one row per item to review."""
    c = DEFAULTS | (cfg.get("controls") or {})
    daybooks = (cfg.get("opex_packs") or {}).get("daybooks") or {}
    g = gl.copy()
    g["daybook"] = g["source_type"].map(lambda s: daybooks.get(s, s)) if "source_type" in g else ""
    g["who"] = g["supplier"].fillna("").astype(str).str.strip() if "supplier" in g else ""
    g["memo"] = g["description"].fillna("").astype(str) if "description" in g else ""
    cur = g[g["period"] == period]
    findings = []

    def add(check, rows, why):
        for _, r in rows.iterrows():
            findings.append({"check": check, "posted": r.get("posting_date"), "gl_account": r.get("gl_account"),
                             "account_name": r.get("account_name"), "supplier": r["who"] or None,
                             "description": r["memo"], "voucher": r.get("voucher"),
                             "amount": round(float(r["amount"]), 2), "why": why(r)})

    # 1. Duplicate invoices: debit lines on supplier invoices, same supplier + amount, different vouchers
    inv = cur[(cur["daybook"] == "Supplier Invoice") & (cur["amount"] >= c["duplicate_min"]) & (cur["who"] != "")]
    dups = inv.groupby(["who", "amount"]).filter(lambda d: d["voucher"].nunique() > 1)
    for (who, amt), d in dups.groupby(["who", "amount"]):
        first = d.iloc[[0]].assign(voucher=", ".join(str(v) for v in d["voucher"]))
        add("Possible duplicate invoice", first,
            lambda r, d=d: f"{len(d)} invoices from {r['who']} for {r['amount']:,.2f} in the same month "
                           f"(posted {', '.join(str(x)[:10] for x in d['posting_date'])})")

    # 2. Unusual manual journals: large, and a description not seen in the prior 3 months
    manual = g[g["daybook"] == "Manual Entry"].assign(pattern=lambda d: _pattern(d["memo"]))
    recent = set(manual[(manual["period"] >= _shift(period, -3)) & (manual["period"] < period)]["pattern"])
    big = manual[(manual["period"] == period) & (manual["amount"].abs() >= c["manual_min"])
                 & ~manual["pattern"].isin(recent)]
    if g["period"].min() <= _shift(period, -3) and len(big):    # needs 3 months of history to judge
        # one finding per journal: its largest debit line
        first = big.sort_values("amount", ascending=False).drop_duplicates("voucher")
        add("Unusual manual journal", first,
            lambda r: f"Manual journal of {r['amount']:,.2f} with a description not used in the prior 3 months")

    # 3. Unreversed accruals: last month's accruals with no opposite entry on the same account this month
    words_a = "|".join(c["accrual_words"])
    words_r = "|".join(c["reversal_words"])
    last = manual[(manual["period"] == _shift(period, -1)) & manual["memo"].str.upper().str.contains(words_a)
                  & ~manual["memo"].str.upper().str.contains(words_r)]
    this_month = g[g["period"] == period]
    for voucher, journal in last.groupby("voucher"):
        # cleared if any line of the accrual has an equal and opposite entry on its account this month
        # (a reversal, or the payment that settles it)
        cleared = any(((this_month["gl_account"] == r["gl_account"])
                       & ((this_month["amount"] + r["amount"]).abs() < 0.01)).any() for _, r in journal.iterrows())
        if not cleared:
            add("Unreversed accrual", journal[journal["amount"] > 0].head(1),
                lambda r: f"Accrued last month ({r['amount']:,.2f}); nothing reversed or paid it this month")

    # 4. Round-dollar entries that aren't recurring charges
    cand = cur[cur["daybook"].isin(["Supplier Invoice", "Manual Entry"]) & (cur["amount"] >= c["round_min"])
               & ((cur["amount"] % c["round_to"]).round(2) == 0)].drop_duplicates("voucher")
    prior = g[(g["period"] >= _shift(period, -12)) & (g["period"] < period)]
    if g["period"].min() > _shift(period, -12):          # needs 12 months of history to judge "recurring"
        cand = cand.iloc[0:0]
    for _, r in cand.iterrows():
        key_who = (prior["who"] == r["who"]) if r["who"] else (prior["memo"] == r["memo"])
        if not (key_who & ((prior["amount"] - r["amount"]).abs() < 0.01)).any():
            add("Round-dollar entry", pd.DataFrame([r]),
                lambda r: f"Exactly {r['amount']:,.0f}, and not a recurring charge from the prior 12 months")

    cols = ["check", "posted", "gl_account", "account_name", "supplier", "description", "voucher", "amount", "why"]
    out = pd.DataFrame(findings, columns=cols)
    checks = ["Possible duplicate invoice", "Unusual manual journal", "Unreversed accrual", "Round-dollar entry"]
    summary = pd.DataFrame({"check": checks, "items to review": [int((out["check"] == k).sum()) for k in checks]})
    return out, summary
