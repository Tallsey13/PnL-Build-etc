# Outcome: Settings, tool switches and demo mode (Plan Phase 0).
"""Toolkit-wide settings (settings.yaml), and which tools each client has switched on.

Every tool with a screen is listed in TOOLS. A client's client.yaml lists the ones it
uses under `tools:`; the app's sidebar shows only those. A client with no `tools:` list
gets them all.
"""
import os
from dataclasses import dataclass

from core.config import ROOT, ConfigError, load_config


@dataclass(frozen=True)
class Tool:
    file: str         # the screen, in screens/
    title: str        # its name in the sidebar
    icon: str


# Tools a client can switch on or off. Client Setup, Start and Health Check are always shown.
TOOLS = {
    "dashboard": Tool("screens/11_Dashboard.py", "Dashboard", "📈"),
    "standardize_gl": Tool("screens/2_Standardize_GL.py", "Standardize GL", "📒"),
    "pnl_mapping": Tool("screens/3_PnL_Mapping.py", "P&L", "🧾"),
    "balance_sheet": Tool("screens/6_Balance_Sheet.py", "Balance Sheet & Cash Flow", "⚖️"),
    "flux": Tool("screens/7_Flux.py", "Flux Analysis", "🔎"),
    "controls": Tool("screens/8_Controls.py", "Control Checks", "🛡️"),
    "covenants": Tool("screens/10_Covenants.py", "Covenants", "📏"),
    "opex_packs": Tool("screens/5_Opex_Packs.py", "Opex Packs", "📦"),
    "variance_agent": Tool("screens/4_Variance_Agent.py", "Variance Agent", "📊"),
}


def load_settings() -> dict:
    """settings.yaml, checked. TOOLKIT_DEMO_MODE=1 in the environment turns demo mode on."""
    settings = load_config(ROOT / "settings.yaml")
    if os.environ.get("TOOLKIT_DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on"):
        settings["demo_mode"] = True
    settings["demo_mode"] = bool(settings.get("demo_mode"))
    return settings


def client_tools(cfg: dict) -> list[str]:
    """The tools a client has switched on, in TOOLS order. Unknown names stop with a plain message."""
    wanted = cfg.get("tools")
    if wanted is None:
        return list(TOOLS)
    unknown = [t for t in wanted if t not in TOOLS]
    if unknown:
        raise ConfigError(f"{cfg.get('client', 'This client')} lists unknown tool(s): {', '.join(unknown)}. "
                          f"Known tools: {', '.join(TOOLS)}.")
    return [t for t in TOOLS if t in wanted]
