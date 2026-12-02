# Outcome: Environment file and startup check (Plan Phase 0).
"""Compare the installed packages with requirements.txt and say plainly what is missing or too old."""
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).parent.parent
IMPORT_NAMES = {"pyyaml": "PyYAML"}          # requirement name -> installed distribution name


def _version_tuple(text: str) -> tuple:
    parts = []
    for piece in text.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def requirements() -> list[tuple[str, str]]:
    """(package, minimum version) from requirements.txt."""
    out = []
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        name, _, minimum = line.partition(">=")
        out.append((name.strip(), minimum.strip()))
    return out


def check_environment() -> list[dict]:
    """One row per required package: installed version and whether it is new enough."""
    rows = []
    for name, minimum in requirements():
        try:
            installed = metadata.version(IMPORT_NAMES.get(name, name))
        except metadata.PackageNotFoundError:
            rows.append({"package": name, "needs": f">= {minimum}" if minimum else "any", "installed": None,
                         "ok": False, "problem": "not installed"})
            continue
        ok = not minimum or _version_tuple(installed) >= _version_tuple(minimum)
        rows.append({"package": name, "needs": f">= {minimum}" if minimum else "any", "installed": installed,
                     "ok": ok, "problem": "" if ok else f"version {installed} is older than {minimum}"})
    return rows
