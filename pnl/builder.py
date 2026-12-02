# Outcome: P&L Builder (Plan Phase 1). Map: FR-01, FR-02, FR-04.
"""P&L Builder: map GL accounts to P&L lines (pnl.yaml), build the monthly P&L, tie it to the GL."""
import pandas as pd


def parse_ranges(specs: list) -> list[tuple[int, int]]:
    """["40000-49999", "70100"] -> [(40000, 49999), (70100, 70100)]"""
    ranges = []
    for spec in specs:
        low, _, high = str(spec).partition("-")
        ranges.append((int(low), int(high or low)))
    return ranges


def in_ranges(numbers: pd.Series, specs) -> pd.Series:
    """True where a number falls in any of the specs: "4000-7999", or a list such as ["4000", "4100-4199"]."""
    specs = specs if isinstance(specs, list) else [specs]
    mask = pd.Series(False, index=numbers.index)
    for low, high in parse_ranges(specs):
        mask |= numbers.between(low, high)
    return mask


def check_structure(structure: dict) -> list[str]:
    """Problems with pnl.yaml itself. An empty list means the structure is usable."""
    problems = []
    ids = [line["id"] for line in structure["lines"]]
    repeated = {i for i in ids if ids.count(i) > 1}
    if repeated:
        problems.append(f"Line ids used more than once: {', '.join(sorted(repeated))}.")

    for line in structure["lines"]:
        has_accounts, has_formula = "accounts" in line, "formula" in line
        if has_accounts == has_formula:
            problems.append(f"Line '{line['id']}' needs either accounts or a formula, not both or neither.")

    owned = []                     # (low, high, line id) for every range in the file
    for line in structure["lines"]:
        for low, high in parse_ranges(line.get("accounts", [])):
            for o_low, o_high, o_id in owned:
                if low <= o_high and o_low <= high:
                    problems.append(f"Accounts {low}-{high} ({line['id']}) overlap {o_low}-{o_high} ({o_id}).")
            owned.append((low, high, line["id"]))
    return problems


def assign_lines(gl: pd.DataFrame, structure: dict) -> pd.DataFrame:
    """Add in_pnl (is this a P&L account?) and pnl_line (which line it feeds)."""
    gl = gl.copy()
    numbers = pd.to_numeric(gl["gl_account"], errors="coerce")
    gl["in_pnl"] = in_ranges(numbers, structure["pnl_accounts"])
    gl["pnl_line"] = None
    for line in structure["lines"]:
        for low, high in parse_ranges(line.get("accounts", [])):
            gl.loc[numbers.between(low, high), "pnl_line"] = line["id"]
    return gl


def mapping_report(gl: pd.DataFrame) -> pd.DataFrame:
    """One row per GL account: where it went, how many lines, and its net amount."""
    report = (gl.groupby("gl_account")
                .agg(account_name=("account_name", "first"), pnl_line=("pnl_line", "first"),
                     in_pnl=("in_pnl", "first"), gl_lines=("amount", "size"), net_amount=("amount", "sum"))
                .reset_index())

    def status(row):
        if not row["in_pnl"]:
            return "Balance sheet (ignored)"
        return "Mapped" if pd.notna(row["pnl_line"]) else "NOT MAPPED"

    report["status"] = report.apply(status, axis=1)
    report["net_amount"] = report["net_amount"].round(2)
    return report


# ---------------------------------------------------------------- steps 2-4: the P&L itself
import re

TOKEN = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*|\d+\.?\d*|[-+*/()])")


def formula_ids(formula: str) -> list[str]:
    """The line ids a formula uses: "revenue - cogs" -> ["revenue", "cogs"]."""
    return [t for t in tokens(formula) if re.fullmatch(r"[A-Za-z_]\w*", t)]


def tokens(formula: str) -> list[str]:
    """Split a formula into ids, numbers and + - * / ( ). Anything else is an error."""
    out, pos = [], 0
    text = formula.strip()
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"Formula '{formula}' has something other than line ids, numbers and + - * / ( ).")
        out.append(m.group(1))
        pos = m.end()
    return out


def check_formulas(structure: dict) -> list[str]:
    """Each formula may use only lines defined above it (ratios may use any line)."""
    problems, known = [], []
    for line in structure["lines"]:
        if "formula" in line:
            try:
                unknown = [i for i in formula_ids(line["formula"]) if i not in known]
            except ValueError as e:
                problems.append(str(e))
                unknown = []
            if unknown:
                problems.append(f"Line '{line['id']}' uses {', '.join(unknown)}, which isn't a line above it.")
        known.append(line["id"])
    for ratio in structure.get("ratios", []):
        unknown = [i for i in formula_ids(ratio["formula"]) if i not in known]
        if unknown:
            problems.append(f"Ratio '{ratio['id']}' uses unknown line(s): {', '.join(unknown)}.")
    bottom = structure.get("bottom_line")
    if bottom and bottom not in known:
        problems.append(f"bottom_line '{bottom}' isn't a line id.")
    return problems


def _evaluate(formula: str, values: dict) -> pd.Series:
    """Work out a formula from lines already calculated. Division by zero gives a blank."""
    expr = " ".join(f"values[{t!r}]" if re.fullmatch(r"[A-Za-z_]\w*", t) else t for t in tokens(formula))
    result = eval(expr, {"__builtins__": {}}, {"values": values})   # only ids, numbers, + - * / ( )
    return result.replace([float("inf"), float("-inf")], float("nan"))


def build_pnl(gl: pd.DataFrame, structure: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The monthly P&L: one row per line (in pnl.yaml order), one column per period, in dollars.

    gl must already have pnl_line (from assign_lines). Returns (lines, ratios).
    Account lines are GL activity times the line's sign; formula lines are worked out from them.
    """
    pnl_gl = gl[gl["in_pnl"]]
    periods = sorted(pnl_gl["period"].unique())
    activity = (pnl_gl.groupby(["pnl_line", "period"])["amount"].sum()
                .unstack("period").reindex(columns=periods).fillna(0.0))
    values, labels = {}, {}
    for line in structure["lines"]:
        if "accounts" in line:
            row = activity.loc[line["id"]] if line["id"] in activity.index else pd.Series(0.0, index=periods)
            values[line["id"]] = row * line.get("sign", 1)
        else:
            values[line["id"]] = _evaluate(line["formula"], values)
        labels[line["id"]] = line.get("label", line["id"])
    lines = pd.DataFrame(values).T.round(2)
    lines.insert(0, "label", [labels[i] for i in lines.index])

    ratios = {r["id"]: _evaluate(r["formula"], values) for r in structure.get("ratios", [])}
    ratio_table = pd.DataFrame(ratios).T if ratios else pd.DataFrame(columns=periods)
    if ratios:
        ratio_table.insert(0, "label", [r.get("label", r["id"]) for r in structure["ratios"]])
    return lines, ratio_table


def tie_out(gl: pd.DataFrame, lines: pd.DataFrame, structure: dict) -> pd.DataFrame:
    """Does the bottom line equal total GL P&L activity, every month, to the cent?

    In the GL, expenses are positive and revenue negative, so profit = -(sum of P&L activity).
    """
    bottom = structure.get("bottom_line") or lines.index[-1]
    periods = [c for c in lines.columns if c != "label"]
    gl_profit = -gl[gl["in_pnl"]].groupby("period")["amount"].sum().reindex(periods).fillna(0.0)
    out = pd.DataFrame({"period": periods,
                        "P&L bottom line": lines.loc[bottom, periods].astype(float).values,
                        "GL P&L activity": gl_profit.round(2).values})
    out["difference"] = (out["P&L bottom line"] - out["GL P&L activity"]).round(2)
    out["ties"] = out["difference"].abs() < 0.005
    return out
