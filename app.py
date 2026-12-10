"""LiquidityLens Streamlit app: run with `streamlit run app.py` (or `make app`)."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from liquiditylens.config import AS_OF, COMPANY
from liquiditylens.forecast import build_forecast
from liquiditylens.ledger import Ledger, calibration_report, generate
from liquiditylens.memo import draft_memo, memo_facts
from liquiditylens.provenance import check
from liquiditylens.receipts import aging, estimate_curves, ts
from liquiditylens.rolling import run_rolling
from liquiditylens.scenarios import SCENARIO_LABELS, run_scenarios, scenarios, size_levers

# Reference palette (dataviz skill, light mode): categorical slots in fixed order, recessive greys.
S1, S2, S3, S4 = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK2, GRID, CRITICAL = "#191919", "#666666", "#e6e6e6", "#d03b3b"

st.set_page_config(page_title="LiquidityLens", layout="wide")


@st.cache_resource(show_spinner="Building the SYNTHETIC ledger")
def ledger() -> Ledger:
    try:
        return Ledger.load()
    except FileNotFoundError:
        lg = generate()
        lg.save()
        return lg


@st.cache_resource
def curves():
    lg = ledger()
    return estimate_curves(lg.invoices[lg.invoices.invoice_date <= ts(AS_OF)], lg.customers, AS_OF)


@st.cache_resource(show_spinner="Running scenarios")
def scenario_runs():
    return run_scenarios(ledger())


@st.cache_resource(show_spinner="Sizing levers")
def lever_table(name: str) -> pd.DataFrame:
    return size_levers(ledger(), scenarios(ledger())[name])


@st.cache_resource(show_spinner="Rolling the forecast four weeks")
def rolled():
    return run_rolling(ledger())


def m(x: float) -> str:
    return f"${x / 1e6:,.1f}M"


def style(fig: go.Figure, height: int = 380) -> go.Figure:
    fig.update_layout(
        height=height,
        plot_bgcolor="white",
        paper_bgcolor="white",
        font=dict(color=INK, size=13),
        margin=dict(l=10, r=10, t=40, b=10),
        hovermode="x unified",
        legend=dict(orientation="h", y=1.08, x=0),
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID, tickfont=dict(color=INK2))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=INK2), tickprefix="$", ticksuffix="M")
    return fig


st.title("LiquidityLens: 13 week cash flow")
st.caption(
    f"Calibrated to {COMPANY} FY2026 10-K and the 2026-09-30 10-Q. Weekly receipts and disbursements come from a "
    "SYNTHETIC ledger whose annual totals and DSO, DIO and DPO match the reported figures within 2%. "
    "The liquidity floor is a management floor, not a disclosed covenant."
)

tab_liq, tab_lev, tab_roll, tab_cal, tab_memo = st.tabs(
    ["Liquidity", "Scenarios and levers", "Rolling and variance", "Calibration", "CFO update"]
)

# ---------------------------------------------------------------------------------------------
with tab_liq:
    scen = scenarios(ledger())
    c1, c2 = st.columns([1, 3])
    with c1:
        key = st.selectbox("Scenario", list(scen), format_func=SCENARIO_LABELS.get)
        st.markdown("**Levers**")
        stretch = st.slider("Stretch payables (days)", 0, 20, 0)
        accel = st.slider("Accelerate collections (days)", 0, 10, 0)
        skip = st.checkbox("Skip 2/10 net 30 discounts", False)
        cut = st.slider("Cut purchases after week 4 (%)", 0, 30, 0)
        capex = st.slider("Capex kept (%)", 0, 100, 100)
        extra = st.slider("Extra revolver draw ($M)", 0, 100, 0)
    settings = scen[key].with_levers(
        stretch_days=stretch,
        accelerate_days=accel,
        take_discounts=not skip,
        purchase_cut=cut / 100,
        capex_factor=capex / 100,
        extra_cash_target=extra * 1e6,
    )
    f = build_forecast(ledger(), settings, curves=curves())
    t = f.table
    base_t = scenario_runs()[0][key].table
    levers_on = bool(stretch or accel or skip or cut or capex < 100 or extra)
    with c2:
        k1, k2, k3, k4, k5 = st.columns(5)
        low = t.loc[t.total_liquidity.idxmin()]
        k1.metric(
            "Liquidity, week 13",
            m(t.total_liquidity.iloc[-1]),
            delta=m(t.total_liquidity.iloc[-1] - base_t.total_liquidity.iloc[-1]) if levers_on else None,
        )
        k2.metric("Lowest liquidity", m(low.total_liquidity), help=f"Week {int(low.week)}")
        k3.metric("Headroom to floor", m(low.total_liquidity - f.inputs.floor))
        k4.metric("Peak leverage", f"{t.leverage.max():.2f}x", help="Covenant maximum 3.50x")
        b = f.breach
        k5.metric("First breach", f"Week {b['week']}" if b else "None", help=", ".join(b["tests"]) if b else None)
        x = [f"W{w}" for w in t.week]
        fig = go.Figure()
        fig.add_bar(x=x, y=t.ending_cash / 1e6, name="Cash", marker_color=S1, marker_line=dict(color="white", width=2))
        fig.add_bar(
            x=x,
            y=t.availability / 1e6,
            name="Revolver availability",
            marker_color=S2,
            marker_line=dict(color="white", width=2),
        )
        fig.add_scatter(x=x, y=t.floor / 1e6, name="Liquidity floor", mode="lines", line=dict(color=INK2, width=2, dash="dash"))
        breach = t[t.breach_any]
        if len(breach):
            fig.add_scatter(
                x=[f"W{w}" for w in breach.week],
                y=breach.total_liquidity / 1e6,
                mode="markers+text",
                marker=dict(color=CRITICAL, size=10, symbol="x"),
                text=["Breach"] * len(breach),
                textposition="top center",
                textfont=dict(color=INK),
                name="Breach week",
            )
        fig.update_layout(
            barmode="stack",
            bargap=0.25,
            title=dict(text=f"Total liquidity by week: {SCENARIO_LABELS[key]}", font=dict(size=15)),
        )
        st.plotly_chart(style(fig), width="stretch")
        rows = [
            "operating_receipts",
            "operating_disbursements",
            "net_operating_cf",
            "capex",
            "taxes",
            "interest_paid",
            "revolver_draw",
            "revolver_repay",
            "ending_cash",
            "revolver_drawn",
            "availability",
            "total_liquidity",
            "ttm_ebitda",
        ]
        tbl = (t.set_index("week")[rows].T / 1e6).round(1)
        tbl.columns = [f"W{c}" for c in tbl.columns]
        ratios = t.set_index("week")[["leverage", "interest_coverage"]].T.round(2)
        ratios.columns = tbl.columns
        st.dataframe(pd.concat([tbl, ratios]), width="stretch")
        st.caption("Values in $M except leverage and interest coverage (x).")

# ---------------------------------------------------------------------------------------------
with tab_lev:
    out, summary = scenario_runs()
    show = summary[
        [
            "label",
            "min_liquidity",
            "trough_week",
            "week13_liquidity",
            "max_leverage",
            "min_interest_coverage",
            "first_breach_week",
            "first_breach_tests",
            "runway_weeks_26",
        ]
    ].copy()
    for c in ("min_liquidity", "week13_liquidity"):
        show[c] = (show[c] / 1e6).round(1)
    show["runway_weeks_26"] = show.runway_weeks_26.map(lambda w: "26+" if w > 26 else w)
    st.subheader("Scenarios ($M)")
    st.dataframe(show.rename(columns={"label": "scenario"}), width="stretch", hide_index=True)
    which = st.radio("Size levers under", ["combined_downside", "revenue_down_15"], format_func=SCENARIO_LABELS.get, horizontal=True)
    lv = lever_table(which)
    st.caption(
        "Score = liquidity gained at the low point / (direct cost + risk points x $250,000). "
        "A lever that creates a leverage or interest coverage breach scores zero."
    )
    fig = go.Figure()
    order = lv.sort_values("trough_gain")
    fig.add_bar(
        y=order.label,
        x=order.trough_gain / 1e6,
        orientation="h",
        marker_color=[S1 if v else GRID for v in order.viable],
        marker_line=dict(color="white", width=2),
        text=[f"{g / 1e6:,.1f}M" + ("" if v else " (not viable)") for g, v in zip(order.trough_gain, order.viable, strict=True)],
        textposition="outside",
        textfont=dict(color=INK),
        name="Liquidity gained at low point",
    )
    fig.update_layout(
        title=dict(text="Liquidity gained at the low point, by lever", font=dict(size=15)),
        showlegend=False,
        hovermode="closest",
    )
    style(fig, 360)
    fig.update_yaxes(tickprefix="", ticksuffix="", gridcolor="white")
    fig.update_xaxes(tickprefix="$", ticksuffix="M", showgrid=True, gridcolor=GRID)
    st.plotly_chart(fig, width="stretch")
    lt = lv[
        [
            "rank",
            "label",
            "trough_gain",
            "week13_gain",
            "extra_runway_weeks",
            "direct_cost",
            "risk_points",
            "score",
            "viable",
            "note",
            "cost_rule",
        ]
    ].copy()
    for c in ("trough_gain", "week13_gain", "direct_cost"):
        lt[c] = (lt[c] / 1e6).round(2)
    lt["score"] = lt.score.round(2)
    st.dataframe(lt, width="stretch", hide_index=True)

# ---------------------------------------------------------------------------------------------
with tab_roll:
    r = rolled()
    st.subheader("Four weekly rolls against SYNTHETIC actuals")
    fig = go.Figure()
    for i, color in zip(range(1, 5), (S1, S2, S3, S4), strict=True):
        p = r.paths[r.paths.roll == i]
        fig.add_scatter(
            x=p.week_end.astype(str),
            y=p.liquidity / 1e6,
            mode="lines",
            line=dict(color=color, width=2),
            name=f"Forecast from {p.cutoff.iloc[0]}",
        )
    fig.add_scatter(
        x=r.actuals.week_end.astype(str),
        y=r.actuals.total_liquidity / 1e6,
        mode="lines+markers",
        line=dict(color=INK, width=2),
        marker=dict(size=9, line=dict(color="white", width=2)),
        name="Actual (SYNTHETIC)",
    )
    fig.update_layout(title=dict(text="Total liquidity: each roll's forecast and the actual weeks", font=dict(size=15)))
    st.plotly_chart(style(fig), width="stretch")
    acc = r.accuracy.copy()
    for c in (
        "receipts_fc",
        "receipts_act",
        "disb_fc",
        "disb_act",
        "net_op_fc",
        "net_op_act",
        "liquidity_fc",
        "liquidity_act",
        "liquidity_err",
    ):
        acc[c] = (acc[c] / 1e6).round(1)
    for c in ("receipts_err_pct", "disb_err_pct"):
        acc[c] = (acc[c] * 100).round(1)
    st.markdown("**Week one forecast accuracy** ($M; errors in %)")
    st.dataframe(acc, width="stretch", hide_index=True)
    roll_n = st.selectbox("Variance for roll", [1, 2, 3, 4])
    v = r.variance[r.variance.roll == roll_n].copy()
    for c in ("forecast", "actual", "variance", "cash_effect", "timing", "permanent"):
        v[c] = (v[c] / 1e6).round(2)
    st.dataframe(v.drop(columns=["roll"]), width="stretch", hide_index=True)
    st.markdown("**Main reasons**")
    for reason in r.reasons[roll_n - 1]:
        st.markdown(f"- {reason}")

# ---------------------------------------------------------------------------------------------
with tab_cal:
    rep = calibration_report(ledger())
    st.subheader("SYNTHETIC ledger vs reported FY2026")
    cal = pd.DataFrame(rep["fy2026"]).T
    cal["gap_pct"] = (cal.gap_pct * 100).round(4)
    st.dataframe(cal, width="stretch")
    st.markdown("**Opening balances at 2026-09-30 (not calibration targets)**")
    op = pd.DataFrame(rep["opening_2026_09_30"]).T
    op["gap_pct"] = (op.gap_pct * 100).round(2)
    st.dataframe(op, width="stretch")
    st.markdown("**AR aging at 2026-09-30 (days past due)**")
    ag = aging(ledger().invoices, AS_OF)
    ag["amount"] = (ag.amount / 1e6).round(1)
    st.dataframe(ag, width="stretch", hide_index=True)
    st.markdown("**Weekly collection profile, top 3 customers** (share of invoice value collected in week k)")
    cv = curves()
    prof = pd.DataFrame(
        {c: cv.weekly_profile(cv.customer_key[c], 16) for c in ("C0001", "C0002", "C0003")},
        index=[f"W{k}" for k in range(1, 17)],
    )
    st.dataframe((prof * 100).round(1).T, width="stretch")

# ---------------------------------------------------------------------------------------------
with tab_memo:
    st.subheader("Lender and CFO update")
    st.caption(
        "Claude writes the text from the computed facts below. Every number it writes is checked against those facts; "
        "a draft with an unmatched number is regenerated once, then replaced by a template. Without ANTHROPIC_API_KEY "
        "the template is used."
    )
    focus = st.selectbox("Headline scenario", list(SCENARIO_LABELS), format_func=SCENARIO_LABELS.get, key="memo_s")
    out, summary = scenario_runs()
    facts = memo_facts(out, summary, lever_table("combined_downside"), focus=focus)
    if st.button("Draft update"):
        res = draft_memo(facts)
        st.session_state["memo"] = res
    res = st.session_state.get("memo")
    if res:
        badge = "Claude draft, all numbers verified" if res.source == "claude" else "Template (fallback)"
        st.markdown(f"**{badge}** (attempts: {res.attempts}; model: {res.model or 'none'})")
        # $ would start LaTeX in Streamlit markdown; two trailing spaces keep the line breaks.
        st.markdown(res.text.replace("$", "\\$").replace("\n", "  \n"))
        st.caption(f"Unmatched numbers in final text: {check(res.text, facts) or 'none'}")
    with st.expander("Facts passed to Claude"):
        st.json(facts)
