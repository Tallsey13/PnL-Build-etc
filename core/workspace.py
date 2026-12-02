# Outcome: Load Data (Plan: The web demo - "upload a file, download the results; nothing is kept").
"""Feed a company's raw files into the toolkit without saving anything.

A client folder's .yaml files say how that company's files are laid out. This module:
  1. lists the input files a client's config expects (GL, budget, opening balances, HR...),
     with the sheets and columns each must have,
  2. checks an uploaded file against that list and says plainly what is missing,
  3. builds a workspace: a temporary copy of the client folder whose configs point at the
     uploaded files. Every tool reads the workspace exactly as it reads a saved client.

An input left out is dropped from the workspace config, and so are the tools that need it.
"""
import io
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

from core.config import load_config

HR_STANDARD = {
    "employees": ["Employee ID", "Name", "Department", "Hire Date"],
    "events": ["Effective Date", "Move", "Employee ID"],
    "payroll_register": ["Period", "Employee ID", "Charged Department", "GL Account", "Component", "Amount"],
    "headcount_plan": ["Period", "Department", "Planned Headcount"],
}
NEEDS = {                       # tools that can't run without an input
    "opening_balances": ["balance_sheet", "covenants"],
    "budget": ["opex_packs", "variance_agent"],
}


@dataclass
class Input:
    key: str                    # the client.yaml section: gl, budget, opening_balances, hr, account_mapping
    label: str
    required: bool
    sample: Path                # the client's own file, used for "use the sample file"
    sheets: dict = field(default_factory=dict)    # sheet name (None = first) -> columns it must have
    what: str = ""


def _amount_cols(amount) -> list[str]:
    return list(amount.values()) if isinstance(amount, dict) else [amount]


def expected_inputs(cfg: dict) -> list[Input]:
    """The files this client's config reads, in the order a person would gather them."""
    out = []
    g = cfg["gl"]
    out.append(Input("gl", "General ledger", True, Path(g["file"]),
                     {g["sheet"]: list(g["columns"]) + _amount_cols(g["amount"])},
                     "Every journal line for the months you want to report on."))
    if m := cfg.get("account_mapping"):
        out.append(Input("account_mapping", "Account mapping", True, Path(m["file"]),
                         {None: [m["account_column"], m["report_line_column"]]},
                         "Which report line each GL account belongs to."))
    if b := cfg.get("budget"):
        out.append(Input("budget", "Budget", False, Path(b["file"]), {b.get("sheet"): list(b["columns"])},
                         "Monthly budget by account and department. Needed for Opex packs."))
    if o := cfg.get("opening_balances"):
        out.append(Input("opening_balances", "Opening trial balance", False, Path(o["file"]),
                         {o.get("sheet"): list(o["columns"])},
                         f"Balances on {o.get('as_of', 'the day before the GL starts')}. "
                         "Needed for the balance sheet, cash flow and covenants."))
    if h := cfg.get("hr"):
        sheets = {}
        for part, std in HR_STANDARD.items():
            spec = h.get(part)
            if spec:
                mapped = spec.get("columns") or {}
                back = {v: k for k, v in mapped.items()}           # standard name -> the file's name
                sheets[spec.get("sheet", part)] = [back.get(c, c) for c in std]
        out.append(Input("hr", "HR workbook", False, Path(h["file"]), sheets,
                         "Employees, people moves, payroll register and headcount plan. "
                         "Adds the Headcount, People Moves and Payroll Bridge tabs to the packs."))
    return out


def check_file(inp: Input, name: str, data: bytes) -> list[str]:
    """What is wrong with an uploaded file for this input, in plain words. Empty list = fine."""
    if not name.lower().endswith((".xlsx", ".xlsm", ".xls")):
        return [f"{name} isn't an Excel file. Save it as .xlsx and upload it again."]
    try:
        book = pd.ExcelFile(io.BytesIO(data), engine="openpyxl")
    except Exception as e:
        return [f"{name} can't be opened as Excel ({e})."]
    problems = []
    for sheet, cols in inp.sheets.items():
        if sheet is not None and sheet not in book.sheet_names:
            problems.append(f"No sheet named '{sheet}'. The file has: {', '.join(book.sheet_names)}.")
            continue
        head = pd.read_excel(book, sheet_name=sheet if sheet is not None else 0, nrows=0)
        missing = [c for c in cols if c not in head.columns]
        if missing:
            where = f"sheet '{sheet}'" if sheet else "the first sheet"
            problems.append(f"Columns missing from {where}: {', '.join(missing)}.")
    return problems


def build_workspace(client_folder: Path, files: dict[str, tuple[str, bytes]]) -> Path:
    """A temporary copy of the client folder whose client.yaml reads the given files.

    files: {input key: (file name, file bytes)}. Inputs not given are dropped, with the tools that need them.
    Returns the workspace folder; it has the client's folder name, so outputs are labelled the same way.
    """
    client_folder = Path(client_folder)
    root = Path(tempfile.mkdtemp(prefix="toolkit_"))
    ws = root / client_folder.name
    (ws / "data").mkdir(parents=True)
    for y in client_folder.glob("*.yaml"):
        if y.name != "client.yaml":
            shutil.copy(y, ws / y.name)
    cfg = load_config(client_folder / "client.yaml")
    for inp in expected_inputs(cfg):
        if inp.key in files:
            name, data = files[inp.key]
            path = ws / "data" / Path(name).name
            path.write_bytes(data)
            cfg[inp.key]["file"] = str(path)
        else:
            cfg.pop(inp.key, None)
            if cfg.get("tools"):
                cfg["tools"] = [t for t in cfg["tools"] if t not in NEEDS.get(inp.key, [])]
    cfg["output"] = str(ws / "output" / f"{cfg['client']} - Standardized GL.xlsx")
    (ws / "client.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return ws


def output_dir(folder: Path, root: Path) -> Path:
    """Where a tool writes files: inside the workspace for uploaded data, else the toolkit's output folder."""
    folder = Path(folder)
    return folder / "output" if folder.name and (folder / "data").exists() and \
        Path(tempfile.gettempdir()) in folder.parents else root / "output"
