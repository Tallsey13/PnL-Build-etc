# Outcome: Opex packs, T&E detail and vendors (Plan Phase 1). Map: FP-02.
"""Read T&E lines: who spent it, how (corporate card or expense report / invoice), at which merchant,
and which vendor and vendor type that merchant belongs to.

Corporate card lines carry the cardholder's name at the start of the description, then the merchant
("MEI CHEN DELTA AIR 0062"); cardholder names come from the HR employee list. Expense reports and
invoices carry the payee as the supplier. Vendor grouping rules are in core/te_vendors.yaml.
"""
import re
from pathlib import Path

import pandas as pd
import yaml

RULES_FILE = Path(__file__).parent.parent / "core" / "te_vendors.yaml"
NO_MERCHANT = "(Expense reimbursements - no merchant detail)"


def load_rules(extra: list | None = None) -> list[dict]:
    rules = yaml.safe_load(RULES_FILE.read_text(encoding="utf-8"))["rules"]
    return list(extra or []) + rules                     # client rules first, so they win


def _clean_merchant(text: str) -> str:
    """'TST* SALT & EMBER GRILL 5737' -> 'Salt & Ember Grill'."""
    t = re.sub(r"^(TST\*|SQ \*|SP \*|PY \*)\s*", "", text.strip(), flags=re.I)
    t = re.sub(r"[#*]?\s*\d{3,}.*$", "", t).strip(" -#*")
    return t.title() if t else text.title()


def classify(te: pd.DataFrame, cfg: dict, cardholders: list[str], line_types: dict[str, str]) -> pd.DataFrame:
    """Add person, source, merchant, vendor and vendor_type to T&E lines from the standard GL."""
    te_cfg = (cfg.get("opex_packs") or {}).get("te") or {}
    card_sources = set(te_cfg.get("card_sources", ["Corporate Card"]))
    rules = load_rules((cfg.get("opex_packs") or {}).get("te_vendor_rules"))
    holders = sorted({h.upper() for h in cardholders}, key=len, reverse=True)
    out = te.copy()
    desc = out["description"].fillna("").astype(str)
    supplier = out["supplier"].fillna("").astype(str).str.strip()
    is_card = out["source_type"].isin(card_sources)
    persons, merchants = [], []
    for card, d, s in zip(is_card, desc, supplier):
        if card:
            holder = next((h for h in holders if d.upper().startswith(h + " ")), None)
            if holder is None:                            # unknown cardholder: first two words
                words = d.split()
                holder = " ".join(words[:2]).upper()
            persons.append(holder.title())
            merchants.append(d[len(holder):].strip())
        else:
            persons.append(s or "(no name)")
            merchants.append(d)
    out["person"] = persons
    out["merchant"] = merchants
    out["te_source"] = ["Corporate card" if c else "Expense report / invoice" for c in is_card]
    vendors, types = [], []
    for card, m, line in zip(is_card, out["merchant"], out["report_line"]):
        rule = next((r for r in rules if r["match"].upper() in str(m).upper()), None)
        if rule:
            vendors.append(rule["vendor"])
            types.append(rule["type"])
        elif card:
            vendors.append(_clean_merchant(str(m)))
            types.append(line_types.get(line, "Travel - other"))
        else:
            vendors.append(NO_MERCHANT)
            types.append("Expense reimbursement")
    out["vendor"] = vendors
    out["vendor_type"] = types
    return out
