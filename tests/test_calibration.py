"""The SYNTHETIC ledger must reproduce ScanSource's reported FY2026 figures within 2%."""

import pandas as pd
import pytest

from liquiditylens.ledger import ar_balance, calibration_report

TOLERANCE = 0.02


def test_annual_totals_and_ratios_within_two_percent(ledger):
    report = calibration_report(ledger)
    for name, row in report["fy2026"].items():
        assert abs(row["gap_pct"]) <= TOLERANCE, f"{name} off by {row['gap_pct']:.2%}"


@pytest.mark.parametrize("name", ["revenue", "cogs", "dso", "dio", "dpo"])
def test_each_required_metric_present(ledger, name):
    assert name in calibration_report(ledger)["fy2026"]


def test_ledger_is_labelled_synthetic(ledger):
    assert ledger.customers.customer_name.str.contains("SYNTHETIC").all()
    assert ledger.vendors.vendor_name.str.contains("SYNTHETIC").all()


def test_writeoffs_leave_ar(ledger):
    inv = ledger.invoices
    w = inv[inv.written_off].iloc[0]
    after = w.writeoff_date + pd.Timedelta(days=1)
    before = ar_balance(inv[inv.invoice_id == w.invoice_id], w.writeoff_date - pd.Timedelta(days=1))
    assert before == pytest.approx(w.amount)
    assert ar_balance(inv[inv.invoice_id == w.invoice_id], after) == 0


def test_generation_is_deterministic(ledger):
    from liquiditylens.ledger import generate

    again = generate()
    assert again.invoices.amount.sum() == pytest.approx(ledger.invoices.amount.sum())
    assert (again.invoices.pay_date.fillna(pd.Timestamp(0)) == ledger.invoices.pay_date.fillna(pd.Timestamp(0))).all()
