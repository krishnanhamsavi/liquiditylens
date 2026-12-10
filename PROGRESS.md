# Progress

Resume: open a session in this folder and say "Continue from PROGRESS.md".

## Checklist

- [x] Phase 0: scaffold, SEC XBRL facts (ScanSource FY2026 and 2026-09-30), ratios
- [x] Phase 1: SYNTHETIC ledger calibrated within 2% (actual gaps under 0.02%), receipts engine
- [x] Phase 2: disbursements engine
- [x] Phase 3: 13WCF with revolver draw and sweep, covenant tests
- [x] Phase 4: rolling forecast (4 rolls) and timing vs permanent variance
- [x] Phase 5: scenarios and levers, ranked with the stated scoring rule
- [x] Phase 6: Excel workbook with live formulas and recalc check (LibreOffice headless, passed for all 5 scenarios), Streamlit app, Claude memo with provenance guard, CLI
- [x] Phase 7: reuse from close-copilot (terms convention, see DECISIONS.md 11)
- [x] Phase 8: README, FINDINGS, NEXT_STEPS, BLOCKED, clean clone run

## Final state (2026-12-10)

* 66 tests pass, ruff clean.
* Base: lowest liquidity $137.7M in week 4, $181.4M at week 13, no breach.
* Combined downside: $67.7M in week 12, breaches the $70.0M floor; stretch payables 10 days ranks first (+$80.6M, +5 weeks).
* Clean clone check (2026-12-10): fresh `git clone`, new .venv from requirements.txt, `python -m liquiditylens all` with no API key, 66 tests pass, ruff clean. scenario_summary.csv, levers_combined_downside.csv, rolling_accuracy.csv, 13wcf_base.csv and calibration_report.json are byte identical to the committed files. The memo used the template path (no key), which passed the number check.

## What is left

Only hand steps: NEXT_STEPS.md. No blockers left (BLOCKED.md items resolved or optional).

## Commands

```
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m liquiditylens all
.venv\Scripts\python -m streamlit run app.py
```

## Notes

* SEC EDGAR document archive blocks requests without a contact email; the XBRL API works with the generic agent in `.env`.
* LibreOffice 26.8.3 installed 2026-12-10; `.\tasks.ps1 excel` reports `recalculated with libreoffice, passed=True`.
