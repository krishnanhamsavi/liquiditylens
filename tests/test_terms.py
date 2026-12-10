import pytest

from liquiditylens.terms import Terms, discount_eligible, parse_terms


def test_parse_net():
    assert parse_terms("NET60") == Terms(60)


def test_parse_discount():
    t = parse_terms("2/10 NET30")
    assert t == Terms(30, 0.02, 10)
    assert t.has_discount


def test_discount_window():
    t = parse_terms("2/10 NET30")
    assert discount_eligible(t, 10)
    assert not discount_eligible(t, 11)
    assert not discount_eligible(parse_terms("NET30"), 1)


def test_annualized_cost_of_skipping_discount():
    # 2/10 net 30: 0.02/0.98 x 365/20 = 37.24%
    assert parse_terms("2/10 NET30").annualized_discount_cost() == pytest.approx(0.3724, abs=1e-4)


def test_bad_terms():
    with pytest.raises(ValueError):
        parse_terms("COD")
