# Outcome: The web demo (Plan: publish on Streamlit). Optional password gate.
"""Ask for a password before showing the app, if one is set in Streamlit's secrets.

Set it in Streamlit Cloud under Manage app -> Settings -> Secrets, for example:
    password = "choose-something"
(APP_PASSWORD or app_password also work.) With no password secret, the app is open to anyone with the link.
"""
import hmac

import streamlit as st

NAMES = ("password", "APP_PASSWORD", "app_password", "PASSWORD")


def _secret() -> str | None:
    try:
        return next((str(st.secrets[n]) for n in NAMES if n in st.secrets), None)
    except Exception:                       # no secrets file at all (e.g. on the laptop)
        return None


def require_password() -> None:
    """Stop the page with a password box until the right password is entered (once per visit)."""
    expected = _secret()
    if not expected or st.session_state.get("password_ok"):
        return

    def check():
        st.session_state["password_ok"] = hmac.compare_digest(st.session_state.get("pw_entry", ""), expected)
        st.session_state["pw_tried"] = True
        st.session_state.pop("pw_entry", None)    # don't keep the typed password around

    st.title("FP&A Toolkit")
    st.text_input("Password", type="password", key="pw_entry", on_change=check)
    if st.session_state.get("pw_tried") and not st.session_state.get("password_ok"):
        st.error("That password isn't right.")
    st.caption("This demo is password protected. Contact halsey@615analytics.com for access.")
    st.stop()
