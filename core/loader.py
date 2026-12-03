# Outcome: GL loader. Foundation for every tool (Plan: Current state). Map: SD-01.
"""Step 2: turn a client's raw GL export into the standard data model."""
import pandas as pd

from core.config import load_config  # noqa: F401  (runners import it from here)
from core.schema import TRANSACTION_FIELDS, check


def as_id(col: pd.Series) -> pd.Series:
    """Make ID columns text, so 5010, 5010.0 and "5010" all match."""
    if pd.api.types.is_numeric_dtype(col):
        col = col.astype("Int64")
    return col.astype("string").str.strip()


def standardize_gl(cfg: dict, raw: pd.DataFrame = None, mapping: pd.DataFrame = None) -> pd.DataFrame:
    """Translate a GL into the standard model. Pass raw/mapping to use data already
    in memory (the GUI does this); leave them out to read the files named in cfg."""
    g = cfg["gl"]
    m = cfg.get("account_mapping")      # optional: the P&L Builder maps by range instead
    if raw is None:
        raw = pd.read_excel(g["file"], sheet_name=g["sheet"])
    if mapping is None and m:
        mapping = pd.read_excel(m["file"], dtype=str)

    # 1. Keep the mapped columns and rename them to standard names
    df = raw[list(g["columns"])].rename(columns=g["columns"])

    # 2. One amount column, expenses positive
    amount = g["amount"]
    if isinstance(amount, str):
        df["amount"] = pd.to_numeric(raw[amount], errors="coerce")
    else:
        df["amount"] = raw[amount["debit"]].fillna(0) - raw[amount["credit"]].fillna(0)

    # 3. Periods in YYYY-MM form
    df["period"] = pd.to_datetime(df["period"].astype(str), format=g["period_format"]).dt.strftime("%Y-%m")

    # 4. ID columns as text
    for c in ("gl_account", "cost_center", "voucher", "supplier_id", "project", "entity"):
        if c in df.columns:
            df[c] = as_id(df[c])

    # 5. GL account -> report line. With an account mapping file, the file decides.
    #    Without one, each account is its own line: "60100-Salaries & Wages".
    if m:
        accounts = as_id(mapping[m["account_column"]])
        lookup = dict(zip(accounts, mapping[m["report_line_column"]]))
        df["report_line"] = df["gl_account"].map(lookup)
    elif "account_name" in df.columns:
        df["report_line"] = df["gl_account"] + "-" + df["account_name"].astype("string").str.strip()
    else:
        df["report_line"] = df["gl_account"]

    # 6. Cost center -> budget owner; default_owner fills any gaps (or everything,
    #    for a client with one owner and no cost centers)
    owners = {str(k): v for k, v in (cfg.get("owners") or {}).items()}
    for code, dept in (cfg.get("departments") or {}).items():      # departments name owners too
        owners.setdefault(str(code), dept.get("owner"))
    # object dtype: with no owners mapped, map() returns an all-empty numeric column that newer pandas
    # refuses to fill with text
    owner = df["cost_center"].astype("object").map(owners) if "cost_center" in df.columns \
        else pd.Series(None, index=df.index)
    owner = owner.astype("object")
    if cfg.get("default_owner"):
        owner = owner.where(owner.notna(), cfg["default_owner"])
    df["owner"] = owner

    # 7. Entities: keep the chosen entity, or all of them with intercompany eliminated (core/entity.py)
    from core.entity import apply
    return apply(df, cfg)


def run_checks(gl: pd.DataFrame, client: str) -> pd.DataFrame:
    """The Checks tab: one row per check."""
    problems = check(gl, TRANSACTION_FIELDS, "transactions")
    bad_accounts = sorted(gl.loc[gl["report_line"].isna(), "gl_account"].dropna().unique())
    bad_centers = (sorted(gl.loc[gl["owner"].isna(), "cost_center"].dropna().unique())
                   if "cost_center" in gl.columns else [])
    return pd.DataFrame([
        ("Client", client),
        ("Rows read", f"{len(gl):,}"),
        ("Periods", f"{gl['period'].min()} to {gl['period'].max()}"),
        ("Total amount", f"${round(gl['amount'].sum(), 2) + 0.0:,.2f}"),   # + 0.0 turns -0.00 into 0.00
        ("GL accounts with no report line", ", ".join(bad_accounts) or "None"),
        ("Cost centers with no owner", ", ".join(bad_centers) or "None"),
        ("Data model problems", "; ".join(problems) or "None"),
    ], columns=["Check", "Result"])


def write_output(gl: pd.DataFrame, checks: pd.DataFrame, target) -> None:
    """Write Checks, By Report Line and Transactions tabs. target is a file path or a
    BytesIO buffer (the GUI uses a buffer for its download button)."""
    by_line = gl.pivot_table(index="report_line", columns="period", values="amount", aggfunc="sum").round(2)
    columns = [f.name for f in TRANSACTION_FIELDS if f.name in gl.columns]
    with pd.ExcelWriter(target) as writer:
        checks.to_excel(writer, sheet_name="Checks", index=False)
        by_line.to_excel(writer, sheet_name="By Report Line")
        gl[columns].to_excel(writer, sheet_name="Transactions", index=False)
