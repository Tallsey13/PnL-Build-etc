# Outcome: App start page (Plan Phase 0: Project reorganization).
"""Start: what each screen is for."""
import streamlit as st

from core.settings import load_settings

st.title("FP&A Toolkit")
if load_settings()["demo_mode"]:
    st.write("Turn a raw general ledger into a monthly P&L, balance sheet, flux analysis, control checks and "
             "department Opex packs, with Excel downloads in which every figure is a live formula.")
    st.markdown("""
1. Open **Upload your files** and upload your GL, plus a budget, opening trial balance and HR file if you have them.
   No files handy? Click **Try with sample data**, or **Try a two-entity group** to see each entity and the
   consolidated group.
2. Confirm the columns, the line each account belongs on, and your departments. The toolkit pre-fills its guesses.
3. Click **Set up my company**. The P&L, Flux Analysis, Control Checks, Opex Packs and other screens appear in the sidebar.
""")
    st.info("Your files are used only for this visit. Nothing is stored after you close the page.")
    st.stop()
st.write("Pick a client at the top of the sidebar, load its raw files on **Load Data**, then open any screen. "
         "In the order you'd usually use them:")

st.markdown("""
| Screen | When to use it | Plan outcome |
|---|---|---|
| **Load Data** | Start here: upload the raw files (GL, budget, opening balances, HR). Every screen then works from them; nothing is saved | Web demo |
| **Client Setup** | Once per new client: map their GL and save their config | Client Setup |
| **Standardize GL** | Each month: turn the new GL into the standard shape and check it | GL loader |
| **P&L** | Build the monthly P&L, tie it to the GL, download it as Excel with live formulas | P&L Builder |
| **Balance Sheet & Cash Flow** | Build the monthly balance sheet and cash flow, checked to balance and tie to cash | Balance sheet and cash flow |
| **Flux Analysis** | Each month: every P&L line vs prior month, prior year and budget, with drafted commentary | Flux analysis |
| **Control Checks** | Each month: duplicate invoices, unusual manual journals, unreversed accruals, round-dollar charges | Control checks |
| **Covenants** | Each quarter: lender covenant tests from the statements, with pass/fail and headroom | Covenant calculator |
| **Opex Packs** | Each month: department packs and a consolidated finance pack in the house format (suppliers, T&E by person and vendor, payroll, headcount, bridge, BTL), from the GL, budget and HR file | Budget loader; Opex packs |
| **Variance Agent** | Investigate the material variances in a built pack and draft commentary | Opex Variance Agent |
| **Health Check** | After any change or update: run every check, fix outdated configs | Testing; Config versioning |
""")
st.caption("Each client chooses which tool screens it uses, in the `tools:` list of its client.yaml, "
           "so some screens may not appear for every client.")

st.info("New here? Open **Health Check** and click **Run all checks**. "
        "If every line passes, the toolkit is working.")
st.caption("Statements, flux analysis, Opex packs and the other Phase 1 tools are added as screens "
           "as they are built. README.md maps every file to its plan outcome.")
