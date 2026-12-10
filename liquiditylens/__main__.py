"""Command line pipeline: python -m liquiditylens data|run|excel|memo|all."""

from __future__ import annotations

import argparse
import json

import pandas as pd

from liquiditylens.config import OUTPUTS, RAW
from liquiditylens.excel import build_workbook, recalc_check
from liquiditylens.ledger import Ledger, calibration_report, generate
from liquiditylens.memo import draft_memo, memo_facts
from liquiditylens.receipts import aging
from liquiditylens.rolling import four_week_check, run_rolling
from liquiditylens.scenarios import run_scenarios, scenarios, size_levers


def _dump(obj, name: str) -> None:
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    (OUTPUTS / name).write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def cmd_data(refresh: bool = False) -> None:
    if refresh or (RAW / "companyfacts_918965.json").exists():
        from liquiditylens.sec import build_facts

        build_facts(refresh=refresh)
    ledger = generate()
    ledger.save()
    rep = calibration_report(ledger)
    _dump(rep, "calibration_report.json")
    worst = max(abs(r["gap_pct"]) for r in rep["fy2026"].values())
    print(f"SYNTHETIC ledger: {len(ledger.invoices):,} invoices, {len(ledger.bills):,} bills; worst calibration gap {worst:.4%}")


def _load() -> Ledger:
    try:
        return Ledger.load()
    except FileNotFoundError:
        cmd_data()
        return Ledger.load()


def cmd_run() -> dict:
    ledger = _load()
    out, summary = run_scenarios(ledger)
    summary.to_csv(OUTPUTS / "scenario_summary.csv", index=False)
    for k, f in out.items():
        f.table.to_csv(OUTPUTS / f"13wcf_{k}.csv", index=False)
    scen = scenarios(ledger)
    lv_down = size_levers(ledger, scen["combined_downside"])
    lv_down.to_csv(OUTPUTS / "levers_combined_downside.csv", index=False)
    lv_rev = size_levers(ledger, scen["revenue_down_15"])
    lv_rev.to_csv(OUTPUTS / "levers_revenue_down_15.csv", index=False)
    roll = run_rolling(ledger)
    roll.accuracy.to_csv(OUTPUTS / "rolling_accuracy.csv", index=False)
    roll.variance.to_csv(OUTPUTS / "rolling_variance.csv", index=False)
    roll.paths.to_csv(OUTPUTS / "rolling_paths.csv", index=False)
    _dump(roll.reasons, "rolling_reasons.json")
    aging(ledger.invoices, "2026-09-30").to_csv(OUTPUTS / "ar_aging_2026_09_30.csv", index=False)
    base = out["base"]
    results = {
        "floor": base.inputs.floor,
        "scenarios": summary.to_dict(orient="records"),
        "levers_combined_downside": lv_down.drop(columns=["cost_rule"]).to_dict(orient="records"),
        "levers_combined_downside_base_runway": lv_down.attrs["base_runway"],
        "rolling_accuracy": roll.accuracy.to_dict(orient="records"),
        "rolling_four_week": four_week_check(roll),
        "rolling_reasons": roll.reasons,
        "late_customer_planted": ledger.params["late_customer_id"],
    }
    _dump(results, "results.json")
    print(summary[["scenario", "min_liquidity", "trough_week", "week13_liquidity", "max_leverage", "first_breach_week"]])
    print(lv_down[["rank", "lever", "trough_gain", "extra_runway_weeks", "direct_cost", "score", "viable"]])
    return {"out": out, "summary": summary, "levers": lv_down}


def cmd_excel(ctx: dict | None = None) -> dict:
    ctx = ctx or cmd_run()
    path = build_workbook(ctx["out"])
    check = recalc_check(ctx["out"], path)
    _dump(check, "excel_recalc_check.json")
    print(f"Workbook {path.name}: recalculated with {check['engine']}, passed={check['passed']}")
    return check


def cmd_memo(ctx: dict | None = None) -> None:
    ctx = ctx or cmd_run()
    facts = memo_facts(ctx["out"], ctx["summary"], ctx["levers"])
    r = draft_memo(facts)
    (OUTPUTS / "lender_cfo_update.md").write_text(r.text + "\n", encoding="utf-8")
    _dump({"source": r.source, "attempts": r.attempts, "model": r.model, "unmatched": r.unmatched}, "memo_meta.json")
    _dump(facts, "memo_facts.json")
    print(f"Memo written by {r.source} after {r.attempts} attempt(s); unmatched numbers: {r.unmatched}")


def main() -> None:
    p = argparse.ArgumentParser(prog="liquiditylens")
    p.add_argument("command", choices=["data", "run", "excel", "memo", "all"])
    p.add_argument("--refresh", action="store_true", help="download SEC companyfacts again")
    a = p.parse_args()
    try:
        import truststore

        truststore.inject_into_ssl()
    except ImportError:
        pass
    pd.set_option("display.width", 200)
    if a.command == "data":
        cmd_data(a.refresh)
    elif a.command == "run":
        cmd_run()
    elif a.command == "excel":
        cmd_excel()
    elif a.command == "memo":
        cmd_memo()
    else:
        cmd_data(a.refresh)
        ctx = cmd_run()
        cmd_excel(ctx)
        cmd_memo(ctx)


if __name__ == "__main__":
    main()
