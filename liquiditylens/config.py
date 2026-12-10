"""Paths, credit facility terms cited from filings, and modelling assumptions.

Every value here is either CITED (with the filing it comes from) or ASSUMED (a modelling
choice, logged in DECISIONS.md). Nothing in this file is a computed result.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW = DATA / "raw"
CALIBRATION = DATA / "calibration"
SYNTHETIC = DATA / "synthetic"
OUTPUTS = ROOT / "outputs"

CIK = 918965
COMPANY = "ScanSource, Inc."
TICKER = "SCSC"

# Forecast anchor: the latest reported balance sheet (10-Q for the quarter ended 2026-09-30).
AS_OF = dt.date(2026, 9, 30)
FORECAST_START = AS_OF + dt.timedelta(days=1)
WEEKS = 13


@dataclass(frozen=True)
class Facility:
    """Credit facility terms. CITED unless marked ASSUMED."""

    # CITED: 8-K filed 2025-12-18 (New Credit Agreement with PNC Bank): five year $400 million
    # multicurrency senior secured revolving credit facility and a five year $100 million term loan.
    revolver_commitment: float = 400_000_000.0
    # CITED: FY2026 10-K debt footnote: Leverage Ratio must be less than or equal to 3.50 to 1.00.
    max_leverage: float = 3.50
    # CITED: FY2026 10-K: Interest Coverage Ratio at least 3.00 to 1.00 at each fiscal quarter end.
    min_interest_coverage: float = 3.00
    # CITED: FY2025 10-K definition: Credit Facility Net Debt is total debt less up to $30 million
    # of unrestricted domestic cash.
    cash_netting_cap: float = 30_000_000.0
    # CITED: FY2026 10-K effective rates at 2026-06-30: revolver 4.62%, term loan 4.65%.
    revolver_rate: float = 0.0462
    term_rate: float = 0.0465
    # ASSUMED: management minimum cash target that triggers an automatic revolver draw. Set equal
    # to the cash netting cap so cash above it is swept to the revolver.
    min_cash_target: float = 30_000_000.0


@dataclass(frozen=True)
class Assumptions:
    """Modelling assumptions. All ASSUMED; see DECISIONS.md for the reasoning."""

    seed: int = 20261001
    n_customers: int = 600
    n_vendors: int = 150
    top_customer_shares: tuple[float, ...] = (0.040, 0.032, 0.025)
    payroll_share_of_sga: float = 0.65
    # Vendor terms mix for merchandise payables (term string convention from close-copilot).
    vendor_terms_mix: dict[str, float] = field(
        default_factory=lambda: {"NET45": 0.15, "NET60": 0.35, "NET90": 0.35, "2/10 NET30": 0.15}
    )
    customer_terms_mix: dict[int, float] = field(default_factory=lambda: {30: 0.45, 45: 0.25, 60: 0.20, 90: 0.10})
    # Months of history simulated before the FY2026 calibration window so AR, AP and inventory
    # balances are warm on 2025-07-01.
    warmup_start: dt.date = dt.date(2025, 3, 1)
    # Truth horizon for SYNTHETIC actuals and the 26 week runway extension.
    truth_end: dt.date = dt.date(2027, 6, 30)
    # SYNTHETIC truth for the unreported quarter: actual sales run this far from the seasonal
    # projection, so the rolling variance has a permanent component to find.
    truth_sales_surprise: float = -0.03
    # SYNTHETIC truth: customer rank 2 pays invoices due in October 2026 this many days late.
    truth_late_customer_rank: int = 2
    truth_late_days: int = 9
    # Liquidity floor rule: average weekly operating disbursements in the base forecast, rounded
    # up to the next $5 million (the company can fund one week of outflows with zero receipts).
    floor_rounding: float = 5_000_000.0
    # Lever scoring: dollar price of one point of relationship or operating risk (1 to 5 scale).
    risk_point_cost: float = 250_000.0
    runway_weeks: int = 26
    committed_purchase_weeks: int = 4


FACILITY = Facility()
ASSUME = Assumptions()
