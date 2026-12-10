"""Scenarios, levers, runway and the lever ranking.

Scenarios change the world (sales, customer behaviour, supplier terms). Levers are management
actions layered on a scenario. Each lever is sized in dollars of liquidity gained at the trough
week and at week 13, and in extra weeks of runway above the covenant tests on a 26 week
extension of the same engine.

Lever scoring rule (stated in README and DECISIONS.md):
    score = trough liquidity gained / (direct cost in the horizon + risk points x $250,000)
Risk points run from 1 (low) to 5 (high) for relationship or operating risk. Every lever has at
least one point, so the denominator is never zero. A lever that creates a leverage or interest
coverage breach the scenario does not already have is not viable and scores zero.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from liquiditylens.config import AS_OF, ASSUME
from liquiditylens.forecast import Forecast, Settings, build_forecast, first_breach
from liquiditylens.ledger import Ledger
from liquiditylens.receipts import estimate_curves, sales_mix, ts


def top_customers(ledger: Ledger, n: int = 3, as_of=AS_OF) -> tuple[str, ...]:
    mix = sales_mix(ledger.invoices[ledger.invoices.invoice_date <= ts(as_of)], as_of)
    return tuple(mix.sort_values(ascending=False).index[:n])


def scenarios(ledger: Ledger) -> dict[str, Settings]:
    top3 = top_customers(ledger)
    return {
        "base": Settings(name="base"),
        "revenue_down_15": Settings(name="revenue_down_15", sales_factor=0.85),
        "top3_pay_15_days_late": Settings(name="top3_pay_15_days_late", late_customers=top3, late_days=15),
        "supplier_terms_minus_10": Settings(name="supplier_terms_minus_10", terms_tightening_days=10),
        "combined_downside": Settings(
            name="combined_downside", sales_factor=0.85, late_customers=top3, late_days=15, terms_tightening_days=10
        ),
    }


SCENARIO_LABELS = {
    "base": "Base",
    "revenue_down_15": "Revenue down 15%",
    "top3_pay_15_days_late": "Top 3 customers pay 15 days late",
    "supplier_terms_minus_10": "Suppliers tighten terms by 10 days",
    "combined_downside": "Combined downside",
}


@dataclass(frozen=True)
class Lever:
    key: str
    label: str
    changes: dict
    risk_points: int
    cost_rule: str


LEVERS = [
    Lever(
        "stretch_payables_10",
        "Stretch payables by 10 days",
        {"stretch_days": 10},
        3,
        "No cash cost; vendors may tighten credit or hold shipments (risk 3).",
    ),
    Lever(
        "skip_early_pay_discounts",
        "Skip 2/10 net 30 early pay discounts",
        {"take_discounts": False},
        1,
        "Discounts forgone on bills paid in the horizon.",
    ),
    Lever(
        "accelerate_collections_5",
        "Accelerate collections by 5 days",
        {"accelerate_days": 5},
        2,
        "Early payment incentive of 0.25% on forecast receipts (ASSUMED).",
    ),
    Lever(
        "cut_purchases_10",
        "Cut inventory purchases 10% after committed weeks",
        {"purchase_cut": 0.10},
        3,
        "Gross profit on 25% of the cut, assumed lost to stockouts (ASSUMED).",
    ),
    Lever(
        "defer_capex",
        "Defer all capex in the horizon",
        {"capex_factor": 0.0},
        1,
        "No cash cost in the horizon; project delay (risk 1).",
    ),
    Lever(
        "draw_revolver_50",
        "Draw $50M extra on the revolver",
        {"extra_cash_target": 50_000_000.0},
        1,
        "Extra interest paid on the draw.",
    ),
]

INCENTIVE_RATE = 0.0025
STOCKOUT_SHARE = 0.25


def summarize(f: Forecast) -> dict:
    t = f.table
    trough = t.loc[t.total_liquidity.idxmin()]
    b = first_breach(t)
    return {
        "scenario": f.settings.name,
        "min_liquidity": float(trough.total_liquidity),
        "trough_week": int(trough.week),
        "week13_liquidity": float(t.total_liquidity.iloc[min(12, len(t) - 1)]),
        "week13_cash": float(t.ending_cash.iloc[min(12, len(t) - 1)]),
        "max_leverage": float(t.leverage.max()),
        "min_interest_coverage": float(t.interest_coverage.min()),
        "min_headroom_to_floor": float((t.total_liquidity - t.floor).min()),
        "first_breach_week": b["week"] if b else None,
        "first_breach_tests": ", ".join(b["tests"]) if b else "",
        "net_operating_cf": float(t.net_operating_cf.sum()),
    }


def runway_weeks(table: pd.DataFrame) -> int:
    """Weeks before the first breach on the extended horizon; horizon + 1 means no breach."""
    b = first_breach(table)
    return b["week"] - 1 if b else len(table) + 1


def run_scenarios(ledger: Ledger, weeks: int = 13) -> tuple[dict[str, Forecast], pd.DataFrame]:
    curves = estimate_curves(ledger.invoices[ledger.invoices.invoice_date <= ts(AS_OF)], ledger.customers, AS_OF)
    out = {k: build_forecast(ledger, s, weeks=weeks, curves=curves) for k, s in scenarios(ledger).items()}
    summary = pd.DataFrame([summarize(f) for f in out.values()])
    long = {
        k: build_forecast(ledger, s, weeks=ASSUME.runway_weeks, curves=curves) for k, s in scenarios(ledger).items()
    }
    summary["runway_weeks_26"] = [runway_weeks(long[k].table) for k in out]
    summary["label"] = summary.scenario.map(SCENARIO_LABELS)
    return out, summary


def lever_cost(lever: Lever, base: Forecast, with_lever: Forecast) -> float:
    if lever.key == "skip_early_pay_discounts":
        return float(base.disbursements.discounts_taken.sum() - with_lever.disbursements.discounts_taken.sum())
    if lever.key == "accelerate_collections_5":
        return float(with_lever.table.operating_receipts.sum() * INCENTIVE_RATE)
    if lever.key == "cut_purchases_10":
        cut = base.disbursements.purchases.sum() - with_lever.disbursements.purchases.sum()
        ratio = base.disbursements.meta["cogs_ratio"]
        return float(cut / ratio * (1 - ratio) * STOCKOUT_SHARE)
    if lever.key == "draw_revolver_50":
        # Interest accrued in the horizon (TTM interest adds each week's accrual; the prior year
        # drop off is the same in both runs, so the difference is the extra accrual).
        return float(with_lever.table.ttm_interest.iloc[-1] - base.table.ttm_interest.iloc[-1])
    return 0.0


def _new_ratio_breach(base: pd.DataFrame, lever: pd.DataFrame) -> str | None:
    """A leverage or interest coverage breach the lever creates that the scenario alone does not
    have. Such a lever is not viable and scores zero."""
    for col, name in (("breach_leverage", "leverage"), ("breach_icr", "interest coverage")):
        if lever[col].any() and not base[col].any():
            wk = int(lever.loc[lever[col], "week"].iloc[0])
            return f"breaches the {name} covenant in week {wk}"
    return None


def size_levers(ledger: Ledger, scenario: Settings, weeks: int = 13) -> pd.DataFrame:
    curves = estimate_curves(ledger.invoices[ledger.invoices.invoice_date <= ts(AS_OF)], ledger.customers, AS_OF)
    base = build_forecast(ledger, scenario, weeks=weeks, curves=curves)
    base_long = build_forecast(ledger, scenario, weeks=ASSUME.runway_weeks, curves=curves)
    base_runway = runway_weeks(base_long.table)
    rows = []
    for lv in LEVERS:
        s = scenario.with_levers(**lv.changes)
        f = build_forecast(ledger, s, weeks=weeks, curves=curves)
        fl = build_forecast(ledger, s, weeks=ASSUME.runway_weeks, curves=curves)
        gain_trough = float(f.table.total_liquidity.min() - base.table.total_liquidity.min())
        gain_w13 = float(f.table.total_liquidity.iloc[-1] - base.table.total_liquidity.iloc[-1])
        cost = lever_cost(lv, base, f)
        denom = cost + lv.risk_points * ASSUME.risk_point_cost
        new_breach = _new_ratio_breach(base.table, f.table)
        rows.append(
            {
                "lever": lv.key,
                "label": lv.label,
                "trough_gain": gain_trough,
                "week13_gain": gain_w13,
                "runway_weeks": runway_weeks(fl.table),
                "extra_runway_weeks": runway_weeks(fl.table) - base_runway,
                "direct_cost": cost,
                "risk_points": lv.risk_points,
                "max_leverage": float(f.table.leverage.max()),
                "viable": new_breach is None,
                "note": new_breach or "",
                "score": gain_trough / denom if new_breach is None else 0.0,
                "cost_rule": lv.cost_rule,
            }
        )
    df = pd.DataFrame(rows).sort_values("score", ascending=False).reset_index(drop=True)
    df.insert(0, "rank", np.arange(1, len(df) + 1))
    df.attrs["base_runway"] = base_runway
    df.attrs["base_min_liquidity"] = float(base.table.total_liquidity.min())
    return df
