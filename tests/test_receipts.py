import numpy as np
import pandas as pd
import pytest

from liquiditylens.receipts import (
    MAX_LAG,
    Curves,
    aging,
    km_pmf,
    new_sales_daily,
    open_ar_daily,
    open_invoices,
    shift_pmf,
    to_weeks,
)


def test_km_without_censoring_is_empirical_share():
    pmf = km_pmf(np.array([1, 1, 2]), np.array([True, True, True]), np.ones(3))
    assert pmf[1] == pytest.approx(2 / 3)
    assert pmf[2] == pytest.approx(1 / 3)
    assert pmf.sum() == pytest.approx(1)


def test_km_handles_right_censoring():
    # One invoice paid at day 5; one still open at age 3. A naive share would say 50% pays at day 5;
    # Kaplan Meier removes the open invoice from the risk set after day 3, so day 5 gets 100%.
    pmf = km_pmf(np.array([5, 3]), np.array([True, False]), np.ones(2))
    assert pmf[5] == pytest.approx(1.0)


def test_km_amount_weighted_and_never_paid_tail():
    # $300 paid at day 2; $100 never paid and observed for 239 days.
    pmf = km_pmf(np.array([2, 239]), np.array([True, False]), np.array([300.0, 100.0]))
    assert pmf[2] == pytest.approx(0.75)
    assert 1 - pmf.sum() == pytest.approx(0.25)


def test_shift_pmf_preserves_mass():
    p = np.array([0.1, 0.2, 0.3, 0.4])
    assert shift_pmf(p, 2).sum() == pytest.approx(1.0)
    assert shift_pmf(p, 2)[2] == pytest.approx(0.1)
    back = shift_pmf(p, -2)
    assert back[0] == pytest.approx(0.6)
    assert back.sum() == pytest.approx(1.0)


def _curve(points: dict[int, float]) -> Curves:
    pmf = np.zeros((1, MAX_LAG + 1))
    for d, v in points.items():
        pmf[0, d] = v
    return Curves(["K"], pmf, {"C1": "K"})


def test_open_invoice_uses_conditional_curve():
    # Half pays at day 10, half at day 20. An invoice aged 15 days has passed day 10 unpaid, so all
    # of it is expected at day 20, five days after the cutoff.
    curves = _curve({10: 0.5, 20: 0.5})
    as_of = pd.Timestamp("2026-09-30")
    inv = pd.DataFrame({"customer_id": ["C1"], "invoice_date": [as_of - pd.Timedelta(days=15)], "amount": [100.0]})
    daily = open_ar_daily(inv, curves, as_of, 14)
    assert daily[0, 4] == pytest.approx(100.0)
    assert daily.sum() == pytest.approx(100.0)


def test_open_invoice_delay_shift():
    curves = _curve({10: 0.5, 20: 0.5})
    as_of = pd.Timestamp("2026-09-30")
    inv = pd.DataFrame({"customer_id": ["C1"], "invoice_date": [as_of - pd.Timedelta(days=15)], "amount": [100.0]})
    daily = open_ar_daily(inv, curves, as_of, 21, shift_days={"C1": 15})
    assert daily[0, 19] == pytest.approx(100.0)


def test_new_sales_convolution():
    curves = _curve({7: 1.0})
    sales = pd.Series([100.0] + [0.0] * 13, index=pd.date_range("2026-10-01", periods=14))
    rec, _rows = new_sales_daily(sales, pd.Series({"C1": 1.0}), curves)
    assert rec[7] == pytest.approx(100.0)
    assert to_weeks(rec, 2).tolist() == pytest.approx([0.0, 100.0])


def test_aging_buckets_sum_to_open_ar(ledger):
    a = aging(ledger.invoices, "2026-09-30")
    assert a.amount.sum() == pytest.approx(open_invoices(ledger.invoices, "2026-09-30").amount.sum())
    assert a.share.sum() == pytest.approx(1.0)
