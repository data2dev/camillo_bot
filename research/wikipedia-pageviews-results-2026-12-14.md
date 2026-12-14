# Wikipedia pageviews earnings backtest: results (Dec 14, 2026)

Plan: [wikipedia-pageviews-plan-2026-12-14.md](wikipedia-pageviews-plan-2026-12-14.md), committed before data collection. Data: [Actions run 49219814389](https://github.com/data2dev/camillo_bot/actions/runs/49219814389). Every event, including skips, is in [events.csv](wikipedia-pageviews-2026-12-14/events.csv); resolved articles and redirects are in [articles.csv](wikipedia-pageviews-2026-12-14/articles.csv). Rescore offline with `python -m backtest.wikipedia score research/wikipedia-pageviews-2026-12-14`.

## Summary

- **No edge.** The primary rule (7-day mean ≥ 2× the prior 28 days) fired on 4 of 245 scored earnings reports, from 3 companies. Two of four beat SPY. Under the plan, fewer than 20 signals is inconclusive.
- **Spikes are rare.** No event reached 3×. Only 8 reached 1.5×. Brand pages for established consumer companies rarely surge in the five weeks before a report.
- **The broader version is a clean null.** Year-over-year growth ≥ 1.5× fired 34 times across 11 companies. Those trades beat SPY 17 of 34 times, with a mean excess of +0.78% against +0.64% for the other reports (permutation p = 0.48).
- **No continuous relationship.** Across all 245 events, Spearman correlation of the 7-day/28-day ratio with excess return was +0.03, and with the absolute move −0.03.
- **Baseline.** Holding every report beat SPY 51% of the time, mean excess +0.70%.
- **Skips.** 55 of 309 reports were skipped by the pre-registered timing check, 52 because the 8-K report date differs from the filing date (all 20 Wingstop reports, most Lululemon and Abercrombie reports). An exploratory table that keeps those 52 when the acceptance time is clearly outside market hours gives the same answer (6 primary signals, 3 wins; year-over-year 39 signals, 19 wins).

Deviations from the plan: none in the primary analysis. The Wingstop/report-date table and the Wikimedia request throttling were added after the first run.


Events found: 309 Item 2.02 8-Ks from 15 companies, 2022-01-01 to 2026-12-11. Status counts: ambiguous_timing 3, ok 254, report_date_mismatch 52.

Excess return = stock minus SPY, entry close to exit close. Win = beat SPY.

| Rule | Scored | Signals | Companies | Signal wins | Signal mean | Signal median | Non-signal wins | Non-signal mean | All-event wins | All-event mean | Binomial p | Permutation p |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| primary: 7d mean >= 2x prior 28d (inconclusive, under 20 signals) | 245 | 4 | 3 | 2/4 (50%) | +2.66% | +3.79% | 122/241 (51%) | +0.67% | 124/245 (51%) | +0.70% | 0.688 | 0.398 |
| variant 1: 7d mean >= 1.5x (inconclusive, under 20 signals) | 245 | 8 | 5 | 4/8 (50%) | +5.47% | +3.79% | 120/237 (51%) | +0.54% | 124/245 (51%) | +0.70% | 0.637 | 0.180 |
| variant 2: 7d mean >= 3x (inconclusive, under 20 signals) | 245 | 0 | 0 | – | – | – | 124/245 (51%) | +0.70% | 124/245 (51%) | +0.70% | 1.000 | 1.000 |
| variant 3: 7d median >= 2x 28d median (inconclusive, under 20 signals) | 245 | 4 | 3 | 1/4 (25%) | -6.54% | -7.62% | 123/241 (51%) | +0.82% | 124/245 (51%) | +0.70% | 0.938 | 0.849 |
| variant 4: 28d mean >= 1.5x same 28d last year | 241 | 34 | 11 | 17/34 (50%) | +0.78% | +0.18% | 106/207 (51%) | +0.64% | 123/241 (51%) | +0.66% | 0.568 | 0.476 |
| variant 5: primary signal, hold 5 more sessions (inconclusive, under 20 signals) | 245 | 4 | 3 | 3/4 (75%) | +8.42% | +11.14% | 122/241 (51%) | +0.25% | 125/245 (51%) | +0.38% | 0.312 | 0.169 |

Exploratory (added after the first run): the pre-registered timing check skips 8-Ks whose report date differs from the filing date, which removed every Wingstop event. This table also keeps those events when the acceptance time is clearly premarket or after hours.

| Rule | Scored | Signals | Signal wins | Signal mean | Non-signal mean | Permutation p |
|---|---|---|---|---|---|---|
| primary: 7d mean >= 2x prior 28d | 297 | 6 | 3/6 (50%) | +1.52% | +1.24% | 0.485 |
| variant 1: 7d mean >= 1.5x | 297 | 10 | 5/10 (50%) | +4.23% | +1.14% | 0.243 |
| variant 2: 7d mean >= 3x | 297 | 1 | 0/1 (0%) | -11.56% | +1.29% | 0.829 |
| variant 3: 7d median >= 2x 28d median | 297 | 5 | 1/5 (20%) | -7.54% | +1.40% | 0.928 |
| variant 4: 28d mean >= 1.5x same 28d last year | 293 | 39 | 19/39 (49%) | +0.58% | +1.31% | 0.618 |
| variant 5: primary signal, hold 5 more sessions | 296 | 6 | 4/6 (67%) | +4.54% | +0.68% | 0.280 |

Across 245 scored events: Spearman(7d/28d ratio, excess return) = +0.033; Spearman(ratio, absolute excess return) = -0.025.

### Primary-rule signals

| Ticker | Filing | Entry | Exit | 7d mean | 28d mean | Ratio | Stock | SPY | Excess |
|---|---|---|---|---|---|---|---|---|---|
| ELF | 2024-08-08 | 2024-08-07 | 2024-08-09 | 415 | 179 | 2.31 | -11.51% | +2.76% | -14.27% |
| ELF | 2026-05-20 | 2026-05-19 | 2026-05-21 | 1,594 | 606 | 2.63 | +0.26% | +1.23% | -0.96% |
| CELH | 2025-08-07 | 2025-08-06 | 2025-08-07 | 1,154 | 413 | 2.79 | +17.27% | -0.08% | +17.35% |
| HIMS | 2024-05-06 | 2024-05-03 | 2024-05-07 | 500 | 235 | 2.13 | +9.68% | +1.14% | +8.54% |

### Per-company primary rule

| Ticker | Scored | Signals | All-event wins | All-event mean | Max ratio |
|---|---|---|---|---|---|
| CROX | 21 | 0 | 10/21 (48%) | -0.07% | 1.11 |
| DECK | 19 | 0 | 11/19 (58%) | +2.70% | 1.07 |
| ELF | 18 | 2 | 10/18 (56%) | +0.63% | 2.63 |
| CELH | 11 | 1 | 6/11 (55%) | +0.87% | 2.79 |
| DUOL | 20 | 0 | 11/20 (55%) | +4.31% | 1.25 |
| HIMS | 20 | 1 | 8/20 (40%) | +1.02% | 2.13 |
| RBLX | 22 | 0 | 9/22 (41%) | -4.15% | 1.32 |
| CAVA | 13 | 0 | 6/13 (46%) | +2.12% | 1.28 |
| WING | 0 | 0 | – | – | – |
| BROS | 19 | 0 | 8/19 (42%) | -2.81% | 1.21 |
| LULU | 14 | 0 | 6/14 (43%) | -4.19% | 1.55 |
| ANF | 4 | 0 | 3/4 (75%) | +15.10% | 1.87 |
| CMG | 20 | 0 | 11/20 (55%) | +1.35% | 1.13 |
| SHAK | 24 | 0 | 14/24 (58%) | +2.14% | 1.18 |
| PTON | 20 | 0 | 11/20 (55%) | +1.61% | 1.14 |
