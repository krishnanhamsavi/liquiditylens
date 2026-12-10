# Blocked items

These need a person. Everything else ran.

## 1. LibreOffice install (resolved 2026-12-10)

Resolved: installed by hand; the formula check now runs on LibreOffice and passes. Original note below.

### Original note

`winget install --id TheDocumentFoundation.LibreOffice` downloaded and verified the installer, then stopped at "Starting package install" because Windows showed a User Account Control prompt. Only you can approve it.

Steps:
1. Approve the UAC prompt if it is still open, or run in an admin PowerShell:
   `winget install --id TheDocumentFoundation.LibreOffice -e --source winget`
2. Confirm `C:\Program Files\LibreOffice\program\soffice.exe` exists (or set `SOFFICE_PATH` in `.env`).
3. Run `.\tasks.ps1 excel`. The output line should say `recalculated with libreoffice, passed=True`, and `outputs/excel_recalc_check.json` shows `"engine": "libreoffice"`.
4. Commit the updated `outputs/excel_recalc_check.json`.

Until then the formula check uses pycel (DECISIONS.md 12).

## 2. SEC document archive needs a contact email

`data.sec.gov` (the XBRL API) works with the generic user agent in `.env`. `www.sec.gov/Archives` refuses it. To read the 8-K and 10-K credit agreement text directly, set `SEC_USER_AGENT="Your Name your@email"` in `.env` yourself. Not needed to run the project; the facts are committed in `data/calibration/scsc_facts.json`.
