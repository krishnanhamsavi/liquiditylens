"""SYNTHETIC transaction ledger calibrated to ScanSource's reported FY2026 figures.

Weekly cash data is never public, so this module simulates the transactions behind the reported
numbers: customers and invoices, payment behaviour, vendors and bills, payroll, rent, other
operating spend, capex, taxes, interest and scheduled principal. Three behavioural parameters are
solved by bisection so that the ledger reproduces the reported working capital ratios at
2026-06-30:

* `ar_delay_scale` scales each customer's habitual days late, to hit DSO.
* `dio_target` sets inventory days of forward COGS cover, to hit DIO.
* `ap_shift` shifts vendor payment timing relative to due date, to hit DPO.

Quarterly revenue, COGS and SG&A are matched exactly by construction (amounts are normalised
per quarter). The ledger runs past the forecast date to provide SYNTHETIC "actuals" for the
rolling forecast. Everything this module writes is labelled SYNTHETIC.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from liquiditylens.config import ASSUME, SYNTHETIC, Assumptions
from liquiditylens.drivers import quarter_drivers
from liquiditylens.sec import FY_END, FY_START, load_facts, wc_ratios
from liquiditylens.terms import parse_terms

WRITE_OFF_DAYS_PAST_DUE = 120


@dataclass
class Ledger:
    customers: pd.DataFrame
    vendors: pd.DataFrame
    invoices: pd.DataFrame
    bills: pd.DataFrame
    other: pd.DataFrame
    inventory: pd.DataFrame
    quarters: pd.DataFrame
    params: dict = field(default_factory=dict)

    def save(self, folder=SYNTHETIC) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("customers", "vendors", "invoices", "bills", "other", "inventory", "quarters"):
            getattr(self, name).to_parquet(folder / f"SYNTHETIC_{name}.parquet", index=False)
        (folder / "SYNTHETIC_params.json").write_text(json.dumps(self.params, indent=2, default=str), encoding="utf-8")

    @classmethod
    def load(cls, folder=SYNTHETIC) -> Ledger:
        parts = {
            n: pd.read_parquet(folder / f"SYNTHETIC_{n}.parquet")
            for n in ("customers", "vendors", "invoices", "bills", "other", "inventory", "quarters")
        }
        for df in parts.values():
            for c in df.columns:
                if c.endswith("_date") or c in ("date", "start", "end"):
                    df[c] = pd.to_datetime(df[c])
        params = json.loads((folder / "SYNTHETIC_params.json").read_text(encoding="utf-8"))
        return cls(**parts, params=params)


# ----------------------------------------------------------------------------------------------
# balances


def ar_balance(invoices: pd.DataFrame, on: pd.Timestamp) -> float:
    """Open receivables at the end of `on`: invoiced, not yet paid and not yet written off."""
    issued = invoices.invoice_date <= on
    paid = invoices.pay_date <= on
    written = invoices.writeoff_date <= on
    return float(invoices.amount[issued & ~paid & ~written].sum())


def ap_balance(bills: pd.DataFrame, on: pd.Timestamp) -> float:
    return float(bills.amount[(bills.bill_date <= on) & ~(bills.pay_date <= on)].sum())


def _bisect(f, lo: float, hi: float, target: float, tol: float = 1e-4, iters: int = 60) -> float:
    """Solve f(x) = target for increasing f on [lo, hi]."""
    flo, fhi = f(lo), f(hi)
    if not (flo <= target <= fhi):
        raise ValueError(f"target {target:.3f} outside [{flo:.3f}, {fhi:.3f}]")
    for _ in range(iters):
        mid = (lo + hi) / 2
        fm = f(mid)
        if abs(fm - target) / target < tol:
            return mid
        lo, hi = (mid, hi) if fm < target else (lo, mid)
    return (lo + hi) / 2


# ----------------------------------------------------------------------------------------------
# generation


def _customers(rng: np.random.Generator, a: Assumptions) -> pd.DataFrame:
    n = a.n_customers
    top = np.array(a.top_customer_shares)
    tail = np.arange(len(top) + 1, n + 1, dtype=float) ** -0.7
    tail = tail / tail.sum() * (1 - top.sum())
    weights = np.concatenate([top, tail])
    terms_keys = np.array(list(a.customer_terms_mix))
    terms = rng.choice(terms_keys, size=n, p=np.array(list(a.customer_terms_mix.values())))
    base_delay = rng.gamma(2.0, 6.0, size=n)
    return pd.DataFrame(
        {
            "customer_id": [f"C{i:04d}" for i in range(1, n + 1)],
            "customer_name": [f"Reseller {i:04d} (SYNTHETIC)" for i in range(1, n + 1)],
            "rank": np.arange(1, n + 1),
            "weight": weights,
            "terms_days": terms.astype(int),
            "base_delay": base_delay,
        }
    )


def _vendors(rng: np.random.Generator, a: Assumptions) -> pd.DataFrame:
    n = a.n_vendors
    w = np.arange(1, n + 1, dtype=float) ** -1.0
    w = w / w.sum()
    keys = list(a.vendor_terms_mix)
    terms = rng.choice(keys, size=n, p=np.array(list(a.vendor_terms_mix.values())))
    return pd.DataFrame(
        {
            "vendor_id": [f"V{i:03d}" for i in range(1, n + 1)],
            "vendor_name": [f"Manufacturer {i:03d} (SYNTHETIC)" for i in range(1, n + 1)],
            "weight": w,
            "terms": terms,
            "base_delay": rng.normal(0, 3, size=n),
        }
    )


def _quarter_of(dates: pd.DatetimeIndex, quarters: pd.DataFrame) -> np.ndarray:
    ends = pd.to_datetime(quarters.end).values
    return np.searchsorted(ends, dates.values, side="left")


def _sales(rng, a: Assumptions, customers: pd.DataFrame, quarters: pd.DataFrame, start, end) -> pd.DataFrame:
    days = pd.bdate_range(start, end)
    qidx = _quarter_of(days, quarters)
    q_bdays = np.array([len(pd.bdate_range(s, e)) for s, e in zip(quarters.start, quarters.end, strict=True)])
    daily = quarters.revenue.values[qidx] / q_bdays[qidx] * rng.lognormal(0, 0.08, len(days))
    counts = rng.poisson(110, len(days))
    day_of = np.repeat(np.arange(len(days)), counts)
    raw = rng.lognormal(0, 0.9, len(day_of))
    day_tot = np.bincount(day_of, weights=raw, minlength=len(days))
    amount = raw / day_tot[day_of] * daily[day_of]
    cust = rng.choice(len(customers), size=len(day_of), p=customers.weight.values)
    inv = pd.DataFrame({"invoice_date": days[day_of], "q": qidx[day_of], "cust": cust, "amount": amount})
    # Normalise so each quarter's simulated revenue equals the quarter's revenue x share of its
    # business days that fall inside the simulation window.
    for qi, grp in inv.groupby("q"):
        share = (days[qidx == qi].size) / q_bdays[qi]
        inv.loc[grp.index, "amount"] *= quarters.revenue.values[qi] * share / grp.amount.sum()
    cogs_ratio = (quarters.cogs / quarters.revenue).values
    inv["cogs"] = inv.amount * cogs_ratio[inv.q.values]
    inv["customer_id"] = customers.customer_id.values[inv.cust]
    inv["terms_days"] = customers.terms_days.values[inv.cust]
    inv["invoice_id"] = [f"INV{i:07d}" for i in range(1, len(inv) + 1)]
    inv["due_date"] = inv.invoice_date + pd.to_timedelta(inv.terms_days, unit="D")
    return inv


def _set_pay_dates(inv: pd.DataFrame, base: np.ndarray, noise: np.ndarray, scale: float) -> None:
    days = np.maximum(1, np.round(inv.terms_days.values + scale * base + noise)).astype(int)
    pay = inv.invoice_date + pd.to_timedelta(days, unit="D")
    inv["pay_date"] = pay.where(~inv.written_off, pd.NaT)


def _inventory(cogs_daily: pd.Series, dio_target: float) -> pd.DataFrame:
    """Daily inventory with purchases on business days topping stock up to dio_target days of
    average forward 91 day COGS."""
    fwd = cogs_daily[::-1].rolling(91, min_periods=1).mean()[::-1].values
    target = dio_target * fwd
    cogs = cogs_daily.values
    bday = cogs_daily.index.day_of_week < 5
    inv = np.empty(len(cogs))
    buy = np.zeros(len(cogs))
    level = target[0]
    for i in range(len(cogs)):
        level -= cogs[i]
        if bday[i] and level < target[i]:
            buy[i] = target[i] - level
            level = target[i]
        inv[i] = level
    return pd.DataFrame({"date": cogs_daily.index, "cogs": cogs, "purchases": buy, "inventory": inv})


def _bills(rng, vendors: pd.DataFrame, inventory: pd.DataFrame) -> pd.DataFrame:
    p = inventory[inventory.purchases > 0]
    counts = rng.poisson(20, len(p)) + 1
    row = np.repeat(np.arange(len(p)), counts)
    vend = rng.choice(len(vendors), size=len(row), p=vendors.weight.values)
    raw = vendors.weight.values[vend] * rng.lognormal(0, 0.5, len(row))
    tot = np.bincount(row, weights=raw, minlength=len(p))
    amount = raw / tot[row] * p.purchases.values[row]
    b = pd.DataFrame(
        {
            "bill_id": [f"BILL{i:07d}" for i in range(1, len(row) + 1)],
            "vendor_id": vendors.vendor_id.values[vend],
            "bill_date": p.date.values[row],
            "amount": amount,
            "terms": vendors.terms.values[vend],
            "vendor_delay": vendors.base_delay.values[vend],
        }
    )
    parsed = {t: parse_terms(t) for t in b.terms.unique()}
    b["net_days"] = b.terms.map(lambda t: parsed[t].net_days)
    b["discount_rate"] = b.terms.map(lambda t: parsed[t].discount_rate)
    b["discount_days"] = b.terms.map(lambda t: parsed[t].discount_days)
    b["due_date"] = b.bill_date + pd.to_timedelta(b.net_days, unit="D")
    # Discount vendors: the company's historical policy takes the 2% discount; 10% of bills miss
    # the window (approval delays) and are paid on net terms instead.
    b["takes_discount"] = (b.discount_rate > 0) & (rng.random(len(b)) < 0.90)
    b["noise"] = rng.normal(0, 2, len(b))
    return b


def _set_bill_payments(b: pd.DataFrame, ap_shift: float) -> None:
    net_days = np.maximum(1, np.round(b.net_days + ap_shift + b.vendor_delay + b.noise)).astype(int)
    days = np.where(b.takes_discount, b.discount_days, net_days)
    b["pay_date"] = b.bill_date + pd.to_timedelta(days, unit="D")
    b["discount_taken"] = np.where(b.takes_discount, b.amount * b.discount_rate, 0.0)
    b["paid_amount"] = b.amount - b.discount_taken


def _fridays(start, end) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="W-FRI")


def _other(rng, quarters: pd.DataFrame, facts: dict, a: Assumptions, start, end) -> pd.DataFrame:
    """Payroll, rent, other operating spend, capex, taxes, historical interest and principal."""
    rows = []
    fy = facts["fy2026"]
    rent_month = fy["lease_payments"] / 12
    payrolls = pd.date_range(pd.Timestamp("2025-01-03"), end, freq="14D")
    for q in quarters.itertuples():
        qs, qe = pd.Timestamp(q.start), pd.Timestamp(q.end)
        if qe < pd.Timestamp(start) or qs > pd.Timestamp(end):
            continue
        p_q = payrolls[(payrolls >= qs) & (payrolls <= qe)]
        months = pd.date_range(qs, qe, freq="MS")
        fridays = _fridays(qs, qe)
        # A steady run rate per payroll (share of SG&A x 14 / days in quarter); other operating
        # spend takes the remainder, so each quarter's SG&A is still matched exactly.
        payroll_amt = a.payroll_share_of_sga * q.sga * 14 / ((qe - qs).days + 1)
        other_total = q.sga - payroll_amt * len(p_q) - rent_month * len(months)
        noise = rng.lognormal(0, 0.15, len(fridays))
        other_amt = other_total * noise / noise.sum()
        rows += [dict(date=d, category="payroll", amount=payroll_amt) for d in p_q]
        rows += [dict(date=d, category="rent", amount=rent_month) for d in months]
        rows += [dict(date=d, category="other_opex", amount=x) for d, x in zip(fridays, other_amt, strict=True)]
        rows += [dict(date=d + pd.Timedelta(days=14), category="capex", amount=q.capex / 3) for d in months]
        if q.source == "reported":
            month_ends = pd.date_range(qs, qe, freq="ME")
            rows += [dict(date=d, category="interest_history", amount=q.interest_expense / 3) for d in month_ends]
        rows.append(
            dict(date=qe, category="principal", amount=facts["balances"][FY_END.isoformat()]["debt_current"] / 4)
        )
    for y in range(pd.Timestamp(start).year, pd.Timestamp(end).year + 1):
        for m, d in ((4, 15), (6, 15), (9, 15), (12, 15)):
            rows.append(dict(date=pd.Timestamp(y, m, d), category="taxes", amount=fy["taxes_paid"] / 4))
    o = pd.DataFrame(rows)
    o["date"] = pd.to_datetime(o.date)
    return o[(o.date >= pd.Timestamp(start)) & (o.date <= pd.Timestamp(end))].sort_values("date").reset_index(drop=True)


def generate(a: Assumptions = ASSUME, facts: dict | None = None) -> Ledger:
    facts = facts or load_facts()
    rng = np.random.default_rng(a.seed)
    start, end = pd.Timestamp(a.warmup_start), pd.Timestamp(a.truth_end)
    quarters = quarter_drivers(a.truth_end, sales_surprise=a.truth_sales_surprise, facts=facts)
    quarters = quarters[(pd.to_datetime(quarters.end) >= start) & (pd.to_datetime(quarters.start) <= end)].reset_index(
        drop=True
    )
    customers = _customers(rng, a)
    vendors = _vendors(rng, a)
    fy = facts["fy2026"]
    targets = facts["ratios_fy2026"]
    fy_end = pd.Timestamp(FY_END)

    # Receivables: write offs at the reported bad debt rate, then solve the delay scale for DSO.
    inv = _sales(rng, a, customers, quarters, start, end)
    p_wo = fy["bad_debt"] / fy["revenue"]
    inv["written_off"] = rng.random(len(inv)) < p_wo
    inv["writeoff_date"] = (inv.due_date + pd.Timedelta(days=WRITE_OFF_DAYS_PAST_DUE)).where(inv.written_off, pd.NaT)
    base = customers.base_delay.values[inv.cust.values]
    noise = rng.normal(0, 5, len(inv))
    fy_mask = (inv.invoice_date >= pd.Timestamp(FY_START)) & (inv.invoice_date <= fy_end)
    fy_rev = inv.amount[fy_mask].sum()

    def dso(scale: float) -> float:
        _set_pay_dates(inv, base, noise, scale)
        return ar_balance(inv, fy_end) / fy_rev * 365

    scale = _bisect(dso, -1.0, 15.0, targets["dso"])
    _set_pay_dates(inv, base, noise, scale)

    # SYNTHETIC truth event: one top customer pays invoices due in October 2026 late.
    late_id = customers.customer_id[customers["rank"] == a.truth_late_customer_rank].iloc[0]
    late = (
        (inv.customer_id == late_id) & (inv.due_date.dt.year == 2026) & (inv.due_date.dt.month == 10) & ~inv.written_off
    )
    inv.loc[late, "pay_date"] = inv.loc[late, "pay_date"] + pd.Timedelta(days=a.truth_late_days)
    inv["truth_late_event"] = late

    # Inventory: solve days of forward cover for DIO.
    cal = pd.date_range(start, end, freq="D")
    cogs_daily = inv.groupby("invoice_date").cogs.sum().reindex(cal, fill_value=0.0)
    fy_cogs = cogs_daily[(cal >= pd.Timestamp(FY_START)) & (cal <= fy_end)].sum()

    def dio(target_days: float) -> float:
        inventory = _inventory(cogs_daily, target_days)
        return float(inventory.loc[inventory.date == fy_end, "inventory"].iloc[0]) / fy_cogs * 365

    dio_target = _bisect(dio, 5.0, 250.0, targets["dio"])
    inventory = _inventory(cogs_daily, dio_target)

    # Payables: bills from purchases, then solve the payment shift for DPO.
    bills = _bills(rng, vendors, inventory)

    def dpo(shift: float) -> float:
        _set_bill_payments(bills, shift)
        return ap_balance(bills, fy_end) / fy_cogs * 365

    ap_shift = _bisect(dpo, -60.0, 200.0, targets["dpo"])
    _set_bill_payments(bills, ap_shift)

    other = _other(rng, quarters, facts, a, start, end)
    inv = inv.drop(columns=["q", "cust"])
    params = dict(
        seed=a.seed,
        ar_delay_scale=scale,
        dio_target_days=dio_target,
        ap_shift_days=ap_shift,
        writeoff_rate=p_wo,
        late_customer_id=late_id,
        truth_sales_surprise=a.truth_sales_surprise,
        warmup_start=a.warmup_start,
        truth_end=a.truth_end,
    )
    return Ledger(customers, vendors, inv, bills, other, inventory, quarters, params)


# ----------------------------------------------------------------------------------------------
# calibration report


def calibration_report(ledger: Ledger, facts: dict | None = None) -> dict:
    """Compare the ledger's FY2026 totals and 2026-06-30 ratios with the reported figures."""
    facts = facts or load_facts()
    fy = facts["fy2026"]
    s, e = pd.Timestamp(FY_START), pd.Timestamp(FY_END)
    inv, o = ledger.invoices, ledger.other
    in_fy = (inv.invoice_date >= s) & (inv.invoice_date <= e)
    o_fy = o[(o.date >= s) & (o.date <= e)]
    rev, cogs = inv.amount[in_fy].sum(), inv.cogs[in_fy].sum()
    inv_bal = float(ledger.inventory.loc[ledger.inventory.date == e, "inventory"].iloc[0])
    r = wc_ratios(ar_balance(inv, e), inv_bal, ap_balance(ledger.bills, e), rev, cogs)
    synth = {
        "revenue": rev,
        "cogs": cogs,
        "sga": o_fy.amount[o_fy.category.isin(["payroll", "rent", "other_opex"])].sum(),
        "capex": o_fy.amount[o_fy.category == "capex"].sum(),
        "taxes_paid": o_fy.amount[o_fy.category == "taxes"].sum(),
        "interest_expense": o_fy.amount[o_fy.category == "interest_history"].sum(),
        "dso": r.dso,
        "dio": r.dio,
        "dpo": r.dpo,
        "ccc": r.ccc,
    }
    reported = {k: fy[k] for k in ("revenue", "cogs", "sga", "capex", "taxes_paid", "interest_expense")}
    reported.update(facts["ratios_fy2026"])
    rows = {
        k: {"synthetic": float(synth[k]), "reported": float(reported[k]), "gap_pct": float(synth[k] / reported[k] - 1)}
        for k in synth
    }
    q1 = pd.Timestamp("2026-09-30")
    bal = facts["balances"]["2026-09-30"]
    inv_q1 = float(ledger.inventory.loc[ledger.inventory.date == q1, "inventory"].iloc[0])
    opening = {
        "ar": (ar_balance(inv, q1), bal["ar"]),
        "inventory": (inv_q1, bal["inventory"]),
        "ap": (ap_balance(ledger.bills, q1), bal["ap"]),
    }
    return {
        "fy2026": rows,
        "opening_2026_09_30": {
            k: {"synthetic": a, "reported": b, "gap_pct": a / b - 1} for k, (a, b) in opening.items()
        },
        "params": ledger.params,
    }
