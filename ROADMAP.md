# Roadmap

## 1. SEC backtest

- [x] Document the project and create the Python, configuration, and GitHub Actions structure.
- [x] Implement monthly EDGAR collection, year-over-year persistence, earnings filing dates, and adjusted-return comparisons.
- [x] Validate the report with a replay that exercises a signal, the entry and exit dates, the benchmark, and a baseline month.
- [x] Run the original cohort with live data. One 2025 holdout signal beat SPY, and both signals across the full run came from ESTC. The result remains inconclusive.
- [x] Run the 15-company expansion with the signal rule fixed. The 2025 replication produced zero signals. Fastly was the sole first-half 2026 holdout signal and beat SPY by 35.40 percentage points. Three of seven calibration signals beat SPY. [Expanded SEC run](https://github.com/data2dev/camillo_bot/actions/runs/48941941845)
- [x] Test 20 additional listed companies. The fixed rule produced 11 signals across 1,080 company-months. Two of the three 2025–June 2026 holdout signals made money and beat SPY. From 2024 forward, annual recalibration kept 1.5× every year, and both rules recorded two wins in four scored signals. The sample remains too sparse to establish a high win rate. [Completed broad SEC run](https://github.com/data2dev/camillo_bot/actions/runs/48944428953)
- [x] Replay the broad cohort with looser screens. In January 2025–June 2026, 1.25× growth found 15 additional earnings events, with 10 wins. One-month persistence found 14 additional events, with six wins. The growth variant had weaker results in 2022–24. Treat it as a research-screen candidate pending a fresh evaluation. [Sensitivity run](https://github.com/data2dev/camillo_bot/actions/runs/48983038008)
- [x] Test six sustained growth tiers and a third month of persistence on the same cohort. The tiers did not show a consistent increase in win rate. In January 2025–June 2026, the 1.25× two-month rule won 11 of 17, versus six of 13 at three months. At 1.50×, the three-month rule produced no signals in that period. The ten shared 1.25× earnings events were flagged a median of 31 days later. [Growth-tier run](https://github.com/data2dev/camillo_bot/actions/runs/48985411628)
- [x] Test 13 additional companies that qualified for a $300 million–$2 billion market-cap screen at the end of 2024. From January 2025 through June 2026, the 1.25× two-month rule won two of ten and averaged 7.89 percentage points below IWM. The 1.50× rule won none of three. [Small-cap run](https://github.com/data2dev/camillo_bot/actions/runs/48991245173)
- [x] Test 18 additional companies that qualified for a $2 billion–$10 billion screen at the end of 2024. Over the same dates, the 1.25× two-month rule won eight of 15 and averaged 3.83 percentage points above IJH. The 1.50× rule won five of eight. This selected sample performed better than the small-cap cohort against its size benchmark, with substantial losses on individual signals. [Mid-cap run](https://github.com/data2dev/camillo_bot/actions/runs/48991713508)
- [x] Test a fresh large-cap batch outside the year-end 2024 U.S. top ten. The run scored 19 of 20 candidates. Accenture lacked a qualifying point-in-time share count in EDGAR's structured data. From January 2025 through June 2026, the 1.25× two-month rule won seven of 11 and averaged 0.78 percentage points above RSP. The 1.50× rule won seven of seven and averaged 10.52 points above RSP. The two rules shared four earnings events. [Large-cap run and coverage details](https://github.com/data2dev/camillo_bot/actions/runs/48993709213)
- [x] Make 1.50× for two months the primary large-cap rule and replay its seven signals with a close-to-close entry on the session before the 8-K report date. All seven stayed profitable and beat RSP. Average stock return was 13.24%, versus 11.16% entering after the signal. This comparison uses the same exit and historical report dates. It still needs a point-in-time earnings calendar test. [Entry-timing run](https://github.com/data2dev/camillo_bot/actions/runs/48994686526)
- [x] Repeat the large-cap rules on a fresh cohort. The run covered 23 of 24 candidates; Trimble lacked a qualifying dated share count. Across 12 paired signals, the pre-earnings entry won eight and averaged +0.56% in stock return, versus five wins and +5.18% for entering after the signal. A win requires making money and beating RSP. [Replication results](https://github.com/data2dev/camillo_bot/actions/runs/48995108579)
- [ ] Test survivorship bias with a universe archived before evaluation. Keep later delisted and acquired issuers in the universe, account for their exit proceeds, and report unresolved return coverage.
- [x] Evaluate the 1.50× two-month rule across historical S&P 500 membership from January 2024 through June 2026, with only the entry before earnings. Of 220 eligible signals, 213 produced trades and 106 made money and beat RSP. Average gross stock return was +1.25%, with +0.72 percentage points versus RSP. The median trade drawdown was −3.20% and the worst was −42.45%. This run did not support a high-precision standalone alert. Caps were unverified for 1,634 issuer-months. [Full S&P 500 run](https://github.com/data2dev/camillo_bot/actions/runs/48999752419)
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
