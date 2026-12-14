# Walk-forward test of the EDGAR own-filings rule: pre-registered plan (Dec 14, 2026)

Committed before the workflow registered any live EDGAR alert. Code: `walkforward/edgar.py`, run once per Eastern day by the **Walk-forward** workflow. State: `edgar/` on the `walkforward-data` branch.

## Why

In the [EDGAR robustness tests](edgar-robustness-2026-12-14.md), counting a company's own filings (all forms) was the only variant that passed in both windows: 43 of 74 trades won in April 2024 to July 2026 (58%, +1.91 pp vs RSP, p = 0.022) and 73 of 120 in 2020 to 2023 (61%, +1.40 pp, p = 0.002), against no-signal pools of 46% and 48% ([results](results-2026-12-14.md)). The variant was chosen after seeing the in-sample data, so it has to hold on events nobody has seen.

## Rule (frozen, unchanged from addendum 1 of the robustness plan)

- **Count.** For each issuer and completed calendar month, the number of EDGAR full-text search hits for the issuer's search term in the issuer's own 10-K, 10-Q, 8-K, 20-F and 6-K documents (exhibits included), using EDGAR's entity filter. A month is counted from the 3rd of the following month, so the search index has caught up, and the count is frozen once stored.
- **Check.** Each month: the last three completed months against the same three months a year earlier. A check qualifies when current ≥ 10, prior ≥ 5 and current/prior ≥ 1.50. An alert fires on the second consecutive qualifying check, once per streak. The alert is dated the first day of the month after the last counted month, as in the backtest.
- **Trade.** The first Item 2.02 8-K filed after the alert date and within 183 days. Buy at the adjusted close of the session before the 8-K's report date. Sell at the adjusted close of the first session after it. The entry must be after the alert date.
- **Win.** A positive stock return that also beats RSP over the same closes.

## Universe (frozen method)

- **Holdings.** The equity holdings in the latest VGT N-PORT portfolio filed publicly by the first of the month, mapped to SEC issuers by ticker, by exact name or through the public OpenFIGI CUSIP lookup, the same matching as the backtest. VGT holds only Information Technology stocks, so all are treated as that sector. Alphabet and Meta are used only to rank the top ten. They are Communication Services, so they never trade, as in the backtest.
- **Size.** Market cap estimated at the prior year-end close (shares outstanding from the latest 10-K or 10-Q filed by then, times the split-consistent close). Issuers below $10B are out. Estimates are frozen for the year.
- **Top ten.** 2026 uses the dated list in `config/vgt.yaml`. Later years exclude the ten largest issuers by that year's cap estimate, the same ranking rule as the 2020 to 2023 holdout.
- **Search term.** The override in `config/backtest_cases.yaml` if the issuer has one, otherwise the SEC company name without its legal suffix. Terms are written to the monthly universe file and the count file.

## What counts

- **Signal trades:** alerts dated December 1, 2026 or later, recorded in the ledger before the trade's entry session. An alert whose entry came before it was recorded is kept as `registered_after_entry` and not counted. Alerts dated August through November 2026 fell between the discovery window and go-live, and are not tracked.
- **No-signal pool:** every Item 2.02 report with entry on or after December 15, 2026, by an issuer eligible in the month of entry, scored the same way.
- Every alert is kept with its status, including skips (`no_item_2_02_in_window`, `no_usable_report_date`, `missing_entry_or_exit_price`).

## Pass mark (same as the robustness tests)

Once at least **20** signal trades are scored: the rule shows an edge when the signal win rate is at least **10 points** above the no-signal pool and the one-sided permutation p-value (20,000 same-size draws from the pool, seed 20261214) is **below 0.05**. Before 20 trades the report says inconclusive. With roughly 30 alerts a year in the backtests, expect this to take about 8 to 10 months.

## Known limits

- Live N-PORT data lags: each monthly universe uses the latest portfolio already public, which can be two to three months old, as in the backtest.
- EDGAR full-text search counts can shift slightly as filings are re-indexed. Counts are frozen when first pulled, so a count can differ from a later re-pull.
- No position sizing, stops or filters. Addendum 2 of the robustness plan found none that helped.
