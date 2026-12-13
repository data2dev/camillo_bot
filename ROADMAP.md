# Roadmap

## 1. SEC backtest

### Current baseline and next steps

- [x] Document the $10B+ VGT baseline. Check for 1.50× year-over-year EDGAR mention growth across three completed months on two consecutive monthly checks. Buy at the close of the trading session before earnings and sell at the close of the first session after. The historical replay uses the company's 8-K Item 2.02 report date as the earnings proxy. [Baseline and replay guide](https://github.com/data2dev/camillo_bot/blob/f64abf2145ba58e8c75e5e358a9a241a1993bcdb/research/vgt-earnings-baseline.md)
- [x] Reproduce the April 2024–July 2026 historical result. Of 43 scored trades, 28 gained and beat RSP. Compounding the 31 equal-weight trade windows produced a gross return of +177.97%. [Reproduction run](https://github.com/data2dev/camillo_bot/actions/runs/49079983830)
- [x] Save the reference holdings, filing counts, and trades in the `vgt-universe` and `vgt-backtest` Actions artifacts used for replay. [Reference artifacts](https://github.com/data2dev/camillo_bot/actions/runs/49050456025)
- [ ] Bring the baseline implementation and replay guide from `codex/sec-tech-sizing` onto `main`. The guide merged into the sizing branch in [PR #10](https://github.com/data2dev/camillo_bot/pull/10).
- [ ] Preserve the reference artifacts in durable storage before the Actions copies expire on March 13, 2027.
- [ ] Verify the earnings schedule with announcements archived before entry. The historical replay timed trades from the 8-K report date.
- [ ] Run the fixed baseline on alerts beyond the April 2024–July 2026 study period and report the new trades, ambiguous company mentions, missing coverage, and drawdown.

### Earlier milestones

- [x] Document the project and create the Python, configuration, and GitHub Actions structure.
- [x] Implement monthly EDGAR collection, year-over-year persistence, earnings filing dates, and adjusted-return comparisons.
- [x] Validate the report with a replay that exercises a signal, the entry and exit dates, the benchmark, and a baseline month.
- [x] Run the original cohort with live data. One 2025 holdout signal beat SPY, and both signals across the full run came from ESTC. The result remains inconclusive.
- [x] Run the 15-company expansion with the signal rule fixed. The 2025 replication produced zero signals. Fastly was the only scored signal in the first-half 2026 holdout and beat SPY by 35.40 percentage points. [Expanded SEC run](https://github.com/data2dev/camillo_bot/actions/runs/48941941845)

## 2. YouTube backtest

- [ ] Select and record dated video IDs for Medicube, Labubu, Dubai chocolate, and Barbie, plus comparable controls. Fix the selection rules and observation deadlines before evaluating the cases.
- [ ] Collect comment text and original timestamps with the YouTube Data API. Track videos with missing or disabled comments and the limitations of surviving comments.
- [ ] Measure weekly purchase intent, scarcity, event plans, and bearish phrases against each case's baseline. Test case-insensitive matching, normalization, and brand/phrase co-occurrence.
- [ ] Check timing and compare alert and reject cases. Report early detections, false alerts, misses, and missing data.

## 3. Build the rest if both backtests support the approach

- [ ] Add the corroborating data sources case by case, starting with Wikipedia pageviews and developer adoption metrics.
- [ ] Add point-in-time company mapping and materiality, earnings windows, organic activity and competing-explanation checks, and a manual consensus assessment.
- [ ] Run candidate scoring before enabling the daily GitHub Actions schedule. Send rare GitHub Issue alerts with source evidence and a human verification checklist, plus a weekly watchlist summary.
- [ ] Explore automated consensus, bearish and exit signals, and cross-language sources once the core checks are working.
