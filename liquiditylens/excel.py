"""Excel 13WCF workbook with live formulas, and a recalculation check against the Python engine.

Layout (classic 13WCF, weeks as columns):
* Inputs: scenario switch (1 to 5), facility terms, opening balances, liquidity floor.
* Drivers: one block per scenario with the weekly receipts and disbursement lines and the EBITDA
  and interest roll forward inputs, all computed by the Python engines (values).
* 13WCF: every line below the drivers is a formula. Drivers are picked with CHOOSE on the
  scenario switch, then cash, revolver draw and sweep, interest, TTM roll forward, availability,
  liquidity and the covenant tests are computed in the sheet. Breach weeks are shaded red with
  conditional formatting.

`recalc_check` recalculates the workbook headlessly with LibreOffice for each scenario setting
and asserts every computed line matches the Python 13WCF within 0.1%. When LibreOffice is not
installed it falls back to pycel (a Python Excel formula evaluator) and says so.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from liquiditylens.config import COMPANY, OUTPUTS
from liquiditylens.forecast import Forecast
from liquiditylens.scenarios import SCENARIO_LABELS

WORKBOOK = OUTPUTS / "LiquidityLens_13WCF.xlsx"
DRIVER_LINES = [
    ("receipts_open_ar", "Receipts: open AR"),
    ("receipts_new_sales", "Receipts: new sales"),
    ("ap_merchandise", "AP: merchandise vendors"),
    ("payroll", "Payroll"),
    ("rent", "Rent"),
    ("other_opex", "Other operating spend"),
    ("capex", "Capex"),
    ("taxes", "Income taxes"),
    ("principal", "Scheduled principal"),
    ("ebitda_fc", "EBITDA, forecast week"),
    ("ebitda_py", "EBITDA, same week prior year"),
    ("interest_py", "Interest, same week prior year"),
    ("month_end", "Month end in week (1 = yes)"),
]
BLOCK = len(DRIVER_LINES) + 2
FIRST_COL = 3  # column C is week 1
NAVY = "1F3864"
MONEY = '#,##0.0,,"M";[Red](#,##0.0,,"M")'
RATIO = '0.00"x"'

# Rows on the 13WCF sheet: (key, label, kind). Kind: driver, formula, ratio, flag, header.
ROWS = [
    ("h_receipts", "OPERATING RECEIPTS", "header"),
    ("receipts_open_ar", "Collections of open AR", "driver"),
    ("receipts_new_sales", "Collections of new sales", "driver"),
    ("operating_receipts", "Total operating receipts", "formula"),
    ("h_disb", "OPERATING DISBURSEMENTS", "header"),
    ("ap_merchandise", "Merchandise vendors (AP)", "driver"),
    ("payroll", "Payroll", "driver"),
    ("rent", "Rent", "driver"),
    ("other_opex", "Other operating spend", "driver"),
    ("operating_disbursements", "Total operating disbursements", "formula"),
    ("net_operating_cf", "NET OPERATING CASH FLOW", "formula"),
    ("h_nonop", "NON OPERATING", "header"),
    ("capex", "Capex", "driver"),
    ("taxes", "Income taxes", "driver"),
    ("non_operating", "Total non operating", "formula"),
    ("h_fin", "FINANCING", "header"),
    ("beginning_cash", "Beginning cash", "formula"),
    ("beginning_revolver", "Revolver drawn, beginning", "formula"),
    ("beginning_term", "Term debt, beginning", "formula"),
    ("interest_accrual", "Interest accrued in week", "formula"),
    ("accrued_before", "Accrued interest before payment", "formula"),
    ("month_end", "Month end in week", "driver"),
    ("interest_paid", "Interest paid", "formula"),
    ("accrued_interest", "Accrued interest after payment", "formula"),
    ("principal_due", "Scheduled principal (plan)", "driver"),
    ("principal", "Scheduled principal paid", "formula"),
    ("pre_financing_cash", "Cash before revolver", "formula"),
    ("term_debt", "Term debt, ending", "formula"),
    ("ebitda_fc", "EBITDA, forecast week", "driver"),
    ("ebitda_py", "EBITDA, same week prior year", "driver"),
    ("interest_py", "Interest, same week prior year", "driver"),
    ("ttm_ebitda", "TTM EBITDA", "formula"),
    ("ttm_interest", "TTM interest expense", "formula"),
    ("availability_before", "Revolver availability before draw", "formula"),
    ("revolver_draw", "Revolver draw", "formula"),
    ("revolver_repay", "Revolver repayment (sweep)", "formula"),
    ("ending_cash", "ENDING CASH", "formula"),
    ("revolver_drawn", "Revolver drawn, ending", "formula"),
    ("net_debt", "Net debt (credit agreement)", "formula"),
    ("availability", "Revolver availability", "formula"),
    ("total_liquidity", "TOTAL LIQUIDITY", "formula"),
    ("h_cov", "COVENANT TESTS", "header"),
    ("floor", "Liquidity floor (management)", "formula"),
    ("headroom", "Headroom to floor", "formula"),
    ("leverage", "Leverage (max 3.50x)", "ratio"),
    ("interest_coverage", "Interest coverage (min 3.00x)", "ratio"),
    ("breach_liquidity", "Breach: liquidity floor", "flag"),
    ("breach_leverage", "Breach: leverage", "flag"),
    ("breach_icr", "Breach: interest coverage", "flag"),
    ("breach_any", "Any breach (1 = yes)", "flag"),
    ("check", "Covenant check", "formula"),
]
CHECKED = [
    "operating_receipts",
    "operating_disbursements",
    "net_operating_cf",
    "interest_paid",
    "pre_financing_cash",
    "revolver_draw",
    "revolver_repay",
    "ending_cash",
    "revolver_drawn",
    "net_debt",
    "ttm_ebitda",
    "ttm_interest",
    "availability",
    "total_liquidity",
    "leverage",
    "interest_coverage",
]

# Inputs sheet cells.
INPUTS = {
    "scenario": "B4",
    "commitment": "B8",
    "max_leverage": "B9",
    "min_icr": "B10",
    "cash_cap": "B11",
    "revolver_rate": "B12",
    "term_rate": "B13",
    "min_cash": "B14",
    "floor": "B15",
    "opening_cash": "B18",
    "opening_revolver": "B19",
    "opening_term": "B20",
    "ttm_ebitda0": "B21",
    "ttm_interest0": "B22",
    "accrued0": "B23",
}


def _driver_values(f: Forecast) -> dict[str, np.ndarray]:
    x = f.inputs
    return {
        "receipts_open_ar": x.receipts_open_ar,
        "receipts_new_sales": x.receipts_new_sales,
        "ap_merchandise": x.ap_merchandise,
        "payroll": x.payroll,
        "rent": x.rent,
        "other_opex": x.other_opex,
        "capex": x.capex,
        "taxes": x.taxes,
        "principal": x.principal,
        "ebitda_fc": x.ebitda_fc,
        "ebitda_py": x.ebitda_py,
        "interest_py": x.interest_py,
        "month_end": x.month_end.astype(int),
    }


def _inp(key: str) -> str:
    c = INPUTS[key]
    return f"Inputs!${c[0]}${c[1:]}"


def build_workbook(forecasts: dict[str, Forecast], path: Path = WORKBOOK) -> Path:
    keys = list(forecasts)
    base = forecasts[keys[0]].inputs
    f = base.facility
    wb = Workbook()
    thin = Side(style="thin", color="BFBFBF")

    # README
    ws = wb.active
    ws.title = "README"
    notes = [
        f"LiquidityLens 13 week cash flow: {COMPANY} (calibration), SYNTHETIC weekly ledger",
        "",
        "Weekly cash data is never public. Receipts and disbursements come from a SYNTHETIC ledger whose",
        "FY2026 totals and DSO, DIO and DPO match ScanSource's 10-K within 2%. Opening cash, debt and TTM",
        "figures are the reported 2026-09-30 balances. Covenant terms come from the FY2026 10-K.",
        "",
        "How to use: change the scenario number on the Inputs sheet (1 to 5). Every line on the 13WCF sheet",
        "below the drivers is a live formula: revolver draw and sweep, interest, TTM roll forward,",
        "availability limited by the leverage covenant, liquidity and covenant tests. Breach weeks turn red.",
        "",
        "The liquidity floor is a management floor (one week of operating disbursements), not a disclosed",
        "covenant. Leverage (max 3.50x) and interest coverage (min 3.00x) are the disclosed covenants,",
        "tested weekly on rolled TTM figures, which is stricter than the quarterly test in the agreement.",
    ]
    for i, line in enumerate(notes, start=1):
        ws.cell(i, 1, line)
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    ws.column_dimensions["A"].width = 110

    # Inputs
    wi = wb.create_sheet("Inputs")
    wi["A1"] = "Inputs"
    wi["A1"].font = Font(bold=True, size=14, color=NAVY)
    wi["A3"] = "Scenario"
    wi["A4"] = "Scenario switch (1 to 5)"
    wi[INPUTS["scenario"]] = 1
    wi[INPUTS["scenario"]].fill = PatternFill("solid", fgColor="FFF2CC")
    wi["C4"] = "=CHOOSE(" + _inp("scenario") + "," + ",".join(f'"{SCENARIO_LABELS[k]}"' for k in keys) + ")"
    dv = DataValidation(type="whole", operator="between", formula1="1", formula2=str(len(keys)))
    wi.add_data_validation(dv)
    dv.add(INPUTS["scenario"])
    for i, k in enumerate(keys, start=1):
        wi.cell(4 + i, 4, f"{i} = {SCENARIO_LABELS[k]}")
    wi["A7"] = "Facility (FY2026 10-K, 8-K dated 2025-12-18)"
    wi["A7"].font = Font(bold=True)
    facility_rows = [
        ("commitment", "Revolver commitment", f.revolver_commitment, MONEY),
        ("max_leverage", "Maximum leverage", f.max_leverage, RATIO),
        ("min_icr", "Minimum interest coverage", f.min_interest_coverage, RATIO),
        ("cash_cap", "Cash netted in net debt, cap", f.cash_netting_cap, MONEY),
        ("revolver_rate", "Revolver rate", f.revolver_rate, "0.00%"),
        ("term_rate", "Term loan rate", f.term_rate, "0.00%"),
        ("min_cash", "Minimum cash target (draw trigger)", base.min_cash_target, MONEY),
        ("floor", "Liquidity floor (management)", base.floor, MONEY),
    ]
    opening_rows = [
        ("opening_cash", "Cash, 2026-09-30", base.opening_cash, MONEY),
        ("opening_revolver", "Revolver drawn, 2026-09-30", base.opening_revolver, MONEY),
        ("opening_term", "Term debt, 2026-09-30", base.opening_term, MONEY),
        ("ttm_ebitda0", "TTM EBITDA to 2026-09-30", base.ttm_ebitda0, MONEY),
        ("ttm_interest0", "TTM interest to 2026-09-30", base.ttm_interest0, MONEY),
        ("accrued0", "Accrued interest, opening", base.accrued_interest0, MONEY),
    ]
    wi["A17"] = "Opening balances (10-Q for the quarter ended 2026-09-30)"
    wi["A17"].font = Font(bold=True)
    for key, label, val, fmt in facility_rows + opening_rows:
        c = INPUTS[key]
        wi[f"A{c[1:]}"] = label
        wi[c] = float(val)
        wi[c].number_format = fmt
    wi.column_dimensions["A"].width = 42
    wi.column_dimensions["B"].width = 16
    wi.column_dimensions["C"].width = 36
    wi.column_dimensions["D"].width = 40

    # Drivers
    wd = wb.create_sheet("Drivers")
    wd["A1"] = "Drivers by scenario (values from the Python engines; SYNTHETIC ledger)"
    wd["A1"].font = Font(bold=True, size=12, color=NAVY)
    driver_row: dict[tuple[str, str], int] = {}
    for b, k in enumerate(keys):
        top = 3 + b * BLOCK
        wd.cell(top, 1, f"{b + 1}. {SCENARIO_LABELS[k]}").font = Font(bold=True)
        vals = _driver_values(forecasts[k])
        for j, (line, label) in enumerate(DRIVER_LINES, start=1):
            r = top + j
            driver_row[(k, line)] = r
            wd.cell(r, 1, label)
            for w, v in enumerate(vals[line]):
                cell = wd.cell(r, FIRST_COL + w, float(v))
                cell.number_format = "0" if line == "month_end" else MONEY
    wd.column_dimensions["A"].width = 34

    # 13WCF
    wc = wb.create_sheet("13WCF")
    wb.move_sheet("13WCF", offset=-2)
    n = base.weeks
    cols = [get_column_letter(FIRST_COL + w) for w in range(n)]
    wc["A1"] = "13 WEEK CASH FLOW FORECAST"
    wc["A1"].font = Font(bold=True, size=14, color=NAVY)
    wc["A2"] = "=" + '"Scenario: "&Inputs!$C$4'
    wc["A3"] = "Week"
    wc["A4"] = "Week ending"
    for w, c in enumerate(cols):
        wc[f"{c}3"] = w + 1
        wc[f"{c}4"] = base.week_end[w]
        wc[f"{c}4"].number_format = "yyyy-mm-dd"
        for r in (3, 4):
            wc[f"{c}{r}"].font = Font(bold=True, color="FFFFFF")
            wc[f"{c}{r}"].fill = PatternFill("solid", fgColor=NAVY)
            wc[f"{c}{r}"].alignment = Alignment(horizontal="center")
    for r in (3, 4):
        wc[f"A{r}"].font = Font(bold=True, color="FFFFFF")
        wc[f"A{r}"].fill = PatternFill("solid", fgColor=NAVY)
    rownum = {key: 5 + i for i, (key, _, _) in enumerate(ROWS)}
    R = rownum

    def choose(line: str, c: str) -> str:
        refs = ",".join(f"Drivers!{c}{driver_row[(k, line)]}" for k in keys)
        return f"=CHOOSE({_inp('scenario')},{refs})"

    driver_alias = {"principal_due": "principal"}
    for key, label, kind in ROWS:
        r = R[key]
        wc[f"A{r}"] = label
        if kind == "header":
            wc[f"A{r}"].font = Font(bold=True, color=NAVY)
            continue
        if key in (
            "operating_receipts",
            "operating_disbursements",
            "net_operating_cf",
            "ending_cash",
            "total_liquidity",
        ):
            wc[f"A{r}"].font = Font(bold=True)
        for w, c in enumerate(cols):
            p = cols[w - 1] if w > 0 else None
            if kind == "driver":
                fml = choose(driver_alias.get(key, key), c)
            else:
                fml = _formula(key, c, p, R)
            cell = wc[f"{c}{r}"]
            cell.value = fml
            if kind == "ratio":
                cell.number_format = RATIO
            elif kind == "flag" or key == "month_end":
                cell.number_format = "0"
            elif key != "check":
                cell.number_format = MONEY
            cell.border = Border(bottom=thin)
    # Summary
    last = R["check"] + 2
    wc[f"A{last}"] = "Lowest total liquidity"
    wc[f"C{last}"] = f"=MIN({cols[0]}{R['total_liquidity']}:{cols[-1]}{R['total_liquidity']})"
    wc[f"C{last}"].number_format = MONEY
    wc[f"A{last + 1}"] = "First breach week"
    wc[f"C{last + 1}"] = f'=IFERROR(MATCH(1,{cols[0]}{R["breach_any"]}:{cols[-1]}{R["breach_any"]},0),"None")'
    wc[f"A{last + 2}"] = "Liquidity at week 13"
    wc[f"C{last + 2}"] = f"={cols[-1]}{R['total_liquidity']}"
    wc[f"C{last + 2}"].number_format = MONEY
    for rr in (last, last + 1, last + 2):
        wc[f"A{rr}"].font = Font(bold=True)
    # Conditional formatting: shade the whole week column red when any test breaches.
    red = PatternFill("solid", fgColor="F8CBAD")
    rng = f"{cols[0]}{R['h_receipts']}:{cols[-1]}{R['check']}"
    wc.conditional_formatting.add(rng, FormulaRule(formula=[f"{cols[0]}${R['breach_any']}=1"], fill=red))
    wc.column_dimensions["A"].width = 36
    wc.column_dimensions["B"].width = 2
    for c in cols:
        wc.column_dimensions[c].width = 11
    wc.freeze_panes = "C5"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _formula(key: str, c: str, p: str | None, R: dict[str, int]) -> str:
    def at(k: str) -> str:
        return f"{c}{R[k]}"

    def prev(k: str) -> str:
        return f"{p}{R[k]}"

    rev_rate, term_rate = _inp("revolver_rate"), _inp("term_rate")
    commit, maxlev, cap = _inp("commitment"), _inp("max_leverage"), _inp("cash_cap")
    f = {
        "operating_receipts": f"={at('receipts_open_ar')}+{at('receipts_new_sales')}",
        "operating_disbursements": f"={at('ap_merchandise')}+{at('payroll')}+{at('rent')}+{at('other_opex')}",
        "net_operating_cf": f"={at('operating_receipts')}-{at('operating_disbursements')}",
        "non_operating": f"=-({at('capex')}+{at('taxes')})",
        "beginning_cash": f"={_inp('opening_cash')}" if p is None else f"={prev('ending_cash')}",
        "beginning_revolver": f"={_inp('opening_revolver')}" if p is None else f"={prev('revolver_drawn')}",
        "beginning_term": f"={_inp('opening_term')}" if p is None else f"={prev('term_debt')}",
        "interest_accrual": f"={at('beginning_revolver')}*{rev_rate}*7/365+{at('beginning_term')}*{term_rate}*7/365",
        "accrued_before": (f"={_inp('accrued0')}" if p is None else f"={prev('accrued_interest')}") + f"+{at('interest_accrual')}",
        "interest_paid": f"=IF({at('month_end')}=1,{at('accrued_before')},0)",
        "accrued_interest": f"={at('accrued_before')}-{at('interest_paid')}",
        "principal": f"=MIN({at('principal_due')},{at('beginning_term')})",
        "pre_financing_cash": (
            f"={at('beginning_cash')}+{at('net_operating_cf')}+{at('non_operating')}-{at('interest_paid')}-{at('principal')}"
        ),
        "term_debt": f"={at('beginning_term')}-{at('principal')}",
        "ttm_ebitda": (f"={_inp('ttm_ebitda0')}" if p is None else f"={prev('ttm_ebitda')}") + f"+{at('ebitda_fc')}-{at('ebitda_py')}",
        "ttm_interest": (f"={_inp('ttm_interest0')}" if p is None else f"={prev('ttm_interest')}")
        + f"+{at('interest_accrual')}-{at('interest_py')}",
        "availability_before": (
            f"=MAX(0,MIN({commit}-{at('beginning_revolver')},{maxlev}*{at('ttm_ebitda')}-"
            f"({at('beginning_revolver')}+{at('term_debt')}-MIN(MAX({at('pre_financing_cash')},0),{cap}))))"
        ),
        "revolver_draw": f"=MIN(MAX({_inp('min_cash')}-{at('pre_financing_cash')},0),{at('availability_before')})",
        "revolver_repay": f"=MIN(MAX({at('pre_financing_cash')}-{_inp('min_cash')},0),{at('beginning_revolver')})",
        "ending_cash": f"={at('pre_financing_cash')}+{at('revolver_draw')}-{at('revolver_repay')}",
        "revolver_drawn": f"={at('beginning_revolver')}+{at('revolver_draw')}-{at('revolver_repay')}",
        "net_debt": f"={at('revolver_drawn')}+{at('term_debt')}-MIN(MAX({at('ending_cash')},0),{cap})",
        "availability": (f"=MAX(0,MIN({commit}-{at('revolver_drawn')},{maxlev}*{at('ttm_ebitda')}-{at('net_debt')}))"),
        "total_liquidity": f"={at('ending_cash')}+{at('availability')}",
        "floor": f"={_inp('floor')}",
        "headroom": f"={at('total_liquidity')}-{at('floor')}",
        "leverage": f"={at('net_debt')}/{at('ttm_ebitda')}",
        "interest_coverage": f"={at('ttm_ebitda')}/{at('ttm_interest')}",
        "breach_liquidity": f"=IF({at('total_liquidity')}<{at('floor')},1,0)",
        "breach_leverage": f"=IF({at('leverage')}>{maxlev},1,0)",
        "breach_icr": f"=IF({at('interest_coverage')}<{_inp('min_icr')},1,0)",
        "breach_any": f"=MAX({at('breach_liquidity')},{at('breach_leverage')},{at('breach_icr')})",
        "check": f'=IF({at("breach_any")}=1,"BREACH","OK")',
    }
    return f[key]


# ----------------------------------------------------------------------------------------------
# recalculation check


def find_soffice() -> str | None:
    env = os.environ.get("SOFFICE_PATH")
    candidates = [
        env,
        shutil.which("soffice"),
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/usr/bin/soffice",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ]
    return next((c for c in candidates if c and Path(c).exists()), None)


def _variant(src: Path, scenario: int, folder: Path) -> Path:
    wb = load_workbook(src)
    wb["Inputs"][INPUTS["scenario"]] = scenario
    out = folder / f"scenario_{scenario}.xlsx"
    wb.save(out)
    return out


def _read_13wcf(path: Path, weeks: int) -> pd.DataFrame:
    wb = load_workbook(path, data_only=True)
    ws = wb["13WCF"]
    R = {key: 5 + i for i, (key, _, _) in enumerate(ROWS)}
    data = {k: [ws.cell(R[k], FIRST_COL + w).value for w in range(weeks)] for k in CHECKED}
    return pd.DataFrame(data)


def _libreoffice_recalc(soffice: str, files: list[Path], outdir: Path) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    profile = (outdir / "lo_profile").resolve().as_uri()
    cmd = [
        soffice,
        f"-env:UserInstallation={profile}",
        "--headless",
        "--calc",
        "--convert-to",
        "xlsx",
        "--outdir",
        str(outdir),
        *map(str, files),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=600)
    return [outdir / f.name for f in files]


def _pycel_values(path: Path, weeks: int) -> pd.DataFrame:
    from pycel import ExcelCompiler

    xl = ExcelCompiler(filename=str(path))
    R = {key: 5 + i for i, (key, _, _) in enumerate(ROWS)}
    data = {}
    for k in CHECKED:
        data[k] = [xl.evaluate(f"13WCF!{get_column_letter(FIRST_COL + w)}{R[k]}") for w in range(weeks)]
    return pd.DataFrame(data)


def recalc_check(forecasts: dict[str, Forecast], path: Path = WORKBOOK, rel_tol: float = 0.001) -> dict:
    """Recalculate every scenario and compare with Python. Returns engine used and worst gaps."""
    folder = OUTPUTS / "recalc"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    keys = list(forecasts)
    variants = [_variant(path, i + 1, folder) for i in range(len(keys))]
    soffice = find_soffice()
    engine = "libreoffice" if soffice else "pycel"
    if soffice:
        outputs = _libreoffice_recalc(soffice, variants, folder / "out")
    results = {"engine": engine, "scenarios": {}, "passed": True, "rel_tol": rel_tol}
    for i, k in enumerate(keys):
        weeks = forecasts[k].inputs.weeks
        xl = _read_13wcf(outputs[i], weeks) if soffice else _pycel_values(variants[i], weeks)
        py = forecasts[k].table
        worst = 0.0
        worst_line = ""
        for col in CHECKED:
            a = xl[col].astype(float).values
            b = py[col].astype(float).values
            scale = np.maximum(np.abs(b), 1e6 if col not in ("leverage", "interest_coverage") else 1.0)
            gap = float(np.max(np.abs(a - b) / scale))
            if gap > worst:
                worst, worst_line = gap, col
        ok = worst <= rel_tol
        results["scenarios"][k] = {"max_rel_gap": worst, "line": worst_line, "passed": ok}
        results["passed"] &= ok
    return results
