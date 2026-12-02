# Outcome: KPI dashboard (Plan Phase 5: KPI dashboard). Map: FP-03.
"""Dashboard: the month at a glance. Headline tiles, trends, the profit bridge, spend by department and
line against budget, cash, and the biggest movers, all from the same files as every other screen."""
import altair as alt
import pandas as pd
import streamlit as st

from core.budget import load_budget
from core.config import ConfigError, current_client, load_config
from core.loader import standardize_gl
from pnl.balance_sheet import build_balance_sheet, load_opening
from pnl.builder import assign_lines
from pnl.dashboard import build
from pnl.flux import compute_flux

# Reference palette (dataviz skill): blue = actual / favourable, red = unfavourable, neutral gray = totals,
# near-black ticks = budget. Text stays in text colors.
BLUE, RED, GRAY, INK, MUTED = "#257de0", "#ec4647", "#9c9c9c", "#1D2622", "#666666"

st.title("Dashboard")
folder = current_client()
if folder is None or not (folder / "client.yaml").exists():
    st.info("Set up a company first (Upload your files).")
    st.stop()
try:
    cfg = load_config(folder / "client.yaml")
    structure = load_config(folder / "pnl.yaml")
    bs = load_config(folder / "bs.yaml") if (folder / "bs.yaml").exists() and cfg.get("opening_balances") else None
except ConfigError as e:
    st.error(str(e))
    st.stop()


@st.cache_data(show_spinner="Reading the GL...")
def load(folder_key: str, cfg_text: str):
    gl = assign_lines(standardize_gl(cfg), structure)
    budget = None
    if cfg.get("budget"):
        budget, _ = load_budget(cfg, dict(zip(gl["gl_account"], gl["account_name"])))
    bs_lines = build_balance_sheet(gl, load_opening(cfg)[0], bs)["lines"] if bs else None
    return gl, budget, bs_lines


gl, budget, bs_lines = load(str(folder), str(cfg))
periods = sorted(gl.loc[gl["in_pnl"], "period"].unique())
left, right = st.columns([1, 3])
end = left.selectbox("Month ended", periods[::-1], format_func=lambda p: pd.Timestamp(p + "-01").strftime("%b %Y"))
right.caption(f"**{cfg['client']}** · built from {len(gl):,} GL lines"
              + (" · with budget" if budget is not None else "") + (" · with balance sheet" if bs else ""))


@st.cache_data(show_spinner="Building the dashboard...")
def dashboard(folder_key: str, end_: str):
    d = build(gl, structure, end_, budget, bs_lines, cfg.get("departments"))
    fx = cfg.get("flux") or {}
    flux = compute_flux(gl, structure, budget, end_, fx.get("min_dollars", 10000), fx.get("min_pct", 0.10),
                        card_sources=tuple(((cfg.get("opex_packs") or {}).get("te") or {}).get("card_sources") or []))
    return d, flux["lines"]


d, flux = dashboard(str(folder), end)
t = d["compare"]["lines"]
month_label = pd.Timestamp(end + "-01").strftime("%b %Y")


def money(v: float) -> str:
    if pd.isna(v):
        return "–"
    a = abs(v)
    s = f"${a / 1e6:,.2f}M" if a >= 1e6 else f"${a / 1e3:,.0f}K" if a >= 1e3 else f"${a:,.0f}"
    return f"-{s}" if v < 0 else s


def has(lid: str) -> bool:
    return lid in t.index


# ---------------------------------------------------------------- headline tiles
def tile(col, label, lid, span="Month", pct=False, dollars=False):
    if not has(lid) and lid not in d["compare"]["ratios"].index:
        return
    src = d["compare"]["ratios"] if pct else t
    val = src.loc[lid, (span, "Actual")]
    py = src.loc[lid, (span, "Prior year")] if (span, "Prior year") in src.columns else float("nan")
    bud = src.loc[lid, (span, "Budget")] if (span, "Budget") in src.columns else float("nan")
    higher = d["directions"].get(lid, "higher") == "higher" if not pct else True
    if pct:
        shown = f"{val:.1%}" if pd.notna(val) else "–"
        delta = f"{(val - py) * 100:+.1f} pts vs PY" if pd.notna(py) else None
    else:
        shown = money(val)
        if dollars:                      # profit lines: a dollar change reads better than % of a loss
            diff = (val - py) if pd.notna(py) else float("nan")
            delta = f"{'+' if diff >= 0 else '-'}{money(abs(diff))} vs PY" if pd.notna(diff) else None
        else:
            delta = (f"{(val - py) / abs(py):+.1%} vs PY" if pd.notna(py) and py else None)
    help_ = (f"Budget: {f'{bud:.1%}' if pct else money(bud)}" if pd.notna(bud) else "No budget for this period")
    col.metric(label, shown, delta, delta_color="normal" if higher else "inverse", help=help_, border=True)


tiles = st.columns(5)
tile(tiles[0], f"Revenue · {month_label}", "revenue")
tile(tiles[1], f"Gross margin · {month_label}", "gm_pct", pct=True)
tile(tiles[2], f"EBITDA · {month_label}", "ebitda", dollars=True)
tile(tiles[3], f"{d['labels'][d['bottom']].split(' (')[0]} · YTD", d["bottom"], span="YTD", dollars=True)
if d["cash"] is not None:
    c = d["cash"]
    prev = c.iloc[-2] if len(c) > 1 else float("nan")
    tiles[4].metric(f"Cash · {month_label}", money(c.iloc[-1]),
                    f"{'+' if c.iloc[-1] >= prev else ''}{money(c.iloc[-1] - prev)} vs prior month" if pd.notna(prev) else None, border=True)
else:
    tile(tiles[4], "Operating expenses · YTD", "opex", span="YTD")

def style(chart: alt.Chart, height=260) -> alt.Chart:
    return (chart.properties(height=height)
            .configure_view(stroke=None)
            .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor="#e9ecea", domainColor="#cfd6d2",
                            tickColor="#cfd6d2", labelFontSize=11, titleFontSize=11, titleFontWeight="normal")
            .configure_legend(labelColor=INK, titleColor=MUTED, orient="top", labelFontSize=11)
            .configure_title(color=INK, fontSize=14, anchor="start", fontWeight=600))


money_axis = alt.Axis(format="$~s", title=None)

# ---------------------------------------------------------------- trends
st.subheader("Trends")
a = d["actual"].T
a.index.name = "period"
trend = a.reset_index().assign(month=lambda x: pd.to_datetime(x["period"] + "-01"))
if d["budget"] is not None:
    trend = trend.merge(d["budget"].T.add_prefix("bud_").reset_index(names="period"), on="period", how="left")
c1, c2 = st.columns(2)
if has("revenue"):
    base = alt.Chart(trend).encode(x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %y")))
    bars = base.mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=14).encode(
        y=alt.Y("revenue:Q", axis=money_axis),
        tooltip=[alt.Tooltip("yearmonth(month):T", title="Month", format="%b %Y"),
                 alt.Tooltip("revenue:Q", title="Revenue", format="$,.0f")]
                + ([alt.Tooltip("bud_revenue:Q", title="Budget", format="$,.0f")] if "bud_revenue" in trend else []))
    layers = [bars]
    if "bud_revenue" in trend:
        layers.append(base.mark_tick(color=INK, thickness=2, size=18).encode(
            y="bud_revenue:Q", tooltip=[alt.Tooltip("bud_revenue:Q", title="Budget", format="$,.0f")]))
    c1.altair_chart(style(alt.layer(*layers).properties(
        title="Revenue by month" + (" (ticks: budget)" if "bud_revenue" in trend else ""))), width="stretch")
if has("ebitda"):
    eb = trend.assign(sign=lambda x: x["ebitda"].ge(0).map({True: "Profit", False: "Loss"}))
    chart = alt.Chart(eb).mark_bar(cornerRadiusEnd=4, size=14).encode(
        x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %y")),
        y=alt.Y("ebitda:Q", axis=money_axis),
        color=alt.Color("sign:N", scale=alt.Scale(domain=["Profit", "Loss"], range=[BLUE, RED]),
                        legend=alt.Legend(title=None)),
        tooltip=[alt.Tooltip("yearmonth(month):T", title="Month", format="%b %Y"),
                 alt.Tooltip("ebitda:Q", title="EBITDA", format="$,.0f")])
    rule = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#cfd6d2").encode(y="y:Q")
    c2.altair_chart(style(alt.layer(chart, rule).properties(title="EBITDA by month")), width="stretch")

c3, c4 = st.columns(2)
if "gm_pct" in trend:
    line = alt.Chart(trend).mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(size=60, color=BLUE)).encode(
        x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %y")),
        y=alt.Y("gm_pct:Q", axis=alt.Axis(format=".1%", title=None, tickCount=5), scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("yearmonth(month):T", title="Month", format="%b %Y"),
                 alt.Tooltip("gm_pct:Q", title="Gross margin", format=".1%")])
    c3.altair_chart(style(line.properties(title="Gross margin %")), width="stretch")
if d["cash"] is not None:
    cash = d["cash"].rename("cash").rename_axis("period").reset_index().assign(month=lambda x: pd.to_datetime(x["period"] + "-01"))
    area = alt.Chart(cash).mark_area(color=BLUE, opacity=0.15, line=alt.LineConfig(color=BLUE, strokeWidth=2)).encode(
        x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %y")),
        y=alt.Y("cash:Q", axis=money_axis),
        tooltip=[alt.Tooltip("yearmonth(month):T", title="Month", format="%b %Y"),
                 alt.Tooltip("cash:Q", title="Cash", format="$,.0f")])
    c4.altair_chart(style(area.properties(title="Cash balance, month end")), width="stretch")
elif has("opex"):
    op = alt.Chart(trend).mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=14).encode(
        x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %y")),
        y=alt.Y("opex:Q", axis=money_axis),
        tooltip=[alt.Tooltip("yearmonth(month):T", title="Month", format="%b %Y"),
                 alt.Tooltip("opex:Q", title="Operating expenses", format="$,.0f")])
    c4.altair_chart(style(op.properties(title="Operating expenses by month")), width="stretch")

# ---------------------------------------------------------------- profit bridge
st.subheader("Year-to-date profit bridge")
options = [k for k, v in (("Prior year", d["bridge_py"]), ("Budget", d["bridge_bud"])) if v]
if options:
    pick = st.radio("Compared with", options, horizontal=True, label_visibility="collapsed")
    br = d["bridge_py"] if pick == "Prior year" else d["bridge_bud"]
    steps = sorted(br["steps"], key=lambda s: -abs(s["value"]))
    if len(steps) > 9:                       # keep it readable: the 8 biggest, the rest together
        rest = sum(s["value"] for s in steps[8:])
        steps = steps[:8] + [{"step": "All other lines", "value": rest}]
    rows, run = [{"step": br["start_label"], "start": 0, "end": br["start"], "kind": "Total",
                  "value": br["start"]}], br["start"]
    for s in steps:
        rows.append({"step": s["step"], "start": run, "end": run + s["value"],
                     "kind": "Favourable" if s["value"] >= 0 else "Unfavourable", "value": s["value"]})
        run += s["value"]
    rows.append({"step": f"Actual YTD", "start": 0, "end": br["end"], "kind": "Total", "value": br["end"]})
    wf = pd.DataFrame(rows).assign(order=range(len(rows)))
    chart = alt.Chart(wf).mark_bar(size=30, cornerRadius=3).encode(
        x=alt.X("step:N", sort=list(wf["step"]), title=None,
                axis=alt.Axis(labelAngle=-35, labelLimit=170, labelOverlap=False)),
        y=alt.Y("start:Q", axis=money_axis), y2="end:Q",
        color=alt.Color("kind:N", scale=alt.Scale(domain=["Total", "Favourable", "Unfavourable"],
                                                  range=[GRAY, BLUE, RED]), legend=alt.Legend(title=None)),
        tooltip=[alt.Tooltip("step:N", title="Line"), alt.Tooltip("value:Q", title="Amount", format="$,.0f"),
                 alt.Tooltip("kind:N", title="Effect on profit")])
    st.altair_chart(style(chart.properties(
        title=f"{br['start_label']} {br['bottom_label'].lower()} to actual: {money(br['start'])} → {money(br['end'])}"),
        height=320), width="stretch")
    st.caption("Each bar is how much a line added to (blue) or took from (red) profit compared with "
               f"{pick.lower()}, year to date.")
else:
    st.caption("No prior year or budget for this year yet, so there is nothing to bridge from.")

# ---------------------------------------------------------------- spend vs budget
st.subheader("Operating expenses, year to date")


def spend_chart(df: pd.DataFrame, title: str):
    df = df.reset_index(names="name").sort_values("Actual", ascending=False)
    has_bud = "Budget" in df and df["Budget"].abs().sum() > 0
    if has_bud:
        df["Variance"] = df["Budget"] - df["Actual"]
        df["Status"] = df["Variance"].ge(0).map({True: "Under budget", False: "Over budget"})
    enc_y = alt.Y("name:N", sort=list(df["name"]), title=None, axis=alt.Axis(labelLimit=220, labelOverlap=False))
    tips = [alt.Tooltip("name:N", title=" "), alt.Tooltip("Actual:Q", format="$,.0f")]
    if has_bud:
        tips += [alt.Tooltip("Budget:Q", format="$,.0f"), alt.Tooltip("Variance:Q", title="Under (+) / over (−)",
                                                                       format="$,.0f")]
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=4, size=16).encode(
        y=enc_y, x=alt.X("Actual:Q", axis=money_axis),
        color=alt.Color("Status:N", scale=alt.Scale(domain=["Under budget", "Over budget"], range=[BLUE, RED]),
                        legend=alt.Legend(title=None)) if has_bud else alt.value(BLUE),
        tooltip=tips)
    layers = [bars]
    if has_bud:
        layers.append(alt.Chart(df).mark_tick(color=INK, thickness=2, size=22).encode(y=enc_y, x="Budget:Q",
                                                                                      tooltip=tips))
    return style(alt.layer(*layers).properties(title=title + (" (ticks: budget)" if has_bud else "")),
                 height=alt.Step(34))                    # a fixed height per bar, however many there are


c5, c6 = st.columns(2)
if len(d["dept"]):
    c5.altair_chart(spend_chart(d["dept"], "By department"), width="stretch")
if len(d["opex_lines"]):
    c6.altair_chart(spend_chart(d["opex_lines"], "By line"), width="stretch")

# ---------------------------------------------------------------- what moved
st.subheader(f"What moved in {month_label}")
account_lines = {l["id"] for l in structure["lines"] if "accounts" in l}      # the lines that moved, not totals
movers = flux[(flux["flags"] != "") & flux.index.isin(account_lines)].copy() if "flags" in flux else flux.iloc[0:0]
if len(movers):
    movers["size"] = movers["var_pm"].abs()
    for lid, row in movers.sort_values("size", ascending=False).head(4).iterrows():
        with st.container(border=True):
            st.markdown(f"**{row.get('label', lid)}** · {money(row['actual'])} this month")
            st.caption(row["commentary"])
    st.caption("Full detail on the **Flux Analysis** screen.")
else:
    st.caption("No line moved past the flux thresholds this month.")
