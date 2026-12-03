# Outcome: Budget loader (Plan Phase 1). Map: FP-02, FP-03. The budget is translated once, like the GL.
"""Translate a client's budget into the one standard budget shape, and check it.

Standard budget: period (YYYY-MM), gl_account, cost_center, budget (positive = the
account's normal balance: revenue and expenses both positive), report_line, owner.
The client's budget file and its column names are set in client.yaml under `budget:`.
In Phase 3 the toolkit's own budget tools will write this same shape.
"""
import pandas as pd

from core.loader import as_id


def load_budget(cfg: dict, account_names: dict[str, str] | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Returns (budget, problems). problems is empty when the budget is fit to report on.
    account_names (GL account -> name) builds report lines the same way as the GL does."""
    b = cfg.get("budget")
    if not b:
        return pd.DataFrame(), ["This client has no budget: add a `budget:` section to client.yaml."]
    raw = pd.read_excel(b["file"], sheet_name=b.get("sheet", 0))
    missing = [c for c in b["columns"] if c not in raw.columns]
    if missing:
        return pd.DataFrame(), [f"The budget file has no column(s): {', '.join(missing)}."]
    df = raw[list(b["columns"])].rename(columns=b["columns"])

    problems = []
    df["budget"] = pd.to_numeric(df["budget"], errors="coerce")
    if df["budget"].isna().any():
        problems.append(f"{int(df['budget'].isna().sum())} budget amount(s) are blank or not numbers.")
    periods = pd.to_datetime(df["period"].astype(str), format=b.get("period_format", "%Y-%m"), errors="coerce")
    if periods.isna().any():
        problems.append(f"{int(periods.isna().sum())} period(s) don't match the format {b.get('period_format')}.")
    df["period"] = periods.dt.strftime("%Y-%m")
    for c in ("gl_account", "cost_center", "entity"):
        if c in df.columns:
            df[c] = as_id(df[c])
    if "cost_center" not in df.columns:
        df["cost_center"] = pd.NA
    from core.entity import apply                  # the chosen entity, or all with intercompany eliminated
    df = apply(df, cfg)

    key = ["period", "gl_account", "cost_center"] + (["entity"] if "entity" in df.columns else [])
    dupes = int(df.duplicated(key).sum())
    if dupes:
        problems.append(f"{dupes} duplicate budget row(s) for the same period, account and department.")
    names = account_names or {}
    unknown = sorted(set(df["gl_account"].dropna()) - set(names)) if names else []
    if unknown:
        problems.append(f"Budget account(s) not in the GL: {', '.join(unknown)}.")
    df["report_line"] = df["gl_account"].map(lambda a: f"{a}-{names[a]}" if a in names else a)

    depts = {str(k): v for k, v in (cfg.get("departments") or {}).items()}
    df["owner"] = df["cost_center"].map(lambda c: depts.get(str(c), {}).get("owner"))
    return df, problems
