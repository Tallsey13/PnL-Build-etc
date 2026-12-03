# Outcome: Opex Variance Agent screen (Plan Phase 1: Flux analysis). Map: FP-01.
"""Opex Variance Agent: a 615 Analytics tool.

Run:  double-click Start Toolkit.bat, then choose Variance Agent in the sidebar
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import streamlit as st

from opex_agent.agent import investigate
from opex_agent.llm import ClaudeBackend, OllamaBackend, RulesBackend, claude_key_from_secrets, claude_model_from_secrets
from opex_agent.pack import load_pack
from opex_agent.tools import anomaly_scan, list_variances, money
from opex_agent.writeback import write_commentary
from core.settings import load_settings

from core.config import ROOT, current_client, load_config
from core.workspace import output_dir
SETTINGS = load_settings()
DEMO = SETTINGS["demo_mode"]
AI = SETTINGS["ai"]

st.markdown("""
<style>
.block-container {padding-top: 2rem; max-width: 1200px;}
.conf {display:inline-block; padding:2px 10px; border-radius:10px; font-size:0.8rem; font-weight:600;}
.conf-high {background:#DDEFE6; color:#1F5C45;} .conf-medium {background:#FBEFD5; color:#7A5410;}
.conf-low {background:#F8DEDA; color:#8A2E22;}
</style>""", unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def _load(data: bytes, units: str):
    return load_pack(io.BytesIO(data), units)


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Pack")
    folder = current_client()
    from core.entity import suffix
    try:
        _sfx = suffix(load_config(folder / "client.yaml"))
    except Exception:
        _sfx = ""
    built = sorted((output_dir(folder, ROOT) / "packs" / (folder.name + (f"_{_sfx}" if _sfx else ""))).glob("*/*.xlsx"),
                   key=lambda p: (-int(p.parent.name.replace("-", "")), p.name)) if folder else []
    if built:
        choice = st.selectbox("Pack (built on the Opex Packs screen)", built,
                              format_func=lambda p: f"{p.parent.name}: {p.name.split(' - Opex Pack')[0]}")
        pack_bytes, pack_name = choice.read_bytes(), choice.name
    units = "label"                                   # built packs are in whole dollars

    st.header("Model")
    secret_key = claude_key_from_secrets()
    modes = ["Local model (Ollama)", "Rules only (no AI)", "Claude (API key)"]
    if DEMO:     # the website: Claude only if the owner set a key in Streamlit's secrets, never a visitor's key
        modes = ["Claude AI agent", "Rules only (no AI)"] if secret_key else ["Rules only (no AI)"]
    start = 0 if DEMO else {"ollama": 0, "rules": 1, "claude": 2}.get(AI.get("mode"), 0)
    mode = st.radio("Who writes the commentary?", modes, index=start,
                    help="With AI, the model chooses which evidence to look at and writes the commentary; "
                         "Python does the arithmetic and checks every figure. Rules-only runs a fixed "
                         "investigation with no AI.")
    if mode == "Local model (Ollama)":
        url = st.text_input("Ollama address", AI.get("ollama_url", "http://localhost:11434"))
        probe = OllamaBackend(url=url)
        models = probe.available_models()
        if models:
            model = st.selectbox("Model", models)
            st.caption(f"Connected: {len(models)} model(s) installed.")
        else:
            model = st.text_input("Model", AI.get("ollama_model", "qwen2.5:7b"))
            st.warning("Ollama isn't reachable. Start it, or switch to Rules only. "
                       "If it can't connect mid-run, the agent falls back to rules.")
        backend = OllamaBackend(model, url)
    elif mode == "Claude AI agent":
        backend = ClaudeBackend(secret_key, claude_model_from_secrets(AI.get("claude_model", "claude-sonnet-5-5")))
        st.caption("The variance and the transactions the agent looks at are sent to Anthropic's API to "
                   "write the commentary. Use Rules only to keep everything in this session.")
    elif mode == "Claude (API key)":
        key = st.text_input("Anthropic API key", value=secret_key or "", type="password")
        model = st.text_input("Model", AI.get("claude_model", "claude-sonnet-5-5"))
        backend = ClaudeBackend(key, model) if key else RulesBackend()
        if not key:
            st.caption("No key entered; using Rules only.")
    else:
        backend = RulesBackend()

    st.header("Materiality")
    basis = st.radio("Compare", ["month", "ytd"], format_func={"month": "This month", "ytd": "Year to date"}.get,
                     horizontal=True)
    min_dollars = st.number_input("Minimum variance ($)", 0, 1_000_000,
                                  int(SETTINGS["materiality"]["min_dollars"]), step=500)
    min_pct = st.slider("Minimum variance (%)", 0, 50, round(SETTINGS["materiality"]["min_pct"] * 100)) / 100

if not built:
    st.title("Variance Agent")
    st.info("No packs built for this client yet. Open **Opex Packs**, pick a month and click "
            "**Build Opex packs**; the agent then investigates those packs.")
    st.stop()
pack = _load(pack_bytes, units)
if st.session_state.get("pack_key") != (pack_name, units):
    st.session_state.update(pack_key=(pack_name, units), results={}, approved={})

# ---------------------------------------------------------------- header
st.title(f"{pack.owner}: {pack.category}")
st.caption(f"Operating expense variance review for {pack.month_label}. {' '.join(pack.notes)}")

var = list_variances(pack, basis, min_dollars, min_pct)
table = var.table
material = table[table["material"]]
anoms = anomaly_scan(pack)
a_col, b_col, c_col, d_col = st.columns(4)
tot_a, tot_b = table[f"{basis}_actual"].sum(), table[f"{basis}_budget"].sum()
a_col.metric("Actual", money(tot_a))
b_col.metric("Budget", money(tot_b))
c_col.metric("Variance", money(tot_b - tot_a), delta=f"{(tot_b - tot_a) / tot_b:+.1%} vs budget",
             delta_color="normal")
d_col.metric("Material variances", len(material), delta=f"{len(anoms)} flags", delta_color="off")

tab_var, tab_inv, tab_anom, tab_out = st.tabs(["Variances", "Investigate", "Flags", "Approved commentary"])

# ---------------------------------------------------------------- variances
with tab_var:
    show = table[["line", "section", f"{basis}_actual", f"{basis}_budget", f"{basis}_var", f"{basis}_var_pct",
                  "fy_remaining", "material"]].rename(columns={
        "line": "Report line", "section": "Group", f"{basis}_actual": "Actual", f"{basis}_budget": "Budget",
        f"{basis}_var": "Variance", f"{basis}_var_pct": "Var %", "fy_remaining": "FY budget left",
        "material": "Material"})

    def _color(v):
        return "color: #A3352B" if v < 0 else "color: #1F6B4E"

    st.dataframe(
        show.style.format({"Actual": "${:,.0f}", "Budget": "${:,.0f}", "Variance": "${:,.0f}",
                           "Var %": "{:+.0%}", "FY budget left": "${:,.0f}"})
        .map(_color, subset=["Variance", "Var %", "FY budget left"]),
        hide_index=True, width="stretch")
    st.caption("Variance = budget - actual, as in the pack: negative (red) is over budget.")

# ---------------------------------------------------------------- investigate
with tab_inv:
    picks = st.multiselect("Lines to investigate", table["line"].tolist(), default=material["line"].tolist())
    if st.button(f"Run agent on {len(picks)} line(s)", type="primary", disabled=not picks):
        for line in picks:
            with st.status(f"Investigating {line}…", expanded=False) as status:
                inv = investigate(pack, line, backend, basis)
                for s in inv.steps:
                    st.write(f"**{s.tool}** {s.args or ''}: {s.thought}")
                status.update(label=f"{line}: done ({len(inv.steps)} steps)", state="complete")
            st.session_state.results[line] = inv

    tx = pack.transactions
    for line, inv in st.session_state.results.items():
        direction = "over" if inv.variance < 0 else "under"
        with st.expander(f"{line}: {money(abs(inv.variance))} {direction} budget", expanded=True):
            st.markdown(f'<span class="conf conf-{inv.confidence}">{inv.confidence} confidence</span> '
                        f'&nbsp; written by {inv.mode}', unsafe_allow_html=True)
            for w in inv.warnings:
                st.warning(w)
            text = st.text_area("Draft commentary (edit before approving)", inv.explanation,
                                key=f"txt_{line}", height=120)
            if inv.drivers:
                st.markdown("**Drivers:** " + "; ".join(inv.drivers))
            if inv.follow_up:
                st.markdown(f"**To confirm:** {inv.follow_up}")
            ids = [int(v[1:]) for v in inv.evidence if v[1:].isdigit()]
            if ids:
                ev = tx[(tx["Report Line"] == line) & tx["Voucher"].isin(ids) & (tx["Period"] == pack.period)]
                st.markdown("**Evidence**")
                st.dataframe(ev[["Voucher", "Posting Date", "Supplier / source", "Description", "Daybook", "Amount"]]
                             .style.format({"Amount": "${:,.2f}", "Posting Date": "{:%m/%d/%Y}"}),
                             hide_index=True, width="stretch")
            with st.popover("See how the agent got here"):
                for i, s in enumerate(inv.steps, 1):
                    st.markdown(f"**Step {i}: {s.tool}** {s.args or ''}  \n_{s.thought}_")
                    st.code(s.result.text, language=None)
            approved = st.checkbox("Approve this commentary", key=f"ok_{line}",
                                   value=line in st.session_state.approved)
            if approved:
                st.session_state.approved[line] = text
            else:
                st.session_state.approved.pop(line, None)

# ---------------------------------------------------------------- flags
with tab_anom:
    st.write("Checks that run on every line without AI: possible duplicate invoices, new suppliers with large "
             "first charges, spend spikes against the line's own history, and full-year budget risk at the "
             "current run rate.")
    if anoms.empty:
        st.success("No flags this month.")
    else:
        st.dataframe(anoms.style.format({"Amount": "${:,.0f}"}), hide_index=True, width="stretch")

# ---------------------------------------------------------------- output
with tab_out:
    approved = st.session_state.approved
    if not approved:
        st.info("Approve commentary on the Investigate tab and it will appear here.")
    else:
        for line, text in approved.items():
            st.markdown(f"**{line}**  \n{text}")
        out = write_commentary(pack_bytes, approved)
        st.download_button("Download pack with commentary", out,
                           file_name=pack_name.replace(".xlsx", " - with commentary.xlsx"),
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           type="primary")
        if not DEMO and st.button("Save commentary into the pack"):
            choice.write_bytes(out)                    # the built pack now carries the approved commentary
            st.success(f"Saved into {choice.name}. The Opex Packs screen downloads it with commentary.")
        st.caption("Commentary is written into the Commentary column of the Summary tab. Nothing else changes.")
