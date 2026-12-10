"""The 13 week cash flow (13WCF): direct method, revolver draw and sweep, covenant tests.

`run_13wcf` is a pure function of weekly inputs so the Excel workbook can reproduce it with live
formulas line for line. `build_forecast` assembles those inputs from the receipts and
disbursements engines for a cutoff date, a scenario and a set of levers.

Weekly financing logic:
  pre financing cash = beginning cash + net operating cash flow + non operating items
                       - interest paid - scheduled principal
  availability       = max(0, min(commitment - drawn, max leverage x TTM EBITDA - net debt))
  draw               = min(max(minimum cash target - pre financing cash, 0), availability)
  repay (sweep)      = min(max(pre financing cash - minimum cash target, 0), drawn)
  total liquidity    = ending cash + availability after financing
Net debt follows the credit agreement: total debt less unrestricted cash up to $30 million.
TTM EBITDA and TTM interest roll weekly: add the forecast week, drop the same week a year ago.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from liquiditylens.config import AS_OF, ASSUME, FACILITY, Facility
from liquiditylens.disbursements import PaymentPolicy, forecast_disbursements
from liquiditylens.drivers import reported_quarters
from liquiditylens.ledger import Ledger
from liquiditylens.receipts import forecast_receipts, ts
from liquiditylens.sec import load_facts, ttm

LINE_ORDER = [
    "receipts_open_ar",
    "receipts_new_sales",
    "operating_receipts",
    "ap_merchandise",
    "payroll",
    "rent",
    "other_opex",
    "operating_disbursements",
    "net_operating_cf",
    "capex",
    "taxes",
    "non_operating",
    "interest_paid",
    "principal",
    "pre_financing_cash",
    "revolver_draw",
    "revolver_repay",
    "ending_cash",
    "revolver_drawn",
    "term_debt",
    "net_debt",
    "ttm_ebitda",
    "ttm_interest",
    "availability",
    "total_liquidity",
    "leverage",
    "interest_coverage",
    "floor",
    "breach_liquidity",
    "breach_leverage",
    "breach_icr",
    "breach_any",
]


@dataclass
class CashInputs:
    week_end: list[dt.date]
    receipts_open_ar: np.ndarray
    receipts_new_sales: np.ndarray
    ap_merchandise: np.ndarray
    payroll: np.ndarray
    rent: np.ndarray
    other_opex: np.ndarray
    capex: np.ndarray
    taxes: np.ndarray
    principal: np.ndarray
    month_end: np.ndarray
    ebitda_fc: np.ndarray
    ebitda_py: np.ndarray
    interest_py: np.ndarray
    opening_cash: float
    opening_revolver: float
    opening_term: float
    ttm_ebitda0: float
    ttm_interest0: float
    floor: float
    min_cash_target: float
    accrued_interest0: float = 0.0
    facility: Facility = FACILITY

    @property
    def weeks(self) -> int:
        return len(self.week_end)


def run_13wcf(x: CashInputs) -> pd.DataFrame:
    f = x.facility
    n = x.weeks
    cash, drawn, term, accrued = x.opening_cash, x.opening_revolver, x.opening_term, x.accrued_interest0
    ttm_e, ttm_i = x.ttm_ebitda0, x.ttm_interest0
    rows = []
    for w in range(n):
        rec = x.receipts_open_ar[w] + x.receipts_new_sales[w]
        disb = x.ap_merchandise[w] + x.payroll[w] + x.rent[w] + x.other_opex[w]
        net_op = rec - disb
        non_op = -(x.capex[w] + x.taxes[w])
        accrual = drawn * f.revolver_rate * 7 / 365 + term * f.term_rate * 7 / 365
        accrued += accrual
        interest_paid = accrued if x.month_end[w] else 0.0
        accrued -= interest_paid
        principal = min(x.principal[w], term)
        pre = cash + net_op + non_op - interest_paid - principal
        term -= principal
        ttm_e += x.ebitda_fc[w] - x.ebitda_py[w]
        ttm_i += accrual - x.interest_py[w]
        net_debt_pre = drawn + term - min(max(pre, 0.0), f.cash_netting_cap)
        avail_pre = max(0.0, min(f.revolver_commitment - drawn, f.max_leverage * ttm_e - net_debt_pre))
        draw = min(max(x.min_cash_target - pre, 0.0), avail_pre)
        repay = min(max(pre - x.min_cash_target, 0.0), drawn)
        cash = pre + draw - repay
        drawn = drawn + draw - repay
        net_debt = drawn + term - min(max(cash, 0.0), f.cash_netting_cap)
        avail = max(0.0, min(f.revolver_commitment - drawn, f.max_leverage * ttm_e - net_debt))
        liquidity = cash + avail
        lev = net_debt / ttm_e if ttm_e > 0 else math.inf
        icr = ttm_e / ttm_i if ttm_i > 0 else math.inf
        b_liq, b_lev, b_icr = liquidity < x.floor, lev > f.max_leverage, icr < f.min_interest_coverage
        rows.append(
            dict(
                week=w + 1,
                week_end=x.week_end[w],
                receipts_open_ar=x.receipts_open_ar[w],
                receipts_new_sales=x.receipts_new_sales[w],
                operating_receipts=rec,
                ap_merchandise=x.ap_merchandise[w],
                payroll=x.payroll[w],
                rent=x.rent[w],
                other_opex=x.other_opex[w],
                operating_disbursements=disb,
                net_operating_cf=net_op,
                capex=x.capex[w],
                taxes=x.taxes[w],
                non_operating=non_op,
                interest_paid=interest_paid,
                accrued_interest=accrued,
                principal=principal,
                pre_financing_cash=pre,
                revolver_draw=draw,
                revolver_repay=repay,
                ending_cash=cash,
                revolver_drawn=drawn,
                term_debt=term,
                net_debt=net_debt,
                ttm_ebitda=ttm_e,
                ttm_interest=ttm_i,
                availability=avail,
                total_liquidity=liquidity,
                leverage=lev,
                interest_coverage=icr,
                floor=x.floor,
                breach_liquidity=b_liq,
                breach_leverage=b_lev,
                breach_icr=b_icr,
                breach_any=b_liq or b_lev or b_icr,
            )
        )
    return pd.DataFrame(rows)


def first_breach(df: pd.DataFrame) -> dict | None:
    hit = df[df.breach_any]
    if hit.empty:
        return None
    r = hit.iloc[0]
    tests = [
        n
        for n, b in (
            ("liquidity floor", r.breach_liquidity),
            ("leverage", r.breach_leverage),
            ("interest coverage", r.breach_icr),
        )
        if b
    ]
    return {"week": int(r.week), "week_end": r.week_end, "tests": tests}


# ----------------------------------------------------------------------------------------------
# inputs


@dataclass(frozen=True)
class Settings:
    """A scenario plus levers. Scenario fields change the world; lever fields are management
    actions."""

    name: str = "base"
    sales_factor: float = 1.0
    late_customers: tuple[str, ...] = ()
    late_days: int = 0
    terms_tightening_days: int = 0
    # levers
    stretch_days: int = 0
    take_discounts: bool = True
    accelerate_days: int = 0
    purchase_cut: float = 0.0
    capex_factor: float = 1.0
    extra_cash_target: float = 0.0

    def policy(self) -> PaymentPolicy:
        return PaymentPolicy(
            take_discounts=self.take_discounts,
            stretch_days=self.stretch_days,
            terms_tightening_days=self.terms_tightening_days,
            purchase_cut=self.purchase_cut,
            committed_weeks=ASSUME.committed_purchase_weeks,
            capex_factor=self.capex_factor,
        )

    def with_levers(self, **kw) -> Settings:
        return replace(self, **kw)


def week_ends(as_of, weeks: int) -> list[dt.date]:
    t = ts(as_of)
    return [(t + pd.Timedelta(days=7 * (w + 1))).date() for w in range(weeks)]


def month_end_flags(as_of, weeks: int) -> np.ndarray:
    """True for a week whose seven days include the last day of a month."""
    t = ts(as_of)
    out = []
    for w in range(weeks):
        days = pd.date_range(t + pd.Timedelta(days=7 * w + 1), periods=7, freq="D")
        out.append(bool(days.is_month_end.any()))
    return np.array(out)


def _per_week_from_quarters(as_of, weeks: int, column: str, lag_days: int = 0) -> np.ndarray:
    """A quarterly reported flow spread evenly over days, summed per forecast week, optionally for
    the same dates `lag_days` earlier (used for the prior year drop off)."""
    q = reported_quarters()
    t = ts(as_of)
    out = np.zeros(weeks)
    for w in range(weeks):
        for k in range(7):
            d = (t + pd.Timedelta(days=7 * w + 1 + k - lag_days)).date()
            row = q[(q.start <= d) & (q.end >= d)]
            if not row.empty:
                r = row.iloc[0]
                out[w] += r[column] / ((r.end - r.start).days + 1)
    return out


def ttm_at(as_of, facts: dict, ledger: Ledger | None = None) -> tuple[float, float]:
    """Reported TTM EBITDA (operating income + D&A) and TTM interest expense at the last reported
    quarter end. Later cutoffs carry rolled values in the opening state instead."""
    e0 = ttm(facts, "operating_income", AS_OF) + ttm(facts, "da", AS_OF)
    i0 = ttm(facts, "interest_expense", AS_OF)
    return e0, i0


def _sga_weekly(as_of, weeks: int) -> np.ndarray:
    q = reported_quarters().iloc[-1]
    return np.full(weeks, q.sga * 7 / ((q.end - q.start).days + 1))


def actual_ebitda(ledger: Ledger, as_of, weeks: int) -> np.ndarray:
    t = ts(as_of)
    inv = ledger.invoices
    w = ((inv.invoice_date - t).dt.days - 1) // 7
    m = (w >= 0) & (w < weeks)
    gp = (inv.amount - inv.cogs)[m].groupby(w[m]).sum().reindex(range(weeks), fill_value=0).values
    return gp - _sga_weekly(as_of, weeks)


def liquidity_floor(base_operating_disbursements: np.ndarray) -> float:
    """Average weekly operating disbursements, rounded up to the next $5 million."""
    step = ASSUME.floor_rounding
    return math.ceil(float(np.mean(base_operating_disbursements)) / step) * step


_FLOOR_CACHE: dict[int, float] = {}


def base_floor(ledger: Ledger) -> float:
    """The liquidity floor from the base case 13 week forecast at the reported balance sheet date.
    Fixed for every scenario, lever and roll so results are comparable."""
    key = id(ledger)
    if key not in _FLOOR_CACHE:
        d = forecast_disbursements(
            ledger.bills, ledger.vendors, ledger.inventory, ledger.invoices, ledger.other, AS_OF, 13
        )
        _FLOOR_CACHE[key] = liquidity_floor(d.operating)
    return _FLOOR_CACHE[key]


@dataclass
class Forecast:
    settings: Settings
    as_of: dt.date
    inputs: CashInputs
    table: pd.DataFrame
    receipts: object = None
    disbursements: object = None
    extras: dict = field(default_factory=dict)

    @property
    def breach(self) -> dict | None:
        return first_breach(self.table)

    @property
    def trough(self) -> pd.Series:
        return self.table.loc[self.table.total_liquidity.idxmin()]


def opening_state(facts: dict) -> dict:
    b = facts["balances"][AS_OF.isoformat()]
    return dict(
        cash=b["cash"], revolver=b["revolver_drawn"], term=b["debt_current"] + b["debt_noncurrent"], accrued=0.0
    )


def build_forecast(
    ledger: Ledger,
    settings: Settings = Settings(),
    as_of=AS_OF,
    weeks: int = 13,
    opening: dict | None = None,
    floor: float | None = None,
    facts: dict | None = None,
    curves=None,
) -> Forecast:
    facts = facts or load_facts()
    t = ts(as_of)
    opening = opening or opening_state(facts)
    shift = {c: settings.late_days for c in settings.late_customers} if settings.late_days else None
    rf = forecast_receipts(
        ledger.invoices,
        ledger.customers,
        t,
        weeks,
        settings.sales_factor,
        shift,
        settings.accelerate_days,
        curves=curves,
    )
    df = forecast_disbursements(
        ledger.bills,
        ledger.vendors,
        ledger.inventory,
        ledger.invoices,
        ledger.other,
        t,
        weeks,
        settings.policy(),
        settings.sales_factor,
    )
    gm = 1 - df.meta["cogs_ratio"]
    ebitda_fc = rf.sales * gm - _sga_weekly(t, weeks)
    if "ttm_ebitda" in opening:
        e0, i0 = opening["ttm_ebitda"], opening["ttm_interest"]
    else:
        e0, i0 = ttm_at(t, facts, ledger)
    if floor is None:
        floor = base_floor(ledger)
    x = CashInputs(
        week_end=week_ends(t, weeks),
        receipts_open_ar=rf.open_ar,
        receipts_new_sales=rf.new_sales,
        ap_merchandise=df.lines["ap_merchandise"],
        payroll=df.lines["payroll"],
        rent=df.lines["rent"],
        other_opex=df.lines["other_opex"],
        capex=df.lines["capex"],
        taxes=df.lines["taxes"],
        principal=df.lines["principal"],
        month_end=month_end_flags(t, weeks),
        ebitda_fc=ebitda_fc,
        ebitda_py=_per_week_from_quarters(t, weeks, "ebitda", lag_days=364),
        interest_py=_per_week_from_quarters(t, weeks, "interest_expense", lag_days=364),
        opening_cash=opening["cash"],
        opening_revolver=opening["revolver"],
        opening_term=opening["term"],
        accrued_interest0=opening.get("accrued", 0.0),
        ttm_ebitda0=e0,
        ttm_interest0=i0,
        floor=floor,
        min_cash_target=FACILITY.min_cash_target + settings.extra_cash_target,
    )
    return Forecast(settings, t.date(), x, run_13wcf(x), rf, df)
