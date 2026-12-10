# LiquidityLens

A 13 week cash flow forecast (13WCF) for a US mid-cap distributor, built the way a treasury team runs one: receipts from AR aging and collection curves, disbursements from AP terms and the payroll and tax calendar, a revolver that draws and sweeps automatically, weekly covenant tests, a weekly roll with variance analysis, downside scenarios, and levers ranked by how much runway they buy. It ships as a Python engine, an Excel workbook with live formulas, a Streamlit app and a one page lender update that Claude drafts and code verifies.

**Data note.** Opening balances, the income statement, the revolver and the covenants are ScanSource, Inc. figures from SEC filings. Weekly invoices, bills and payments are SYNTHETIC, generated so that annual totals and DSO, DIO and DPO match the reported figures within 2%. Files that hold generated data are named `SYNTHETIC_*`.

## The problem

A distributor with $3.2B of revenue runs on a thin margin and a large working capital cycle: about 87 days of receivables, 68 days of inventory and 99 days of payables, financed partly by a revolver. Annual and quarterly statements say nothing about the week the cash runs short. A 13WCF answers that, but only if it is built from the drivers (who pays when, what is due when, how much of the revolver the covenants actually allow) and re-forecast every week against what happened.

## Who it is for

A CFO or treasurer deciding whether liquidity is enough and which actions to prepare, an FP&A analyst who maintains the weekly forecast, and a lender who wants the update in a page with the covenant headroom stated.

## Architecture

```mermaid
flowchart LR
    SEC[SEC XBRL companyfacts<br/>ScanSource 10-K and 10-Q] --> FACTS[sec.py<br/>quarters, balances, DSO DIO DPO]
    FACTS --> GEN[ledger.py<br/>SYNTHETIC invoices, bills, payroll,<br/>calibrated by bisection]
    GEN --> REC[receipts.py<br/>AR aging, Kaplan Meier<br/>collection curves]
    GEN --> DIS[disbursements.py<br/>AP terms, 2/10 net 30,<br/>purchase plan, calendar]
    REC --> F[forecast.py<br/>13WCF, revolver draw and sweep,<br/>leverage and coverage tests]
    DIS --> F
    F --> ROLL[rolling.py<br/>4 weekly rolls, timing vs<br/>permanent variance]
    F --> SCN[scenarios.py<br/>5 scenarios, 6 levers,<br/>scored and ranked]
    SCN --> XL[excel.py<br/>live formula workbook,<br/>recalc check]
    SCN --> MEMO[memo.py<br/>facts table]
    MEMO --> LLM[Claude drafts text]
    LLM --> GUARD[provenance.py<br/>every number checked]
    GUARD -->|fail twice| TPL[template text]
    F --> APP[app.py Streamlit]
    ROLL --> APP
    SCN --> APP
    GUARD --> APP
```

All math lives in tested Python or Excel formulas. Claude only writes prose from a facts table the code built, and any number in its text that is not in that table sends the draft back once, then to a template. Without an API key the template is used and everything else runs.

## How to run

Requires Python 3.11.

```
make setup      # or: .\tasks.ps1 setup   (Windows, no make)
make data       # SEC facts from the committed file, then the SYNTHETIC ledger
make test
make app        # Streamlit on http://localhost:8501
make all        # data, scenarios, levers, rolling, Excel, memo into outputs/
```

Optional `.env` (copy `.env.example`): `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` for the Claude memo, `SEC_USER_AGENT` for refreshing SEC data (`python -m liquiditylens data --refresh`), `SOFFICE_PATH` if LibreOffice is not in the default location.

Outputs: `outputs/LiquidityLens_13WCF.xlsx`, `scenario_summary.csv`, `levers_*.csv`, `13wcf_<scenario>.csv`, `rolling_*.csv`, `lender_cfo_update.md`, `calibration_report.json`, `excel_recalc_check.json`, `results.json`.

## Results from the committed run

As of 2026-09-30, 13 weeks to 2026-12-30. Floor is a $70.0M management liquidity floor (no liquidity covenant is disclosed).

| Scenario | Lowest liquidity | Week | Week 13 | Peak leverage | First breach |
|---|---|---|---|---|---|
| Base | $137.7M | 4 | $181.4M | 2.51x | none |
| Revenue down 15% | $98.0M | 12 | $99.6M | 2.76x | none in 13 weeks (runway 15 weeks) |
| Top 3 customers pay 15 days late | $123.0M | 4 | $166.2M | 2.65x | none |
| Suppliers tighten terms by 10 days | $137.7M | 4 | $164.8M | 2.51x | none |
| Combined downside | $67.7M | 12 | $69.7M | 3.09x | week 12, liquidity floor |

Best levers under the combined downside: stretch payables 10 days (+$80.6M at the low point, +5 weeks of runway, no direct cost), accelerate collections 5 days (+$54.3M, +4 weeks, $2.4M), skip early pay discounts (+$43.3M, +4 weeks, $2.9M). An extra $50M revolver draw is not viable because it pushes leverage to 3.58x. Full ranking and the CFO answer are in [FINDINGS.md](FINDINGS.md).

Other checks:

* Calibration: FY2026 revenue, COGS, SG&A, capex, taxes and interest match reported to 0.0001%; DSO, DIO and DPO to within 0.02% (test tolerance 2%).
* Rolling forecast: week one receipts error +4.1%, +1.7%, -1.5%, -5.0% over four rolls; four week receipts forecast $298.7M against $296.9M actual. The planted late customer surfaces in roll 4 as the largest open slip ($2.0M).
* Excel: every forecast cell is a formula; a scenario switch on the Inputs sheet drives the 13WCF sheet. Recalculated values match Python for all five scenarios (largest gap about 1e-14, tolerance 0.1%), recalculated headlessly with LibreOffice 26.8. pycel is the fallback when LibreOffice is not installed.
* Memo: Claude (`claude-opus-5-5`) draft passed the number check on the first attempt; see `outputs/lender_cfo_update.md`.
* 66 tests pass; ruff clean. A fresh clone with no API key reproduces the committed scenario, lever, rolling and calibration outputs byte for byte and falls back to the template memo.

## Screenshots

Liquidity by week with the floor, scenario selector and lever sliders:

![Liquidity tab](screenshots/01_liquidity.png)

Scenario summary and levers ranked by liquidity gained at the low point:

![Scenarios and levers](screenshots/02_scenarios_levers.png)

Four weekly rolls against SYNTHETIC actuals, accuracy and variance:

![Rolling and variance](screenshots/03_rolling_variance.png)

Calibration of the SYNTHETIC ledger to reported figures:

![Calibration](screenshots/04_calibration.png)

Lender and CFO update drafted by Claude, every number checked:

![CFO update](screenshots/05_cfo_update.png)

## Limitations

* **SYNTHETIC weekly data.** Invoices, bills, payment dates and the weekly "actuals" used for the rolling test are generated. They are calibrated to annual totals and ratios, not to ScanSource's real customer list, terms or seasonality within a quarter. Weekly results show how the method behaves, not what ScanSource's cash did.
* **Calibration targets are annual.** Balances at 2026-09-30 were not targets and land within 6% of reported (inventory is the furthest at 6.0% low).
* **Simplified covenants.** Leverage is debt less cash up to $30M over trailing EBITDA (operating income plus D&A), tested weekly rather than quarterly. Real credit agreements define EBITDA with add backs, The revolver, term loan and both covenant thresholds are verified against the 8-K and the 2026-09-30 10-Q; the $30M cash netting cap comes from the previous agreement and is not confirmed for the current one (see data/SOURCES.md). The $70.0M floor is a management choice, not a lender test.
* **No intercompany, FX or foreign entities.** ScanSource operates outside the US; all cash is treated as one US dollar pool available to the revolver.
* **Lever costs are assumptions.** The 0.25% collection incentive, the stockout share for purchase cuts and the $250,000 per risk point are stated in `config.py` and the lever table, and they drive the ranking.
* **Bad debt and payment behaviour** are fitted to one year of reported bad debt expense and a single delay scale; there is no credit model per customer.
