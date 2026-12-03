# Outcome: Config versioning (Plan Phase 0). Every config is checked before any tool uses it.
"""Load a config file, check its version and its required settings, and say plainly what is wrong.

Every config starts with `config_version`. When the toolkit changes a config's shape, the
version goes up and upgrade_configs.py brings old files forward. A config is never read
on a guess: an old, newer or incomplete file stops with a message that says what to do.
"""
from pathlib import Path

import yaml

CURRENT_VERSION = 1

# What each kind of config must contain. "gl.file" means the key "file" inside "gl".
REQUIRED = {
    "client": ["client", "gl.file", "gl.sheet", "gl.period_format", "gl.columns", "gl.amount"],
    "pnl": ["name", "pnl_accounts", "lines"],
    "settings": ["ai.mode", "materiality.min_dollars", "materiality.min_pct", "output_folder"],
    "bs": ["name", "bs_accounts", "lines", "balance_check"],
    "covenants": ["name", "test_months", "measures", "tests"],
}


class ConfigError(Exception):
    """A config can't be used as it is. The message says why and what to do."""


def config_kind(path) -> str:
    """pnl.yaml and bs.yaml are statement structures, settings.yaml the toolkit settings; anything else is a client config."""
    return {"pnl.yaml": "pnl", "bs.yaml": "bs", "covenants.yaml": "covenants",
            "settings.yaml": "settings"}.get(Path(path).name, "client")


def load_config(path, kind: str | None = None) -> dict:
    """Read a config and check it. Raises ConfigError with a plain message if it isn't usable."""
    path = Path(path)
    kind = kind or config_kind(path)
    if not path.exists():
        raise ConfigError(f"{path} doesn't exist. Check the folder name and spelling.")
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    version = cfg.get("config_version")
    if version is None:
        raise ConfigError(f"{path} has no config_version, so it was written for an older toolkit. "
                          f"Upgrade it with:  python upgrade_configs.py {path.parent}")
    if version > CURRENT_VERSION:
        raise ConfigError(f"{path} is config_version {version}, but this toolkit reads up to "
                          f"version {CURRENT_VERSION}. It was made by a newer toolkit: update the toolkit.")
    if version < CURRENT_VERSION:
        raise ConfigError(f"{path} is config_version {version}; this toolkit needs {CURRENT_VERSION}. "
                          f"Upgrade it with:  python upgrade_configs.py {path.parent}")

    missing = [key for key in REQUIRED[kind] if not _has(cfg, key)]
    if missing:
        raise ConfigError(f"{path} is missing required setting(s): {', '.join(missing)}.")
    if kind == "client" and cfg.get("entities"):
        from core.entity import scope_from_session
        cfg = scope_from_session(cfg)            # the sidebar's Entity choice (each entity or consolidated)
    return cfg


def _has(cfg: dict, dotted: str) -> bool:
    """True if a dotted key such as "gl.file" is present and not blank."""
    node = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or node.get(part) in (None, "", [], {}):
            return False
        node = node[part]
    return True


def upgrade_text(text: str) -> tuple[str, int | None]:
    """Bring one config file's text to CURRENT_VERSION. Returns (new text, old version).

    Version 0 (no config_version line) to version 1 changes nothing but the version line,
    so the line goes at the top and every comment in the file is kept. A future upgrade
    that changes the shape adds its step here.
    """
    cfg = yaml.safe_load(text) or {}
    old = cfg.get("config_version")
    if old == CURRENT_VERSION:
        return text, old
    if old is None:
        lines = text.splitlines(keepends=True)
        first = next((i for i, l in enumerate(lines) if l.strip() and not l.lstrip().startswith("#")),
                     len(lines))           # after the opening comments, before the first setting
        lines.insert(first, f"config_version: {CURRENT_VERSION}\n\n")
        return "".join(lines), old
    raise ConfigError(f"No upgrade step from config_version {old} to {CURRENT_VERSION}.")


# ---------------------------------------------------------------- used by the app and the runners
ROOT = Path(__file__).parent.parent          # the toolkit folder


def list_clients() -> list[Path]:
    """Every client folder that has a client.yaml, e.g. clients/cumberland."""
    return sorted(p.parent for p in (ROOT / "clients").glob("*/client.yaml"))


def upgrade_folder(folder) -> list[str]:
    """Upgrade every .yaml in a client folder (backing each up as .bak). One message per file."""
    import shutil
    folder = Path(folder)
    messages = []
    for path in sorted(folder.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        new_text, old = upgrade_text(text)
        if new_text == text:
            messages.append(f"{path.name}: already config_version {CURRENT_VERSION}, left alone")
            continue
        shutil.copy(path, path.with_name(path.name + ".bak"))
        path.write_text(new_text, encoding="utf-8")
        try:
            load_config(path)
            messages.append(f"{path.name}: upgraded from version {old or 0} to {CURRENT_VERSION} "
                            f"(backup: {path.name}.bak)")
        except ConfigError as e:
            messages.append(f"{path.name}: upgraded, but still not usable: {e}")
    return messages or [f"No .yaml files in {folder}."]


def current_client() -> Path | None:
    """The client picked in the app's sidebar, or the first client if none is picked yet.

    If files were uploaded for that client on the Load Data screen, this is the workspace that
    reads them instead (core/workspace.py), so every screen works from the uploaded files."""
    try:
        import streamlit as st
        picked = st.session_state.get("client_folder")
        ws = st.session_state.get("workspace")
    except Exception:                       # not running in the app
        picked, ws = None, None
    if ws and Path(ws["folder"]).exists() and (ws["source"] == "upload" or
                                                (picked is not None and ws["source"] == str(picked))):
        return Path(ws["folder"])        # files uploaded on Upload your files, or on Load Data for this client
    if picked is not None:
        return Path(picked)
    clients = list_clients()
    return clients[0] if clients else None
