# Wikipedia pageviews earnings backtest: pre-registered plan (Dec 14, 2026)

This file was committed before any pageview, price or earnings data for this study was collected. The companies, articles, rule, variants and statistics below are fixed. Anything added after the first run is labeled as exploratory in the results file.

## Question

Does a short-term surge in English Wikipedia pageviews for a company's main consumer brand, measured before an earnings release, predict a positive stock return through the earnings reaction, relative to SPY? Wikipedia pageviews stand in for Google Trends because they are free, daily, absolute (not rescaled per query) and available back to 2015.

## Universe (fixed)

Fifteen U.S. 8-K filers whose results depend mostly on one consumer brand or product. Each article title is a seed. The collector resolves it to the current canonical article and adds the views of every main-namespace redirect to that article, so renames and alternate spellings are counted once. If the first seed does not exist, the next one is used. The resolved titles and redirect counts are recorded in the output.

| Ticker | Company | Brand measured | Seed article titles (first existing wins) |
|---|---|---|---|
| CROX | Crocs | Crocs | Crocs |
| DECK | Deckers Outdoor | Hoka + UGG (two articles, summed) | Hoka (company) / Hoka One One; UGG (brand) / Ugg (brand) |
| ELF | e.l.f. Beauty | e.l.f. | E.l.f. Cosmetics / E.l.f. Beauty |
| CELH | Celsius Holdings | Celsius drink | Celsius Holdings |
| DUOL | Duolingo | Duolingo | Duolingo |
| HIMS | Hims & Hers Health | Hims & Hers | Hims & Hers Health |
| RBLX | Roblox | Roblox platform | Roblox |
| CAVA | Cava Group | Cava | Cava (restaurant) / Cava Group / Cava (restaurant chain) |
| WING | Wingstop | Wingstop | Wingstop |
| BROS | Dutch Bros | Dutch Bros | Dutch Bros / Dutch Bros. Coffee / Dutch Bros Coffee |
| LULU | Lululemon | Lululemon | Lululemon / Lululemon Athletica |
| ANF | Abercrombie & Fitch | Abercrombie & Fitch | Abercrombie & Fitch |
| CMG | Chipotle | Chipotle | Chipotle Mexican Grill |
| SHAK | Shake Shack | Shake Shack | Shake Shack |
| PTON | Peloton | Peloton | Peloton Interactive |

Left out: On Holding and Nintendo, because they file 6-Ks rather than 8-Ks, so release times cannot be read the same way. Birkenstock for the same reason.

Pageviews come from the Wikimedia REST API: `en.wikipedia`, `all-access`, agent `user` (excludes known spiders and traffic Wikimedia classifies as automated), daily. Days missing from the response count as zero views.

## Events (fixed)

Every 8-K with Item 2.02 filed from Jan 1, 2022 through Dec 11, 2026 by the 15 issuers, found through EDGAR submissions. Pre-announcements filed under Item 2.02 count as events.

Release timing follows `backtest/trends.py`. An 8-K accepted before 9:30 a.m. ET on its filing date is a premarket release and reacts at that day's close. One accepted at or after 4:00 p.m. ET reacts at the next session's close. Anything accepted during market hours, or with a report date different from the filing date, is recorded as skipped for ambiguous timing.

- **Entry**: close of the last trading session before the filing date.
- **Exit**: the first close that can react (filing-date close for premarket, next session for after-hours).
- **Return**: stock adjusted close, entry to exit, minus SPY over the same dates. Adjusted closes come from Yahoo Finance through `collectors/prices.py`.
- **Pageview window**: the 35 calendar days ending the day before the entry date, so nothing from the entry day or later is used.

Every event is recorded, including skips (ambiguous timing, missing prices, too little pageview history) with the reason.

## Primary rule

Signal when the mean daily views over the last 7 days of the window are at least **2×** the mean over the preceding 28 days, and the 28-day baseline is positive. On a signal, go long from entry to exit. This is the same rule as the Google Trends walk-forward and the six-case retro.

## Variants (fixed, reported alongside, not used to pick a winner)

1. **Threshold 1.5×**, same windows.
2. **Threshold 3×**, same windows.
3. **Medians**: median of the last 7 days ≥ 2× median of the preceding 28 days, to limit single-day spikes.
4. **Year over year**: mean of the last 28 days ≥ 1.5× the mean of the same 28 calendar days one year earlier. This is closer to Camillo's "demand is growing" idea than a short spike.
5. **Longer hold**: primary signal, exit five sessions after the reaction close.

## What gets reported

For the primary rule and each variant:

- Number of events, signals and skips, and how many companies produced signals.
- For signals: share that beat SPY, mean and median excess return.
- The same numbers for every non-signal event, and for all events together (the "trade every report" baseline).
- One-sided exact binomial p-value for the signal win rate against 50%.
- Permutation p-value (10,000 shuffles, fixed seed 20261214) for the difference in mean excess return between signal and non-signal events.

Across all scored events, also:

- Spearman correlation between the 7-day/28-day ratio and excess return (direction).
- Spearman correlation between the ratio and absolute excess return (does a surge predict a bigger move in either direction).

## Known limits

- Wikipedia readers are not shoppers. Pageviews also rise with news, controversy, memes and stock moves themselves (for example, after a prior earnings surprise).
- Fifteen survivors chosen in 2026 bias the sample toward brands that did well. Returns should be read against the same companies' non-signal events, not against zero.
- With roughly 250 events and a 2× threshold, the number of signals may be small. A result with fewer than 20 signals will be reported as inconclusive regardless of its p-value.
- Five variants plus the primary rule are six looks at the same data. Only the primary rule is the test; the variants describe sensitivity.
