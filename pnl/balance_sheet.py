# Outcome: Balance sheet and cash flow (Plan Phase 1). Map: FR-01, FR-03, FR-04, CT-01.
"""Build the monthly balance sheet and the indirect cash flow from the same GL as the P&L.

Inputs: the standard GL (every account), the opening trial balance (client.yaml:
opening_balances), the balance sheet structure (bs.yaml) and the P&L structure (pnl.yaml).

Checks, every month:
  - the balance sheet balances (bs.yaml balance_check: total assets = total liabilities & equity)
  - the cash flow's net change equals the change in the cash lines
Every balance sheet account must land on a line; any that don't are listed.
"""
import pandas as pd

from core.loader import as_id
from pnl.builder import _evaluate, check_formulas, parse_ranges

CASH_FLOW_KINDS = ("cash", "operating", "investing", "financing", "noncash")


def load_opening(cfg: dict) -> tuple[pd.Series, list[str]]:
    """Opening balance by GL account, debit positive. Empty if the client has none."""
    ob = cfg.get("opening_balances")
    if not ob:
        return pd.Series(dtype=float), ["No opening balances in client.yaml: balances start at zero."]
    raw = pd.read_excel(ob["file"], sheet_name=ob.get("sheet", 0))
    df = raw[list(ob["columns"])].rename(columns=ob["columns"])
    df["gl_account"] = as_id(df["gl_account"])
    if "entity" in df.columns:                    # the chosen entity, or all with intercompany eliminated
        from core.entity import apply
        df["entity"] = as_id(df["entity"])
        df = apply(df, cfg)
    if "amount" not in df.columns:
        df["amount"] = pd.to_numeric(df["debit"], errors="coerce").fillna(0) - \
                       pd.to_numeric(df["credit"], errors="coerce").fillna(0)
    notes = []
    total = round(df["amount"].sum(), 2)
    if abs(total) >= 0.01:
        notes.append(f"The opening trial balance doesn't balance: debits exceed credits by {total:,.2f}.")
    return df.groupby("gl_account")["amount"].sum(), notes


def check_bs_structure(bs: dict) -> list[str]:
    """Problems with bs.yaml itself."""
    problems = check_formulas(bs)
    for line in bs["lines"]:
        kinds = [k for k in ("accounts", "formula", "special") if k in line]
        if len(kinds) != 1:
            problems.append(f"Line '{line['id']}' needs exactly one of accounts, formula or special.")
        if "accounts" in line and line.get("cash_flow") not in CASH_FLOW_KINDS:
            problems.append(f"Line '{line['id']}' needs cash_flow: one of {', '.join(CASH_FLOW_KINDS)}.")
    ids = {line["id"] for line in bs["lines"]}
    for i in bs.get("balance_check", []):
        if i not in ids:
            problems.append(f"balance_check names '{i}', which isn't a line.")
    return problems


def _line_of(accounts: pd.Series, bs: dict) -> pd.Series:
    numbers = pd.to_numeric(accounts, errors="coerce")
    out = pd.Series(None, index=accounts.index, dtype=object)
    for line in bs["lines"]:
        for low, high in parse_ranges(line.get("accounts", [])):
            out[numbers.between(low, high)] = line["id"]
    return out


def build_balance_sheet(gl: pd.DataFrame, opening: pd.Series, bs: dict) -> dict:
    """gl: the standard GL with in_pnl (from assign_lines). Returns a dict with
    lines (balance sheet, one column per month plus 'opening'), cash_flow, checks, unmapped."""
    from pnl.builder import in_ranges
    periods = sorted(gl["period"].unique())
    acct_num = pd.to_numeric(gl["gl_account"], errors="coerce")
    bs_gl = gl[in_ranges(acct_num, bs["bs_accounts"])].copy()
    bs_gl["bs_line"] = _line_of(bs_gl["gl_account"], bs)

    # Balance by account at each month end, debit positive
    accounts = sorted(set(bs_gl["gl_account"]) | set(opening.index))
    activity = (bs_gl.groupby(["gl_account", "period"])["amount"].sum().unstack("period")
                .reindex(index=accounts, columns=periods).fillna(0.0))
    balances = activity.cumsum(axis=1).add(opening.reindex(accounts).fillna(0.0), axis=0)
    balances.insert(0, "opening", opening.reindex(accounts).fillna(0.0))
    line_of_account = _line_of(pd.Series(accounts, index=accounts), bs)

    unmapped = [a for a in accounts if pd.isna(line_of_account[a]) and abs(balances.loc[a]).max() >= 0.005]

    # P&L earnings by month (profit = minus P&L activity)
    pnl_by_month = -gl[gl["in_pnl"]].groupby("period")["amount"].sum().reindex(periods).fillna(0.0)
    cols = ["opening"] + periods
    current_year = pd.Series(0.0, index=cols)
    prior_years = pd.Series(0.0, index=cols)
    for p in periods:
        year = p[:4]
        current_year[p] = pnl_by_month[[q for q in periods if q[:4] == year and q <= p]].sum()
        prior_years[p] = pnl_by_month[[q for q in periods if q[:4] < year]].sum()

    raw, values, labels = {}, {}, {}
    for line in bs["lines"]:
        lid = line["id"]
        labels[lid] = line.get("label", lid)
        if "accounts" in line:
            members = [a for a in accounts if line_of_account[a] == lid]
            raw[lid] = balances.loc[members].sum() if members else pd.Series(0.0, index=cols)
            v = raw[lid] * line.get("sign", 1)
            if line.get("add") == "prior_year_earnings":
                v = v + prior_years
            values[lid] = v
        elif line.get("special") == "current_year_earnings":
            values[lid] = current_year
        else:
            values[lid] = _evaluate(line["formula"], values)
    lines = pd.DataFrame(values).T[cols].round(2)
    lines.insert(0, "label", [labels[i] for i in lines.index])

    # Indirect cash flow: net income, then each line's change (cash effect = minus the change
    # in its debit-positive balance), grouped by its cash_flow kind
    cf_rows = [("Net income", "operating", pnl_by_month)]
    noncash = pd.Series(0.0, index=periods)
    for line in bs["lines"]:
        kind = line.get("cash_flow")
        if "accounts" not in line or kind == "cash":
            continue
        change = -(raw[line["id"]].diff()[periods])
        if kind == "noncash":
            noncash = noncash + change
        else:
            cf_rows.append((_cf_label(line, change), kind, change))
    cf_rows.insert(1, ("Depreciation & amortization (non-cash)", "operating", noncash))
    order = {"operating": 0, "investing": 1, "financing": 2}
    cf_rows = sorted(cf_rows, key=lambda r: order[r[1]])          # stable: keeps bs.yaml order within a section
    cash_flow = pd.DataFrame({label: s.round(2) for label, _, s in cf_rows}).T
    cash_flow.insert(0, "section", [k for _, k, _ in cf_rows])

    cash_ids = [line["id"] for line in bs["lines"] if line.get("cash_flow") == "cash"]
    cash = sum(raw[i] for i in cash_ids)
    net_change = cash_flow[periods].sum()
    cash_change = cash.diff()[periods]
    a, b = bs["balance_check"]
    checks = pd.DataFrame({
        "period": periods,
        bs["lines"][[l["id"] for l in bs["lines"]].index(a)].get("label", a): lines.loc[a, periods].values,
        bs["lines"][[l["id"] for l in bs["lines"]].index(b)].get("label", b): lines.loc[b, periods].values,
        "cash flow: net change": net_change.round(2).values,
        "cash: change on balance sheet": cash_change.round(2).values,
    })
    checks["balances"] = (lines.loc[a, periods] - lines.loc[b, periods]).abs().round(2).values < 0.005
    checks["cash flow ties"] = (net_change - cash_change).abs().round(2).values < 0.005
    return {"lines": lines, "cash_flow": cash_flow, "checks": checks, "unmapped": unmapped,
            "balances": balances, "line_of_account": line_of_account}


def _cf_label(line: dict, change: pd.Series) -> str:
    if line.get("cf_label"):
        return line["cf_label"]
    name = line.get("label", line["id"]).replace("Less ", "")
    kind = line.get("cash_flow")
    if kind == "operating":
        return f"Change in {name.lower()}"
    if kind == "investing":
        return f"Purchases / sales of {name.lower()}"
    return f"Change in {name.lower()}"
