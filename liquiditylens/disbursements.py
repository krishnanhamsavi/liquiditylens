"""Disbursements engine: merchandise AP by vendor terms, payroll, rent, other operating spend,
capex, taxes and scheduled principal. Interest is computed in the 13WCF from debt balances.

Only information known on the cutoff date is used: open bills, each vendor's habitual payment
lag against due date (median over the last 180 days), the inventory balance, and the calendar of
recurring payments seen in the ledger.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from liquiditylens.receipts import forecast_sales_daily, to_weeks, ts

CATEGORIES = ["ap_merchandise", "payroll", "rent", "other_opex", "capex", "taxes", "principal"]


@dataclass(frozen=True)
class PaymentPolicy:
    """Scenario and lever settings that change disbursement timing or amounts."""

    take_discounts: bool = True
    stretch_days: int = 0  # lever: pay non discount bills this many days later
    terms_tightening_days: int = 0  # scenario: new bills fall due this many days sooner
    purchase_factor: float = 1.0  # scenario: purchases follow forecast COGS (after committed weeks)
    purchase_cut: float = 0.0  # lever: cut purchases by this share after committed weeks
    committed_weeks: int = 4
    capex_factor: float = 1.0  # lever: 0 defers all capex in the horizon


def vendor_lags(bills: pd.DataFrame, as_of, days: int = 180) -> pd.Series:
    """Median days paid after due date, per vendor, over recent paid non discount bills."""
    t = ts(as_of)
    h = bills[(bills.pay_date <= t) & (bills.pay_date > t - pd.Timedelta(days=days)) & (bills.discount_taken == 0)]
    lag = (h.pay_date - h.due_date).dt.days
    return lag.groupby(h.vendor_id).median()


def _bill_payment_days(
    b: pd.DataFrame, lags: pd.Series, default_lag: float, t: pd.Timestamp, policy: PaymentPolicy, new: bool
) -> tuple[np.ndarray, np.ndarray]:
    """Expected payment date offset (days after cutoff) and cash amount per bill."""
    lag = b.vendor_id.map(lags).fillna(default_lag).values
    net_days = b.net_days.values - (policy.terms_tightening_days if new else 0)
    due = b.bill_date + pd.to_timedelta(net_days, unit="D")
    pay_net = due + pd.to_timedelta(np.round(lag + policy.stretch_days), unit="D")
    disc_date = b.bill_date + pd.to_timedelta(b.discount_days, unit="D")
    use_disc = (b.discount_rate.values > 0) & policy.take_discounts & (disc_date.values > t.to_datetime64())
    pay = np.where(use_disc, disc_date.values, pay_net.values)
    off = (pd.to_datetime(pay) - t).days.values
    # A bill already past its expected payment date is assumed paid in the next three days.
    off = np.where(off < 1, 3, off)
    cash = np.where(use_disc, b.amount.values * (1 - b.discount_rate.values), b.amount.values)
    return off.astype(int), cash


@dataclass
class DisbursementsForecast:
    as_of: dt.date
    weeks: int
    lines: dict[str, np.ndarray]
    purchases: np.ndarray
    cogs: np.ndarray
    discounts_taken: np.ndarray
    per_bill_open: pd.DataFrame
    meta: dict = field(default_factory=dict)

    @property
    def operating(self) -> np.ndarray:
        return sum(self.lines[c] for c in ("ap_merchandise", "payroll", "rent", "other_opex"))


def _recurring(other: pd.DataFrame, t: pd.Timestamp, h: int) -> dict[str, np.ndarray]:
    days = pd.date_range(t + pd.Timedelta(days=1), periods=h, freq="D")
    out = {}
    hist = other[other.date <= t]
    # Payroll: biweekly from the last run, at the last run's amount.
    p = hist[hist.category == "payroll"]
    last = p.date.max()
    runs = pd.date_range(last + pd.Timedelta(days=14), days[-1], freq="14D")
    out["payroll"] = np.isin(days, runs) * float(p.amount[p.date == last].iloc[0])
    r = hist[hist.category == "rent"]
    out["rent"] = (days.day == 1) * float(r.amount.iloc[-1])
    o = hist[hist.category == "other_opex"].tail(13)
    out["other_opex"] = (days.day_of_week == 4) * float(o.amount.mean())
    c = hist[hist.category == "capex"]
    out["capex"] = (days.day == 15) * float(c.amount.iloc[-1])
    tx = hist[hist.category == "taxes"]
    tax_days = [(m, 15) for m in (4, 6, 9, 12)]
    out["taxes"] = np.array([(d.month, d.day) in tax_days for d in days]) * float(tx.amount.iloc[-1])
    pr = hist[hist.category == "principal"]
    out["principal"] = np.array([d.is_quarter_end for d in days]) * float(pr.amount.iloc[-1])
    return out


def forecast_disbursements(
    bills: pd.DataFrame,
    vendors: pd.DataFrame,
    inventory: pd.DataFrame,
    invoices: pd.DataFrame,
    other: pd.DataFrame,
    as_of,
    weeks: int = 13,
    policy: PaymentPolicy = PaymentPolicy(),
    sales_factor: float = 1.0,
    cogs_ratio: float | None = None,
) -> DisbursementsForecast:
    t = ts(as_of)
    h = weeks * 7
    known_bills = bills[bills.bill_date <= t]
    lags = vendor_lags(known_bills, t)
    default_lag = float(lags.median()) if len(lags) else 0.0

    # Open bills at the cutoff.
    open_b = known_bills[~(known_bills.pay_date <= t)]
    off, cash = _bill_payment_days(open_b, lags, default_lag, t, policy, new=False)
    open_daily = np.zeros((len(open_b), h))
    inside = off <= h
    open_daily[np.where(inside)[0], off[inside] - 1] = cash[inside]
    per_bill = pd.DataFrame(
        to_weeks(open_daily, weeks), index=open_b.bill_id.values, columns=[f"w{i}" for i in range(1, weeks + 1)]
    )
    per_bill.insert(0, "vendor_id", open_b.vendor_id.values)

    # Purchases keep inventory days of forward COGS cover at today's level.
    known_inv = invoices[invoices.invoice_date <= t]
    if cogs_ratio is None:
        recent = known_inv[known_inv.invoice_date > t - pd.Timedelta(days=91)]
        cogs_ratio = float(recent.cogs.sum() / recent.amount.sum())
    base_sales = forecast_sales_daily(t, h + 91, known_inv)
    cogs_base = base_sales.values * cogs_ratio
    cogs_scn = cogs_base * sales_factor
    inv_t = float(inventory.loc[inventory.date <= t, "inventory"].iloc[-1])
    fwd0 = cogs_base[:91].mean()
    cover = inv_t / fwd0
    days = base_sales.index[:h]
    bday = days.day_of_week < 5

    def purchase_plan(cogs: np.ndarray) -> np.ndarray:
        fwd = pd.Series(cogs).iloc[::-1].rolling(91, min_periods=1).mean().iloc[::-1].values
        target = cover * fwd
        level, buy = inv_t, np.zeros(h)
        for i in range(h):
            level -= cogs[i]
            if bday[i] and level < target[i]:
                buy[i] = target[i] - level
                level = target[i]
        return buy

    buy_base = purchase_plan(cogs_base)
    buy = purchase_plan(cogs_scn) * policy.purchase_factor
    committed = np.arange(h) < policy.committed_weeks * 7
    buy = np.where(committed, buy_base, buy * (1 - policy.purchase_cut))

    # New bills: purchases split across vendors by their recent share of bills, paid per terms.
    recent_b = known_bills[known_bills.bill_date > t - pd.Timedelta(days=91)]
    share = recent_b.groupby("vendor_id").amount.sum()
    share = share / share.sum()
    v = vendors.set_index("vendor_id").loc[share.index]
    new_daily = np.zeros(h)
    discounts = np.zeros(h)
    for i in np.where(buy > 0)[0]:
        nb = pd.DataFrame(
            {
                "vendor_id": share.index,
                "amount": buy[i] * share.values,
                "bill_date": days[i],
                "net_days": v.terms.map(lambda s: int(s.split("NET")[-1])).values,
            }
        )
        nb["discount_rate"] = np.where(v.terms.str.startswith("2/10").values, 0.02, 0.0)
        nb["discount_days"] = np.where(nb.discount_rate > 0, 10, 0)
        o2, c2 = _bill_payment_days(nb, lags, default_lag, t, policy, new=True)
        ok = o2 <= h
        np.add.at(new_daily, o2[ok] - 1, c2[ok])
        np.add.at(discounts, o2[ok] - 1, (nb.amount.values - c2)[ok])
    _, open_cash = off, cash
    open_disc = np.zeros(h)
    np.add.at(open_disc, off[inside] - 1, (open_b.amount.values - open_cash)[inside])

    rec = _recurring(other, t, h)
    rec["capex"] = rec["capex"] * policy.capex_factor
    lines = {"ap_merchandise": to_weeks(open_daily.sum(axis=0) + new_daily, weeks)}
    lines.update({k: to_weeks(v_, weeks) for k, v_ in rec.items()})
    return DisbursementsForecast(
        as_of=t.date(),
        weeks=weeks,
        lines=lines,
        purchases=to_weeks(buy, weeks),
        cogs=to_weeks(cogs_scn[:h], weeks),
        discounts_taken=to_weeks(discounts + open_disc, weeks),
        per_bill_open=per_bill,
        meta={
            "cover_days": cover,
            "inventory_open": inv_t,
            "cogs_ratio": cogs_ratio,
            "default_vendor_lag": default_lag,
        },
    )
