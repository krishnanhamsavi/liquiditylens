import pandas as pd
import pytest

from liquiditylens.rolling import actual_lines, run_rolling


@pytest.fixture(scope="module")
def rolled(ledger):
    return run_rolling(ledger, n_rolls=4)


def test_each_roll_opens_from_last_actual_week(rolled):
    for r in range(1, 4):
        prev = rolled.actuals.iloc[r - 1]
        nxt = rolled.rolls[r].inputs
        assert nxt.opening_cash == pytest.approx(prev.ending_cash)
        assert nxt.opening_revolver == pytest.approx(prev.revolver_drawn)
        assert nxt.ttm_ebitda0 == pytest.approx(prev.ttm_ebitda)


def test_timing_plus_permanent_equals_variance(rolled):
    v = rolled.variance[rolled.variance.line != "sales_invoiced_memo"]
    assert (v.timing + v.permanent - v.cash_effect).abs().max() < 1.0


def test_actual_lines_match_ledger(ledger):
    t = pd.Timestamp("2026-09-30")
    a = actual_lines(ledger, t)
    inv = ledger.invoices
    paid = (inv.pay_date > t) & (inv.pay_date <= t + pd.Timedelta(days=7))
    assert a["receipts_open_ar"] + a["receipts_new_sales"] == pytest.approx(inv.amount[paid].sum())


def test_planted_late_customer_is_found_as_timing(rolled, ledger):
    """The SYNTHETIC truth has customer rank 2 paying October invoices 9 days late. The variance
    report should name it as a timing slip in at least one roll."""
    late = ledger.params["late_customer_id"]
    assert any(late in reason for roll in rolled.reasons for reason in roll)


def test_week_one_receipts_accuracy(rolled):
    assert rolled.accuracy.receipts_err_pct.abs().max() < 0.10
