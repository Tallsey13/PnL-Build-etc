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

# Owners come from the company's departments (client.yaml, or the Upload screen's department table)
owners: dict[str, list[str]] = {}
for code, dep in (cfg.get("departments") or {}).items():
    owners.setdefault(str(dep.get("owner") or cfg.get("default_owner") or "Unassigned"), []).append(str(code))
EVERYONE = "Everyone (whole company)"

left, mid, right = st.columns([1, 1, 2])
end = left.selectbox("Month ended", periods[::-1], format_func=lambda p: pd.Timestamp(p + "-01").strftime("%b %Y"))
owner = mid.selectbox("Owner", [EVERYONE] + sorted(owners), disabled=len(owners) < 2,
                      help="Show only the departments this budget owner is responsible for. Owners are set per "
                           "department in the company's setup." if len(owners) >= 2 else
                      "Give departments different owners (in the setup) to filter by owner.")
codes = None if owner == EVERYONE else owners[owner]
right.caption(f"**{cfg['client']}** · built from {len(gl):,} GL lines"
              + (" · with budget" if budget is not None else "") + (" · with balance sheet" if bs else "")
              + (f"  \n**Showing {owner}'s departments:** "
                 + ", ".join((cfg.get('departments') or {}).get(c, {}).get("name", c) for c in codes)
                 if codes else ""))


@st.cache_data(show_spinner="Building the dashboard...")
def dashboard(folder_key: str, end_: str, owner_: str):
    g, b, bal = gl, budget, bs_lines
    deps = cfg.get("departments")
    if owner_ != EVERYONE:
        mine = set(owners[owner_])
        from pnl.dashboard import _opex_ids
        cost_ids = set(_opex_ids(structure))          # an owner answers for spend, not revenue or profit
        g = gl[gl["cost_center"].astype(str).isin(mine) & (gl["pnl_line"].isin(cost_ids) | ~gl["in_pnl"])]
        if budget is not None and "cost_center" in budget:
            bl = assign_lines(budget, structure)
            b = budget[budget["cost_center"].astype(str).isin(mine) & bl["pnl_line"].isin(cost_ids).values]
        bal = None                          # cash and the balance sheet belong to the whole company
        deps = {k: v for k, v in (deps or {}).items() if str(k) in mine}
    d = build(g, structure, end_, b, bal, deps)
    fx = cfg.get("flux") or {}
    flux = compute_flux(g, structure, b, end_, fx.get("min_dollars", 10000), fx.get("min_pct", 0.10),
                        card_sources=tuple(((cfg.get("opex_packs") or {}).get("te") or {}).get("card_sources") or []))
    return d, flux["lines"]


d, flux = dashboard(f"{folder}|{cfg.get('entity_scope', '')}", end, owner)
if codes:
    st.caption("Owner view: spend only. Revenue, profit and cash belong to the whole company, so they're "
               "shown when the filter is set to Everyone.")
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


def style(chart: alt.Chart, height=260) -> alt.Chart:
    return (chart.properties(height=height)
            .configure_view(stroke=None)
            .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor="#e9ecea", domainColor="#cfd6d2",
                            tickColor="#cfd6d2", labelFontSize=11, titleFontSize=11, titleFontWeight="normal")
            .configure_legend(labelColor=INK, titleColor=MUTED, orient="top", labelFontSize=11)
            .configure_title(color=INK, fontSize=14, anchor="start", fontWeight=600))


money_axis = alt.Axis(format="$~s", title=None)


def owner_view() -> None:
    """A budget owner's dashboard: their spend against budget and last year. Revenue and profit belong
    to the company, so they are left out here."""
    ot = d["compare"]["lines"]
    ids = [i for i in ("opex",) if i in ot.index]
    if not ids:
        st.info("This P&L has no operating-expenses total to show by owner.")
        return
    m, y = ot.loc["opex", "Month"], ot.loc["opex", "YTD"]
    fy_budget = float("nan")
    if budget is not None and "cost_center" in budget:
        from pnl.builder import assign_lines as _al
        bb = _al(budget[budget["cost_center"].astype(str).isin(codes)], structure)
        opex_lines = [l for l in d["opex_lines"].index]
        lab = d["labels"]
        bb = bb[bb["pnl_line"].map(lambda x: lab.get(x) in opex_lines) & bb["period"].str.startswith(end[:4])]
        fy_budget = bb["budget"].sum()

    def ou_label(var, when):
        return f"vs budget · {when}" if pd.isna(var) else f"{'Under' if var >= 0 else 'Over'} budget · {when}"

    def ou_value(var):
        return "–" if pd.isna(var) else money(abs(var))

    tl = st.columns(5)
    tl[0].metric(f"Spend · {month_label}", money(m["Actual"]),
                 f"{(m['Actual'] - m['Prior year']) / abs(m['Prior year']):+.1%} vs PY" if pd.notna(m.get("Prior year")) and m.get("Prior year") else None,
                 delta_color="inverse", border=True, help=f"Budget: {money(m.get('Budget', float('nan')))}")
    tl[1].metric(ou_label(m.get("Var $ vs Bud", float("nan")), month_label), ou_value(m.get("Var $ vs Bud", float("nan"))),
                 f"{m['Var % vs Bud']:+.1%}" if pd.notna(m.get("Var % vs Bud")) else None, border=True,
                 help="Positive = under budget (favourable).")
    tl[2].metric("Spend · YTD", money(y["Actual"]),
                 f"{(y['Actual'] - y['Prior year']) / abs(y['Prior year']):+.1%} vs PY" if pd.notna(y.get("Prior year")) and y.get("Prior year") else None,
                 delta_color="inverse", border=True, help=f"Budget: {money(y.get('Budget', float('nan')))}")
    tl[3].metric(ou_label(y.get("Var $ vs Bud", float("nan")), "YTD"), ou_value(y.get("Var $ vs Bud", float("nan"))),
                 f"{y['Var % vs Bud']:+.1%}" if pd.notna(y.get("Var % vs Bud")) else None, border=True,
                 help="Positive = under budget (favourable).")
    tl[4].metric(f"Budget left · FY{end[2:4]}", money(fy_budget - y["Actual"]) if pd.notna(fy_budget) else "–",
                 border=True, help=f"Full-year budget {money(fy_budget)} less spend to date"
                 + (f" ({(fy_budget - y['Actual']) / fy_budget:.0%} of the year's budget left)." if pd.notna(fy_budget) and fy_budget else "."))

    st.subheader("Spend trend")
    tr = d["actual"].T.rename_axis("period").reset_index()
    tr = tr.assign(month=pd.to_datetime(tr["period"] + "-01"))[["period", "month", "opex"]]
    if d["budget"] is not None and "opex" in d["budget"].index:
        tr = tr.merge(d["budget"].T[["opex"]].rename(columns={"opex": "bud"}).rename_axis("period").reset_index(),
                      on="period", how="left")
    a1, a2 = st.columns(2)
    base = alt.Chart(tr).encode(x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %y")))
    tips = [alt.Tooltip("yearmonth(month):T", title="Month", format="%b %Y"),
            alt.Tooltip("opex:Q", title="Spend", format="$,.0f")] + \
        ([alt.Tooltip("bud:Q", title="Budget", format="$,.0f")] if "bud" in tr else [])
    layers = [base.mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=14).encode(
        y=alt.Y("opex:Q", axis=money_axis), tooltip=tips)]
    if "bud" in tr:
        layers.append(base.mark_tick(color=INK, thickness=2, size=18).encode(y="bud:Q", tooltip=tips))
    a1.altair_chart(style(alt.layer(*layers).properties(
        title="Spend by month" + (" (ticks: budget)" if "bud" in tr else ""))), width="stretch")
    ytd_rows = tr[tr["period"].str.startswith(end[:4])].copy()
    if "bud" in ytd_rows and ytd_rows["bud"].notna().any():
        ytd_rows["Actual"] = ytd_rows["opex"].cumsum()
        ytd_rows["Budget"] = ytd_rows["bud"].cumsum()
        long = ytd_rows.melt(id_vars=["month"], value_vars=["Actual", "Budget"], var_name="series", value_name="value")
        cum = alt.Chart(long).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=60)).encode(
            x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b")),
            y=alt.Y("value:Q", axis=money_axis),
            color=alt.Color("series:N", scale=alt.Scale(domain=["Actual", "Budget"], range=[BLUE, INK]),
                            legend=alt.Legend(title=None)),
            strokeDash=alt.StrokeDash("series:N", scale=alt.Scale(domain=["Actual", "Budget"], range=[[1, 0], [5, 4]]),
                                      legend=None),
            tooltip=[alt.Tooltip("yearmonth(month):T", title="Month", format="%b %Y"),
                     alt.Tooltip("series:N", title=" "), alt.Tooltip("value:Q", title="Year to date", format="$,.0f")])
        a2.altair_chart(style(cum.properties(title=f"Cumulative spend vs budget, {end[:4]}")), width="stretch")

    st.subheader("Year to date: over and under by line")
    opts = [k for k in ("Budget", "Prior year") if ("YTD", k) in ot.columns and pd.notna(ot.loc["opex", ("YTD", k)])]
    if not opts:
        st.caption("No budget or prior year to compare with.")
        return
    pick = st.radio("Compared with", opts, horizontal=True, label_visibility="collapsed", key="owner_bridge")
    lab_to_id = {v: k for k, v in d["labels"].items()}
    rows = []
    for name in d["opex_lines"].index:
        lid = lab_to_id.get(name)
        if lid in ot.index:
            act, comp = float(ot.loc[lid, ("YTD", "Actual")]), float(ot.loc[lid, ("YTD", pick)])
            rows.append({"line": name, "diff": act - comp, "Actual": act, pick: comp,
                         "kind": "Over (more spend)" if act > comp else "Under (less spend)"})
    vf = pd.DataFrame(rows).sort_values("diff", ascending=False)
    total = float(y["Actual"]) - float(ot.loc["opex", ("YTD", pick)])
    enc_y = alt.Y("line:N", sort=list(vf["line"]), title=None, axis=alt.Axis(labelLimit=240, labelOverlap=False))
    bars = alt.Chart(vf).mark_bar(cornerRadiusEnd=4, size=18).encode(
        y=enc_y, x=alt.X("diff:Q", axis=alt.Axis(format="$~s", title=f"Actual minus {pick.lower()}")),
        color=alt.Color("kind:N", scale=alt.Scale(domain=["Under (less spend)", "Over (more spend)"], range=[BLUE, RED]),
                        legend=alt.Legend(title=None)),
        tooltip=[alt.Tooltip("line:N", title="Line"), alt.Tooltip("Actual:Q", format="$,.0f"),
                 alt.Tooltip(f"{pick}:Q", format="$,.0f"), alt.Tooltip("diff:Q", title="Difference", format="$,.0f")])
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color="#9c9c9c").encode(x="x:Q")
    st.altair_chart(style(alt.layer(bars, zero).properties(
        title=f"{'Over' if total > 0 else 'Under'} {pick.lower()} by {money(abs(total))} year to date "
              f"({money(float(ot.loc['opex', ('YTD', pick)]))} → {money(float(y['Actual']))})"),
        height=alt.Step(34)), width="stretch")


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
        shown = f"{val:.1%}" if pd.notna(val) and abs(val) != float("inf") else "–"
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


if not codes:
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

else:
    owner_view()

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
