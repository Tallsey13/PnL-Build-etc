# Outcome: Upload & map (Plan: The web demo - upload only, no saved clients).
"""Turn a visitor's raw files into a working client, with no saved setup.

The visitor uploads a GL (and optionally a budget, opening trial balance and HR workbook), confirms
which column is which, puts each GL account on a statement line, says what each journal source is,
and names the departments. This module makes the guesses that pre-fill those screens and writes the
four config files (client, pnl, bs) into a temporary workspace that every tool reads (core/workspace.py).

Everything a guess decides can be changed on screen; nothing here is specific to one company.
"""
import re
import tempfile
from pathlib import Path

import pandas as pd
import yaml

from core.config import CURRENT_VERSION

# ---------------------------------------------------------------- columns
SYNONYMS = {
    # GL
    "entity": ["company", "entity", "legal entity", "company code", "entity code", "subsidiary", "co"],
    "Entity": ["company", "entity", "legal entity", "company code", "entity code", "subsidiary"],
    "period": ["period", "fiscal period", "accounting period", "acct period", "gl period", "month"],
    "posting_date": ["posting date", "posted", "txn date", "transaction date", "gl date", "date"],
    "gl_account": ["gl account", "account", "gl acct", "acct", "natural account", "account number", "acct no"],
    "account_name": ["account name", "account description", "acct description", "acct name", "account title"],
    "cost_center": ["department", "dept", "cost center", "cost centre", "cc", "division"],
    "supplier": ["vendor name", "vendor", "supplier", "payee", "vendor/customer", "name"],
    "supplier_id": ["vendor id", "vendor no", "vendor number", "supplier id", "vendor code"],
    "supplier_class": ["vendor class", "vendor type", "supplier class"],
    "project": ["project", "project code", "job"],
    "description": ["memo", "line memo", "description", "line description", "narrative"],
    "source_type": ["journal source", "source", "journal type", "je type", "daybook", "module"],
    "voucher": ["doc no", "document", "document number", "voucher", "je number", "reference", "doc"],
    "debit": ["debit", "dr", "debit amount"],
    "credit": ["credit", "cr", "credit amount"],
    "amount": ["amount", "net amount", "net", "balance", "value"],
    # chart of accounts
    "account_type": ["account type", "acct type", "type", "account class", "class", "classification"],
    "account_group": ["report line", "fs line", "financial statement line", "rollup", "group", "category",
                      "subtype", "sub type", "detail type", "account subtype"],
    # budget
    "budget": ["budget", "plan", "budget amount", "amount", "forecast"],
    # HR (standard names first; the toolkit's own column names)
    "Employee ID": ["employee id", "emp id", "employee no", "employee number", "id"],
    "Name": ["name", "full name", "employee name", "employee"],
    "Employee": ["employee", "name", "full name", "employee name"],
    "Department": ["department", "dept", "home dept"],
    "Title": ["title", "job title", "position"],
    "Hire Date": ["hire date", "start date", "date hired"],
    "Termination Date": ["termination date", "end date", "term date", "leave date"],
    "Annual Salary": ["annual salary", "base salary", "salary"],
    "Effective Date": ["effective date", "date"],
    "Move": ["move", "event", "action", "change type"],
    "From Title": ["from title", "old title", "prior title"],
    "To Title": ["to title", "new title"],
    "From Department": ["from department", "old dept", "from dept", "old department"],
    "To Department": ["to department", "new dept", "to dept", "new department"],
    "From Salary": ["from salary", "old salary", "prior salary"],
    "To Salary": ["to salary", "new salary"],
    "Pay Date": ["pay date", "check date", "payment date"],
    "Period": ["period", "pay period", "month"],
    "Home Department": ["home department", "home dept"],
    "Charged Department": ["charged department", "dept charged", "charged dept", "cost center"],
    "GL Account": ["gl account", "account"],
    "Component": ["component", "earning type", "pay type", "earning code"],
    "Amount": ["amount", "pay amount"],
    "Planned Headcount": ["planned headcount", "plan hc", "headcount", "plan"],
}

GL_FIELDS = [("period", True), ("gl_account", True), ("entity", False), ("account_name", False), ("posting_date", False),
             ("cost_center", False), ("supplier", False), ("supplier_id", False), ("supplier_class", False),
             ("description", False), ("source_type", False), ("voucher", False), ("project", False)]
COA_FIELDS = [("gl_account", True), ("account_name", False), ("account_type", False), ("account_group", False)]
BUDGET_FIELDS = [("period", True), ("gl_account", True), ("cost_center", False), ("entity", False), ("budget", True)]
HR_PARTS = {      # part: (label, default sheet words, [(standard column, required)])
    "employees": ("Employees", ["employee", "staff", "roster"],
                  [("Employee ID", True), ("Name", True), ("Department", True), ("Entity", False), ("Title", False),
                   ("Hire Date", True), ("Termination Date", False), ("Annual Salary", False)]),
    "events": ("People moves", ["event", "change", "move"],
               [("Effective Date", True), ("Move", True), ("Employee ID", True), ("Entity", False), ("Employee", False),
                ("From Title", False), ("To Title", False), ("From Department", False), ("To Department", False),
                ("From Salary", False), ("To Salary", False)]),
    "payroll_register": ("Payroll register", ["payroll", "register"],
                         [("Pay Date", False), ("Period", True), ("Employee ID", True), ("Entity", False), ("Employee", False),
                          ("Home Department", False), ("Charged Department", True), ("GL Account", False),
                          ("Component", True), ("Amount", True)]),
    "headcount_plan": ("Headcount plan", ["plan", "headcount"],
                       [("Period", True), ("Department", True), ("Entity", False), ("Planned Headcount", True)]),
}
# Event words the toolkit understands; anything else is shown as "Other change"
MOVE_WORDS = ["Hire", "Leaver - Voluntary", "Leaver - Involuntary", "Promotion", "Merit increase", "Transfer"]


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9/]+", " ", str(text).lower()).strip()


def guess(field: str, columns: list[str], taken: set[str]) -> str | None:
    """Best column for a field: an exact synonym first, then a column that contains one."""
    free = [c for c in columns if c not in taken]
    words = SYNONYMS.get(field, [_norm(field)])
    for w in words:
        for c in free:
            if _norm(c) == w:
                return c
    for w in words:
        if len(w) < 4:
            continue
        for c in free:
            if w in _norm(c):
                return c
    return None


def guess_columns(fields: list[tuple[str, bool]], columns: list[str]) -> dict[str, str | None]:
    """{field: column or None}, required fields first, so each column is used once."""
    taken, out = set(), {}
    for f, _ in sorted(fields, key=lambda x: not x[1]):
        out[f] = guess(f, columns, taken)
        if out[f]:
            taken.add(out[f])
    return {f: out[f] for f, _ in fields}


def guess_coa(columns: list[str]) -> dict[str, str | None]:
    """Columns of a chart of accounts. Here a 'Description' or 'Name' column is the account's name (in a GL
    it would be the line's memo), so it gets a second look when the usual names don't match."""
    g = guess_columns(COA_FIELDS, columns)
    if not g["account_name"]:
        taken = {v for v in g.values() if v}
        g["account_name"] = next((c for c in columns if c not in taken and any(
            w in _norm(c) for w in ("description", "name", "title"))), None)
    return g


def guess_sheet(sheets: list[str], words: list[str]) -> str:
    for w in words:
        for s in sheets:
            if w in s.lower():
                return s
    return sheets[0]


def detect_period_format(values: pd.Series) -> str | None:
    from core.setup_helpers import PERIOD_FORMATS
    sample = values.dropna().astype(str).head(200)
    if sample.empty:
        return None
    for fmt in PERIOD_FORMATS:
        try:
            pd.to_datetime(sample, format=fmt)
            return fmt
        except (ValueError, TypeError):
            continue
    try:                                     # real Excel dates
        pd.to_datetime(values.dropna().head(200))
        return "%Y-%m-%d"
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------- statement lines
PNL_LINES = [   # id, label, normal side ("credit" = revenue-like), favourable_when
    ("revenue", "Revenue", "credit"),
    ("cogs", "Cost of sales", "debit"),
    ("payroll", "Payroll & benefits", "debit"),
    ("facilities", "Rent & facilities", "debit"),
    ("technology", "Software & IT", "debit"),
    ("marketing", "Marketing", "debit"),
    ("travel", "Travel, meals & entertainment", "debit"),
    ("professional", "Professional fees & contractors", "debit"),
    ("other_opex", "Other operating expenses", "debit"),
    ("da", "Depreciation & amortization", "debit"),
    ("other_net", "Interest & other, net", "debit"),
]
BS_LINES = [    # id, label, cash flow kind
    ("cash", "Cash", "cash"),
    ("receivables", "Accounts receivable", "operating"),
    ("inventory", "Inventory", "operating"),
    ("other_current_assets", "Prepaids & other current assets", "operating"),
    ("fixed_assets", "Fixed assets (cost)", "investing"),
    ("accum_depreciation", "Accumulated depreciation", "noncash"),
    ("other_assets", "Other long-term assets", "investing"),
    ("payables", "Accounts payable", "operating"),
    ("accrued", "Accrued liabilities", "operating"),
    ("deferred_revenue", "Deferred revenue", "operating"),
    ("debt", "Debt", "financing"),
    ("other_liabilities", "Other liabilities", "operating"),
    ("equity", "Equity", "financing"),
]
LINE_LABELS = {i: l for i, l, _ in PNL_LINES} | {i: l for i, l, _ in BS_LINES}
PNL_IDS = [i for i, _, _ in PNL_LINES]
BS_IDS = [i for i, _, _ in BS_LINES]

BS_KEYWORDS = [  # first match wins; checked against the lower-case account name
    ("accum_depreciation", ["accumulated depreciation", "accum depr", "accumulated amort", "accum amort"]),
    ("deferred_revenue", ["deferred revenue", "unearned", "customer deposit", "contract liabilit"]),
    ("receivables", ["receivable", "unbilled"]),
    ("payables", ["accounts payable", "trade payable", "a/p"]),
    ("accrued", ["accrued", "accrual", "payroll liabilit", "taxes payable", "sales tax payable"]),
    ("cash", ["cash", "bank", "checking", "savings", "money market", "petty"]),
    ("inventory", ["inventory", "raw material", "work in progress", "finished goods"]),
    ("other_current_assets", ["prepaid", "deposit", "other current asset", "advance"]),
    ("fixed_assets", ["equipment", "furniture", "vehicle", "building", "leasehold", "computer", "fixed asset",
                      "property", "machinery"]),
    ("other_assets", ["intangible", "goodwill", "software development", "right of use", "investment"]),
    ("debt", ["loan", "revolv", "credit facility", "line of credit", "note payable", "notes payable", "debt",
              "mortgage", "borrowing"]),
    ("equity", ["equity", "stock", "capital", "retained earnings", "distribution", "member", "partner",
                "dividend"]),
]
PNL_KEYWORDS = [
    ("da", ["depreciation", "amortization", "amortisation"]),
    ("other_net", ["interest", "gain on", "loss on", "other income", "other expense", "foreign exchange",
                   "fx ", "income tax"]),
    ("revenue", ["discount", "returns", "allowance", "rebate"]),          # contra revenue
    ("cogs", ["cost of", "cogs", "cost of sales", "cost of goods", "hosting", "materials", "subcontract",
              "labor", "labour", "freight in", "support salar", "support payroll", "third-party software",
              "direct"]),
    ("revenue", ["revenue", "fees earned", "turnover"]),               # names that say revenue outright
    ("payroll", ["salar", "wage", "payroll", "bonus", "commission", "benefit", "401k", "health", "pto",
                 "employer tax", "fica", "overtime"]),
    ("travel", ["travel", "meal", "entertainment", "airfare", "lodging", "hotel", "mileage", "t&e"]),
    ("facilities", ["rent", "lease", "facilit", "utilit", "occupancy", "janitorial", "repairs"]),
    ("technology", ["software", "saas", "telephone", "internet", "computer", "telecom", "communications",
                    "technology", "it services", "cloud"]),
    ("marketing", ["marketing", "advertising", "promotion", "events", "trade show", "sponsorship"]),
    ("professional", ["legal", "accounting", "audit", "consult", "professional", "contractor", "recruit"]),
    ("revenue", ["sales", "income", "subscription"]),
    ("other_opex", ["insurance", "office", "supplies", "bank fee", "postage", "dues", "license", "tax",
                    "training", "miscellaneous", "other"]),
]


# Account types as accounting systems label them (QuickBooks, NetSuite, Xero, Sage...): (statement, line or None)
TYPE_RULES = [
    (["accumulated depreciation", "accum depr", "contra asset"], ("bs", "accum_depreciation")),
    (["deferred revenue", "deferrevenue", "unearned", "contract liabilit"], ("bs", "deferred_revenue")),
    (["bank", "cash"], ("bs", "cash")),
    (["accounts receivable", "acctrec", "a/r", "receivable", "unbilledrec", "unbilled"], ("bs", "receivables")),
    (["inventory"], ("bs", "inventory")),
    (["fixed asset", "fixedasset", "property", "ppe"], ("bs", "fixed_assets")),
    (["other current asset", "othcurrasset", "current asset", "prepaid", "deferexpense", "deferred expense"],
     ("bs", "other_current_assets")),
    (["other asset", "othasset", "non-current asset", "noncurrent asset", "long term asset", "long-term asset"],
     ("bs", "other_assets")),
    (["accounts payable", "acctpay", "a/p", "payable"], ("bs", "payables")),
    (["credit card", "credcard"], ("bs", "accrued")),
    (["other current liab", "othcurrliab", "current liab", "accrued"], ("bs", "accrued")),
    (["long term liab", "longtermliab", "long-term liab", "non-current liab", "noncurrent liab", "loan", "debt"],
     ("bs", "debt")),
    (["equity", "capital", "retained"], ("bs", "equity")),
    (["asset"], ("bs", None)),
    (["liabilit"], ("bs", None)),
    (["cost of goods", "cogs", "cost of sales", "cost of revenue", "direct cost"], ("pnl", "cogs")),
    (["other income", "othincome", "non-operating income", "other expense", "othexpense", "non-operating expense",
      "interest"], ("pnl", "other_net")),
    (["depreciation", "amortization"], ("pnl", "da")),
    (["income", "revenue", "sales"], ("pnl", "revenue")),
    (["expense", "overhead", "operating"], ("pnl", None)),
]


def type_hint(text) -> tuple[str, str | None] | None:
    """('bs' or 'pnl', a line or None) from a chart of accounts' type, e.g. 'Other Current Asset' or 'COGS'."""
    t = str(text or "").strip().lower()
    if not t or t == "nan":
        return None
    return next((hint for words, hint in TYPE_RULES if any(w in t for w in words)), None)


def _match(name: str, keywords: list) -> str | None:
    return next((line for line, words in keywords if any(w in name for w in words)), None)


def guess_line(account: str, name: str, net: float, opening: float = 0.0, acct_type=None, group=None) -> str:
    """A statement line for one account, from its name, its number and which side it sits on.

    Statement first: an account with an opening balance is on the balance sheet; otherwise the usual
    numbering decides (1-3 balance sheet, 4+ P&L); with no numbering, the name does. Then the name picks
    the line within that statement. A revenue-sounding name with a debit balance and no contra word
    (discount, returns) becomes an other expense.
    """
    n = f"{name or ''} {group or ''}".lower().replace("nan", "")
    lead = str(account).strip()[:1]
    bs_hit, pnl_hit = _match(n, BS_KEYWORDS), _match(n, PNL_KEYWORDS)
    hint = type_hint(acct_type) or type_hint(group)
    if hint:                                       # the chart of accounts says which statement, maybe which line
        statement, line = hint
        if statement == "bs":
            if bs_hit in ("accum_depreciation", "debt", "deferred_revenue") or not line:
                return bs_hit or line or {"1": "other_current_assets", "2": "other_liabilities",
                                          "3": "equity"}.get(lead, "other_assets")
            return line
        if line in ("cogs", "other_net", "da"):
            return line
        if line == "revenue":
            return "other_net" if pnl_hit == "other_net" else "revenue"
        # an expense: the name picks the opex line; never revenue
        if pnl_hit in ("revenue", None):
            return "other_opex"
        return pnl_hit
    if abs(opening) >= 0.005:
        on_bs = True
    elif lead.isdigit():
        on_bs = lead in "123" and lead != "0"
    else:
        on_bs = bs_hit is not None and pnl_hit is None
    if on_bs:
        if bs_hit:
            return bs_hit
        return {"1": "other_current_assets", "2": "other_liabilities", "3": "equity"}.get(lead, "other_assets")
    if pnl_hit == "revenue" and net > 0 and not any(w in n for w in ("discount", "return", "allowance", "rebate")):
        return "other_opex"
    if pnl_hit:
        return pnl_hit
    return "revenue" if net < 0 else "other_opex"


INTERCO_WORDS = ("intercompany", "inter-company", "inter company", "affiliate", "due from related", "due to related",
                 "due from parent", "due to parent", "due from subsidiar", "due to subsidiar", "i/c ")


def is_intercompany(name) -> bool:
    n = f"{str(name or '').lower()} "
    return any(w in n for w in INTERCO_WORDS)


def account_table(gl: pd.DataFrame, opening: pd.Series | None = None, coa: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per GL account with its name, net amount, lines and the guessed statement line.

    coa (optional): the chart of accounts with gl_account and any of account_name, account_type,
    account_group. It fills missing names, adds accounts with no activity yet, and its types drive the guess."""
    g = gl if "account_name" in gl else gl.assign(account_name=None)
    t = (g.groupby("gl_account").agg(account_name=("account_name", "first"), net=("amount", "sum"),
                                     lines=("amount", "size")).reset_index())
    if coa is not None and len(coa):
        c = coa.drop_duplicates("gl_account").set_index("gl_account")
        extra = [a for a in c.index if a not in set(t["gl_account"])]
        t = pd.concat([t, pd.DataFrame({"gl_account": extra, "account_name": None, "net": 0.0, "lines": 0})],
                      ignore_index=True)
        if "account_name" in c:
            from_coa = t["gl_account"].map(c["account_name"])
            t["account_name"] = t["account_name"].where(t["account_name"].notna() & (t["account_name"].astype(str) != ""),
                                                        from_coa)
        t["account_type"] = t["gl_account"].map(c["account_type"]) if "account_type" in c else None
        t["account_group"] = t["gl_account"].map(c["account_group"]) if "account_group" in c else None
    if opening is not None and len(opening):
        extra = [a for a in opening.index if a not in set(t["gl_account"])]
        t = pd.concat([t, pd.DataFrame({"gl_account": extra, "account_name": None, "net": 0.0, "lines": 0})])
    op = opening if opening is not None else pd.Series(dtype=float)
    types = t["account_type"] if "account_type" in t else [None] * len(t)
    groups = t["account_group"] if "account_group" in t else [None] * len(t)
    t["line"] = [guess_line(a, nm, v, float(op.get(a, 0.0)), ty, gr)
                 for a, nm, v, ty, gr in zip(t["gl_account"], t["account_name"], t["net"], types, groups)]
    t["interco"] = [is_intercompany(nm) for nm in t["account_name"]]
    num = pd.to_numeric(t["gl_account"], errors="coerce")
    return t.assign(_n=num).sort_values(["_n", "gl_account"]).drop(columns="_n").reset_index(drop=True)


SOURCE_KINDS = {   # what the visitor picks: the daybook the toolkit uses
    "Supplier invoice": "Supplier Invoice",
    "Expense report": "Supplier Invoice",
    "Corporate card": "Manual Entry",
    "Manual journal": "Manual Entry",
    "Payroll": "Payroll",
    "Bank / payment": "Banking",
    "Customer invoice / revenue": "Revenue",
    "Inventory": "Inventory Issue",
    "Other": "Other",
}


def guess_source(value: str) -> str:
    v = str(value).lower()
    rules = [("Corporate card", ["card", "amex", "visa", "mastercard", "brex", "ramp", "p-card", "pcard"]),
             ("Expense report", ["expense", "concur", "expensify", "reimburs"]),
             ("Payroll", ["payroll", "adp", "gusto", "paychex"]),
             ("Bank / payment", ["bank", "payment", "receipt", "cash", "transfer", "wire", "check"]),
             ("Supplier invoice", ["ap invoice", "bill", "purchase", "vendor invoice", "ap ", "payables"]),
             ("Customer invoice / revenue", ["ar ", "ar invoice", "revenue", "billing", "credit memo", "sales"]),
             ("Inventory", ["inventory", "stock"]),
             ("Manual journal", ["journal", "gj", "je", "manual", "adjust", "accrual"])]
    for kind, words in rules:
        if any(w in v + " " for w in words):
            return kind
    return "Other"


# ---------------------------------------------------------------- configs
def _accounts(table: pd.DataFrame, line: str) -> list[str]:
    return [str(a) for a in table.loc[table["line"] == line, "gl_account"]]


def make_pnl(table: pd.DataFrame) -> dict:
    lines = []
    for lid, label, side in PNL_LINES:
        line = {"id": lid, "label": label, "accounts": _accounts(table, lid)}
        if side == "credit":
            line["sign"] = -1
        lines.append(line)
    opex_ids = ["payroll", "facilities", "technology", "marketing", "travel", "professional", "other_opex"]
    lines.insert(2, {"id": "gross_margin", "label": "Gross margin", "formula": "revenue - cogs"})
    idx = [l["id"] for l in lines].index("other_opex") + 1
    lines.insert(idx, {"id": "opex", "label": "Total operating expenses", "formula": " + ".join(opex_ids)})
    lines.insert(idx + 1, {"id": "ebitda", "label": "EBITDA", "formula": "gross_margin - opex"})
    idx = [l["id"] for l in lines].index("da") + 1
    lines.insert(idx, {"id": "ebit", "label": "Operating income", "formula": "ebitda - da"})
    lines.append({"id": "net_income", "label": "Net income (before tax)", "formula": "ebit - other_net"})
    return {"config_version": CURRENT_VERSION, "name": "P&L",
            "pnl_accounts": [a for l in lines for a in l.get("accounts", [])] or ["0"],
            "lines": lines, "bottom_line": "net_income",
            "ratios": [{"id": "gm_pct", "label": "Gross margin %", "formula": "gross_margin / revenue"},
                       {"id": "ebitda_pct", "label": "EBITDA margin %", "formula": "ebitda / revenue"}]}


def make_bs(table: pd.DataFrame) -> dict:
    lines = []
    for lid, label, kind in BS_LINES:
        line = {"id": lid, "label": label, "accounts": _accounts(table, lid), "cash_flow": kind}
        if lid in ("payables", "accrued", "deferred_revenue", "debt", "other_liabilities", "equity"):
            line["sign"] = -1
        if lid == "equity":
            line["add"] = "prior_year_earnings"
            line["cf_label"] = "Equity changes"
        if lid == "debt":
            line["cf_label"] = "Borrowings (repayments)"
        if lid in ("fixed_assets", "other_assets"):
            line["cf_label"] = "Capital expenditures" if lid == "fixed_assets" else "Other investments"
        lines.append(line)
    ids = [l["id"] for l in lines]
    lines.insert(ids.index("other_assets") + 1, {"id": "total_assets", "label": "Total assets",
                 "formula": "cash + receivables + inventory + other_current_assets + fixed_assets"
                            " + accum_depreciation + other_assets"})
    ids = [l["id"] for l in lines]
    lines.insert(ids.index("other_liabilities") + 1, {"id": "total_liabilities", "label": "Total liabilities",
                 "formula": "payables + accrued + deferred_revenue + debt + other_liabilities"})
    lines.append({"id": "current_earnings", "label": "Current-year earnings", "special": "current_year_earnings"})
    lines.append({"id": "total_equity", "label": "Total equity", "formula": "equity + current_earnings"})
    lines.append({"id": "total_liabilities_equity", "label": "Total liabilities & equity",
                  "formula": "total_liabilities + total_equity"})
    return {"config_version": CURRENT_VERSION, "name": "Balance Sheet",
            "bs_accounts": [a for l in lines for a in l.get("accounts", [])] or ["0"],
            "lines": lines, "balance_check": ["total_assets", "total_liabilities_equity"]}


def make_client(name: str, files: dict, gl_map: dict, table: pd.DataFrame, sources: dict, departments: dict,
                budget_map: dict | None = None, tb_map: dict | None = None, hr_map: dict | None = None,
                entities: dict | None = None) -> dict:
    """client.yaml from the visitor's choices. files: {kind: path}; *_map: what the screens collected."""
    cfg = {"config_version": CURRENT_VERSION, "client": name,
           "gl": {"file": str(files["gl"]), "sheet": gl_map["sheet"], "period_format": gl_map["period_format"],
                  "columns": gl_map["columns"], "amount": gl_map["amount"]},
           "default_owner": "Budget owner",
           "departments": {str(k): v for k, v in departments.items()}}
    if entities and len(entities) > 1:            # each entity on its own, plus consolidated
        cfg["entities"] = {str(k): {"name": v} for k, v in entities.items()}
        ic = [str(a) for a in table.loc[table.get("interco", pd.Series(False, index=table.index)).astype(bool), "gl_account"]]
        if ic:
            cfg["intercompany"] = {"accounts": ic}
    tools = ["dashboard", "standardize_gl", "pnl_mapping", "flux", "controls"]
    if tb_map:
        cfg["opening_balances"] = {"file": str(files["opening_balances"]), "sheet": tb_map["sheet"],
                                   "as_of": tb_map["as_of"], "columns": tb_map["columns"]}
        tools.append("balance_sheet")
    if budget_map:
        cfg["budget"] = {"file": str(files["budget"]), "sheet": budget_map["sheet"],
                         "period_format": budget_map["period_format"], "columns": budget_map["columns"]}
    daybooks = {str(s): SOURCE_KINDS[k] for s, k in sources.items()}
    sections = [{"name": LINE_LABELS[l], "accounts": _accounts(table, l), **({"te": True} if l == "travel" else {})}
                for l in ("facilities", "technology", "marketing", "travel", "professional", "other_opex")
                if _accounts(table, l)]
    if budget_map and sections:
        cfg["opex_packs"] = {"sections": sections, "payroll_accounts": _accounts(table, "payroll") or ["0"],
                             "consolidated": {"name": "All departments", "owner": "Finance"},
                             "daybooks": daybooks,
                             "te": {"card_sources": [s for s, k in sources.items() if k == "Corporate card"]}}
        tools += ["opex_packs", "variance_agent"]
    else:
        cfg["opex_packs"] = {"daybooks": daybooks, "sections": sections,
                             "te": {"card_sources": [s for s, k in sources.items() if k == "Corporate card"]}}
    if hr_map:
        hr = {"file": str(files["hr"]), "employee_detail": {"default": "names", "consolidated": "pay"}}
        for part, spec in hr_map.items():
            if part == "pay_components":
                continue
            hr[part] = {"sheet": spec["sheet"], "columns": spec["columns"]}
        if "payroll_register" in hr:
            hr["payroll_register"]["pay_components"] = hr_map.get("pay_components") or ["Pay"]
        cfg["hr"] = hr
    cfg["tools"] = tools
    return cfg


def build(name: str, uploads: dict[str, tuple[str, bytes]], gl_map, table, sources, departments,
          budget_map=None, tb_map=None, hr_map=None, entities=None) -> Path:
    """Write the uploads and the three configs into a fresh temporary workspace; return its folder."""
    root = Path(tempfile.mkdtemp(prefix="toolkit_"))
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "company"
    ws = root / slug
    (ws / "data").mkdir(parents=True)
    files = {}
    for kind, (fname, data) in uploads.items():
        path = ws / "data" / f"{kind}_{Path(fname).name}"
        path.write_bytes(data)
        files[kind] = path
    cfg = make_client(name, files, gl_map, table, sources, departments, budget_map, tb_map, hr_map, entities)
    cfg["output"] = str(ws / "output" / f"{name} - Standardized GL.xlsx")
    for fname, content in (("client.yaml", cfg), ("pnl.yaml", make_pnl(table)), ("bs.yaml", make_bs(table))):
        (ws / fname).write_text(yaml.safe_dump(content, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return ws


# ---------------------------------------------------------------- save and restore a setup
SETUP_VERSION = 1


def export_setup(name: str, gl_map: dict, table: pd.DataFrame, sources: dict, departments: dict,
                 budget_map=None, tb_map=None, hr_map=None, coa_map=None, entities=None,
                 signatures: dict | None = None) -> bytes:
    """Every choice made on the upload screen, as a small YAML file the visitor keeps. No data, only choices:
    column matches, the line for each account, intercompany ticks, sources, departments, entity names,
    and each file's sheets and columns (so a later upload can be matched to the right slot)."""
    lines = {str(r.gl_account): {"line": r.line, **({"interco": True} if bool(getattr(r, "interco", False)) else {})}
             for r in table.itertuples()}
    doc = {"toolkit_setup": SETUP_VERSION, "company": name, "gl": gl_map, "budget": budget_map,
           "opening_balances": tb_map, "hr": hr_map, "coa": coa_map, "accounts": lines,
           "sources": {str(k): v for k, v in sources.items()},
           "departments": {str(k): v for k, v in departments.items()},
           "entities": entities or None, "files": signatures or {}}
    return yaml.safe_dump({k: v for k, v in doc.items() if v is not None}, sort_keys=False,
                          allow_unicode=True).encode("utf-8")


def read_setup(data: bytes) -> dict:
    doc = yaml.safe_load(data.decode("utf-8"))
    if not isinstance(doc, dict) or "toolkit_setup" not in doc:
        raise ValueError("This isn't a setup file saved by the toolkit.")
    return doc


def signature(book: pd.ExcelFile) -> dict[str, list[str]]:
    return {s: [str(c) for c in pd.read_excel(book, sheet_name=s, nrows=0).columns] for s in book.sheet_names}


def match_files(setup: dict, files: list[tuple[str, bytes]]) -> tuple[dict, list[str]]:
    """Put each uploaded file in its slot (gl, budget, opening_balances, hr, coa) by its sheets and columns,
    compared with what the setup recorded. Returns ({kind: (name, bytes)}, [names that matched nothing])."""
    import io
    wanted = setup.get("files") or {}
    out, unmatched = {}, []
    for fname, data in files:
        try:
            sig = signature(pd.ExcelFile(io.BytesIO(data), engine="openpyxl"))
        except Exception:
            unmatched.append(fname)
            continue
        best, best_score = None, 0.0
        for kind, sheets in wanted.items():
            if kind in out:
                continue
            need = [(s, set(cols)) for s, cols in sheets.items()]
            hits = sum(1 for s, cols in need if s in sig and cols <= set(sig[s]))
            score = hits / max(len(need), 1)
            if score > best_score:
                best, best_score = kind, score
        if best and best_score >= 0.99:
            out[best] = (fname, data)
        else:
            unmatched.append(fname)
    return out, unmatched


def rebuild(setup: dict, uploads: dict[str, tuple[str, bytes]]) -> tuple[Path, list[str]]:
    """Set the company up again from a saved setup and freshly uploaded files. New accounts, sources,
    departments and entities since the setup was saved get the usual guesses, and are listed in the notes."""
    import io
    from core.loader import as_id, standardize_gl
    from pnl.balance_sheet import load_opening
    tmp = Path(tempfile.mkdtemp(prefix="restore_"))
    notes = []
    (tmp / "gl.xlsx").write_bytes(uploads["gl"][1])
    gl = standardize_gl({"gl": {"file": str(tmp / "gl.xlsx"), **setup["gl"]}, "default_owner": "Budget owner"})
    tb_map = setup.get("opening_balances") if "opening_balances" in uploads else None
    opening = None
    if tb_map:
        (tmp / "tb.xlsx").write_bytes(uploads["opening_balances"][1])
        opening, _ = load_opening({"opening_balances": {"file": str(tmp / "tb.xlsx"), **tb_map}})
    coa = None
    cm = setup.get("coa")
    if cm and "coa" in uploads:
        c = pd.read_excel(io.BytesIO(uploads["coa"][1]), sheet_name=cm["sheet"], engine="openpyxl")
        cols = {v: k for k, v in cm["columns"].items() if v}
        coa = c.rename(columns=cols)[list(cols.values())]
        coa["gl_account"] = as_id(coa["gl_account"])
    table = account_table(gl, opening, coa)
    saved = setup.get("accounts") or {}
    known = table["gl_account"].astype(str).isin(saved)
    table.loc[known, "line"] = table.loc[known, "gl_account"].astype(str).map(lambda a: saved[a]["line"])
    table["interco"] = [bool(saved.get(str(a), {}).get("interco", False)) if k else bool(i)
                        for a, k, i in zip(table["gl_account"], known, table.get("interco", [False] * len(table)))]
    new = table.loc[~known, "gl_account"].astype(str).tolist()
    if new:
        notes.append(f"{len(new)} account(s) not in your saved setup were placed by the usual guess: "
                     + ", ".join(new[:8]) + ("..." if len(new) > 8 else "") + ". Check them on the full screen.")
    sources = dict(setup.get("sources") or {})
    for s in gl["source_type"].dropna().astype(str).unique() if "source_type" in gl else []:
        if s not in sources:
            sources[s] = guess_source(s)
            notes.append(f"New journal source '{s}' treated as {sources[s].lower()}.")
    departments = dict(setup.get("departments") or {})
    for c in gl["cost_center"].dropna().astype(str).unique() if "cost_center" in gl else []:
        if c not in departments:
            departments[c] = {"name": f"Department {c}", "owner": "Budget owner"}
            notes.append(f"New department {c} added with no owner.")
    entities = setup.get("entities")
    if entities and "entity" in gl:
        for e in gl["entity"].dropna().astype(str).unique():
            entities.setdefault(e, e)
    hr_map = setup.get("hr") if "hr" in uploads else None
    budget_map = setup.get("budget") if "budget" in uploads else None
    ws = build(setup.get("company", "My Company"), uploads, setup["gl"], table, sources, departments,
               budget_map, tb_map, hr_map, entities)
    return ws, notes
