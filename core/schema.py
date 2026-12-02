# Outcome: Standard data model. Foundation for every tool (Plan: Current state; 'GL first').
"""The standard data model: the one shape every client's data is translated into."""
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Field:
    name: str
    required: bool
    kind: str
    description: str


TRANSACTION_FIELDS = [
    Field("period", True, "period", "Accounting month, e.g. 2026-09"),
    Field("report_line", True, "text", "Line on the variance report, e.g. 61020-CONSULTING"),
    Field("owner", True, "text", "Budget owner, e.g. Okafor"),
    Field("amount", True, "number", "Net amount in dollars; positive = expense"),
    Field("posting_date", False, "date", "Date the entry posted"),
    Field("gl_account", False, "text", "GL account number"),
    Field("account_name", False, "text", "GL account name, e.g. Rent"),
    Field("supplier", False, "text", "Vendor or payee"),
    Field("description", False, "text", "Line description or memo"),
    Field("source_type", False, "text", "Invoice, manual journal, accrual, etc."),
    Field("voucher", False, "text", "Document ID the agent cites as evidence"),
    Field("cost_center", False, "text", "Cost center or department"),
    Field("supplier_id", False, "text", "Vendor or payee ID"),
    Field("supplier_class", False, "text", "Vendor classification, e.g. Trade, Employee Expense"),
    Field("project", False, "text", "Project code; projects can be reported below the line"),
]

BUDGET_FIELDS = [
    Field("period", True, "period", "Accounting month, e.g. 2026-09"),
    Field("report_line", True, "text", "Line on the variance report"),
    Field("owner", True, "text", "Budget owner"),
    Field("budget", True, "number", "Budget amount in dollars"),
]


def check(df: pd.DataFrame, fields: list[Field], table: str) -> list[str]:
    """Return a list of problems with df. An empty list means it fits the model."""
    problems = []
    for f in fields:
        if f.name not in df.columns:
            if f.required:
                problems.append(f"{table}: required field '{f.name}' is missing.")
            continue
        col = df[f.name]
        if f.required and col.isna().any():
            problems.append(f"{table}: '{f.name}' has {col.isna().sum()} blank value(s).")
        if f.kind == "number" and not pd.api.types.is_numeric_dtype(col):
            problems.append(f"{table}: '{f.name}' should be numbers but isn't.")
        if f.kind == "period":
            bad = ~col.astype(str).str.fullmatch(r"\d{4}-\d{2}")
            if bad.any():
                problems.append(f"{table}: '{f.name}' has {bad.sum()} value(s) not in YYYY-MM form, "
                                f"e.g. '{col[bad].iloc[0]}'.")
    return problems
