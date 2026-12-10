"""Rolling forecast: four weekly rolls against SYNTHETIC actuals, with variance analysis.

Each week the forecast is rebuilt from what is known at the new cutoff (actual cash, revolver,
open invoices and bills, quarter to date sales run rate), then last week's forecast is compared
with what actually happened, line by line.

Variance classification:
* Timing: cash that moved between weeks but is still coming or was pulled forward. An open
  invoice or bill forecast to settle this week that is still open at week end, or one that
  settled earlier than forecast.
* Permanent: cash that will not reverse. Write offs, sales or purchase volume different from
  forecast, and spend lines (payroll, other operating spend) at a different level.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from liquiditylens.config import AS_OF
from liquiditylens.forecast import (
    CashInputs,
    Forecast,
    Settings,
    _per_week_from_quarters,
    actual_ebitda,
    base_floor,
    build_forecast,
    month_end_flags,
    opening_state,
    run_13wcf,
    ttm_at,
    week_ends,
)
from liquiditylens.ledger import Ledger
from liquiditylens.receipts import ts
from liquiditylens.sec import load_facts

LINES = ["receipts_open_ar", "receipts_new_sales", "ap_merchandise", "payroll", "rent", "other_opex", "capex", "taxes"]


def _in_week(dates: pd.Series, t: pd.Timestamp) -> pd.Series:
    return (dates > t) & (dates <= t + pd.Timedelta(days=7))


def actual_lines(ledger: Ledger, as_of) -> dict[str, float]:
    """SYNTHETIC actual cash lines for the seven days after `as_of`."""
    t = ts(as_of)
    inv, b, o = ledger.invoices, ledger.bills, ledger.other
    paid = _in_week(inv.pay_date, t)
    out = {
        "receipts_open_ar": float(inv.amount[paid & (inv.invoice_date <= t)].sum()),
        "receipts_new_sales": float(inv.amount[paid & (inv.invoice_date > t)].sum()),
        "ap_merchandise": float(b.paid_amount[_in_week(b.pay_date, t)].sum()),
        "sales": float(inv.amount[_in_week(inv.invoice_date, t)].sum()),
        "purchases": float(ledger.inventory.purchases[_in_week(ledger.inventory.date, t)].sum()),
    }
    ow = o[_in_week(o.date, t)]
    for c in ("payroll", "rent", "other_opex", "capex", "taxes", "principal"):
        out[c] = float(ow.amount[ow.category == c].sum())
    return out


def actual_week(ledger: Ledger, as_of, state: dict, floor: float) -> pd.Series:
    """Run the 13WCF mechanics for one week of actual lines from `state`."""
    a = actual_lines(ledger, as_of)
    one = lambda k: np.array([a[k]])  # noqa: E731
    x = CashInputs(
        week_end=week_ends(as_of, 1),
        receipts_open_ar=one("receipts_open_ar"),
        receipts_new_sales=one("receipts_new_sales"),
        ap_merchandise=one("ap_merchandise"),
        payroll=one("payroll"),
        rent=one("rent"),
        other_opex=one("other_opex"),
        capex=one("capex"),
        taxes=one("taxes"),
        principal=one("principal"),
        month_end=month_end_flags(as_of, 1),
        ebitda_fc=actual_ebitda(ledger, as_of, 1),
        ebitda_py=_per_week_from_quarters(as_of, 1, "ebitda", lag_days=364),
        interest_py=_per_week_from_quarters(as_of, 1, "interest_expense", lag_days=364),
        opening_cash=state["cash"],
        opening_revolver=state["revolver"],
        opening_term=state["term"],
        accrued_interest0=state.get("accrued", 0.0),
        ttm_ebitda0=state["ttm_ebitda"],
        ttm_interest0=state["ttm_interest"],
        floor=floor,
        min_cash_target=30_000_000.0,
    )
    row = run_13wcf(x).iloc[0].copy()
    row["sales"], row["purchases"] = a["sales"], a["purchases"]
    return row


def _receipts_attribution(ledger: Ledger, f: Forecast, t: pd.Timestamp, actual: pd.Series) -> dict:
    inv = ledger.invoices.set_index("invoice_id")
    fc = f.receipts.per_invoice["w1"]
    end = t + pd.Timedelta(days=7)
    sub = inv.loc[fc.index]
    act = sub.amount.where(_in_week(sub.pay_date, t), 0.0)
    diff = act - fc
    written = sub.writeoff_date <= end
    permanent_open = float(diff[written].sum())
    timing_open = float(diff[~written].sum())
    by_cust = diff[~written].groupby(sub.customer_id[~written]).sum().sort_values()
    # New sales: volume effect at the forecast collection rate is permanent; the rest is timing.
    fc_sales, fc_new = f.receipts.sales[0], f.receipts.new_sales[0]
    rate = fc_new / fc_sales if fc_sales else 0.0
    vol = (actual["sales"] - fc_sales) * rate
    new_diff = actual["receipts_new_sales"] - fc_new
    return {
        "receipts_open_ar": {"timing": timing_open, "permanent": permanent_open},
        "receipts_new_sales": {"timing": new_diff - vol, "permanent": vol},
        "late_customers": by_cust.head(3).to_dict(),
    }


def _ap_attribution(ledger: Ledger, f: Forecast, t: pd.Timestamp, actual: pd.Series) -> dict:
    b = ledger.bills.set_index("bill_id")
    fc_all = f.disbursements.per_bill_open
    fc = fc_all["w1"]
    later = fc_all.drop(columns=["vendor_id", "w1"]).sum(axis=1)
    sub = b.loc[fc.index]
    paid_now = _in_week(sub.pay_date, t)
    act = sub.paid_amount.where(paid_now, 0.0)
    diff = act - fc
    end = t + pd.Timedelta(days=7)
    still_open = ~(sub.pay_date <= end)
    # Paid this week as forecast but at a different amount (a discount missed or taken): permanent.
    amount_diff = paid_now & (fc > 0)
    timing = float(diff[still_open | (paid_now & (fc == 0) & (later > 0))].sum())
    permanent_open = float(diff[amount_diff].sum())
    residual_open = float(diff.sum()) - timing - permanent_open
    open_paid_total = float(act.sum())
    new_actual = actual["ap_merchandise"] - open_paid_total
    fc_new = f.table.ap_merchandise.iloc[0] - float(fc.sum())
    fc_purch = f.disbursements.purchases[0]
    rate = fc_new / fc_purch if fc_purch else 0.0
    vol = (actual["purchases"] - fc_purch) * rate
    new_diff = new_actual - fc_new
    return {"timing": timing + residual_open + (new_diff - vol), "permanent": permanent_open + vol}


@dataclass
class RollResult:
    rolls: list[Forecast]
    actuals: pd.DataFrame
    variance: pd.DataFrame
    accuracy: pd.DataFrame
    reasons: list[list[str]]
    paths: pd.DataFrame


def _fmt(x: float) -> str:
    return f"${abs(x) / 1e6:,.1f}M"


def run_rolling(ledger: Ledger, n_rolls: int = 4, facts: dict | None = None) -> RollResult:
    facts = facts or load_facts()
    floor = base_floor(ledger)
    e0, i0 = ttm_at(AS_OF, facts)
    state = {**opening_state(facts), "ttm_ebitda": e0, "ttm_interest": i0}
    rolls, actual_rows, var_rows, acc_rows, reasons, paths = [], [], [], [], [], []
    for r in range(n_rolls):
        t = ts(AS_OF) + pd.Timedelta(days=7 * r)
        f = build_forecast(ledger, Settings(), as_of=t, weeks=13, opening=state, floor=floor, facts=facts)
        rolls.append(f)
        paths.append(
            pd.DataFrame(
                {"roll": r + 1, "cutoff": t.date(), "week_end": f.table.week_end, "liquidity": f.table.total_liquidity}
            )
        )
        a = actual_week(ledger, t, state, floor)
        a["roll"] = r + 1
        actual_rows.append(a)
        fw = f.table.iloc[0]
        rec = _receipts_attribution(ledger, f, t, a)
        ap = _ap_attribution(ledger, f, t, a)
        for line in LINES:
            fv, av = float(fw[line]), float(a[line])
            sign = 1 if line.startswith("receipts") else -1  # cash effect: + is favourable
            if line in rec:
                timing, perm = rec[line]["timing"], rec[line]["permanent"]
            elif line == "ap_merchandise":
                timing, perm = ap["timing"], ap["permanent"]
            else:
                timing, perm = 0.0, av - fv
            var_rows.append(
                {
                    "roll": r + 1,
                    "week_end": fw.week_end,
                    "line": line,
                    "forecast": fv,
                    "actual": av,
                    "variance": av - fv,
                    "cash_effect": sign * (av - fv),
                    "timing": sign * timing,
                    "permanent": sign * perm,
                }
            )
        v = pd.DataFrame([x for x in var_rows if x["roll"] == r + 1])
        top = v.reindex(v.cash_effect.abs().sort_values(ascending=False).index).head(3)
        rs = []
        # Sales invoiced is not cash this week, but a volume miss is the leading indicator of a
        # permanent receipts gap once those invoices come due.
        fc_sales = float(f.receipts.sales[0])
        sales_gap = a["sales"] - fc_sales
        var_rows.append(
            {
                "roll": r + 1,
                "week_end": fw.week_end,
                "line": "sales_invoiced_memo",
                "forecast": fc_sales,
                "actual": float(a["sales"]),
                "variance": sales_gap,
                "cash_effect": 0.0,
                "timing": 0.0,
                "permanent": sales_gap,
            }
        )
        if fc_sales and abs(sales_gap / fc_sales) >= 0.01:
            word = "below" if sales_gap < 0 else "above"
            rs.append(
                f"sales invoiced (memo): {_fmt(sales_gap)} {word} forecast ({sales_gap / fc_sales:+.1%}), "
                "permanent, reaches receipts when those invoices fall due"
            )
        for x in top.itertuples():
            kind = "timing" if abs(x.timing) >= abs(x.permanent) else "permanent"
            word = "favourable" if x.cash_effect > 0 else "unfavourable"
            text = (
                f"{x.line.replace('_', ' ')}: {_fmt(x.cash_effect)} {word}, mostly {kind} "
                f"(timing {_fmt(x.timing)}, permanent {_fmt(x.permanent)})"
            )
            if x.line == "receipts_open_ar" and rec["late_customers"]:
                cid, amt = next(iter(rec["late_customers"].items()))
                if amt < 0:
                    text += f"; largest slip {cid} at {_fmt(amt)} still open"
            rs.append(text)
        reasons.append(rs)
        fc_rec = fw.operating_receipts
        fc_dis = fw.operating_disbursements
        acc_rows.append(
            {
                "roll": r + 1,
                "week_end": fw.week_end,
                "receipts_fc": fc_rec,
                "receipts_act": a.operating_receipts,
                "receipts_err_pct": (a.operating_receipts - fc_rec) / a.operating_receipts,
                "disb_fc": fc_dis,
                "disb_act": a.operating_disbursements,
                "disb_err_pct": (a.operating_disbursements - fc_dis) / a.operating_disbursements,
                "net_op_fc": fw.net_operating_cf,
                "net_op_act": a.net_operating_cf,
                "liquidity_fc": fw.total_liquidity,
                "liquidity_act": a.total_liquidity,
                "liquidity_err": a.total_liquidity - fw.total_liquidity,
            }
        )
        # Advance the state with the actual week.
        state = {
            "cash": float(a.ending_cash),
            "revolver": float(a.revolver_drawn),
            "term": float(a.term_debt),
            "accrued": float(a.accrued_interest),
            "ttm_ebitda": float(a.ttm_ebitda),
            "ttm_interest": float(a.ttm_interest),
        }
    return RollResult(
        rolls=rolls,
        actuals=pd.DataFrame(actual_rows).reset_index(drop=True),
        variance=pd.DataFrame(var_rows),
        accuracy=pd.DataFrame(acc_rows),
        reasons=reasons,
        paths=pd.concat(paths, ignore_index=True),
    )


def four_week_check(result: RollResult) -> dict:
    """The first forecast's cumulative weeks 1 to 4 against the four actual weeks."""
    f0 = result.rolls[0].table.head(len(result.actuals))
    a = result.actuals
    return {
        "receipts_fc": float(f0.operating_receipts.sum()),
        "receipts_act": float(a.operating_receipts.sum()),
        "disb_fc": float(f0.operating_disbursements.sum()),
        "disb_act": float(a.operating_disbursements.sum()),
        "net_op_fc": float(f0.net_operating_cf.sum()),
        "net_op_act": float(a.net_operating_cf.sum()),
    }
