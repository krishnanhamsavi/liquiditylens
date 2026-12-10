# Decisions

Each entry: the choice, the alternatives, and why.

## 1. Calibration company: ScanSource, Inc. (SCSC)

Shortlist (all US listed distributors with large receivables, inventory and payables and a revolving credit facility):

| Candidate | Why considered | Outcome |
|---|---|---|
| ScanSource (SCSC), specialty technology distributor, FY ends June 30 | Revenue $3.2B, AR $770M, inventory $522M, AP $753M at 2026-06-30; $400M revolver; leverage and interest coverage covenants disclosed | **Chosen** |
| MRC Global (MRC), pipe, valve and fittings distributor | ABL revolver, working capital heavy | XBRL facts stop at the 2025-09-30 10-Q (merger with DNOW), so no current balance sheet to anchor a forecast |
| SpartanNash (SPTN), grocery distributor and retailer | $1B+ ABL revolver, large inventory | XBRL facts stop at the 2025-07-12 10-Q (taken private), same problem |

ScanSource also has the most interesting liquidity position of the three: revolver drawn rose from $0 at 2026-06-30 to $231.9M at 2026-09-30 while cash fell from $88.4M to $45.9M (10-Q), so the question "do we breach in 13 weeks" is live rather than academic.

## 2. Which covenant is the "minimum liquidity covenant"

ScanSource's credit agreement discloses two financial covenants: Leverage Ratio of at most 3.50x and Interest Coverage Ratio of at least 3.00x (FY2026 10-K). It does not disclose a minimum liquidity covenant. Alternatives: invent a lender covenant, or use only the disclosed tests. Choice: test both disclosed covenants every week, and add a **management liquidity floor** that is labelled as such everywhere. The floor is computed, not picked: average weekly operating disbursements in the base forecast rounded up to the next $5M ($70M), meaning the company can fund one full week of outflows with zero receipts. It is computed once and held fixed for every scenario, lever and roll so results are comparable.

## 3. Revolver availability is limited by the leverage covenant

Availability = min(undrawn commitment, 3.50 x TTM EBITDA less net debt). Alternative: undrawn commitment only. At 2026-09-30 the undrawn commitment is $168M but leverage room is about $80M, so ignoring the covenant would overstate liquidity by roughly $88M. Net debt follows the credit agreement definition (total debt less up to $30M of unrestricted domestic cash; I cannot split domestic from foreign cash, so all cash is treated as domestic, which slightly flatters net debt).

## 4. Covenants tested weekly on rolled TTM figures

The agreement tests interest coverage at quarter ends; the FY2025 10-K said leverage applies "at all times". Choice: compute both every week on a pro forma basis (TTM EBITDA = reported TTM at 2026-09-30, plus each forecast week, less the same week a year earlier spread evenly from the reported quarter). Weekly testing is stricter than quarterly and is flagged as a simplification.

## 5. Facility size from the 8-K, not XBRL

XBRL has the drawn balance but no commitment size for the new agreement. The December 18, 2025 8-K states a $400M revolver and a $100M term loan. SEC's EDGAR archive refused automated document requests without a contact email, so the figures were taken from search result excerpts of the 8-K and the FY2026 10-K (URLs in data/SOURCES.md). The values are hard coded in `config.py` with citations. They were later verified against the filing text (see 15).

## 6. Synthetic ledger calibration by bisection on three behaviour parameters

Alternatives: hand tune parameters, or fit a full distribution of payment behaviour. Choice: quarterly revenue, COGS and SG&A are matched exactly by normalising generated amounts per quarter; DSO, DIO and DPO are matched by solving one monotone parameter each (customer delay scale, inventory days of forward cover, vendor payment shift) with common random numbers so bisection converges. Result: all calibration targets within 0.02%. The 2026-09-30 balances were not targeted; the ledger lands within 2.4% (AR), 6.0% (inventory) and 0.6% (AP) of the 10-Q, which is an out of sample check on the behaviour model.

## 7. Collection curves: amount weighted Kaplan Meier, not simple averages

Alternatives: average days to pay, or the empirical share of each invoice cohort collected by week k. Both bias toward fast payers because recent invoices that are still open are dropped or counted as unpaid. Kaplan Meier treats open invoices as censored at their age, so they inform early lags without biasing later ones. Customers with at least 40 paid invoices in the last year get their own curve (122 of 600); the rest share a curve by payment terms. Written off invoices never leave the risk set, so the never paid tail of the curve is the bad debt assumption, estimated rather than assumed.

## 8. Open invoices use the curve conditional on their age

An invoice 15 days old has already survived the first 15 days, so its expected receipts are the curve beyond day 15 divided by the share still unpaid at day 15. This is what makes the aging buckets matter: a 60 day old invoice from a usually prompt payer is treated as likely uncollectable, not as about to pay.

## 9. Purchases keep inventory days of cover constant, with four committed weeks

Alternatives: purchases equal COGS, or a fixed purchase budget. Choice: purchases top inventory back to today's days of forward COGS cover. Weeks 1 to 4 are committed purchase orders and do not respond to a revenue shock; from week 5 purchases follow the lower forecast. Without the commitment, a revenue drop would immediately cut purchases and look like it improves cash, which is not how distributors experience a downturn.

## 10. Lever scoring rule

score = trough liquidity gained / (direct cost in the horizon + risk points x $250,000). Alternatives: rank by dollars only (ignores cost and relationships) or by a weighted scorecard (opaque). The ratio keeps units in dollars, makes the relationship cost explicit and arguable, and never divides by zero because every lever has at least one risk point. A lever that creates a leverage or interest coverage breach the scenario does not already have scores zero (this catches "draw the revolver", which adds cash but pushes net debt over 3.50x once the cash exceeds the $30M netting cap).

## 11. Reuse from close-copilot (Phase 7)

`../close-copilot` exists on this machine. Its matching engine reconciles bank, sub-ledger and GL lines, which this project does not need. Reused: the vendor terms string convention ("NET30", "2/10 NET30") and the discount window rule (eligible when paid within the discount days of the bill date) from `close_copilot/generate/ap.py`, ported into `liquiditylens/terms.py` with tests. Not imported as a dependency, so this repo runs on its own.

## 12. Formula check engine: LibreOffice first, pycel as a fallback

The prompt asks for a headless LibreOffice recalculation. LibreOffice was installed with winget during the run, but the installer waits on a Windows administrator prompt that only the owner can approve, so it was not available overnight. Alternatives: skip the check, or compare against values openpyxl cached (openpyxl writes no cached values, so that proves nothing). Choice: `recalc_check` uses LibreOffice when `soffice` is found and otherwise evaluates the saved formulas with pycel, an independent Python formula engine. Both read the formulas in the file, not the Python numbers. The first committed result used pycel; after LibreOffice was installed the committed result is from LibreOffice, with the same outcome (largest gap about 1e-14).

## 13. Recalc tolerance: 0.1% relative, with a $1M scale floor

A pure relative test fails on lines that are near zero (a $3 rounding difference on a $1,000 revolver repayment is 0.3%). Each gap is divided by max(|Python value|, $1M) for money lines and by the value itself for ratios. Observed gaps are about 1e-14, so the tolerance is not what makes the check pass.

## 14. Memo guard: facts table in, every number checked, one retry, then a template

Alternatives: let the model see the whole forecast table (more numbers it could misquote), or check only dollar amounts. Choice: `memo_facts` builds a small table of rounded display values, the model may use only those, and `provenance.check` extracts every number (dollars, millions, percents, ratios, plain counts, dates) and requires a match within the precision the text wrote. Percents only match percent facts, so "12%" cannot borrow the week number 12. A failed draft is regenerated once with the unmatched numbers named; a second failure, a refusal or an API error uses the template, which passes the same check in tests. Model comes from `ANTHROPIC_MODEL` (default `claude-opus-5-5`).

## 15. Facility terms: search excerpts first, then verified against filing text

SEC's document archive refused the generic research user agent, and sending a personal email in the agent was blocked by a privacy rule on this machine. Revolver size ($400M), term loan ($100M), 3.50x maximum leverage and 3.00x minimum interest coverage were first taken from web search excerpts of the 8-K and 10-K. On 2026-12-10 all four were verified against the filed text through SEC EDGAR full-text search, which returns the matching sentences without fetching the archive: the 8-K and its Exhibit 10.1 for the facility sizes, and the 2026-09-30 10-Q for both covenant thresholds. The $30M cash netting cap remains from the FY2025 10-K (previous agreement); without a cap the model would show more availability, so keeping it is the conservative choice.
