# Findings

All figures come from the committed run (`python -m liquiditylens all`, outputs in `outputs/`). The company is ScanSource, Inc. (NASDAQ: SCSC), a US technology distributor, as of 2026-09-30. Opening balances, the income statement, the revolver and the covenants are reported or cited. The weekly receipts and disbursements come from a SYNTHETIC ledger calibrated to the reported figures, so the weekly path is a model, not the company's actual cash.

## The CFO question

Do we have enough liquidity over the next 13 weeks, when is the tightest week, and what do we do if the downside arrives?

**Answer.** In the base case, yes, with room. Total liquidity (cash plus revolver availability, where availability is capped by the 3.50x leverage covenant) is lowest at $137.7M in week 4 (week ending 2026-10-28), which is $67.7M above the $70.0M management floor, and ends week 13 at $181.4M. Peak leverage is 2.51x against the 3.50x maximum, and interest coverage never falls below 11.7x against a 3.00x minimum. No covenant test is breached.

The single downsides are survivable. The combined downside is not. Revenue down 15%, the top 3 customers paying 15 days late and suppliers cutting terms by 10 days together push liquidity to $67.7M in week 12, $2.3M below the floor. That is the first breach, and it is the floor, not a lender covenant: leverage reaches 3.09x, still inside 3.50x. Runway before the first breach is 11 weeks.

The response is to prepare the payables lever now and keep collections in reserve. Stretching payables by 10 days alone adds $80.6M at the low point and 5 weeks of runway, which clears the shortfall by a wide margin. Drawing more on the revolver does not help, because the extra draw raises net debt above the $30M cash netting cap and pushes leverage to 3.58x.

## Scenarios

| Scenario | Lowest liquidity | Week | Week 13 liquidity | Peak leverage | Min interest coverage | First breach | Runway (of 26 weeks) |
|---|---|---|---|---|---|---|---|
| Base | $137.7M | 4 | $181.4M | 2.51x | 11.7x | none | no breach |
| Revenue down 15% | $98.0M | 12 | $99.6M | 2.76x | 9.8x | none in 13 weeks | 15 weeks |
| Top 3 customers pay 15 days late | $123.0M | 4 | $166.2M | 2.65x | 11.5x | none | no breach |
| Suppliers tighten terms by 10 days | $137.7M | 4 | $164.8M | 2.51x | 11.7x | none | no breach |
| Combined downside | $67.7M | 12 | $69.7M | 3.09x | 9.6x | week 12, liquidity floor | 11 weeks |

Runway extends each scenario to 26 weeks and counts the weeks before the first breach of any test.

Supplier terms do not move the low point because the first four weeks of purchases are already committed and their bills were issued under the old terms. The cost shows up later: week 13 liquidity is $16.6M lower than base.

## Lever ranking under the combined downside

Scoring rule: liquidity gained at the low point / (direct cost in the horizon + risk points x $250,000). A lever that creates a leverage or interest coverage breach scores zero. Each lever is measured on its own against the combined downside.

| Rank | Lever | Gain at low point | Extra runway | Direct cost | Risk points | Score |
|---|---|---|---|---|---|---|
| 1 | Stretch payables by 10 days | $80.6M | 5 weeks | $0.0M | 3 | 107.5 |
| 2 | Accelerate collections by 5 days | $54.3M | 4 weeks | $2.4M | 2 | 18.5 |
| 3 | Skip 2/10 net 30 early pay discounts | $43.3M | 4 weeks | $2.9M | 1 | 13.6 |
| 4 | Defer all capex in the horizon | $1.8M | 0 weeks | $0.0M | 1 | 7.4 |
| 5 | Cut inventory purchases 10% after committed weeks | $7.0M | 2 weeks | $1.7M | 3 | 2.9 |
| 6 | Draw $50M extra on the revolver | not viable | 0 weeks | $0.5M | 1 | 0 |

Direct costs: collections assume a 0.25% early pay incentive on accelerated receipts; skipped discounts cost the 2% not taken; cut purchases cost the gross profit on the assumed stockouts; the revolver draw costs its extra interest. Stretching payables has no direct cost in the horizon but carries the most relationship risk, which is why it has 3 risk points.

The same order holds under revenue down 15% alone (`outputs/levers_revenue_down_15.csv`).

## Forecast accuracy over four weekly rolls

The forecast was rolled forward four times against SYNTHETIC actuals that include a 3% sales shortfall and one planted late payer (C0002, 9 days late).

| Roll | Week ending | Receipts error | Disbursements error | Liquidity error |
|---|---|---|---|---|
| 1 | 2026-10-07 | +4.1% | -5.8% | +$7.0M |
| 2 | 2026-10-14 | +1.7% | +1.5% | -$3.2M |
| 3 | 2026-10-21 | -1.5% | -22.0% | +$11.5M |
| 4 | 2026-10-28 | -5.0% | +3.2% | -$4.5M |

Errors are actual minus forecast for the first week of each roll. Over the four weeks combined, receipts were forecast at $298.7M against $296.9M actual (0.6% high) and disbursements at $284.8M against $292.0M (2.5% low).

The variance engine labels each gap as timing or permanent. Week 3's large disbursement gap is $14.0M of merchandise payments that slipped into the next week, all timing. In week 4 the planted late customer appears by name: C0002 is the largest open slip at $2.0M. The sales shortfall appears as a permanent variance in invoiced sales before it reaches receipts.

## Calibration

The SYNTHETIC ledger matches ScanSource FY2026 revenue ($3,226.1M), cost of goods sold, SG&A, capex, taxes paid and interest expense to within 0.0001%. DSO is 87.09 days, DIO 68.37 and DPO 98.60, against reported 87.09, 68.37 and 98.59. The largest gap on any calibrated metric is 0.02%, inside the 2% tolerance the test enforces. Balances at 2026-09-30 were not calibration targets and land within 6% of reported (AR -2.3%, inventory -6.0%, AP -0.6%).
