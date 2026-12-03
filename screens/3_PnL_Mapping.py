# Outcome: P&L Builder screen (Plan Phase 1). Map: FR-01, FR-02, FR-04. Same as run_pnl.py, with buttons.
"""P&L: build a client's monthly P&L from its GL, tie it to the GL, and download it as Excel."""
import io
import os

import pandas as pd
import streamlit as st

from core.config import ROOT, ConfigError, current_client, load_config
from core.budget import load_budget
from core.loader import standardize_gl
from pnl.builder import assign_lines, build_pnl, check_formulas, check_structure, mapping_report, tie_out
from pnl.excel import write_pnl_workbook
from pnl.periods import SPANS, compare, file_name, span_label

os.chdir(ROOT)

st.title("P&L")
st.write("Builds the monthly P&L from the GL using the client's P&L structure (pnl.yaml), checks that it "
         "agrees with the GL to the cent, and gives you an Excel version in which every figure is a formula. "
         "Pick a month to add month, quarter-to-date and year-to-date comparisons with variances.")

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
    st.info("The Health Check screen can upgrade it with one click.")
    st.stop()


@st.cache_data(show_spinner=False)
def gl_periods(cfg_text: str) -> list[str]:
    return sorted(standardize_gl(cfg)["period"].unique())


available = gl_periods(str(cfg))
left, mid, right = st.columns([2, 2, 2])
end = left.selectbox("Month ended", available[::-1], format_func=lambda p: pd.Timestamp(p + "-01").strftime("%b %Y"),
                     help="Month, QTD and YTD are built to the end of this month.")
spans = left.multiselect("Periods", SPANS, default=SPANS,
                         help="Any one, any two, or all three side by side. The saved file is named for your choice.")
with mid:
    st.write("Compare with")
    want_py = st.checkbox("Prior year (same months)", value=True,
                          help="YTD to Nov 2026 is compared with YTD to Nov 2025: the same 11 months, not all of 2025.")
    want_bud = st.checkbox("Budget", value=bool(cfg.get("budget")), disabled=not cfg.get("budget"),
                           help="Needs a budget: in client.yaml, or uploaded on Load Data.")
right.caption("Variances: positive = favourable (more revenue or profit, less cost). Prior year and budget each "
              "get their own tab in the Excel download.")

if st.button("Build P&L", type="primary"):
    problems = check_structure(structure) + check_formulas(structure)
    if problems:
        st.error("Fix pnl.yaml first:\n\n" + "\n".join(f"- {p}" for p in problems))
        st.stop()

    with st.spinner("Building the P&L..."):
        gl = assign_lines(standardize_gl(cfg), structure)
        report = mapping_report(gl)
        lines, ratios = build_pnl(gl, structure)
        ties = tie_out(gl, lines, structure)
        budget = None
        if want_bud:
            budget, bud_problems = load_budget(cfg, dict(zip(gl["gl_account"], gl["account_name"])))
            if bud_problems:
                st.warning("Budget problems: " + " ".join(bud_problems))
        comp = compare(gl, structure, end, budget, want_py, spans) \
            if spans and (want_py or budget is not None) else None
        buffer = io.BytesIO()
        write_pnl_workbook(gl, structure, report, cfg["client"], buffer, end=end if comp else None,
                           budget=budget, prior_year=want_py, spans=spans)
    name = file_name(cfg["client"], end, spans if comp else [])
    st.session_state["pnl_result"] = (cfg["client"], report, lines, ratios, ties, buffer.getvalue(), comp, name)

if "pnl_result" in st.session_state:
    client, report, lines, ratios, ties, xlsx, comp, name = st.session_state["pnl_result"]
    unmapped = report[report["status"] == "NOT MAPPED"]

    a, b, c = st.columns(3)
    a.metric("Accounts mapped", int((report["status"] == "Mapped").sum()))
    b.metric("Not mapped", len(unmapped))
    c.metric("Months that tie to the GL", f"{int(ties['ties'].sum())} of {len(ties)}")
    if ties["ties"].all() and unmapped.empty:
        st.success("Every P&L account maps to a line, and the P&L agrees with the GL to the cent, every month.")
    else:
        if not unmapped.empty:
            st.warning("These P&L accounts have no line. Add their account range to a line in pnl.yaml:")
            st.dataframe(unmapped, hide_index=True)
        if not ties["ties"].all():
            st.error("The P&L doesn't agree with the GL in some months: see the tie-out below.")

    st.download_button(f"Download {name}", xlsx, file_name=name, type="primary")
    st.caption("Excel, every figure a live formula.")

    if comp is not None:
        st.subheader("Month, QTD and YTD")
        for note in comp["notes"]:
            st.caption(note)
        t = comp["lines"].set_index(("", "Line"))
        t.index.name = None
        t.columns = pd.MultiIndex.from_tuples([(span_label(s, comp["spans"][s]), m) for s, m in t.columns])
        money = [c for c in t.columns if not c[1].startswith("Var %")]
        pct = [c for c in t.columns if c[1].startswith("Var %")]

        def colour(v):
            return "" if pd.isna(v) else ("color: #1a7f37" if v > 0 else "color: #c62828" if v < 0 else "")
        st.dataframe(t.style.format("{:,.0f}", subset=money, na_rep="").format("{:.1%}", subset=pct, na_rep="")
                     .map(colour, subset=[c for c in t.columns if c[1].startswith("Var")]), width="stretch")
        if not comp["ratios"].empty:
            rt = comp["ratios"].set_index(("", "Line"))
            rt.index.name = None
            rt.columns = pd.MultiIndex.from_tuples([(span_label(s, comp["spans"][s]), m) for s, m in rt.columns])
            st.dataframe(rt.style.format("{:.1%}", na_rep=""), width="stretch")
            st.caption("Margin variances are in percentage points.")
        st.subheader("Monthly trend")

    periods = [p for p in lines.columns if p != "label"]
    show = st.radio("Show", ["Last 12 months", "All months"], horizontal=True)
    cols = periods[-12:] if show == "Last 12 months" else periods
    table = lines.set_index("label")[cols]
    table.columns = [pd.Timestamp(p + "-01").strftime("%b-%y") for p in cols]
    st.dataframe(table.style.format("{:,.0f}"))
    if not ratios.empty:
        rt = ratios.set_index("label")[cols]
        rt.columns = table.columns
        st.dataframe(rt.style.format("{:.1%}", na_rep=""))

    with st.expander("Tie-out: P&L bottom line vs GL, by month"):
        st.dataframe(ties, hide_index=True)
    with st.expander("Every account and where it went"):
        st.dataframe(report, hide_index=True)
