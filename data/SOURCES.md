# Sources

All external numbers come from ScanSource, Inc. (CIK 918965) SEC filings. Retrieved 2026-12-10.

| Data | Source | Used for |
|---|---|---|
| Revenue, COGS, SG&A, operating income, D&A, interest expense, capex, lease payments, bad debt provision, interest paid, taxes paid (quarterly and FY2026) | SEC XBRL companyfacts API: https://data.sec.gov/api/xbrl/companyfacts/CIK0000918965.json | Ledger calibration, seasonality, TTM EBITDA and interest |
| AR, inventory, AP, cash, revolver drawn, current and noncurrent debt at 2026-06-30 and 2026-09-30 | Same companyfacts API (10-K for FY ended 2026-06-30, 10-Q for quarter ended 2026-09-30) | DSO, DIO, DPO targets; opening balances |
| Leverage Ratio at most 3.50x; Interest Coverage Ratio at least 3.00x; effective revolver rate 4.62% and term loan rate 4.65% at 2026-06-30 | FY2026 10-K, debt footnote: https://www.sec.gov/Archives/edgar/data/918965/000091896526000044/scsc-20260630.htm | Covenant tests, interest |
| Credit Facility Net Debt = total debt less up to $30M of unrestricted domestic cash; leverage applies at all times | FY2025 10-K: https://www.sec.gov/Archives/edgar/data/918965/000091896525000029/scsc-20250630.htm | Net debt definition |
| $400M multicurrency revolving credit facility and $100M term loan, New Credit Agreement dated 2025-12-18 | 8-K: https://www.sec.gov/Archives/edgar/data/918965/000119312525327081/d58956d8k.htm | Revolver commitment |

Notes

* The extracted values are committed in `data/calibration/scsc_facts.json` with the retrieval date. `python -m liquiditylens data --refresh` downloads them again.
* The covenant and facility values were read from search result excerpts of the filings above, because the EDGAR document archive rejects automated requests that do not declare a contact email. NEXT_STEPS.md asks for a manual check against the filings.
* Everything in `data/synthetic/` and every customer, vendor, invoice and bill is SYNTHETIC.
