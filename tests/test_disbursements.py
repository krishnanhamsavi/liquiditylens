import pandas as pd
import pytest

from liquiditylens.disbursements import PaymentPolicy, _bill_payment_days, forecast_disbursements

T = pd.Timestamp("2026-09-30")


def bills(**kw):
    b = pd.DataFrame(
        {
            "vendor_id": ["V1", "V2"],
            "amount": [1000.0, 1000.0],
            "bill_date": [T - pd.Timedelta(days=5)] * 2,
            "net_days": [30, 60],
            "discount_rate": [0.02, 0.0],
            "discount_days": [10, 0],
        }
    )
    for k, v in kw.items():
        b[k] = v
    return b


def test_discount_bill_paid_on_day_ten_at_98_percent():
    off, cash = _bill_payment_days(bills(), pd.Series({"V1": 0.0, "V2": 0.0}), 0.0, T, PaymentPolicy(), new=False)
    assert off[0] == 5 and cash[0] == pytest.approx(980.0)
    assert off[1] == 55 and cash[1] == pytest.approx(1000.0)


def test_skipping_discount_pays_full_on_net_terms():
    off, cash = _bill_payment_days(
        bills(), pd.Series({"V1": 0.0, "V2": 0.0}), 0.0, T, PaymentPolicy(take_discounts=False), new=False
    )
    assert off[0] == 25 and cash[0] == pytest.approx(1000.0)


def test_stretch_and_vendor_lag():
    off, _ = _bill_payment_days(bills(), pd.Series({"V2": 4.0}), 0.0, T, PaymentPolicy(stretch_days=10), new=False)
    assert off[1] == 55 + 4 + 10


def test_tightening_applies_to_new_bills_only():
    pol = PaymentPolicy(terms_tightening_days=10)
    old, _ = _bill_payment_days(bills(), pd.Series(dtype=float), 0.0, T, pol, new=False)
    new, _ = _bill_payment_days(bills(), pd.Series(dtype=float), 0.0, T, pol, new=True)
    assert old[1] - new[1] == 10


def test_past_due_bill_paid_in_next_days():
    b = bills(bill_date=[T - pd.Timedelta(days=200)] * 2)
    off, _ = _bill_payment_days(b, pd.Series(dtype=float), 0.0, T, PaymentPolicy(), new=False)
    assert (off == 3).all()


def test_engine_on_ledger(ledger):
    d = forecast_disbursements(ledger.bills, ledger.vendors, ledger.inventory, ledger.invoices, ledger.other, T, 13)
    assert (d.lines["payroll"] > 0).sum() in (6, 7)
    assert d.lines["taxes"].sum() > 0  # December 15 estimated tax
    skip = forecast_disbursements(
        ledger.bills,
        ledger.vendors,
        ledger.inventory,
        ledger.invoices,
        ledger.other,
        T,
        13,
        PaymentPolicy(take_discounts=False),
    )
    assert skip.discounts_taken.sum() == pytest.approx(0.0)
    assert skip.lines["ap_merchandise"].sum() < d.lines["ap_merchandise"].sum()
