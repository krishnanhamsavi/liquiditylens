import pytest

from liquiditylens.config import ASSUME
from liquiditylens.scenarios import LEVERS, run_scenarios, scenarios, size_levers, top_customers


@pytest.fixture(scope="module")
def scen(ledger):
    return run_scenarios(ledger)


@pytest.fixture(scope="module")
def levers(ledger):
    return size_levers(ledger, scenarios(ledger)["combined_downside"])


def test_top_customers_are_the_largest(ledger):
    assert top_customers(ledger) == ("C0001", "C0002", "C0003")


def test_combined_downside_is_the_worst(scen):
    _, s = scen
    s = s.set_index("scenario")
    for k in ("base", "revenue_down_15", "top3_pay_15_days_late", "supplier_terms_minus_10"):
        assert s.loc["combined_downside", "min_liquidity"] <= s.loc[k, "min_liquidity"] + 1
    assert s.loc["base", "first_breach_week"] != s.loc["base", "first_breach_week"]  # NaN: no breach


def test_revenue_shock_lowers_ttm_ebitda(scen):
    out, _ = scen
    assert out["revenue_down_15"].table.ttm_ebitda.iloc[-1] < out["base"].table.ttm_ebitda.iloc[-1]


def test_late_payers_delay_receipts_but_not_sales(scen):
    out, _ = scen
    base, late = out["base"], out["top3_pay_15_days_late"]
    assert late.receipts.sales.sum() == pytest.approx(base.receipts.sales.sum())
    assert late.table.operating_receipts.sum() < base.table.operating_receipts.sum()


def test_every_lever_is_sized_and_scored(levers):
    assert set(levers.lever) == {lv.key for lv in LEVERS}
    assert levers.score.is_monotonic_decreasing


def test_score_rule(levers):
    for r in levers[levers.viable].itertuples():
        assert r.score == pytest.approx(r.trough_gain / (r.direct_cost + r.risk_points * ASSUME.risk_point_cost))


def test_revolver_draw_is_flagged_when_it_breaks_leverage(levers):
    row = levers.set_index("lever").loc["draw_revolver_50"]
    if not row.viable:
        assert "leverage" in row.note and row.score == 0
    else:
        # If it stays within the covenant, drawing cannot add more than the cash it holds back.
        assert row.trough_gain < 50_000_000


def test_stretching_payables_adds_liquidity(levers):
    assert levers.set_index("lever").loc["stretch_payables_10", "trough_gain"] > 0
