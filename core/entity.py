# Outcome: Multi-entity reporting: each entity on its own, and the group consolidated with eliminations.
"""Entities: one GL with a Company (or Entity) column, one currency.

client.yaml
  entities:                        # entity code in the files: display name
    BWS: {name: Brightwater Software Inc}
    BWC: {name: Brightwater Consulting LLC}
  intercompany:
    accounts: ["1300-1399", "2400-2499", "4900", "6900"]   # removed on consolidation

The GL, budget, opening balances and HR files each map their entity column to the standard field
`entity` (`Entity` in the HR files). The scope travels in cfg["entity_scope"]: an entity code, or
"consolidated" (the default). Every loader calls apply() so every tool works on the chosen scope:
  - an entity: only its rows, intercompany accounts included (that is its own P&L and balance sheet)
  - consolidated: every entity's rows with the intercompany accounts removed, which is the elimination;
    check() confirms those accounts net to zero across the entities, so removing them changes nothing else.
"""
import pandas as pd

CONSOLIDATED = "consolidated"


def has_entities(cfg: dict) -> bool:
    return bool(cfg.get("entities"))


def names(cfg: dict) -> dict[str, str]:
    return {str(k): (v or {}).get("name", str(k)) if isinstance(v, dict) else str(v or k)
            for k, v in (cfg.get("entities") or {}).items()}


def scope(cfg: dict) -> str:
    s = cfg.get("entity_scope")
    return str(s) if s and str(s) in names(cfg) else CONSOLIDATED


def label(cfg: dict) -> str:
    """'Brightwater Consulting LLC' or 'Consolidated'."""
    s = scope(cfg)
    return "Consolidated" if s == CONSOLIDATED else names(cfg)[s]


def interco_mask(df: pd.DataFrame, cfg: dict, account_col: str = "gl_account") -> pd.Series:
    specs = (cfg.get("intercompany") or {}).get("accounts")
    if not specs or account_col not in df:
        return pd.Series(False, index=df.index)
    from pnl.builder import in_ranges
    return in_ranges(pd.to_numeric(df[account_col], errors="coerce"), specs)


def apply(df: pd.DataFrame, cfg: dict, entity_col: str = "entity", account_col: str = "gl_account") -> pd.DataFrame:
    """The rows for the chosen scope. Files without an entity column pass through unchanged."""
    if not has_entities(cfg) or entity_col not in df:
        return df
    codes = df[entity_col].astype("object").map(lambda v: None if pd.isna(v) else str(v).strip())
    s = scope(cfg)
    if s != CONSOLIDATED:
        return df[codes == s]
    return df[~interco_mask(df, cfg, account_col)]


def check(gl_all: pd.DataFrame, cfg: dict, pnl_specs=None) -> pd.DataFrame:
    """Intercompany by month across all entities, the P&L side and the balance-sheet side separately; each
    must net to zero. (All intercompany accounts together always net to zero, because each entity's own
    entry balances, so only the two sides can show a missing or mismatched entry.)
    gl_all is the GL before scoping. pnl_specs: the P&L account ranges (pnl.yaml pnl_accounts); without
    them, accounts starting 1-3 count as balance sheet and the rest as P&L."""
    m = interco_mask(gl_all, cfg)
    ic = gl_all[m].copy()
    if ic.empty:
        return pd.DataFrame(columns=["period", "P&L side", "balance sheet side", "nets to zero"])
    num = pd.to_numeric(ic["gl_account"], errors="coerce")
    if pnl_specs:
        from pnl.builder import in_ranges
        on_pnl = in_ranges(num, pnl_specs)
    else:
        on_pnl = ~ic["gl_account"].astype(str).str[:1].isin(["1", "2", "3"])
    ic["side"] = on_pnl.map({True: "P&L side", False: "balance sheet side"})
    t = ic.pivot_table(index="period", columns="side", values="amount", aggfunc="sum").round(2).fillna(0.0)
    for c in ("P&L side", "balance sheet side"):
        if c not in t:
            t[c] = 0.0
    t["nets to zero"] = (t["P&L side"].abs() < 0.01) & (t["balance sheet side"].abs() < 0.01)
    return t[["P&L side", "balance sheet side", "nets to zero"]].reset_index()


def suffix(cfg: dict) -> str:
    """A folder- and file-safe tag for outputs, so entity outputs never overwrite each other."""
    if not has_entities(cfg):
        return ""
    s = scope(cfg)
    return "consolidated" if s == CONSOLIDATED else s


def scope_from_session(cfg: dict) -> dict:
    """In the app, the sidebar's Entity choice (st.session_state['entity']) sets the scope and the
    company name shown on every screen and output."""
    if not has_entities(cfg):
        return cfg
    chosen = None
    try:
        from streamlit.runtime import exists
        if exists():                                # only inside the running app
            import streamlit as st
            chosen = st.session_state.get("entity")
    except Exception:
        pass
    if chosen and "entity_scope" not in cfg:
        cfg["entity_scope"] = chosen
    cfg.setdefault("company_name", cfg.get("client"))
    cfg["client"] = f"{cfg['company_name']} · {label(cfg)}"
    return cfg


def elimination_status(cfg: dict, pnl_specs=None) -> str:
    """'Intercompany nets to zero in all 23 months' or the months that don't, from the unscoped GL."""
    if not (cfg.get("intercompany") or {}).get("accounts"):
        return "No intercompany accounts named: consolidated is a straight sum of the entities."
    import copy
    from core.loader import standardize_gl
    raw = copy.deepcopy(cfg)
    raw.pop("entities", None)                     # every entity's rows, intercompany included
    t = check(standardize_gl(raw), cfg, pnl_specs)
    if t.empty:
        return "No intercompany activity in the GL."
    bad = t[~t["nets to zero"]]
    if bad.empty:
        return f"Intercompany nets to zero across the entities in all {len(t)} months, so it eliminates cleanly."
    return ("Intercompany does NOT net to zero in: " +
            ", ".join(f"{r['period']} (P&L {r['P&L side']:,.2f}, balance sheet {r['balance sheet side']:,.2f})"
                      for _, r in bad.iterrows()) +
            ". One side of an intercompany entry is missing, in a different month or a different amount.")
