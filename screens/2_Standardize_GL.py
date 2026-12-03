# Outcome: GL loader screen (Plan: Current state). Map: SD-01. Same as run_gl.py, with buttons.
"""Standardize GL: translate a client's GL into the standard model, check it, download it."""
import io
import os

import pandas as pd
import streamlit as st

from core.config import ROOT, ConfigError, current_client, load_config
from core.loader import run_checks, standardize_gl, write_output

os.chdir(ROOT)                              # configs name their files from the toolkit folder

st.title("Standardize GL")
st.write("Translates a client's GL into the standard shape every tool reads, and checks it. "
         "Do this each month when a new GL arrives.")

folder = current_client()
if folder is None:
    st.warning("No clients yet. Set one up on the Client Setup screen.")
    st.stop()
st.caption(f"Client: **{folder.name}** (change it at the top of the sidebar)")

if st.button("Standardize GL", type="primary"):
    try:
        cfg = load_config(folder / "client.yaml")
    except ConfigError as e:
        st.error(f"Can't use this client's config: {e}")
        st.info("The Health Check screen can upgrade it with one click.")
        st.stop()
    with st.spinner("Reading and checking the GL..."):
        gl = standardize_gl(cfg)
        checks = run_checks(gl, cfg["client"])
        from core.entity import elimination_status, has_entities, label
        if has_entities(cfg):
            checks = pd.concat([checks, pd.DataFrame([("Entity", label(cfg)),
                                                      ("Intercompany eliminations", elimination_status(
                                                          cfg, (load_config(folder / "pnl.yaml").get("pnl_accounts")
                                                                if (folder / "pnl.yaml").exists() else None)))],
                                                     columns=["Check", "Result"])], ignore_index=True)

    problems = checks[checks["Check"].isin(["GL accounts with no report line", "Cost centers with no owner",
                                            "Data model problems"]) & (checks["Result"] != "None")]
    if problems.empty:
        st.success("Everything maps cleanly.")
    else:
        st.warning("Some items need attention: see the checks below.")
    st.dataframe(checks, hide_index=True)

    buffer = io.BytesIO()
    write_output(gl, checks, buffer)
    name = f"{cfg['client']} - Standardized GL.xlsx"
    st.download_button("Download the standardized GL", buffer.getvalue(), file_name=name)
    st.caption("The workbook has three tabs: Checks, By Report Line (to tie out to the client's reports) "
               "and Transactions (the GL in the standard shape).")
