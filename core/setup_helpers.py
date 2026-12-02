# Outcome: Client Setup page helpers (Plan: Current state). Map: SD-01.
"""Helpers for the Client Setup page: smart defaults so mapping is mostly confirming."""
import pandas as pd

# Words clients commonly use for each field, best match first
HINTS = {
    "period": ["period", "fiscal period", "acct period", "accounting period", "month"],
    "posting_date": ["posted", "posting date", "gl date", "date"],
    "gl_account": ["account", "gl account", "acct", "natural account"],
    "account_name": ["account name", "account description", "acct name"],
    "cost_center": ["cost center", "dept", "department", "cc"],
    "supplier": ["vendor name", "vendor", "supplier", "payee"],
    "description": ["memo", "description", "line description"],
    "source_type": ["journal source", "source", "journal type", "je type", "daybook"],
    "voucher": ["doc no", "voucher", "document", "doc", "je number"],
    "debit": ["debit", "dr"],
    "credit": ["credit", "cr"],
    "amount": ["net amount", "amount", "net"],
    "account_column": ["account", "gl account", "acct"],
    "report_line_column": ["report line", "line", "category"],
}

PERIOD_FORMATS = {
    "%b-%Y": "Sep-2026",
    "%Y-%m": "2026-09",
    "%m/%Y": "09/2026",
    "%Y%m": "202609",
    "%B %Y": "September 2026",
    "%Y/%m": "2026/09",
    "%Y-%m-%d": "2026-09-01 (a full date)",
}


def guess_column(field: str, columns: list[str], taken: set[str]) -> str | None:
    """Best client column for a field: exact name match first, then partial match.
    Columns already taken by another field are skipped."""
    free = [c for c in columns if c not in taken]
    lower = {c: c.lower().strip() for c in free}
    for hint in HINTS.get(field, []):
        for c in free:
            if lower[c] == hint:
                return c
    for hint in HINTS.get(field, []):
        for c in free:
            if hint in lower[c]:
                return c
    return None


def detect_period_format(values: pd.Series) -> str | None:
    """First format that reads every sample value, or None if none do."""
    sample = values.dropna().astype(str).head(50)
    for fmt in PERIOD_FORMATS:
        try:
            pd.to_datetime(sample, format=fmt)
            return fmt
        except (ValueError, TypeError):
            continue
    return None
