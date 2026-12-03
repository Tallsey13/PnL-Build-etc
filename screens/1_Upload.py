# Outcome: Upload & map (Plan: The web demo - upload only, no saved clients).
"""Upload your files: a visitor's raw exports in, a working set of screens out. Nothing is saved.

1 Files  2 Columns  3 Accounts  4 Sources & departments  5 Build. Every dropdown and table starts
with the toolkit's best guess (core/web_setup.py); the visitor only fixes what is wrong.
"""
import hashlib
import io
from pathlib import Path

import pandas as pd
import streamlit as st

from core.config import ROOT, load_config
from core.loader import run_checks, standardize_gl
from core.setup_helpers import PERIOD_FORMATS
from core import web_setup as w
from pnl.balance_sheet import load_opening

def _first(*dirs):
    return next((d for d in dirs if d.exists()), dirs[0])


# Two samples: the website package keeps them in sample_data/ and sample_data/group/
SAMPLES = {
    "single": {"name": "Brightwater Software (sample)", "button": "Try with sample data",
               "help": "Brightwater Software, a fictitious SaaS company.",
               "dir": _first(ROOT / "sample_data", ROOT / "clients" / "brightwater" / "data"),
               "files": {"gl": "Brightwater_GL_2025-2026.xlsx", "budget": "Brightwater_Budget.xlsx",
                         "opening_balances": "Brightwater_Opening_TB_2024-12-31.xlsx", "hr": "Brightwater_HR.xlsx",
                         "coa": "Brightwater_COA.xlsx"}},
    "group": {"name": "Brightwater Group (sample)", "button": "Try a two-entity group",
              "help": "Brightwater Group: two legal entities in one GL (a Company column) with intercompany fees.",
              "dir": _first(ROOT / "sample_data" / "group", ROOT / "clients" / "brightwater_group" / "data"),
              "files": {"gl": "Group_GL_2025-2026.xlsx", "budget": "Group_Budget.xlsx",
                        "opening_balances": "Group_Opening_TB_2024-12-31.xlsx", "hr": "Group_HR.xlsx",
                        "coa": "Group_COA.xlsx"},
              "entities": {"BWS": "Brightwater Software Inc", "BWC": "Brightwater Consulting LLC"}},
}
KINDS = [("gl", "General ledger", True, "Every journal line for the months to report on: one row per line."),
         ("budget", "Budget", False, "Monthly budget by account (and department). Needed for Opex packs."),
         ("opening_balances", "Opening trial balance", False,
          "Balances the day before the GL starts. Needed for the balance sheet and cash flow."),
         ("hr", "HR workbook", False, "Employees, people moves, payroll register, headcount plan (one sheet each). "
                                      "Adds headcount and payroll tabs to the packs."),
         ("coa", "Chart of accounts", False, "Account numbers with their names and types (e.g. Asset, Income, "
                                             "Cost of Goods Sold, Expense). Sharpens where each account lands, fills "
                                             "names the GL lacks, and includes accounts with no activity yet.")]
NONE = "(not in my file)"

st.title("Upload your files")
st.write("Start from your own exports. The toolkit guesses which column is which and where each account "
         "belongs; you confirm or fix the guesses, then every screen in the sidebar works from your files. "
         "**Nothing is saved**: your files are used for this visit only.")

# ---------------------------------------------------------------- quick restore
with st.expander("Been here before? Quick restore from your setup file",
                 expanded=not st.session_state.get("workspace")):
    st.caption("Drop the setup file you downloaded last time together with your data files. The toolkit puts "
               "each file in its place, reapplies your choices and sets the company up in one step.")
    quick = st.file_uploader("Setup file and data files", type=["yaml", "yml", "xlsx", "xlsm", "xls", "csv"],
                             accept_multiple_files=True, key="quick_files")
    if quick:
        setup_files = [f for f in quick if f.name.lower().endswith((".yaml", ".yml"))]
        data_files = [f for f in quick if not f.name.lower().endswith((".yaml", ".yml"))]
        if len(setup_files) != 1:
            st.info("Include exactly one setup file (.yaml) with your data files.")
        elif not data_files:
            st.info("Now add your data files (at least the general ledger).")
        else:
            try:
                saved = w.read_setup(setup_files[0].getvalue())
                def _xl(f):
                    if not f.name.lower().endswith(".csv"):
                        return f.name, f.getvalue()
                    buf = io.BytesIO()
                    pd.read_csv(io.BytesIO(f.getvalue())).to_excel(buf, sheet_name="Sheet1", index=False)
                    return Path(f.name).stem + ".xlsx", buf.getvalue()
                placed, unmatched = w.match_files(saved, [_xl(f) for f in data_files])
            except Exception as e:
                st.error(f"Couldn't read that setup file: {e}")
                placed, unmatched, saved = {}, [], None
            if saved:
                labels_q = {k: lab for k, lab, _, _ in KINDS}
                st.write("**" + saved.get("company", "Company") + "**: " + ", ".join(
                    f"{labels_q.get(k, k)} = {v[0]}" for k, v in placed.items()))
                if unmatched:
                    st.warning("These didn't match any file in your setup (different sheets or columns): "
                               + ", ".join(unmatched) + ". Use the full screen below for them.")
                if "gl" not in placed:
                    st.error("None of these files looks like the general ledger in your setup.")
                elif st.button("Restore and set up", type="primary"):
                    with st.spinner("Setting up from your saved choices..."):
                        try:
                            ws_r, notes_r = w.rebuild(saved, placed)
                            cfg_r = load_config(ws_r / "client.yaml")
                            checks_r = run_checks(standardize_gl(cfg_r), saved.get("company", "Company"))
                        except Exception as e:
                            st.error(f"Restore failed: {e}. Use the full screen below.")
                            st.stop()
                    st.session_state["workspace"] = {"source": "upload", "folder": str(ws_r),
                                                     "name": saved.get("company", "Company"),
                                                     "inputs": [labels_q.get(k, k).lower() for k in placed]}
                    st.session_state["up_checks"] = checks_r
                    st.session_state["up_restore_notes"] = notes_r
                    st.session_state["up_setup_bytes"] = setup_files[0].getvalue()
                    st.rerun()
    wsr = st.session_state.get("workspace")
    if wsr and wsr.get("source") == "upload" and st.session_state.get("up_restore_notes") is not None \
            and "up_checks" in st.session_state and not st.session_state.get("upf_gl"):
        st.success(f"**{wsr['name']}** is set up from your saved choices. Open any screen in the sidebar.")
        for n in st.session_state["up_restore_notes"]:
            st.caption("• " + n)

# ---------------------------------------------------------------- 1. files
st.header("1. Your files")
def _use_sample(which: str | None):
    st.session_state["up_sample"] = which
    st.session_state["up_name"] = SAMPLES[which]["name"] if which else "My Company"


left, right = st.columns([3, 2])
st.session_state.setdefault("up_name", "My Company")
name = left.text_input("Company name", key="up_name")
sample = SAMPLES.get(st.session_state.get("up_sample") or "")
with right:
    st.write("")
    b1, b2 = st.columns(2)
    b1.button(SAMPLES["single"]["button"], on_click=_use_sample, args=("single",), help=SAMPLES["single"]["help"])
    b2.button(SAMPLES["group"]["button"], on_click=_use_sample, args=("group",), help=SAMPLES["group"]["help"])
    if sample:
        st.caption(f"Using the {sample['name'].replace(' (sample)', '')} sample files. "
                   "Upload your own below to replace any of them.")
        st.button("Stop using the sample", on_click=_use_sample, args=(None,))
    with st.expander("Download the sample files"):
        for key, smp in SAMPLES.items():
            for kind, fname in smp["files"].items():
                if (smp["dir"] / fname).exists():
                    st.download_button(fname, (smp["dir"] / fname).read_bytes(), file_name=fname, key=f"dl_{key}_{kind}")

uploads = {}
for kind, label, required, what in KINDS:
    up = st.file_uploader(f"{label}{'' if required else ' (optional)'}", type=["xlsx", "xlsm", "xls", "csv"],
                          key=f"upf_{kind}", help=what)
    if up is not None:
        uploads[kind] = (up.name, up.getvalue())
    elif sample and kind in sample["files"] and (sample["dir"] / sample["files"][kind]).exists():
        uploads[kind] = (sample["files"][kind], (sample["dir"] / sample["files"][kind]).read_bytes())
if "gl" not in uploads:
    st.info("Upload a general ledger to start, or click **Try with sample data**.")
    st.stop()
_labels = {k: lab.lower() for k, lab, _, _ in KINDS}
st.caption("Using: " + ", ".join(f"{_labels.get(k, k)} ({v[0]})" for k, v in uploads.items()))


def to_excel_bytes(name_: str, data: bytes) -> tuple[str, bytes]:
    """CSV uploads become one-sheet Excel files, so every tool reads them the same way."""
    if not name_.lower().endswith(".csv"):
        return name_, data
    buf = io.BytesIO()
    pd.read_csv(io.BytesIO(data)).to_excel(buf, sheet_name="Sheet1", index=False)
    return Path(name_).stem + ".xlsx", buf.getvalue()


uploads = {k: to_excel_bytes(*v) for k, v in uploads.items()}
books = {k: pd.ExcelFile(io.BytesIO(v[1]), engine="openpyxl") for k, v in uploads.items()}


def sheet_pick(kind: str, label: str, words: list[str] | None = None) -> tuple[str, pd.DataFrame]:
    names = books[kind].sheet_names
    default = w.guess_sheet(names, words) if words else names[0]
    sheet = st.selectbox(f"{label}: sheet", names, index=names.index(default), key=f"sh_{kind}_{label}") \
        if len(names) > 1 else names[0]
    return sheet, pd.read_excel(books[kind], sheet_name=sheet)


def column_pickers(fields, columns, key, cols_per_row=3) -> dict[str, str | None]:
    """A dropdown per field, pre-set to the best guess. Returns {field: column or None}."""
    guesses = w.guess_columns(fields, columns)
    out = {}
    grid = st.columns(cols_per_row)
    for i, (f, required) in enumerate(fields):
        options = [NONE] + columns
        g = guesses[f]
        with grid[i % cols_per_row]:
            choice = st.selectbox(f"{f.replace('_', ' ')}{' *' if required else ''}", options,
                                  index=options.index(g) if g else 0, key=f"col_{key}_{f}")
        out[f] = None if choice == NONE else choice
    return out


def amount_pickers(columns, used, key) -> str | dict | None:
    rest = [c for c in columns if c not in used]
    dc = w.guess_columns([("debit", False), ("credit", False)], rest)
    style = st.radio("Amounts are in", ["One signed amount column", "Debit and credit columns"],
                     index=1 if dc["debit"] and dc["credit"] else 0, horizontal=True, key=f"amt_{key}")
    a, b = st.columns(2)
    if style.startswith("Debit"):
        d = a.selectbox("Debit column *", columns, index=columns.index(dc["debit"]) if dc["debit"] else 0,
                        key=f"dr_{key}")
        c = b.selectbox("Credit column *", columns, index=columns.index(dc["credit"]) if dc["credit"] else 0,
                        key=f"cr_{key}")
        return {"debit": d, "credit": c}
    g = w.guess("amount" if key != "budget" else "budget", rest, set())
    return a.selectbox("Amount column * (debits positive, credits negative)", columns,
                       index=columns.index(g) if g in columns else 0, key=f"am_{key}")


def period_format(values: pd.Series, key: str) -> str:
    detected = w.detect_period_format(values)
    fmts = list(PERIOD_FORMATS)
    fmt = st.selectbox("Period format", fmts, index=fmts.index(detected) if detected in fmts else 0,
                       format_func=lambda f: f"{PERIOD_FORMATS[f]}  ({f})", key=f"pf_{key}")
    if not detected:
        st.warning("None of the usual formats reads every period. Check the period column.")
    return fmt


def mapping(chosen: dict) -> dict:
    return {col: field for field, col in chosen.items() if col}


problems = []
# ---------------------------------------------------------------- 2. columns
st.header("2. Match the columns")
with st.expander("General ledger", expanded=True):
    gl_sheet, gl_raw = sheet_pick("gl", "General ledger")
    st.dataframe(gl_raw.head(3), hide_index=True)
    gl_cols = column_pickers(w.GL_FIELDS, list(gl_raw.columns), "gl")
    gl_amount = amount_pickers(list(gl_raw.columns), set(c for c in gl_cols.values() if c), "gl")
    gl_fmt = period_format(gl_raw[gl_cols["period"]], "gl") if gl_cols["period"] else None
    st.caption("* required. Account must be the natural account number (e.g. 6100), not a combined string.")
    for f, req in w.GL_FIELDS:
        if req and not gl_cols[f]:
            problems.append(f"General ledger: choose the {f.replace('_', ' ')} column.")
    picked = [c for c in list(gl_cols.values()) + (list(gl_amount.values()) if isinstance(gl_amount, dict)
                                                   else [gl_amount]) if c]
    if len(picked) != len(set(picked)):
        problems.append("General ledger: the same column is chosen twice.")

budget_map = tb_map = hr_map = None
if "budget" in uploads:
    with st.expander("Budget"):
        b_sheet, b_raw = sheet_pick("budget", "Budget")
        st.dataframe(b_raw.head(3), hide_index=True)
        b_cols = column_pickers(w.BUDGET_FIELDS, list(b_raw.columns), "budget", 4)
        b_fmt = period_format(b_raw[b_cols["period"]], "budget") if b_cols["period"] else None
        st.caption("Budget amounts should be positive for both revenue and costs.")
        if all(b_cols[f] for f, req in w.BUDGET_FIELDS if req):
            budget_map = {"sheet": b_sheet, "period_format": b_fmt, "columns": mapping(b_cols)}
        else:
            problems.append("Budget: choose the period, account and budget columns (or remove the budget file).")
if "opening_balances" in uploads:
    with st.expander("Opening trial balance"):
        t_sheet, t_raw = sheet_pick("opening_balances", "Trial balance")
        st.dataframe(t_raw.head(3), hide_index=True)
        t_cols = column_pickers([("gl_account", True), ("entity", False)], list(t_raw.columns), "tb", 2)
        t_amount = amount_pickers(list(t_raw.columns), {c for c in t_cols.values() if c}, "tb")
        first = None
        if gl_fmt and gl_cols["period"]:
            try:
                first = pd.to_datetime(gl_raw[gl_cols["period"]].astype(str), format=gl_fmt).min()
            except (ValueError, TypeError):
                pass
        as_of = st.date_input("Balances as of", (first - pd.Timedelta(days=1)) if first is not None
                              else pd.Timestamp.today(), key="tb_asof")
        if t_cols["gl_account"]:
            cols_map = {t_cols["gl_account"]: "gl_account"} | ({t_cols["entity"]: "entity"} if t_cols["entity"] else {})
            cols_map |= {v: k for k, v in t_amount.items()} if isinstance(t_amount, dict) else {t_amount: "amount"}
            tb_map = {"sheet": t_sheet, "as_of": str(as_of), "columns": cols_map}
coa, coa_map = None, None
if "coa" in uploads:
    with st.expander("Chart of accounts"):
        c_sheet, c_raw = sheet_pick("coa", "Chart of accounts")
        st.dataframe(c_raw.head(3), hide_index=True)
        cg = w.guess_coa(list(c_raw.columns))
        grid = st.columns(4)
        c_cols = {}
        for i, (f, req) in enumerate(w.COA_FIELDS):
            opts = [NONE] + list(c_raw.columns)
            with grid[i]:
                ch = st.selectbox(f"{f.replace('_', ' ')}{' *' if req else ''}", opts,
                                  index=opts.index(cg[f]) if cg[f] else 0, key=f"col_coa_{f}")
            c_cols[f] = None if ch == NONE else ch
        st.caption("Type is the account type in your system (Asset, Liability, Equity, Income, Cost of Goods Sold, "
                   "Expense, Other Income...). Group is an optional reporting category.")
        coa_map = {"sheet": c_sheet, "columns": c_cols}
        if c_cols["gl_account"]:
            from core.loader import as_id
            coa = c_raw.rename(columns={v: k for k, v in c_cols.items() if v})[[k for k, v in c_cols.items() if v]]
            coa["gl_account"] = as_id(coa["gl_account"])
            coa = coa[coa["gl_account"].notna()]
if "hr" in uploads:
    with st.expander("HR workbook"):
        hr_map = {}
        for part, (label, words, fields) in w.HR_PARTS.items():
            st.markdown(f"**{label}**")
            use = st.checkbox(f"My file has {label.lower()}", value=True, key=f"hr_use_{part}")
            if not use:
                continue
            s, raw = sheet_pick("hr", label, words)
            chosen = column_pickers(fields, list(raw.columns), f"hr_{part}", 4)
            missing = [f for f, req in fields if req and not chosen[f]]
            if missing:
                problems.append(f"HR {label}: choose {', '.join(missing)} (or untick it).")
            hr_map[part] = {"sheet": s, "columns": mapping(chosen)}
            if part == "payroll_register" and chosen["Component"]:
                comps = sorted(raw[chosen["Component"]].dropna().astype(str).unique())
                hr_map["pay_components"] = st.multiselect(
                    "Which pay types are base pay? (the rest count as employer taxes and benefits)", comps,
                    default=[c for c in comps if not any(x in c.lower() for x in ("tax", "benefit", "er "))],
                    key="hr_paycomp")
        if not any(k in hr_map for k in w.HR_PARTS):
            hr_map = None

if problems:
    for p in problems:
        st.error(p)
    st.stop()

# ---------------------------------------------------------------- read the GL once
gl_map = {"sheet": gl_sheet, "period_format": gl_fmt, "columns": mapping(gl_cols), "amount": gl_amount}
sig = hashlib.md5(repr((sorted((k, hashlib.md5(v[1]).hexdigest()) for k, v in uploads.items()),
                        gl_map, tb_map, None if coa is None else coa.to_csv())).encode()).hexdigest()
if st.session_state.get("up_sig") != sig:
    try:
        tmp = Path(st.session_state.setdefault("up_tmp", str(Path(__import__("tempfile").mkdtemp()))))
        (tmp / "gl.xlsx").write_bytes(uploads["gl"][1])
        gl = standardize_gl({"gl": {"file": str(tmp / "gl.xlsx"), **gl_map}, "default_owner": "Budget owner"})
        opening = None
        if tb_map:
            (tmp / "tb.xlsx").write_bytes(uploads["opening_balances"][1])
            opening, _ = load_opening({"opening_balances": {"file": str(tmp / "tb.xlsx"), **tb_map}})
    except Exception as e:
        st.error(f"Couldn't read the GL with these columns: {e}")
        st.stop()
    bad = gl["gl_account"][pd.to_numeric(gl["gl_account"], errors="coerce").isna()].unique()
    st.session_state.update(up_sig=sig, up_gl=gl, up_bad=list(bad[:5]),
                            up_table=w.account_table(gl, opening, coa),
                            up_sources=pd.DataFrame({"Journal source": sorted(gl["source_type"].dropna().astype(str)
                                                                              .unique())} if "source_type" in gl
                                                    else {"Journal source": []}),
                            up_depts=sorted(gl["cost_center"].dropna().astype(str).unique())
                            if "cost_center" in gl else [],
                            up_entities=sorted(gl["entity"].dropna().astype(str).unique()) if "entity" in gl else [])
gl = st.session_state["up_gl"]
if st.session_state["up_bad"]:
    st.error("Some accounts aren't numbers (e.g. " + ", ".join(map(str, st.session_state["up_bad"])) +
             "). Choose the natural account column, or split the account out in your export.")
    st.stop()
st.success(f"Read {len(gl):,} GL lines from {gl['period'].min()} to {gl['period'].max()}. "
           f"Debits minus credits: {round(gl["amount"].sum(), 2) + 0:,.2f}.")

# ---------------------------------------------------------------- 3. accounts
st.header("3. Put each account on a line")
st.write("Each account starts on the line its name and number suggest. Change any that are wrong: this decides "
         "the P&L, the balance sheet and the sections of the Opex packs.")
labels = {v: k for k, v in w.LINE_LABELS.items()}
table = st.session_state["up_table"].copy()
table["Line"] = table["line"].map(w.LINE_LABELS)
multi = len(st.session_state.get("up_entities", [])) > 1
cols_shown = ["gl_account", "account_name", "net", "lines", "Line"] + (["interco"] if multi else [])
edited = st.data_editor(
    table[cols_shown].rename(
        columns={"gl_account": "Account", "account_name": "Name", "net": "Net (debit +)", "lines": "GL lines",
                 "interco": "Intercompany"}),
    column_config={"Line": st.column_config.SelectboxColumn("Line", options=list(w.LINE_LABELS.values()),
                                                            required=True),
                   "Intercompany": st.column_config.CheckboxColumn(
                       "Intercompany", help="Ticked accounts are removed when the entities are consolidated."),
                   "Net (debit +)": st.column_config.NumberColumn(format="%.0f")},
    disabled=["Account", "Name", "Net (debit +)", "GL lines"], hide_index=True, key="up_lines", height=420)
table["line"] = edited["Line"].map(labels).values
if multi:
    table["interco"] = edited["Intercompany"].fillna(False).astype(bool).values
    st.caption(f"{int(table['interco'].sum())} intercompany account(s) ticked: they stay in each entity's own "
               "reports and are removed from the consolidated view.")
pnl_n = table["line"].isin(w.PNL_IDS).sum()
st.caption(f"{pnl_n} P&L accounts, {len(table) - pnl_n} balance sheet accounts.")

# ---------------------------------------------------------------- 4. sources and departments
st.header("4. Journal sources and departments")
left, right = st.columns(2)
with left:
    st.write("What each journal source is (it decides suppliers, card spend and the control checks):")
    src = st.session_state["up_sources"].copy()
    src["Kind"] = [w.guess_source(s) for s in src["Journal source"]]
    src = st.data_editor(src, column_config={"Kind": st.column_config.SelectboxColumn(
        "Kind", options=list(w.SOURCE_KINDS), required=True)}, disabled=["Journal source"], hide_index=True,
        key="up_src")
    sources = dict(zip(src["Journal source"], src["Kind"]))
with right:
    st.write("Department names and budget owners (each gets its own Opex pack):")
    codes = st.session_state["up_depts"]
    dep = st.data_editor(pd.DataFrame({"Code": codes, "Name": [f"Department {c}" for c in codes],
                                       "Owner": ["Budget owner"] * len(codes)}),
                         disabled=["Code"], hide_index=True, key="up_dep")
    departments = {r["Code"]: {"name": r["Name"] or r["Code"], "owner": r["Owner"] or "Budget owner"}
                   for _, r in dep.iterrows()}
    if not codes:
        st.caption("No department column chosen: the packs come out as one company-wide pack.")

entities = None
if st.session_state.get("up_entities") and len(st.session_state["up_entities"]) > 1:
    st.write("Entity names (every screen can show each entity on its own, or all of them consolidated):")
    ecodes = st.session_state["up_entities"]
    known = (sample or {}).get("entities", {})
    ent = st.data_editor(pd.DataFrame({"Code": ecodes, "Name": [known.get(c, c) for c in ecodes]}),
                         disabled=["Code"], hide_index=True, key="up_ent")
    entities = {r["Code"]: (r["Name"] or r["Code"]) for _, r in ent.iterrows()}

# ---------------------------------------------------------------- 5. build
st.header("5. Build")
if st.button("Set up my company", type="primary"):
    with st.spinner("Writing the setup and checking it..."):
        try:
            ws = w.build(name, uploads, gl_map, table, sources, departments, budget_map, tb_map, hr_map, entities)
            cfg = load_config(ws / "client.yaml")
            checks = run_checks(standardize_gl(cfg), name)
        except Exception as e:
            st.error(f"Setup failed: {e}")
            st.stop()
    st.session_state["workspace"] = {"source": "upload", "folder": str(ws), "name": name,
                                     "inputs": [k.replace("_", " ") for k in uploads]}
    st.session_state["up_checks"] = checks
    used = {"gl": [gl_sheet]} | ({"budget": [budget_map["sheet"]]} if budget_map else {}) \
        | ({"opening_balances": [tb_map["sheet"]]} if tb_map else {}) \
        | ({"coa": [coa_map["sheet"]]} if coa_map else {}) \
        | ({"hr": [v["sheet"] for k, v in hr_map.items() if isinstance(v, dict)]} if hr_map else {})
    sigs = {k: {s: [str(c) for c in pd.read_excel(books[k], sheet_name=s, nrows=0).columns] for s in sheets}
            for k, sheets in used.items()}
    st.session_state["up_setup_bytes"] = w.export_setup(name, gl_map, table, sources, departments, budget_map,
                                                        tb_map, hr_map, coa_map, entities, sigs)
    st.session_state["up_restore_notes"] = None
    st.rerun()

wsp = st.session_state.get("workspace")
if wsp and wsp.get("source") == "upload" and "up_checks" in st.session_state:
    st.success(f"**{wsp['name']}** is set up. Open **P&L**, **Flux Analysis** or **Opex Packs** in the sidebar.")
    st.dataframe(st.session_state["up_checks"], hide_index=True)
    st.caption("Change anything above and click **Set up my company** again to rebuild.")
if st.session_state.get("up_setup_bytes") and wsp and wsp.get("source") == "upload":
    st.download_button("Download my setup", st.session_state["up_setup_bytes"],
                       file_name=f"{wsp['name']} - toolkit setup.yaml", mime="text/yaml",
                       help="Your choices only, no data. Next time, drop it with your files under Quick restore.")
