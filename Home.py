# Outcome: App start page and sidebar (Plan Phase 0: Project reorganization; Settings, tool switches and demo mode).
"""615 Analytics FP&A Toolkit: the app's front door.

The easy way: double-click "Start Toolkit.bat". Or from the toolkit folder:  streamlit run Home.py

This file builds the sidebar: a client picker, then the screens. Which tool screens appear
depends on the `tools:` list in the chosen client's client.yaml.
"""
import os
from pathlib import Path

import streamlit as st

from core.config import ROOT, ConfigError, list_clients, load_config
from core.environment import check_environment
from core.password import require_password
from core.settings import TOOLS, client_tools, load_settings

st.set_page_config(page_title="FP&A Toolkit", page_icon="📊", layout="wide")
os.chdir(ROOT)                                  # configs name their files from the toolkit folder
require_password()                              # only if a password is set in Streamlit's secrets

try:
    settings = load_settings()
except ConfigError as e:
    st.error(f"Can't read settings.yaml: {e}")
    st.stop()

tools, problem = [], None
clients, folder = [], None
demo = settings["demo_mode"]
ws = st.session_state.get("workspace")
uploaded = bool(ws and ws.get("source") == "upload" and Path(ws["folder"]).exists())
with st.sidebar:
    if demo:
        st.info("**Upload only:** your files are used for this visit and never saved.")
    if uploaded:
        st.success(f"Working on **{ws['name']}** from your uploaded files.")
        if st.button("Start over with other files"):
            for k in [k for k in st.session_state if k.startswith("up") or k == "workspace"]:
                del st.session_state[k]
            st.rerun()
        try:
            tools = client_tools(load_config(Path(ws["folder"]) / "client.yaml"))
        except ConfigError as e:
            problem = str(e)
    elif not demo:
        clients = list_clients()
        if clients:
            folder = st.selectbox("Client", clients, format_func=lambda p: p.name, key="client_folder")
            using_load = bool(ws and ws["source"] == str(folder) and Path(ws["folder"]).exists())
            if using_load:
                st.success(f"Using your uploaded files ({', '.join(ws['inputs'])}).")
                if st.button("Clear uploaded files"):
                    del st.session_state["workspace"]
                    st.rerun()
            else:
                st.caption("Using this client's saved files. Open **Load Data** to use your own.")
            try:
                tools = client_tools(load_config((Path(ws["folder"]) if using_load else folder) / "client.yaml"))
            except ConfigError as e:
                problem = str(e)
    # Entity: each legal entity on its own, or the group consolidated (core/entity.py)
    active = Path(ws["folder"]) if uploaded else (Path(ws["folder"]) if (not demo and ws and clients and
                                                                         ws["source"] == str(folder)) else
                                                 (folder if not demo and clients else None))
    try:
        ent_cfg = load_config(active / "client.yaml") if active else {}
    except ConfigError:
        ent_cfg = {}
    if ent_cfg.get("entities"):
        from core.entity import CONSOLIDATED, names
        options = [CONSOLIDATED] + list(names(ent_cfg))
        if st.session_state.get("entity") not in options:
            st.session_state["entity"] = CONSOLIDATED
        st.selectbox("Entity", options, key="entity",
                     format_func=lambda c: "Consolidated (all entities)" if c == CONSOLIDATED else
                     (names(ent_cfg)[c] if names(ent_cfg)[c] == c else f"{names(ent_cfg)[c]} ({c})"),
                     help="Every screen and download follows this choice. Consolidated adds the entities up "
                          "and removes intercompany.")
    if problem:
        st.error(f"This setup needs attention.\n\n{problem}")
    if not demo:
        outdated = [r["package"] for r in check_environment() if not r["ok"]]
        if outdated:
            st.warning(f"Package(s) missing or too old: {', '.join(outdated)}. Open **Health Check**.")

pages = [st.Page("screens/0_Start.py", title="Start", icon="🏠", default=True),
         st.Page("screens/1_Upload.py", title="Upload your files", icon="⬆️")]
if not demo:
    pages += [st.Page("screens/1_Load_Data.py", title="Load Data", icon="📥"),
              st.Page("screens/1_Client_Setup.py", title="Client Setup", icon="🗂️")]
pages += [st.Page(TOOLS[t].file, title=TOOLS[t].title, icon=TOOLS[t].icon) for t in tools]
if not demo:
    pages.append(st.Page("screens/9_Health_Check.py", title="Health Check", icon="✅"))
st.navigation(pages).run()
