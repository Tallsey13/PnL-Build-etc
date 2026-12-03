# Outcome: Opex packs screen (Plan Phase 1: Budget loader, Opex packs). Map: FP-02.
"""Opex Packs: build every department's actuals-vs-budget pack from the raw GL and the budget."""
import io
import os
import zipfile

import pandas as pd
import streamlit as st

from core.budget import load_budget
from core.config import ROOT, ConfigError, current_client, load_config
from core.workspace import output_dir
from core.loader import standardize_gl
from opex_pack.builder import build_packs
from core.hr import load_hr
from core.settings import load_settings
from pnl.builder import assign_lines, check_formulas, check_structure
from pnl.flux import compute_flux

os.chdir(ROOT)

st.title("Opex Packs")
st.write("Builds one pack per department, plus a consolidated pack for finance, straight from the GL, the budget "
         "and the HR file: Summary with drafted commentary, suppliers, T&E by person and by vendor, payroll, "
         "headcount, people moves, payroll bridge, below-the-line projects and every transaction. Each tab has "
         "check cells that tie back to the Summary. The Variance Agent then investigates the packs built here.")

folder = current_client()
if folder is None:
    st.warning("No clients yet. Set one up on the Client Setup screen.")
    st.stop()
st.caption(f"Client: **{folder.name}** (change it at the top of the sidebar)")
try:
    cfg = load_config(folder / "client.yaml")
    structure = load_config(folder / "pnl.yaml")
except ConfigError as e:
    st.error(f"Can't use this client's config: {e}")
    st.stop()
missing = [k for k in ("departments", "budget", "opex_packs") if not cfg.get(k)]
if not missing and not (cfg.get("opex_packs") or {}).get("sections"):
    missing = ["opex_packs: sections"]
if missing:
    st.warning(f"This client's client.yaml needs these sections first: {', '.join(missing)}.")
    st.stop()
problems = check_structure(structure) + check_formulas(structure)
if problems:
    st.error("Fix pnl.yaml first:\n\n" + "\n".join(f"- {p}" for p in problems))
    st.stop()


@st.cache_data(show_spinner="Reading the GL and the budget...")
def prepare(folder_name: str):
    gl = assign_lines(standardize_gl(cfg), structure)
    budget, issues = load_budget(cfg, dict(zip(gl["gl_account"], gl["account_name"])))
    return gl, budget, issues


gl, budget, issues = prepare(f"{folder}|{cfg.get('entity_scope', '')}")   # one cache entry per company and entity
if issues:
    st.error("The budget needs attention before packs can be built:\n\n" + "\n".join(f"- {i}" for i in issues))
    st.stop()

budget_years = sorted({p[:4] for p in budget["period"]})
months = sorted(p for p in gl["period"].unique() if p[:4] in budget_years)
if not months:
    st.warning("The GL has no months in the budget's year(s).")
    st.stop()
period = st.selectbox("Month", months[::-1], format_func=lambda p: f"{p[5:]}/{p[:4]}")

if cfg.get("hr"):                           # who sees which people, and whose pay, in their pack
    from opex_pack.hr_tabs import DETAIL_LABELS, detail_level
    with st.expander("Employee detail in each pack", expanded=False):
        st.caption("Each pack can list the people in its departments. Choose per budget owner: no list, names "
                   "and titles, or names with salary and payroll cost. Defaults come from the company's setup "
                   "(hr: employee_detail).")
        owners = sorted({str(d.get("owner")) for d in (cfg.get("departments") or {}).values() if d.get("owner")})
        cons = (cfg.get("opex_packs") or {}).get("consolidated") or {}
        cons_label = f"Consolidated pack ({cons.get('owner', 'Finance')})"
        rows = [{"Pack owner": o, "Employee detail": DETAIL_LABELS[detail_level(cfg, o)]} for o in owners]
        rows.append({"Pack owner": cons_label,
                     "Employee detail": DETAIL_LABELS[detail_level(cfg, cons.get("owner", "Finance"), True)]})
        edited = st.data_editor(pd.DataFrame(rows), hide_index=True, disabled=["Pack owner"], key="emp_detail",
                                column_config={"Employee detail": st.column_config.SelectboxColumn(
                                    options=list(DETAIL_LABELS.values()), required=True)})
        back = {v: k for k, v in DETAIL_LABELS.items()}
        chosen = dict(zip(edited["Pack owner"], edited["Employee detail"].map(back)))
        cfg.setdefault("hr", {})["employee_detail"] = {
            "default": "names", "consolidated": chosen.pop(cons_label),
            "owners": {o: lvl for o, lvl in chosen.items()}}

if st.button("Build Opex packs", type="primary"):
    from core.entity import suffix
    out_dir = output_dir(folder, ROOT) / "packs" / (folder.name + (f"_{suffix(cfg)}" if suffix(cfg) else "")) / period
    for old in out_dir.glob("*.xlsx") if out_dir.exists() else []:
        old.unlink()                              # a rebuild replaces the month's packs, never mixes with them
    with st.spinner("Building packs..."):
        settings = load_settings()
        fx = settings.get("flux") or {}
        flux = compute_flux(gl, structure, budget, period, fx.get("min_dollars", 10000), fx.get("min_pct", 0.10),
                             card_sources=tuple(((cfg.get("opex_packs") or {}).get("te") or {}).get("card_sources") or []))
        mat = settings.get("materiality") or {}
        packs, tie = build_packs(cfg, structure, gl, budget, period, out_dir, flux=flux, hr=load_hr(cfg),
                                 materiality=(mat.get("min_dollars", 1500), mat.get("min_pct", 0.05)))
    st.session_state["packs_result"] = (period, packs, tie, out_dir)

if "packs_result" in st.session_state:
    period_built, packs, tie, out_dir = st.session_state["packs_result"]
    if tie["ties"].all():
        st.success(f"{len(packs) - 1} department packs and the consolidated finance pack built for {period_built}. "
                   "The consolidated pack equals the GL, and the department packs add up to it, to the cent.")
    else:
        st.error("The packs don't add up for this month: see the check below.")
    show = packs.copy()
    show["month_variance"] = show["month_budget"] - show["month_actual"]
    st.dataframe(show[["department", "owner", "lines", "month_actual", "month_budget", "month_variance",
                       "ytd_actual", "ytd_budget"]].style.format(
        {c: "{:,.0f}" for c in ["month_actual", "month_budget", "month_variance", "ytd_actual", "ytd_budget"]}),
        hide_index=True)
    st.caption("Variance = budget - actual: negative means over budget.")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name in packs["file"]:
            z.write(out_dir / name, name)
    st.download_button(f"Download all {len(packs)} packs (zip)", buffer.getvalue(),
                       file_name=f"{cfg['client']} - Opex Packs - {period_built}.zip", type="primary")
    for name in packs["file"]:
        st.download_button(f"Download {name}", (out_dir / name).read_bytes(), file_name=name, key=f"dl_{name}")
    with st.expander("Check: packs vs GL"):
        st.dataframe(tie, hide_index=True)
    st.info("Next: open **Variance Agent** to investigate these packs.")
