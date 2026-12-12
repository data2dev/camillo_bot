# Roadmap

## 1. SEC backtest

- [x] Document the project and create the Python, configuration, and GitHub Actions structure.
- [x] Implement monthly EDGAR collection, year-over-year persistence, earnings filing dates, and adjusted-return comparisons.
- [x] Validate the report with a replay that exercises a signal, the entry and exit dates, the benchmark, and a baseline month.
- [x] Run the original cohort with live data. One 2025 holdout signal beat SPY, and both signals across the full run came from ESTC. The result remains inconclusive.
- [x] Run the 15-company expansion with the signal rule fixed. The 2025 replication produced zero signals. Fastly was the sole first-half 2026 holdout signal and beat SPY by 35.40 percentage points. Three of seven calibration signals beat SPY. [Expanded SEC run](https://github.com/data2dev/camillo_bot/actions/runs/48941941845)
- [ ] Test 20 additional listed companies and compare the fixed threshold with annual recalibration using only trades that had already closed when each decision was made.
- [ ] Investigate ambiguous company mentions and verify release dates for any candidate signals before interpreting lead time. Treat a sparse holdout as inconclusive.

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
