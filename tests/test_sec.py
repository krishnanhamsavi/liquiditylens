import datetime as dt

import pytest

from liquiditylens.sec import _quarters_from_periods, load_facts, wc_ratios

D = dt.date


def test_wc_ratios_hand_computed():
    r = wc_ratios(ar=100.0, inventory=50.0, ap=80.0, revenue=730.0, cogs=365.0)
    assert r.dso == pytest.approx(50.0)
    assert r.dio == pytest.approx(50.0)
    assert r.dpo == pytest.approx(80.0)
    assert r.ccc == pytest.approx(20.0)


def test_wc_ratios_rejects_nonpositive():
    with pytest.raises(ValueError):
        wc_ratios(1, 1, 1, 0, 1)


def test_quarters_from_ytd_totals():
    # Fiscal year from July: Q1 discrete, Q2 only as 6M YTD, Q3 as 9M YTD, Q4 only as the full year.
    periods = {
        (D(2025, 7, 1), D(2025, 9, 30)): 10.0,
        (D(2025, 7, 1), D(2025, 12, 31)): 25.0,
        (D(2025, 7, 1), D(2026, 3, 31)): 45.0,
        (D(2025, 7, 1), D(2026, 6, 30)): 70.0,
        (D(2026, 7, 1), D(2026, 9, 30)): 12.0,
    }
    q = _quarters_from_periods(periods)
    assert list(q.value) == [10.0, 15.0, 20.0, 25.0, 12.0]
    assert q.end.iloc[-2] == D(2026, 6, 30)


def test_committed_facts_match_reported_ratios():
    f = load_facts()
    b = f["balances"]["2026-06-30"]
    r = wc_ratios(b["ar"], b["inventory"], b["ap"], f["fy2026"]["revenue"], f["fy2026"]["cogs"])
    assert r.dso == pytest.approx(f["ratios_fy2026"]["dso"])
    # Quarterly revenue for FY2026 sums to the 10-K annual figure.
    fy = [q["value"] for q in f["quarters"]["revenue"] if "2025-07-01" <= q["start"] and q["end"] <= "2026-06-30"]
    assert len(fy) == 4
    assert sum(fy) == pytest.approx(f["fy2026"]["revenue"])
