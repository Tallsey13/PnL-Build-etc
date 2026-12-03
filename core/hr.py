# Outcome: HR data loader (Plan: Data beyond the GL - payroll register). Map: FP-05.
"""Read a client's HR workbook (client.yaml: hr) into tables: employees, events, payroll_register,
headcount_plan. Any part the client doesn't have is simply left out.

The toolkit expects these column names; a client whose file differs maps them with `columns:` under
each part in client.yaml, e.g.  employees: {sheet: Staff, columns: {Emp No: Employee ID}}.
  Employees         Employee ID, Name, Department, Title, Hire Date, Termination Date, Annual Salary
  Events            Effective Date, Move, Employee ID, Employee, From Title, To Title, From Department,
                    To Department, From Salary, To Salary   (Move: Hire, Leaver - Voluntary, Leaver - Involuntary,
                    Promotion, Merit increase, Transfer in / out)
  Payroll Register  Pay Date, Period (YYYY-MM), Employee ID, Employee, Home Department, Charged Department,
                    GL Account, Component (e.g. Pay, Employer tax), Amount
  Headcount Plan    Period (YYYY-MM), Department, Planned Headcount
"""
import pandas as pd


def load_hr(cfg: dict) -> dict | None:
    h = cfg.get("hr")
    if not h:
        return None
    out = {}
    for part in ("employees", "events", "payroll_register", "headcount_plan"):
        spec = h.get(part)
        if spec:
            df = pd.read_excel(h["file"], sheet_name=spec.get("sheet", part))
            if spec.get("columns"):
                df = df.rename(columns=spec["columns"])
            if "Entity" in df.columns:            # the chosen entity's people (all of them when consolidated)
                from core.entity import CONSOLIDATED, scope
                if scope(cfg) != CONSOLIDATED and cfg.get("entities"):
                    df = df[df["Entity"].astype(str).str.strip() == scope(cfg)]
            out[part] = df
    reg = h.get("payroll_register") or {}
    out["pay_components"] = reg.get("pay_components", ["Pay"])   # earning types that are base pay
    return out
