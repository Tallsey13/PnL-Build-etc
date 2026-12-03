# Outcome: Flux analysis screen (Plan Phase 1). Map: FP-01, FR-02.
"""Flux Analysis: every P&L line vs prior month, prior year and budget, with drafted commentary."""
import io
import os

import pandas as pd
import streamlit as st

from core.budget import load_budget
from core.config import ROOT, ConfigError, current_client, load_config
from core.loader import standardize_gl
from core.settings import load_settings
from pnl.builder import assign_lines, check_formulas, check_structure
from pnl.flux import compute_flux
from pnl.flux_excel import write_flux_workbook

os.chdir(ROOT)

st.title("Flux Analysis")
st.write("Compares every P&L line with prior month, prior year and budget, flags the ones that pass the "
         "thresholds, and drafts commentary from the GL: which accounts moved, and which suppliers and vouchers "
         "drove them. Review and edit the commentary before it goes anywhere.")

folder = current_client()
if folder is None or not (folder / "pnl.yaml").exists():
    st.warning("This client has no pnl.yaml (P&L structure) yet.")
    st.stop()
st.caption(f"Client: **{folder.name}** (change it at the top of the sidebar)")
try:
    cfg = load_config(folder / "client.yaml")
    structure = load_config(folder / "pnl.yaml")
except ConfigError as e:
    st.error(f"Can't use this client's config: {e}")
    st.stop()
problems = check_structure(structure) + check_formulas(structure)
if problems:
    st.error("Fix pnl.yaml first:\n\n" + "\n".join(f"- {p}" for p in problems))
    st.stop()


@st.cache_data(show_spinner="Reading the GL...")
def prepare(name: str):
    gl = assign_lines(standardize_gl(cfg), structure)
    budget, issues = load_budget(cfg, dict(zip(gl["gl_account"], gl["account_name"]))) if cfg.get("budget") \
        else (pd.DataFrame(), [])
    return gl, budget, issues


gl, budget, issues = prepare(f"{folder}|{cfg.get('entity_scope', '')}")   # one cache entry per company and entity
if issues:
    st.warning("The budget has problems, so budget comparisons are left out:\n\n" + "\n".join(f"- {i}" for i in issues))
    budget = pd.DataFrame()
months = sorted(gl["period"].unique())[1:]
fx = load_settings().get("flux") or {}
c1, c2, c3 = st.columns(3)
period = c1.selectbox("Month", months[::-1], format_func=lambda p: pd.Timestamp(p + "-01").strftime("%b %Y"))
min_dollars = c2.number_input("Flag variances of at least ($)", 0, 10_000_000, int(fx.get("min_dollars", 10000)), 1000)
min_pct = c3.number_input("and at least (%)", 0, 1000, round(fx.get("min_pct", 0.10) * 100), 1) / 100

if st.button("Run flux analysis", type="primary"):
    flux = compute_flux(gl, structure, budget if len(budget) else None, period, min_dollars, min_pct,
                         card_sources=tuple(((cfg.get("opex_packs") or {}).get("te") or {}).get("card_sources") or []))
    buffer = io.BytesIO()
    write_flux_workbook(flux, cfg["client"], buffer)
    st.session_state["flux_result"] = (flux, buffer.getvalue(), cfg["client"])

if "flux_result" in st.session_state:
    flux, xlsx, client = st.session_state["flux_result"]
    L, names = flux["lines"], flux["names"]
    flagged = L[L["flags"] != ""]
    st.metric("Lines flagged", f"{len(flagged)} of {len(L)}")
    st.download_button(f"Download {client} flux analysis (Excel)", xlsx,
                       file_name=f"{client} - Flux - {flux['period']}.xlsx", type="primary")
    table = L[["label", "actual", "pm", "var_pm", "py", "var_py", "bud", "var_bud", "flags"]].rename(columns={
        "label": "Line", "actual": "Actual", "pm": names["pm"], "var_pm": "Var vs PM", "py": names["py"],
        "var_py": "Var vs PY", "bud": "Budget", "var_bud": "Var vs budget", "flags": "Flagged vs"})
    st.dataframe(table.style.format({c: "{:,.0f}" for c in table.columns if c not in ("Line", "Flagged vs")},
                                    na_rep=""), hide_index=True)
    st.subheader("Draft commentary")
    for lid, row in flagged.iterrows():
        st.markdown(f"**{row['label']}**  \n{row['commentary']}")
    with st.expander("GL evidence behind the commentary"):
        st.dataframe(flux["drivers"], hide_index=True)
