# Outcome: Balance sheet and cash flow screen (Plan Phase 1). Map: FR-01, FR-03, CT-01.
"""Balance Sheet & Cash Flow: build both from the GL and opening balances, check them, download as Excel."""
import io
import os

import pandas as pd
import streamlit as st

from core.config import ROOT, ConfigError, current_client, load_config
from core.loader import standardize_gl
from pnl.balance_sheet import build_balance_sheet, check_bs_structure, load_opening
from pnl.bs_excel import write_bs_workbook
from pnl.builder import assign_lines

os.chdir(ROOT)

st.title("Balance Sheet & Cash Flow")
st.write("Builds the monthly balance sheet and the indirect cash flow from the same GL as the P&L, starting "
         "from the client's opening trial balance. Checks that assets equal liabilities plus equity and that "
         "the cash flow ties to cash, every month.")

folder = current_client()
if folder is None or not (folder / "bs.yaml").exists():
    st.warning("This client has no bs.yaml (balance sheet structure) yet.")
    st.stop()
st.caption(f"Client: **{folder.name}** (change it at the top of the sidebar)")

if st.button("Build balance sheet & cash flow", type="primary"):
    try:
        cfg = load_config(folder / "client.yaml")
        pnl = load_config(folder / "pnl.yaml")
        bs = load_config(folder / "bs.yaml")
    except ConfigError as e:
        st.error(f"Can't use this client's config: {e}")
        st.stop()
    problems = check_bs_structure(bs)
    if problems:
        st.error("Fix bs.yaml first:\n\n" + "\n".join(f"- {p}" for p in problems))
        st.stop()
    with st.spinner("Building..."):
        gl = assign_lines(standardize_gl(cfg), pnl)
        opening, notes = load_opening(cfg)
        result = build_balance_sheet(gl, opening, bs)
        buffer = io.BytesIO()
        as_of = (cfg.get("opening_balances") or {}).get("as_of") or pd.Timestamp(min(gl["period"]) + "-01") \
            - pd.Timedelta(days=1)
        write_bs_workbook(gl, result, bs, str(as_of)[:10], cfg["client"], buffer)
    st.session_state["bs_result"] = (cfg["client"], result, notes, buffer.getvalue())

if "bs_result" in st.session_state:
    client, result, notes, xlsx = st.session_state["bs_result"]
    checks, lines, cf = result["checks"], result["lines"], result["cash_flow"]
    for note in notes:
        st.warning(note)
    a, b, c = st.columns(3)
    a.metric("Months that balance", f"{int(checks['balances'].sum())} of {len(checks)}")
    b.metric("Months the cash flow ties", f"{int(checks['cash flow ties'].sum())} of {len(checks)}")
    c.metric("Accounts not on a line", len(result["unmapped"]))
    if checks["balances"].all() and checks["cash flow ties"].all() and not result["unmapped"]:
        st.success("The balance sheet balances and the cash flow ties to cash, every month.")
    else:
        if result["unmapped"]:
            st.warning("These balance sheet accounts have no line in bs.yaml: " + ", ".join(result["unmapped"]))
        st.error("Some months don't agree: see the checks below.")
    st.download_button(f"Download {client} balance sheet & cash flow (Excel, live formulas)", xlsx,
                       file_name=f"{client} - Balance Sheet & Cash Flow.xlsx", type="primary")

    periods = [p for p in lines.columns if p not in ("label", "opening")]
    show = st.radio("Show", ["Last 12 months", "All months"], horizontal=True)
    cols = periods[-12:] if show == "Last 12 months" else periods
    names = [pd.Timestamp(p + "-01").strftime("%b-%y") for p in cols]
    st.subheader("Balance sheet")
    t = lines.set_index("label")[cols]
    t.columns = names
    st.dataframe(t.style.format("{:,.0f}"))
    st.subheader("Cash flow")
    f = cf.drop(columns="section")[cols]
    f.columns = names
    st.dataframe(f.style.format("{:,.0f}"))
    with st.expander("Checks, by month"):
        st.dataframe(checks, hide_index=True)
