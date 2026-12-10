from types import SimpleNamespace

import pytest

from liquiditylens.memo import draft_memo, memo_facts, template_memo
from liquiditylens.provenance import check
from liquiditylens.scenarios import run_scenarios, scenarios, size_levers


@pytest.fixture(scope="module")
def facts(ledger):
    out, summary = run_scenarios(ledger)
    levers = size_levers(ledger, scenarios(ledger)["combined_downside"])
    return memo_facts(out, summary, levers)


def test_template_passes_the_guard(facts):
    text = template_memo(facts)
    assert check(text, facts) == []
    assert "SYNTHETIC" in text
    assert "—" not in text and "–" not in text


def _fake_client(*texts):
    calls = []

    def create(**kw):
        calls.append(kw)
        t = texts[min(len(calls) - 1, len(texts) - 1)]
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=t)])

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))), calls


def test_good_draft_is_kept(facts):
    good = f"Liquidity ends at ${facts['week13_liquidity_m']}M in week {facts['horizon_weeks']}."
    client, calls = _fake_client(good)
    r = draft_memo(facts, client=client)
    assert r.source == "claude" and r.attempts == 1 and r.text == good and len(calls) == 1


def test_bad_draft_is_regenerated_then_falls_back(facts):
    client, calls = _fake_client("Liquidity is $123456.7M.", "Still $98765.4M.")
    r = draft_memo(facts, client=client)
    assert r.source == "template" and len(calls) == 2
    assert "$123456.7M" in calls[1]["messages"][0]["content"]  # feedback names the bad number
    assert check(r.text, facts) == []


def test_second_attempt_can_recover(facts):
    good = f"Lowest liquidity ${facts['lowest_liquidity_m']}M in week {facts['lowest_liquidity_week']}."
    client, _ = _fake_client("Liquidity is $123456.7M.", good)
    r = draft_memo(facts, client=client)
    assert r.source == "claude" and r.attempts == 2


def test_no_key_uses_template(facts, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    r = draft_memo(facts)
    assert r.source == "template" and r.attempts == 0
