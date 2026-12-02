# Outcome: Opex Variance Agent: investigation loop and guardrails (Plan Phase 1: Flux analysis). Map: FP-01.
"""The variance investigation agent.

Loop: the model sees the variance, picks a tool, reads the result, and repeats
until it can explain the variance; then it drafts commentary. Guardrails check
the draft before a person sees it:
  * every cited voucher must have appeared in a tool result
  * every dollar figure in the commentary must match a number a tool produced
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from opex_agent.llm import BackendError, RulesBackend
from opex_agent.pack import Pack
from opex_agent.tools import TOOLS, ToolResult, line_trend, money, run_tool

MAX_STEPS = 6


@dataclass
class Step:
    thought: str
    tool: str
    args: dict
    result: ToolResult


@dataclass
class Investigation:
    line: str
    variance: float
    steps: list[Step] = field(default_factory=list)
    explanation: str = ""
    drivers: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    confidence: str = "low"
    follow_up: str = ""
    warnings: list[str] = field(default_factory=list)
    mode: str = ""


SYSTEM = """You are a senior FP&A analyst investigating one budget variance in an operating expense pack.
Your job: find WHY the line is over or under budget, using the tools, then write commentary for an executive.

Tools (call one at a time):
{tools}

Rules:
- Use the tools to find evidence. Never invent numbers, suppliers, or voucher IDs.
- Only use dollar figures that appear in tool results. Round only to the nearest dollar.
- Distinguish a one-off spike from a structural run-rate issue (compare this month to the prior-month average).
- Check timing (accruals, reversals) before calling something a real overspend.
- Stop as soon as you can explain the variance; you have at most {max_steps} tool calls.

Reply with JSON only, in one of two forms:
{{"thought": "what you will check and why", "action": "<tool name>", "args": {{}}}}
{{"thought": "...", "action": "final",
  "explanation": "2-4 plain-English sentences for an executive: what drove the variance and whether it will continue",
  "drivers": ["short driver 1", "short driver 2"],
  "evidence": ["voucher IDs from tool results, e.g. V4013"],
  "confidence": "high|medium|low",
  "follow_up": "what a person should confirm, or empty"}}"""


def _numbers(text: str) -> list[float]:
    vals = []
    for m in re.finditer(r"\$\s?(-?[\d,]+(?:\.\d+)?)(?:\s?([kKmM])(?![A-Za-z]))?", text):
        v = float(m.group(1).replace(",", ""))
        v *= {"k": 1e3, "m": 1e6}.get((m.group(2) or "").lower(), 1)
        vals.append(abs(v))
    return vals


def _verify(inv: Investigation, seen_text: str, seen_vouchers: set[str]) -> None:
    good = [v for v in inv.evidence if v in seen_vouchers]
    bad = [v for v in inv.evidence if v not in seen_vouchers]
    if bad:
        inv.warnings.append(f"Removed voucher(s) not found in the data: {', '.join(bad)}")
    inv.evidence = good
    known = _numbers(seen_text)
    for n in _numbers(inv.explanation):
        if not any(abs(n - k) <= max(2.0, 0.02 * k) for k in known):
            inv.warnings.append(f"Check figure {money(n)}: it doesn't match any number the tools produced.")
    if inv.warnings and inv.confidence == "high":
        inv.confidence = "medium"


def _parse(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    start, end = raw.find("{"), raw.rfind("}")
    return json.loads(raw[start:end + 1])


# ---------------------------------------------------------------- AI-driven loop

def _ai_loop(pack: Pack, line: str, var_text: str, backend, inv: Investigation) -> None:
    tool_list = "\n".join(f"- {k}: {v[1]}" for k, v in TOOLS.items())
    first = line_trend(pack, line)  # seed with context so smaller models start well
    inv.steps.append(Step("Start with the line's monthly history.", "line_trend", {}, first))
    msgs = [
        {"role": "system", "content": SYSTEM.format(tools=tool_list, max_steps=MAX_STEPS)},
        {"role": "user", "content": f"Variance to explain: {var_text}\n\nResult of line_trend:\n{first.text}"},
    ]
    called = {("line_trend", "")}
    for _ in range(MAX_STEPS + 2):
        try:
            reply = _parse(backend.chat(msgs))
        except (BackendError, json.JSONDecodeError, ValueError) as e:
            inv.warnings.append(f"Model problem ({e}); finished with the rules-based plan.")
            _rules_loop(pack, line, inv, resume=True)
            return
        msgs.append({"role": "assistant", "content": json.dumps(reply)})
        action = str(reply.get("action", "")).strip()
        if action == "final" or len(inv.steps) > MAX_STEPS:
            if action != "final":
                msgs.append({"role": "user", "content": "Tool limit reached. Reply now with the final JSON."})
                continue
            inv.explanation = str(reply.get("explanation", "")).strip()
            inv.drivers = [str(d) for d in reply.get("drivers", [])][:5]
            inv.evidence = [str(v).strip() for v in reply.get("evidence", [])]
            inv.confidence = str(reply.get("confidence", "low")).lower()
            inv.follow_up = str(reply.get("follow_up", "")).strip()
            return
        args = reply.get("args") or {}
        key = (action, json.dumps(args, sort_keys=True) if args else "")
        if key in called:
            msgs.append({"role": "user", "content": "You already ran that. Pick a different tool or give the final answer."})
            continue
        called.add(key)
        result = run_tool(pack, line, action, args)
        inv.steps.append(Step(str(reply.get("thought", "")), action, args, result))
        msgs.append({"role": "user", "content": f"Result of {action}:\n{result.text}"})
    inv.warnings.append("The model didn't finish; used the rules-based draft.")
    _rules_loop(pack, line, inv, resume=True)


# ---------------------------------------------------------------- rules-only plan (no AI)

def _rules_loop(pack: Pack, line: str, inv: Investigation, resume: bool = False) -> None:
    done = {s.tool for s in inv.steps}
    plan = [("line_trend", {}, "Is this a one-off or the normal run rate?"),
            ("supplier_drivers", {}, "Which suppliers moved?"),
            ("accruals_and_timing", {}, "Could timing explain it?")]
    for tool, args, why in plan:
        if tool not in done:
            inv.steps.append(Step(why, tool, args, run_tool(pack, line, tool, args)))
    r = pack.summary.set_index("line").loc[line]
    over = r["month_var"] < 0
    sup_tbl = next(s.result.table for s in inv.steps if s.tool == "supplier_drivers")
    top_sup = None
    if sup_tbl is not None and len(sup_tbl):
        # pick the biggest mover in the same direction as the variance
        moved = sup_tbl[sup_tbl["Change vs avg"] > 0] if over else sup_tbl[sup_tbl["Change vs avg"] < 0]
        top_sup = moved["Change vs avg"].abs().idxmax() if len(moved) else None
    if top_sup and not any(s.tool == "top_transactions" for s in inv.steps):
        inv.steps.append(Step(f"Pull the evidence for {top_sup}.", "top_transactions",
                              {"supplier": top_sup}, run_tool(pack, line, "top_transactions", {"supplier": top_sup})))
    if resume and inv.explanation:
        return

    trend = next(s.result.table for s in inv.steps if s.tool == "line_trend")["Actual"]
    cur, avg = trend.get(pack.period, 0), trend.drop(pack.period, errors="ignore").mean()
    word = "over" if over else "under"
    prior = trend.drop(pack.period, errors="ignore")
    monthly_budget = r["ytd_budget"] / len(pack.periods)
    same_side = int(((prior > monthly_budget) if over else (prior < monthly_budget)).sum())
    structural = len(prior) > 0 and same_side / len(prior) >= 0.75
    parts = [f"{line} is {money(abs(r['month_var']))} {word} budget this month "
             f"({money(cur)} actual vs {money(r['month_budget'])} budget)."]
    if structural:
        parts.append(f"Spend was {'above' if over else 'below'} its average monthly budget in {same_side} of "
                     f"{len(prior)} prior months, so this is a sustained run-rate gap rather than a one-off "
                     f"and will likely continue.")
        inv.drivers.append("Run rate consistently " + ("above" if over else "below") + " budget")
    if top_sup is not None:
        chg = sup_tbl.loc[top_sup, "Change vs avg"]
        now, was = sup_tbl.loc[top_sup, "This month"], sup_tbl.loc[top_sup, "Prior avg"]
        if abs(now) < 1:
            parts.append(f"The largest movement is {top_sup}, with no activity this month vs a "
                         f"{money(was)} monthly average.")
        else:
            parts.append(f"The largest movement is {top_sup} at {money(now)} vs a {money(was)} "
                         f"monthly average ({'+' if chg > 0 else ''}{money(chg)}).")
        inv.drivers.append(f"{top_sup} {('up' if chg > 0 else 'down')} {money(abs(chg))} vs average")
    if r["fy_remaining"] < 0:
        parts.append(f"The line is already {money(-r['fy_remaining'])} past its full-year budget.")
    inv.explanation = " ".join(parts)
    ev = next((s.result for s in inv.steps if s.tool == "top_transactions"), None)
    if ev is None or not ev.vouchers:
        ev = run_tool(pack, line, "top_transactions", {})
        inv.steps.append(Step("Pull the largest transactions on the line.", "top_transactions", {}, ev))
    inv.evidence = sorted(ev.vouchers)[:4] if ev else []
    inv.confidence = "medium"
    inv.follow_up = "Confirm with the budget owner whether the driver is planned."


# ---------------------------------------------------------------- entry point

def investigate(pack: Pack, line: str, backend, basis: str = "month") -> Investigation:
    r = pack.summary.set_index("line").loc[line]
    v = r[f"{basis}_var"]
    var_text = (f"{line} ({'this month' if basis == 'month' else 'year to date'}): actual "
                f"{money(r[f'{basis}_actual'])} vs budget {money(r[f'{basis}_budget'])}, "
                f"{money(abs(v))} {'OVER' if v < 0 else 'under'} budget.")
    inv = Investigation(line=line, variance=v)
    if isinstance(backend, RulesBackend):
        inv.mode = "Rules only"
        _rules_loop(pack, line, inv)
    else:
        inv.mode = backend.name
        _ai_loop(pack, line, var_text, backend, inv)
    seen_text = var_text + "\n" + "\n".join(s.result.text for s in inv.steps)
    seen_vouchers = set().union(*(s.result.vouchers for s in inv.steps)) if inv.steps else set()
    _verify(inv, seen_text, seen_vouchers)
    return inv
