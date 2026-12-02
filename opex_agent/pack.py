# Outcome: Opex Variance Agent: reads a FINISHED Opex pack. Temporary: retired when the agent reads the standard GL (Plan Phase 1: Flux analysis). Map: FP-01.
"""Load an Opex pack (.xlsx) into clean pandas tables, all in whole dollars.

The pack's Summary, Payroll, People Moves and Payroll Bridge tabs are scaled
(e.g. "$ / 2,000"); the scale is read from row 2 of each tab and undone here,
so everything downstream works in plain dollars.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd
from openpyxl import load_workbook

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class Pack:
    owner: str
    category: str
    month_label: str          # e.g. "Sep 2026"
    period: str               # e.g. "2026-09"
    summary: pd.DataFrame     # one row per report line, dollars
    transactions: pd.DataFrame
    payroll: pd.DataFrame     # GL account x month, dollars
    headcount: pd.DataFrame   # walk rows x month (counts)
    people_moves: pd.DataFrame
    payroll_bridge: pd.DataFrame
    notes: list[str] = field(default_factory=list)

    @property
    def periods(self) -> list[str]:
        return sorted(self.transactions["Period"].unique())


def _label_scale(ws) -> float:
    """Read the unit from row 2, e.g. '$ / 2,000' -> 2000; 'Whole dollars' -> 1."""
    text = str(ws.cell(2, 1).value or "")
    m = re.search(r"\$\s*/\s*([\d,]+)", text)
    return float(m.group(1).replace(",", "")) if m else 1.0


def _scale(ws, units: str) -> float:
    """Multiplier from a tab's displayed figures to dollars.

    units="thousands": any scaled tab is read as $000s (what a reader sees in the pack).
    units="label": trust the label literally (e.g. '$ / 2,000' -> x2,000).
    """
    s = _label_scale(ws)
    if s == 1.0:
        return 1.0
    return 1000.0 if units == "thousands" else s


def _header_meta(ws) -> tuple[str, str, str]:
    owner = str(ws.cell(1, 1).value or "").split(" - ")[0].strip()
    text = str(ws.cell(2, 1).value or "")
    cat = re.search(r"Budget category:\s*([^|]+)", text)
    month = re.search(r"Month:\s*([^|]+)", text)
    return owner, (cat.group(1).strip() if cat else ""), (month.group(1).strip() if month else "")


def _month_grid(ws, label_col: int = 1, first_data_row: int = 1, stop_blank: bool = True) -> pd.DataFrame:
    """Find the first header row containing month names and read the block beneath it."""
    rows = list(ws.iter_rows(values_only=True))
    for i, r in enumerate(rows):
        vals = [str(v) for v in r if v is not None]
        if sum(v in MONTHS for v in vals) >= 3:
            header = [str(v) if v is not None else "" for v in r]
            data = []
            for r2 in rows[i + 1:]:
                if r2[label_col - 1] is None:
                    if stop_blank:
                        break
                    continue
                data.append(r2)
            df = pd.DataFrame(data, columns=header)
            return df
    return pd.DataFrame()


def _parse_summary(ws, scale: float) -> pd.DataFrame:
    out, section = [], ""
    for r in ws.iter_rows(min_row=6, values_only=True):
        label = r[0]
        if label is None:
            continue
        text = str(label)
        if text.startswith("    ") and r[1] is not None and r[2] is not None:
            out.append({
                "line": text.strip(),
                "section": section,
                "month_actual": r[1] * scale, "month_budget": r[2] * scale,
                "ytd_actual": r[5] * scale, "ytd_budget": r[6] * scale,
                "fy_budget": (r[9] or 0) * scale,
            })
        elif not text.startswith("    ") and not text.lower().startswith(("total", "memo")) and r[1] is None:
            section = text.strip()
        if text.lower().startswith("total non-payroll"):
            break
    df = pd.DataFrame(out)
    # Pack convention: variance = budget - actual; positive = under budget (favourable)
    for p in ("month", "ytd"):
        df[f"{p}_var"] = df[f"{p}_budget"] - df[f"{p}_actual"]
        df[f"{p}_var_pct"] = df[f"{p}_var"] / df[f"{p}_budget"].where(df[f"{p}_budget"] != 0)
    df["fy_remaining"] = df["fy_budget"] - df["ytd_actual"]
    return df


def load_pack(path_or_buffer, units: str = "thousands") -> Pack:
    wb = load_workbook(path_or_buffer, data_only=True, read_only=False)
    notes: list[str] = []

    ws = wb["Summary"]
    owner, category, month_label = _header_meta(ws)
    summary = _parse_summary(ws, _scale(ws, units))
    # Transaction tabs are whole dollars at the label's scale; rescale them so they
    # match the Summary as displayed (e.g. '$ / 2,000' read as $000s -> x0.5).
    tx_factor = _scale(ws, units) / _label_scale(ws)

    tx = pd.read_excel(path_or_buffer, sheet_name="YTD Transactions")
    tx["Period"] = tx["Period"].astype(str)
    tx["Posting Date"] = pd.to_datetime(tx["Posting Date"], errors="coerce")
    amount_col = [c for c in tx.columns if str(c).startswith("Amount")][0]
    tx = tx.rename(columns={amount_col: "Amount"})
    tx["Amount"] = tx["Amount"] * tx_factor
    opex = tx[tx["Section"].str.lower() == "opex"].copy()
    period = max(opex["Period"])

    # Reconciliation guardrail: transactions must tie to the Summary
    check = opex[opex["Period"] == period].groupby("Report Line")["Amount"].sum()
    merged = summary.set_index("line")["month_actual"].to_frame().join(check.rename("tx"))
    gap = (merged["month_actual"] - merged["tx"].fillna(0)).abs()
    if (gap > 1).any():
        notes.append("Some Summary lines do not tie to transactions: " + ", ".join(gap[gap > 1].index))
    else:
        notes.append("Transactions tie to the Summary for every report line.")

    missing = [n for n in ("Payroll", "Headcount", "People Moves", "Payroll Bridge") if n not in wb.sheetnames]
    if missing:
        notes.append("No payroll tabs in this pack (payroll needs a payroll register).")

    def grid(name: str, money: bool) -> pd.DataFrame:
        if name not in wb.sheetnames:
            return pd.DataFrame()
        w = wb[name]
        df = _month_grid(w)
        if money and not df.empty:
            s = _scale(w, units)
            for c in df.columns:
                if c in MONTHS or c.endswith("YTD"):
                    df[c] = pd.to_numeric(df[c], errors="coerce") * s
        return df

    return Pack(
        owner=owner, category=category, month_label=month_label, period=period,
        summary=summary, transactions=tx,
        payroll=grid("Payroll", True), headcount=grid("Headcount", False),
        people_moves=grid("People Moves", False), payroll_bridge=grid("Payroll Bridge", True),
        notes=notes,
    )
