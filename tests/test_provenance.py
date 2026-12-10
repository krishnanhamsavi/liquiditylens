import datetime as dt

from liquiditylens.provenance import check, extract

FACTS = {
    "low_m": 67.7,
    "week": 12,
    "lev": 3.09,
    "as_of": "2026-09-30",
    "growth_pct": 15,
    "definition": "revenue down 15%, terms tightened by 10 days",
    "nested": {"items": [{"gain_m": 80.6}]},
    "day": dt.date(2026, 10, 28),
}


def test_matching_numbers_pass_in_several_formats():
    text = "Liquidity is $67.7M ($67.7 million) in week 12, leverage 3.09x, gain $80.6M, revenue down 15%, 10 days."
    assert check(text, FACTS) == []


def test_rounding_is_allowed_only_to_the_written_precision():
    assert check("Liquidity is $68M.", FACTS) == []  # 67.7 rounds to 68
    assert check("Liquidity is $67.9M.", FACTS) == ["$67.9M"]


def test_invented_numbers_fail():
    bad = check("Liquidity is $999.9M in week 40 with leverage 4.1x and a 12% drop.", FACTS)
    assert set(bad) == {"$999.9M", "40", "4.1x", "12%"}


def test_dates_must_exist_in_facts():
    assert check("As of 2026-09-30 and October 28, 2026.", FACTS) == []
    assert check("As of December 2, 2031.", FACTS) == ["December 2, 2031"]


def test_dates_are_not_read_as_numbers():
    found, _ = extract("Week ending 2026-10-28")
    assert [f.kind for f in found] == ["date"]


def test_percent_does_not_match_a_plain_count():
    # 12 is a week number, not a percentage.
    assert check("Revenue fell 12%.", FACTS) == ["12%"]
