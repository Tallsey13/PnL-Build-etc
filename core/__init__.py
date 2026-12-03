"""Shared core: the standard data model, the GL loader and setup helpers. Every tool reads from here."""

import pandas as _pd

try:        # pandas 3.1+ warns that its default Excel reader will change; keep openpyxl and quiet the logs
    _pd.set_option("io.excel.xlsx.reader", "openpyxl")
except Exception:
    pass
