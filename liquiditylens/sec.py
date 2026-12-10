"""Pull calibration facts from SEC EDGAR XBRL companyfacts and compute working capital ratios.

The companyfacts API (data.sec.gov) is called with the User-Agent in env var SEC_USER_AGENT.
The raw JSON is cached in data/raw (gitignored); the extracted facts are committed to
data/calibration/scsc_facts.json so the pipeline runs offline from a clean clone.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass

import pandas as pd

from liquiditylens.config import AS_OF, CALIBRATION, CIK, COMPANY, RAW

COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FACTS_FILE = CALIBRATION / "scsc_facts.json"

FLOW_TAGS = {
    "revenue": "RevenueFromContractWithCustomerExcludingAssessedTax",
    "cogs": "CostOfGoodsAndServicesSold",
    "sga": "SellingGeneralAndAdministrativeExpense",
    "operating_income": "OperatingIncomeLoss",
    "da": "DepreciationDepletionAndAmortization",
    "interest_expense": "InterestExpenseNonoperating",
    "capex": "PaymentsToAcquireProductiveAssets",
    "lease_payments": "OperatingLeasePayments",
    "bad_debt": "ProvisionForDoubtfulAccounts",
    "interest_paid": "InterestPaidNet",
    "taxes_paid": "IncomeTaxesPaidNet",
}
INSTANT_TAGS = {
    "ar": "AccountsReceivableNetCurrent",
    "inventory": "InventoryNet",
    "ap": "AccountsPayableCurrent",
    "cash": "CashAndCashEquivalentsAtCarryingValue",
    "revolver_drawn": "LongTermLineOfCredit",
    "debt_current": "LongTermDebtCurrent",
    "debt_noncurrent": "LongTermDebtNoncurrent",
}
FY_END = dt.date(2026, 6, 30)
FY_START = dt.date(2025, 7, 1)


def fetch_companyfacts(refresh: bool = False) -> dict:
    """Return the companyfacts JSON, downloading it when missing or when refresh is set."""
    path = RAW / f"companyfacts_{CIK}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    import requests
    import truststore

    truststore.inject_into_ssl()
    agent = os.environ.get("SEC_USER_AGENT")
    if not agent:
        from dotenv import dotenv_values

        agent = dotenv_values(".env").get("SEC_USER_AGENT")
    if not agent:
        raise RuntimeError("Set SEC_USER_AGENT in .env (see .env.example).")
    r = requests.get(COMPANYFACTS_URL.format(cik=CIK), headers={"User-Agent": agent}, timeout=120)
    r.raise_for_status()
    RAW.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    return r.json()


def _units(facts: dict, tag: str) -> list[dict]:
    node = facts["facts"]["us-gaap"][tag]["units"]
    return node.get("USD") or next(iter(node.values()))


def _d(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def quarterly_series(facts: dict, tag: str) -> pd.DataFrame:
    """Fiscal quarter values for a flow tag, deriving each Q4 as fiscal year minus Q1 to Q3.

    Duplicate facts for the same period keep the most recently filed value.
    """
    latest: dict[tuple[dt.date, dt.date], tuple[str, float]] = {}
    for x in _units(facts, tag):
        if "start" not in x:
            continue
        key = (_d(x["start"]), _d(x["end"]))
        if key not in latest or x.get("filed", "") >= latest[key][0]:
            latest[key] = (x.get("filed", ""), float(x["val"]))
    return _quarters_from_periods({k: v[1] for k, v in latest.items()})


def _quarters_from_periods(periods: dict[tuple[dt.date, dt.date], float]) -> pd.DataFrame:
    """Turn a mix of discrete quarters and year to date totals into discrete quarters.

    Periods sharing a start date that runs past one quarter are year to date totals from a fiscal
    year start: each quarter is the difference between consecutive cumulative totals. Discrete
    quarters that do not fall inside such a year are kept as reported.
    """
    quarters: dict[tuple[dt.date, dt.date], float] = {}
    starts = {s for (s, e) in periods if (e - s).days >= 170}
    for s in starts:
        cumulative = sorted((e, v) for (st, e), v in periods.items() if st == s)
        prev_end, prev_val = s - dt.timedelta(days=1), 0.0
        for e, v in cumulative:
            span = (e - prev_end).days
            if 80 <= span <= 100:
                quarters[(prev_end + dt.timedelta(days=1), e)] = v - prev_val
            prev_end, prev_val = e, v
    covered = set(quarters)
    for (s, e), v in periods.items():
        if 80 <= (e - s).days <= 100 and not any(qs <= s and e <= qe for qs, qe in covered):
            quarters[(s, e)] = v
    df = pd.DataFrame([{"start": s, "end": e, "value": v} for (s, e), v in quarters.items()])
    return df.sort_values("end").reset_index(drop=True)


def annual_value(facts: dict, tag: str, start: dt.date, end: dt.date) -> float:
    for x in sorted(_units(facts, tag), key=lambda x: x.get("filed", ""), reverse=True):
        if x.get("start") == start.isoformat() and x["end"] == end.isoformat():
            return float(x["val"])
    q = quarterly_series(facts, tag)
    inside = q[(q.start >= start) & (q.end <= end)]
    if len(inside) == 4:
        return float(inside.value.sum())
    raise KeyError(f"{tag} has no value for {start} to {end}")


def instant_value(facts: dict, tag: str, on: dt.date) -> float:
    vals = [x for x in _units(facts, tag) if "start" not in x and x["end"] == on.isoformat()]
    if not vals:
        raise KeyError(f"{tag} has no instant value on {on}")
    return float(sorted(vals, key=lambda x: x.get("filed", ""))[-1]["val"])


@dataclass(frozen=True)
class WorkingCapitalRatios:
    dso: float
    dio: float
    dpo: float

    @property
    def ccc(self) -> float:
        return self.dso + self.dio - self.dpo


def wc_ratios(
    ar: float, inventory: float, ap: float, revenue: float, cogs: float, days: float = 365.0
) -> WorkingCapitalRatios:
    """End of period ratios: DSO = AR / revenue x days, DIO and DPO on COGS."""
    if revenue <= 0 or cogs <= 0:
        raise ValueError("revenue and cogs must be positive")
    return WorkingCapitalRatios(dso=ar / revenue * days, dio=inventory / cogs * days, dpo=ap / cogs * days)


def build_facts(refresh: bool = False) -> dict:
    """Extract every calibration input into one dict and write data/calibration/scsc_facts.json."""
    facts = fetch_companyfacts(refresh=refresh)
    out: dict = {
        "company": COMPANY,
        "cik": CIK,
        "source_url": COMPANYFACTS_URL.format(cik=CIK),
        "retrieved": dt.date.fromtimestamp((RAW / f"companyfacts_{CIK}.json").stat().st_mtime).isoformat(),
        "fiscal_year": {"start": FY_START.isoformat(), "end": FY_END.isoformat()},
        "fy2026": {},
        "balances": {},
        "quarters": {},
    }
    for name, tag in FLOW_TAGS.items():
        out["fy2026"][name] = annual_value(facts, tag, FY_START, FY_END)
    for on in (FY_END, AS_OF):
        out["balances"][on.isoformat()] = {}
        for name, tag in INSTANT_TAGS.items():
            try:
                out["balances"][on.isoformat()][name] = instant_value(facts, tag, on)
            except KeyError:
                out["balances"][on.isoformat()][name] = None
    for name in ("revenue", "cogs", "sga", "operating_income", "da", "interest_expense", "capex"):
        q = quarterly_series(facts, FLOW_TAGS[name])
        q = q[q.end >= dt.date(2022, 6, 30)]
        out["quarters"][name] = [
            {"start": r.start.isoformat(), "end": r.end.isoformat(), "value": r.value} for r in q.itertuples()
        ]
    b = out["balances"][FY_END.isoformat()]
    r = wc_ratios(b["ar"], b["inventory"], b["ap"], out["fy2026"]["revenue"], out["fy2026"]["cogs"])
    out["ratios_fy2026"] = {"dso": r.dso, "dio": r.dio, "dpo": r.dpo, "ccc": r.ccc}
    CALIBRATION.mkdir(parents=True, exist_ok=True)
    FACTS_FILE.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def load_facts() -> dict:
    return json.loads(FACTS_FILE.read_text(encoding="utf-8"))


def quarter_value(facts: dict, name: str, end: dt.date) -> float:
    for q in facts["quarters"][name]:
        if q["end"] == end.isoformat():
            return float(q["value"])
    raise KeyError(f"{name} quarter ending {end} not in facts")


def ttm(facts: dict, name: str, end: dt.date) -> float:
    rows = [q for q in facts["quarters"][name] if q["end"] <= end.isoformat()]
    rows = sorted(rows, key=lambda q: q["end"])[-4:]
    if len(rows) < 4 or rows[-1]["end"] != end.isoformat():
        raise KeyError(f"not enough quarters of {name} to {end}")
    return float(sum(q["value"] for q in rows))
