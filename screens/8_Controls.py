# Outcome: Control checks screen (Plan Phase 1). Map: AC-03, AC-04, CA-01.
"""Control Checks: scan the whole GL for one month: duplicate invoices, unusual manual journals,
unreversed accruals and round-dollar entries."""
import io
import os

import pandas as pd
import streamlit as st

from core.config import ROOT, ConfigError, current_client, load_config
from core.controls import run_controls
from core.loader import standardize_gl

os.chdir(ROOT)

st.title("Control Checks")
st.write("Scans every GL line for the month and lists what a controller should look at: possible duplicate "
         "invoices, unusual manual journals, accruals nothing cleared, and round-dollar charges that aren't "
         "recurring. The checks only flag; you decide.")

folder = current_client()
if folder is None:
    st.warning("No clients yet. Set one up on the Client Setup screen.")
    st.stop()
st.caption(f"Client: **{folder.name}** (change it at the top of the sidebar)")
try:
    cfg = load_config(folder / "client.yaml")
except ConfigError as e:
    st.error(f"Can't use this client's config: {e}")
    st.stop()


@st.cache_data(show_spinner="Reading the GL...")
def prepare(name: str):
    return standardize_gl(cfg)


gl = prepare(f"{folder}|{cfg.get('entity_scope', '')}")   # one cache entry per company and entity
months = sorted(gl["period"].unique())
period = st.selectbox("Month", months[::-1], format_func=lambda p: pd.Timestamp(p + "-01").strftime("%b %Y"))

if st.button("Run control checks", type="primary"):
    findings, summary = run_controls(gl, cfg, period)
    st.session_state["controls_result"] = (period, findings, summary)

if "controls_result" in st.session_state:
    period_run, findings, summary = st.session_state["controls_result"]
    cols = st.columns(len(summary))
    for col, (_, r) in zip(cols, summary.iterrows()):
        col.metric(r["check"], r["items to review"])
    if findings.empty:
        st.success(f"Nothing to review for {pd.Timestamp(period_run + '-01'):%b %Y}.")
    else:
        st.warning(f"{len(findings)} item(s) to review for {pd.Timestamp(period_run + '-01'):%b %Y}.")
        st.dataframe(findings, hide_index=True)
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer) as writer:
            summary.to_excel(writer, sheet_name="Summary", index=False)
            findings.to_excel(writer, sheet_name="Items to review", index=False)
        st.download_button("Download items to review (Excel)", buffer.getvalue(),
                           file_name=f"{cfg['client']} - Control Checks - {period_run}.xlsx", type="primary")
    st.caption("Thresholds can be changed in client.yaml under controls: duplicate_min, manual_min, round_min, "
               "round_to. The round-dollar check runs once the GL has 12 months of history.")
