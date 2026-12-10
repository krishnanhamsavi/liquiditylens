"""Quarterly drivers: reported quarters from the facts file plus a seasonal projection.

ScanSource's fiscal year starts July 1, so fiscal quarter 1 ends September 30. The seasonal
projection chains the average quarter over prior quarter revenue ratio for each fiscal quarter,
computed from every reported pair in the facts file.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from liquiditylens.sec import load_facts


def fiscal_quarter(end: dt.date) -> int:
    """Fiscal quarter number (1 to 4) for a quarter ending on `end`, fiscal year starting July."""
    return {9: 1, 12: 2, 3: 3, 6: 4}[end.month]


def _next_quarter(end: dt.date) -> tuple[dt.date, dt.date]:
    start = end + dt.timedelta(days=1)
    m, y = start.month + 3, start.year
    if m > 12:
        m, y = m - 12, y + 1
    return start, dt.date(y, m, 1) - dt.timedelta(days=1)


def reported_quarters(facts: dict | None = None) -> pd.DataFrame:
    facts = facts or load_facts()
    frames = []
    for name in ("revenue", "cogs", "sga", "capex", "operating_income", "da", "interest_expense"):
        q = pd.DataFrame(facts["quarters"][name])
        q["start"] = pd.to_datetime(q["start"]).dt.date
        q["end"] = pd.to_datetime(q["end"]).dt.date
        frames.append(q.set_index(["start", "end"])["value"].rename(name))
    df = pd.concat(frames, axis=1).dropna(subset=["revenue", "cogs"]).reset_index()
    df["fq"] = df["end"].map(fiscal_quarter)
    df["ebitda"] = df["operating_income"] + df["da"]
    df["source"] = "reported"
    return df.sort_values("end").reset_index(drop=True)


def seasonal_ratios(q: pd.DataFrame) -> dict[int, float]:
    """Average revenue ratio of each fiscal quarter to the quarter before it."""
    q = q.sort_values("end").reset_index(drop=True)
    ratios: dict[int, list[float]] = {1: [], 2: [], 3: [], 4: []}
    for i in range(1, len(q)):
        ratios[int(q.fq[i])].append(q.revenue[i] / q.revenue[i - 1])
    return {k: sum(v) / len(v) for k, v in ratios.items() if v}


def quarter_drivers(through: dt.date, sales_surprise: float = 0.0, facts: dict | None = None) -> pd.DataFrame:
    """Reported quarters, then projected quarters up to `through`.

    Projected revenue = prior quarter revenue x seasonal ratio x (1 + sales_surprise). COGS ratio,
    SG&A and capex hold at the last reported quarter, EBITDA follows from gross profit less SG&A.
    """
    q = reported_quarters(facts)
    ratios = seasonal_ratios(q)
    last = q.iloc[-1]
    rows = []
    prev_rev, end = float(last.revenue), last.end
    base_prev_rev = prev_rev
    cogs_ratio = float(last.cogs / last.revenue)
    while end < through:
        start, end = _next_quarter(end)
        fq = fiscal_quarter(end)
        base_rev = base_prev_rev * ratios[fq]
        rev = base_rev * (1 + sales_surprise)
        cogs = rev * cogs_ratio
        rows.append(
            dict(
                start=start,
                end=end,
                revenue=rev,
                cogs=cogs,
                sga=float(last.sga),
                capex=float(last.capex),
                fq=fq,
                ebitda=rev - cogs - float(last.sga),
                source="projected",
            )
        )
        base_prev_rev, prev_rev = base_rev, rev
    return pd.concat([q, pd.DataFrame(rows)], ignore_index=True) if rows else q
