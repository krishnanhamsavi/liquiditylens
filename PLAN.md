# LiquidityLens build plan

Question: does the company breach its liquidity floor or its leverage covenant in the next 13 weeks, under what conditions, and which levers buy the most runway?

Calibration company: ScanSource, Inc. (NASDAQ: SCSC, CIK 918965), a specialty technology distributor. FY2026 (July 2025 to June 2026) 10-K figures and the September 30, 2026 10-Q balances anchor the synthetic ledger. Forecast start: October 1, 2026.

## Phases

| Phase | What | Main files | Tests |
|---|---|---|---|
| 0 | Scaffold, SEC XBRL pull, ratios (DSO, DIO, DPO, CCC) | `liquiditylens/sec.py`, `data/calibration/scsc_facts.json`, `data/SOURCES.md` | `tests/test_sec.py` (ratio math, quarter derivation) |
| 1a | Synthetic ledger calibrated to FY2026 within 2% | `liquiditylens/ledger.py` | `tests/test_calibration.py` |
| 1b | Receipts engine: aging, collection curves, new sales with seasonality, bad debt | `liquiditylens/receipts.py` | `tests/test_receipts.py` (hand made curves) |
| 2 | Disbursements engine: AP terms incl. 2/10 net 30, payroll, rent, capex, interest, principal, tax | `liquiditylens/disbursements.py`, `liquiditylens/terms.py` | `tests/test_disbursements.py`, `tests/test_terms.py` |
| 3 | 13WCF with revolver auto draw and sweep, covenant tests, first breach week | `liquiditylens/forecast.py` | `tests/test_forecast.py` (draw logic, covenant math on toy inputs) |
| 4 | Four weekly rolls against SYNTHETIC actuals, variance with timing vs permanent | `liquiditylens/rolling.py` | `tests/test_rolling.py` |
| 5 | Scenarios and levers, runway on a 26 week extension, lever ranking | `liquiditylens/scenarios.py` | `tests/test_scenarios.py` |
| 6 | Excel 13WCF with live formulas and LibreOffice recalculation check; Streamlit app; Claude memo with number provenance guard | `liquiditylens/excel.py`, `app.py`, `liquiditylens/memo.py`, `liquiditylens/provenance.py` | `tests/test_excel.py`, `tests/test_provenance.py` |
| 7 | Reuse from ../close-copilot (terms convention and discount window rule) | `liquiditylens/terms.py`, DECISIONS.md | covered by phase 2 tests |
| 8 | README, FINDINGS, clean clone run | `README.md`, `FINDINGS.md`, `NEXT_STEPS.md` | full suite |

## Commands

`make setup`, `make data`, `make test`, `make app` (Windows without make: `.\tasks.ps1 setup|data|test|app`).
