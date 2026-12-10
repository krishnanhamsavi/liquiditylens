"""Receipts engine: AR aging, collection curves, new sales forecast and weekly receipts.

Collection curves are discrete time, amount weighted Kaplan Meier estimates of days from invoice
to cash, estimated only from what is known on the cutoff date. Invoices still open at the cutoff
are right censored at their age, so recent invoices inform the early days of the curve without
biasing it toward fast payers. Written off invoices never leave the risk set, so their mass stays
in the never paid tail, which is the bad debt assumption.

Customers with enough paid history get their own curve; the rest share a curve by payment terms.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from liquiditylens.drivers import quarter_drivers

MAX_LAG = 240
AGING_BUCKETS = [(-10_000, 0, "Current"), (1, 30, "1-30"), (31, 60, "31-60"), (61, 90, "61-90"), (91, 10_000, "91+")]


def ts(d) -> pd.Timestamp:
    return pd.Timestamp(d).normalize()


def open_invoices(invoices: pd.DataFrame, as_of) -> pd.DataFrame:
    t = ts(as_of)
    m = (invoices.invoice_date <= t) & ~(invoices.pay_date <= t) & ~(invoices.writeoff_date <= t)
    return invoices[m].copy()


def aging(invoices: pd.DataFrame, as_of) -> pd.DataFrame:
    """Open AR by days past due bucket, amount and share."""
    o = open_invoices(invoices, as_of)
    dpd = (ts(as_of) - o.due_date).dt.days
    out = []
    for lo, hi, name in AGING_BUCKETS:
        amt = o.amount[(dpd >= lo) & (dpd <= hi)].sum()
        out.append({"bucket": name, "amount": float(amt)})
    df = pd.DataFrame(out)
    df["share"] = df.amount / df.amount.sum()
    return df


@dataclass
class Curves:
    """Collection curves: pmf[k, d] is the share of invoice value collected d days after invoice."""

    keys: list[str]
    pmf: np.ndarray
    customer_key: dict[str, str]
    n_obs: dict[str, int] = field(default_factory=dict)

    @property
    def p_never(self) -> np.ndarray:
        return 1 - self.pmf.sum(axis=1)

    def index(self, key: str) -> int:
        return self.keys.index(key)

    def survival(self) -> np.ndarray:
        """S[k, a] = share not yet collected after a days."""
        return 1 - np.cumsum(self.pmf, axis=1)

    def weekly_profile(self, key: str, weeks: int = 20) -> np.ndarray:
        p = self.pmf[self.index(key)]
        return np.array([p[w * 7 + 1 : (w + 1) * 7 + 1].sum() for w in range(weeks)])


def km_pmf(exit_lag: np.ndarray, paid: np.ndarray, weight: np.ndarray, max_lag: int = MAX_LAG) -> np.ndarray:
    """Amount weighted discrete Kaplan Meier pmf over lags 0..max_lag.

    exit_lag is the payment lag for paid invoices and the censoring age otherwise.
    """
    lag = np.clip(exit_lag, 0, max_lag + 1).astype(int)
    exits = np.bincount(lag, weights=weight, minlength=max_lag + 2)
    events = np.bincount(lag[paid], weights=weight[paid], minlength=max_lag + 2)
    at_risk = weight.sum() - np.concatenate([[0.0], np.cumsum(exits)[:-1]])
    with np.errstate(divide="ignore", invalid="ignore"):
        hazard = np.where(at_risk > 0, events / at_risk, 0.0)[: max_lag + 1]
    surv = np.cumprod(1 - hazard)
    prev = np.concatenate([[1.0], surv[:-1]])
    return prev * hazard


def estimate_curves(
    invoices: pd.DataFrame, customers: pd.DataFrame, as_of, lookback_days: int = 365, min_paid: int = 40
) -> Curves:
    t = ts(as_of)
    h = invoices[(invoices.invoice_date <= t) & (invoices.invoice_date > t - pd.Timedelta(days=lookback_days))]
    paid = (h.pay_date <= t).values
    age = (t - h.invoice_date).dt.days.values
    lag = np.where(paid, (h.pay_date - h.invoice_date).dt.days.fillna(0).values, age)
    paid_counts = h[paid].groupby("customer_id").size()
    own = set(paid_counts[paid_counts >= min_paid].index)
    terms = customers.set_index("customer_id").terms_days
    customer_key = {c: (c if c in own else f"TERMS{terms[c]}") for c in customers.customer_id}
    key = h.customer_id.map(customer_key).values
    keys = sorted(set(customer_key.values()))
    pmf = np.zeros((len(keys), MAX_LAG + 1))
    n_obs = {}
    for i, k in enumerate(keys):
        m = key == k
        if m.sum() == 0:
            # A terms group with no history borrows the pooled curve.
            m = np.ones(len(key), dtype=bool)
        pmf[i] = km_pmf(lag[m], paid[m], h.amount.values[m])
        n_obs[k] = int(m.sum())
    return Curves(keys, pmf, customer_key, n_obs)


def _shift_array(customer_ids: pd.Series, shift_days: dict[str, int] | None) -> np.ndarray:
    if not shift_days:
        return np.zeros(len(customer_ids), dtype=int)
    return customer_ids.map(shift_days).fillna(0).astype(int).values


def open_ar_daily(
    open_inv: pd.DataFrame,
    curves: Curves,
    as_of,
    horizon_days: int,
    shift_days: dict[str, int] | None = None,
    accelerate_days: int = 0,
) -> np.ndarray:
    """Expected receipts per open invoice per future day (rows = invoices, cols = day 1..H).

    Each invoice uses its curve conditional on not being paid by its current age. A positive
    shift delays every remaining receipt by that many days; accelerate_days pulls receipts forward
    (never before day 1).
    """
    t = ts(as_of)
    k = open_inv.customer_id.map(curves.customer_key).map({key: i for i, key in enumerate(curves.keys)}).values
    age = (t - open_inv.invoice_date).dt.days.values
    padded = np.concatenate([curves.pmf, np.zeros((len(curves.keys), horizon_days + 400))], axis=1)
    surv = 1 - np.cumsum(curves.pmf, axis=1)
    s_age = np.where(age <= MAX_LAG, surv[k, np.minimum(age, MAX_LAG)], 0.0)
    shift = _shift_array(open_inv.customer_id, shift_days) - accelerate_days
    days = np.arange(1, horizon_days + 1)
    lag = age[:, None] + days[None, :] - shift[:, None]
    valid = lag > age[:, None]
    lag = np.clip(lag, 0, padded.shape[1] - 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        cond = np.where(s_age[:, None] > 1e-9, padded[k[:, None], lag] / s_age[:, None], 0.0)
    cond = np.where(valid, cond, 0.0)
    if accelerate_days > 0:
        # Receipts pulled forward from before day 1 land on day 1.
        early = np.zeros(len(age))
        for j in range(1, accelerate_days + 1):
            lj = age + j
            early += np.where(
                (lj <= MAX_LAG) & (s_age > 1e-9), curves.pmf[k, np.minimum(lj, MAX_LAG)] / np.maximum(s_age, 1e-9), 0
            )
        cond[:, 0] += early
    return cond * open_inv.amount.values[:, None]


def forecast_sales_daily(
    as_of, horizon_days: int, actual_invoices: pd.DataFrame | None = None, sales_factor: float = 1.0
) -> pd.Series:
    """Daily sales for day 1..H from the seasonal quarterly projection.

    When the cutoff falls inside a projected quarter, the remaining days are rescaled by the
    quarter to date run rate (actual / projected), the usual rolling forecast update.
    """
    t = ts(as_of)
    end = t + pd.Timedelta(days=horizon_days)
    q = quarter_drivers(end.date())
    days = pd.date_range(t + pd.Timedelta(days=1), end, freq="D")
    out = pd.Series(0.0, index=days)
    run_rate = 1.0
    for row in q.itertuples():
        qs, qe = ts(row.start), ts(row.end)
        bd = pd.bdate_range(qs, qe)
        per_day = row.revenue / len(bd)
        if row.source == "projected" and actual_invoices is not None and qs <= t < qe:
            qtd_days = bd[bd <= t]
            if len(qtd_days) >= 5:
                actual = actual_invoices.amount[
                    (actual_invoices.invoice_date >= qs) & (actual_invoices.invoice_date <= t)
                ].sum()
                run_rate = actual / (per_day * len(qtd_days))
        mask = (days >= qs) & (days <= qe) & (days.day_of_week < 5)
        out[mask] = per_day * (run_rate if row.source == "projected" else 1.0)
    return out * sales_factor


def sales_mix(invoices: pd.DataFrame, as_of, days: int = 91) -> pd.Series:
    t = ts(as_of)
    recent = invoices[(invoices.invoice_date <= t) & (invoices.invoice_date > t - pd.Timedelta(days=days))]
    s = recent.groupby("customer_id").amount.sum()
    return s / s.sum()


def new_sales_daily(
    sales: pd.Series, mix: pd.Series, curves: Curves, shift_days: dict[str, int] | None = None, accelerate_days: int = 0
) -> tuple[np.ndarray, pd.DataFrame]:
    """Expected receipts per day from forecast sales, by curve key, and the key level sales."""
    h = len(sales)
    key_mix = mix.groupby(mix.index.map(curves.customer_key)).sum()
    shifts = shift_days or {}
    rows, receipts = [], np.zeros(h)
    # Customers with a scenario shift are convolved on their own so the shift applies to them only.
    shifted = [c for c in mix.index if shifts.get(c, 0) != 0]
    groups: list[tuple[str, float, int]] = []
    for c in shifted:
        groups.append((curves.customer_key[c], float(mix[c]), shifts[c]))
        key_mix[curves.customer_key[c]] -= float(mix[c])
    groups += [(k, float(v), 0) for k, v in key_mix.items() if v > 0]
    for key, share, shift in groups:
        pmf = shift_pmf(curves.pmf[curves.index(key)], shift - accelerate_days)
        s = sales.values * share
        receipts += np.convolve(s, pmf)[:h]
        rows.append({"key": key, "share": share, "sales": s.sum(), "p_never": float(1 - pmf.sum())})
    return receipts, pd.DataFrame(rows)


def shift_pmf(pmf: np.ndarray, offset: int) -> np.ndarray:
    """Delay a lag pmf by `offset` days, or pull it forward when negative (mass that would land
    before the invoice date lands on the invoice date). Total mass is unchanged."""
    if offset == 0:
        return pmf
    if offset > 0:
        return np.concatenate([np.zeros(offset), pmf])
    k = -offset
    out = pmf[k:].copy()
    out[0] += pmf[:k].sum()
    return out


def to_weeks(daily: np.ndarray, weeks: int) -> np.ndarray:
    d = np.asarray(daily)
    if d.ndim == 1:
        return d[: weeks * 7].reshape(weeks, 7).sum(axis=1)
    return d[:, : weeks * 7].reshape(d.shape[0], weeks, 7).sum(axis=2)


@dataclass
class ReceiptsForecast:
    as_of: dt.date
    weeks: int
    open_ar: np.ndarray
    new_sales: np.ndarray
    sales: np.ndarray
    bad_debt: np.ndarray
    per_invoice: pd.DataFrame
    curves: Curves

    @property
    def total(self) -> np.ndarray:
        return self.open_ar + self.new_sales


def forecast_receipts(
    invoices: pd.DataFrame,
    customers: pd.DataFrame,
    as_of,
    weeks: int = 13,
    sales_factor: float = 1.0,
    shift_days: dict[str, int] | None = None,
    accelerate_days: int = 0,
    curves: Curves | None = None,
) -> ReceiptsForecast:
    t = ts(as_of)
    h = weeks * 7
    known = invoices[invoices.invoice_date <= t]
    curves = curves or estimate_curves(known, customers, t)
    o = open_invoices(known, t)
    daily_open = open_ar_daily(o, curves, t, h, shift_days, accelerate_days)
    sales = forecast_sales_daily(t, h, known, sales_factor)
    mix = sales_mix(known, t)
    daily_new, key_rows = new_sales_daily(sales, mix, curves, shift_days, accelerate_days)
    weighted_never = float((key_rows.share * key_rows.p_never).sum() / key_rows.share.sum()) if len(key_rows) else 0.0
    per_invoice = pd.DataFrame(
        to_weeks(daily_open, weeks), index=o.invoice_id.values, columns=[f"w{i}" for i in range(1, weeks + 1)]
    )
    per_invoice.insert(0, "customer_id", o.customer_id.values)
    sales_w = to_weeks(sales.values, weeks)
    return ReceiptsForecast(
        as_of=t.date(),
        weeks=weeks,
        open_ar=to_weeks(daily_open.sum(axis=0), weeks),
        new_sales=to_weeks(daily_new, weeks),
        sales=sales_w,
        bad_debt=sales_w * weighted_never,
        per_invoice=per_invoice,
        curves=curves,
    )
