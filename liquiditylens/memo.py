"""Lender and CFO liquidity update: Claude drafts the text from computed facts only.

The model never calculates. It receives a facts table built here from the engine outputs, writes
prose, and the provenance guard checks every number it wrote against that table. A draft that
fails is regenerated once with the unmatched numbers named; a second failure, a missing API key,
a refusal or an API error falls back to a deterministic template built from the same facts.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

import pandas as pd

from liquiditylens.config import ASSUME, COMPANY, FACILITY
from liquiditylens.forecast import Forecast
from liquiditylens.provenance import check
from liquiditylens.scenarios import SCENARIO_LABELS

DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM = """You write short liquidity updates for a CFO and the company's lenders.

Rules:
- Use only numbers that appear in the FACTS JSON. Never add, subtract, average or otherwise
  compute a new number. Fields ending in _m are millions of US dollars: write them as $X.XM
  with the same digits. Ratios are written like 2.51x. Dates may be written as in FACTS or as
  "December 23, 2026".
- Do not mention filings, form numbers, fiscal years or any figure that is not in FACTS.
- Plain, specific language. No hype. Never use em dashes or en dashes, and do not join
  clauses with hyphens; use full stops or commas.
- The weekly ledger is SYNTHETIC and calibrated to reported figures; say so in one sentence.
- Output plain text with short headed sections, under the word limit given."""


def _m(x: float) -> float:
    return round(float(x) / 1e6, 1)


def memo_facts(forecasts: dict[str, Forecast], summary: pd.DataFrame, levers: pd.DataFrame, focus: str = "base") -> dict:
    """The only numbers the memo may use, rounded for display."""
    s = summary.set_index("scenario")
    f = forecasts[focus]
    t = f.table
    trough = t.loc[t.total_liquidity.idxmin()]
    down = s.loc["combined_downside"]
    opening_liq = f.inputs.opening_cash + max(
        0.0,
        min(
            FACILITY.revolver_commitment - f.inputs.opening_revolver,
            FACILITY.max_leverage * f.inputs.ttm_ebitda0
            - (f.inputs.opening_revolver + f.inputs.opening_term - min(f.inputs.opening_cash, FACILITY.cash_netting_cap)),
        ),
    )
    facts = {
        "company": f"{COMPANY} (weekly ledger SYNTHETIC, calibrated to reported figures)",
        "as_of": str(f.as_of),
        "horizon_weeks": len(t),
        "scenario": SCENARIO_LABELS[focus],
        "opening_cash_m": _m(f.inputs.opening_cash),
        "opening_revolver_drawn_m": _m(f.inputs.opening_revolver),
        "opening_liquidity_m": _m(opening_liq),
        "revolver_commitment_m": _m(FACILITY.revolver_commitment),
        "liquidity_floor_m": _m(f.inputs.floor),
        "max_leverage_covenant": FACILITY.max_leverage,
        "min_interest_coverage_covenant": FACILITY.min_interest_coverage,
        "week13_liquidity_m": _m(t.total_liquidity.iloc[-1]),
        "week13_cash_m": _m(t.ending_cash.iloc[-1]),
        "week13_revolver_drawn_m": _m(t.revolver_drawn.iloc[-1]),
        "lowest_liquidity_m": _m(trough.total_liquidity),
        "lowest_liquidity_week": int(trough.week),
        "lowest_liquidity_week_end": str(trough.week_end),
        "headroom_to_floor_at_low_m": _m(trough.total_liquidity - trough.floor),
        "peak_leverage": round(float(t.leverage.max()), 2),
        "lowest_interest_coverage": round(float(t.interest_coverage.min()), 1),
        "first_breach_week": s.loc[focus, "first_breach_week"] if pd.notna(s.loc[focus, "first_breach_week"]) else "none",
        "net_operating_cash_flow_13w_m": _m(t.net_operating_cf.sum()),
        "downside": {
            "scenario": SCENARIO_LABELS["combined_downside"],
            "definition": "revenue down 15%, top 3 customers pay 15 days late, suppliers tighten terms by 10 days",
            "lowest_liquidity_m": _m(down.min_liquidity),
            "lowest_liquidity_week": int(down.trough_week),
            "headroom_to_floor_at_low_m": _m(down.min_headroom_to_floor),
            "peak_leverage": round(float(down.max_leverage), 2),
            "first_breach_week": int(down.first_breach_week) if pd.notna(down.first_breach_week) else "none",
            "first_breach_test": down.first_breach_tests or "none",
            "runway_weeks_before_breach": int(down.runway_weeks_26) if down.runway_weeks_26 <= ASSUME.runway_weeks else "more than 26",
        },
        "levers_ranked_under_downside": [
            {
                "rank": int(r["rank"]),
                "lever": r["label"],
                "liquidity_gain_at_low_m": _m(r["trough_gain"]),
                "extra_runway_weeks": int(r["extra_runway_weeks"]),
                "direct_cost_m": _m(r["direct_cost"]),
                "viable": bool(r["viable"]),
                "note": r["note"],
            }
            for _, r in levers.head(4).iterrows()
        ],
    }
    return facts


def _headroom(x: float) -> str:
    return f"${x}M above the floor" if x >= 0 else f"${abs(x)}M below the floor"


def template_memo(facts: dict) -> str:
    d = facts["downside"]
    lv = [x for x in facts["levers_ranked_under_downside"] if x["viable"]][:3]
    breach = (
        f"No covenant test breaches in the {facts['horizon_weeks']} weeks."
        if facts["first_breach_week"] == "none"
        else f"First breach in week {facts['first_breach_week']}."
    )
    lines = [
        f"Liquidity update, {facts['company']}, as of {facts['as_of']}",
        "",
        f"Position. {facts['scenario']} case: total liquidity of ${facts['week13_liquidity_m']}M at week "
        f"{facts['horizon_weeks']}, lowest point ${facts['lowest_liquidity_m']}M in week "
        f"{facts['lowest_liquidity_week']} (week ending {facts['lowest_liquidity_week_end']}). Headroom to the "
        f"${facts['liquidity_floor_m']}M liquidity floor at the low point is ${facts['headroom_to_floor_at_low_m']}M. "
        f"Leverage peaks at {facts['peak_leverage']:.2f}x against a {facts['max_leverage_covenant']:.2f}x maximum. {breach}",
        "",
        f"Downside. Under the {d['scenario']} ({d['definition']}), liquidity falls to ${d['lowest_liquidity_m']}M "
        f"in week {d['lowest_liquidity_week']}, {_headroom(d['headroom_to_floor_at_low_m'])}. First breach: week "
        f"{d['first_breach_week']} ({d['first_breach_test']}).",
        "",
        "Recommended levers, ranked by liquidity gained per dollar of cost and relationship risk:",
    ]
    for x in lv:
        lines.append(
            f"{x['rank']}. {x['lever']}: ${x['liquidity_gain_at_low_m']}M at the low point, "
            f"{x['extra_runway_weeks']} extra weeks of runway, direct cost ${x['direct_cost_m']}M."
        )
    lines += [
        "",
        "The weekly ledger is SYNTHETIC and calibrated to reported figures; balances and covenants are reported.",
    ]
    return "\n".join(lines)


@dataclass
class MemoResult:
    text: str
    source: str  # "claude" or "template"
    attempts: int
    unmatched: list[str]
    model: str | None = None


def _client():
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    import anthropic

    return anthropic.Anthropic()


def _call(client, model: str, facts: dict, words: int, feedback: str | None) -> str | None:
    import anthropic

    user = (
        f"FACTS:\n{json.dumps(facts, indent=1, default=str)}\n\nWrite the one page lender and CFO update in "
        f"under {words} words: liquidity at week 13, lowest point and week, covenant headroom, the downside, "
        "and the recommended levers."
    )
    if feedback:
        user += f"\n\nYour previous draft used numbers that are not in FACTS: {feedback}. Use only FACTS numbers."
    try:
        resp = client.beta.messages.create(
            model=model,
            max_tokens=4000,
            system=SYSTEM,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.APIError:
        return None
    if resp.stop_reason == "refusal":
        return None
    return "\n".join(b.text for b in resp.content if b.type == "text").strip() or None


def draft_memo(facts: dict, words: int = 300, client=None) -> MemoResult:
    client = client if client is not None else _client()
    if client is None:
        return MemoResult(template_memo(facts), "template", 0, [], None)
    model = os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
    feedback = None
    last_bad: list[str] = []
    for attempt in (1, 2):
        text = _call(client, model, facts, words, feedback)
        if text is None:
            break
        bad = check(text, facts)
        if not bad:
            return MemoResult(text, "claude", attempt, [], model)
        last_bad = bad
        feedback = ", ".join(bad)
    return MemoResult(template_memo(facts), "template", 2, last_bad, model)
