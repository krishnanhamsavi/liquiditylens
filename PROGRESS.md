# Progress

Resume: open a session in this folder and say "Continue from PROGRESS.md".

## Checklist

- [x] Phase 0: scaffold, SEC XBRL facts (ScanSource FY2026 and 2026-09-30), ratios
- [x] Phase 1: SYNTHETIC ledger calibrated within 2% (actual gaps under 0.02%), receipts engine
- [x] Phase 2: disbursements engine
- [x] Phase 3: 13WCF with revolver draw and sweep, covenant tests
- [ ] Phase 4: rolling forecast and variance
- [ ] Phase 5: scenarios and levers (engine written in `scenarios.py`, tests and outputs pending)
- [ ] Phase 6: Excel workbook with live formulas and LibreOffice check, Streamlit app, Claude memo
- [x] Phase 7: reuse from close-copilot (terms convention, see DECISIONS.md 11)
- [ ] Phase 8: README, FINDINGS, clean clone run

## Commands

```
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
```

## Notes

* SEC EDGAR document archive blocks requests without a contact email; the XBRL API works with the generic agent in `.env`.
* LibreOffice install via winget was started in the background on 2026-12-10.
