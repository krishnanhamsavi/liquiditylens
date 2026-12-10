import datetime as dt

import numpy as np
import pytest

from liquiditylens.config import Facility
from liquiditylens.forecast import CashInputs, first_breach, liquidity_floor, month_end_flags, run_13wcf

M = 1_000_000.0


def toy(weeks=3, receipts=100.0, ap=100.0, **kw) -> CashInputs:
    z = np.zeros(weeks)
    base = dict(
        week_end=[dt.date(2026, 10, 7) + dt.timedelta(days=7 * i) for i in range(weeks)],
        receipts_open_ar=np.full(weeks, receipts * M),
        receipts_new_sales=z.copy(),
        ap_merchandise=np.full(weeks, ap * M),
        payroll=z.copy(),
        rent=z.copy(),
        other_opex=z.copy(),
        capex=z.copy(),
        taxes=z.copy(),
        principal=z.copy(),
        month_end=np.zeros(weeks, dtype=bool),
        ebitda_fc=z.copy(),
        ebitda_py=z.copy(),
        interest_py=z.copy(),
        opening_cash=30 * M,
        opening_revolver=100 * M,
        opening_term=0.0,
        ttm_ebitda0=100 * M,
        ttm_interest0=5 * M,
        floor=50 * M,
        min_cash_target=30 * M,
        facility=Facility(revolver_rate=0.0, term_rate=0.0),
    )
    base.update(kw)
    return CashInputs(**base)


def test_draw_covers_shortfall_to_minimum_cash():
    t = run_13wcf(toy(ap=120.0))
    # 20M burn each week is drawn so cash stays at the 30M target.
    assert t.revolver_draw.tolist() == pytest.approx([20 * M] * 3)
    assert t.ending_cash.tolist() == pytest.approx([30 * M] * 3)
    assert t.revolver_drawn.iloc[-1] == pytest.approx(160 * M)


def test_sweep_repays_excess_cash():
    t = run_13wcf(toy(receipts=110.0))
    assert t.revolver_repay.iloc[0] == pytest.approx(10 * M)
    assert t.ending_cash.iloc[0] == pytest.approx(30 * M)


def test_availability_is_capped_by_leverage():
    # Net debt = 100 drawn - 30 cash = 70; 3.5 x 100 EBITDA = 350; leverage room 280 exceeds the
    # 300 undrawn commitment only if the commitment is larger, so commitment binds at 300 here.
    t = run_13wcf(toy())
    assert t.availability.iloc[0] == pytest.approx(min(400 * M - 100 * M, 3.5 * 100 * M - 70 * M))
    # With EBITDA of 40, leverage room = 140 - 70 = 70.
    t2 = run_13wcf(toy(ttm_ebitda0=40 * M))
    assert t2.availability.iloc[0] == pytest.approx(70 * M)
    assert t2.total_liquidity.iloc[0] == pytest.approx(100 * M)


def test_draw_limited_by_availability_and_breach_flagged():
    # Pre financing cash is -70, so no cash is netted: net debt 100, leverage room 3.5 x 40 - 100
    # = 40. Drawing 40 leaves cash at -30 and leverage exactly at 3.5x.
    t = run_13wcf(toy(ap=200.0, ttm_ebitda0=40 * M))
    assert t.revolver_draw.iloc[0] == pytest.approx(40 * M)
    assert t.ending_cash.iloc[0] == pytest.approx(-30 * M)
    assert t.leverage.iloc[0] == pytest.approx(3.5)
    b = first_breach(t)
    assert b["week"] == 1 and "liquidity floor" in b["tests"]


def test_ttm_rolls_and_leverage_breach():
    x = toy(ebitda_fc=np.full(3, 5 * M), ebitda_py=np.full(3, 15 * M), ttm_ebitda0=30 * M)
    t = run_13wcf(x)
    assert t.ttm_ebitda.tolist() == pytest.approx([20 * M, 10 * M, 0.0])
    # Net debt 70 / TTM EBITDA 20 = 3.5 is compliant (the test is "less than or equal to");
    # week 2 at 7.0x breaches.
    assert t.leverage.iloc[0] == pytest.approx(3.5)
    assert not t.breach_leverage.iloc[0]
    assert t.breach_leverage.iloc[1]


def test_interest_accrues_and_pays_at_month_end():
    f = Facility(revolver_rate=0.0365, term_rate=0.0)
    x = toy(facility=f, receipts=100.0, ap=100.0, month_end=np.array([False, True, False]))
    t = run_13wcf(x)
    weekly = 100 * M * 0.0365 * 7 / 365
    assert t.interest_paid.tolist() == pytest.approx([0.0, 2 * weekly, 0.0], rel=1e-3)


def test_month_end_flags():
    flags = month_end_flags("2026-09-30", 5)
    # Week 5 covers Oct 29 to Nov 4 and contains Oct 31.
    assert flags.tolist() == [False, False, False, False, True]


def test_floor_rounds_up_to_five_million():
    assert liquidity_floor(np.array([66 * M, 68 * M])) == 70 * M
