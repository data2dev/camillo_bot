# Lazy Prices, fixed: results (Dec 14, 2026)

Run: [Actions 49303598727](https://github.com/data2dev/camillo_bot/actions/runs/49303598727), same 250 companies as the [filing-language run](filing-language-results-2026-12-14.md). It compares only risk factors and MD&A with filler words removed, against the same form a year earlier. 6,280 filings had a year-ago match and a 3-month outcome. Both sections were found in 6,123 of 7,994 reports, and MD&A alone in 1,439 more.

## Summary

**No: in this sample, big rewrites don't flag losers. If anything, the sign runs the other way.**

- **No reliable link either way.** Without controls, similarity has essentially no link to the 3-month move (IC +0.01 in 2024–26, 0.00 in 2020–23). On average, the most-changed fifth did *better* than the rest (+5.5 pp and +3.6 pp), but neither gap is significant (t 0.9 and 1.3).
- **With controls, the sign is still reversed and still doesn't hold.** With size, profitability and price controls, changers again did slightly better (−3.2 pp coefficient, t −2.0 in 2024–26). The holdout shows the same direction but isn't significant (t −1.6). That is the opposite of the paper's finding, and it isn't confirmed.
- **As a loser filter it cuts winners just as often.** Dropping the most-changed fifth would have removed 33% of big losers but also 28% of big winners in 2024–26 (30% and 29% in 2020–23). Average 3-month returns got *worse* after dropping them (−0.9% → −2.0%, and +1.1% → +0.4%). Big rewrites mark companies where something is happening, in either direction.

## Why this may differ from the paper

- The paper's edge came from slow price drift across thousands of stocks over 1995–2014, and it has reportedly weakened since publication.
- 250 survivors is a small sample, and it is missing many of the worst losers.
- A 3-month window is shorter than the paper's main horizon.
- Section extraction is regex-based. It missed MD&A in about 18% of reports and risk factors in about 22%, mostly 10-Qs that only point back to the 10-K.

## Full report from the run



Risk factors (Item 1A) and MD&A only, stopwords removed, each 10-K/10-Q against the same form a year earlier. Outcome: 63-session move vs SPY starting the session after filing. **Changers** = least similar fifth within each quarter. Higher similarity is expected to be better, so a positive IC and a negative changer gap support the idea. Length change is sign-flipped so higher means steadier.

Filings with a year-ago match and a 3-month outcome: 6280 (2567 in 2024–26, 3713 in 2020–23).

Section extraction: 10-K no MD&A/no risk: 82, 10-K no MD&A/risk: 60, 10-K MD&A/no risk: 131, 10-K MD&A/risk: 1727, 10-Q no MD&A/no risk: 169, 10-Q no MD&A/risk: 121, 10-Q MD&A/no risk: 1308, 10-Q MD&A/risk: 4396.

| Measure | Period | IC | t | Changers minus rest | t | Quarters |
|---|---|---|---|---|---|---|
| combined_similarity | 2024–26 | +0.012 | +0.6 | +5.46% | +0.9 | 11 |
| combined_similarity | 2020–23 | -0.003 | -0.1 | +3.64% | +1.3 | 16 |
| mdna_similarity | 2024–26 | +0.059 | +3.0 | +3.99% | +0.6 | 11 |
| mdna_similarity | 2020–23 | +0.032 | +1.0 | +3.28% | +1.4 | 16 |
| risk_similarity | 2024–26 | -0.013 | -0.6 | +11.84% | +1.3 | 11 |
| risk_similarity | 2020–23 | -0.029 | -1.4 | +0.39% | +0.2 | 16 |
| combined_jaccard | 2024–26 | +0.012 | +0.6 | +5.82% | +1.0 | 11 |
| combined_jaccard | 2020–23 | -0.010 | -0.4 | +3.68% | +1.6 | 16 |
| length_change | 2024–26 | +0.027 | +1.7 | +7.36% | +1.2 | 11 |
| length_change | 2020–23 | -0.010 | -0.5 | +3.89% | +1.9 | 16 |

## With size, profitability and price controls

Within-quarter regression of the move (winsorized 1%/99%) on the similarity percentile (0 = most changed, 1 = least changed) plus controls. **Coef** is the expected move difference between the most-changed and least-changed filing.

| Measure | Period | Model | Coef | t | Quarters |
|---|---|---|---|---|---|
| combined_similarity | 2024–26 | alone | -0.10% | -0.1 | 11 |
| combined_similarity | 2024–26 | + size, profit, price | -3.15% | -2.0 | 11 |
| combined_similarity | 2024–26 | + biotech flag | -3.39% | -2.2 | 11 |
| combined_similarity | 2020–23 | alone | -4.26% | -1.2 | 16 |
| combined_similarity | 2020–23 | + size, profit, price | -2.42% | -1.6 | 16 |
| combined_similarity | 2020–23 | + biotech flag | -1.93% | -1.2 | 16 |
| mdna_similarity | 2024–26 | alone | +2.80% | +1.6 | 11 |
| mdna_similarity | 2024–26 | + size, profit, price | -0.47% | -0.4 | 11 |
| mdna_similarity | 2024–26 | + biotech flag | -1.26% | -1.1 | 11 |
| mdna_similarity | 2020–23 | alone | -3.62% | -0.9 | 16 |
| mdna_similarity | 2020–23 | + size, profit, price | -1.52% | -1.0 | 16 |
| mdna_similarity | 2020–23 | + biotech flag | -1.64% | -1.3 | 16 |
| risk_similarity | 2024–26 | alone | -1.19% | -0.6 | 11 |
| risk_similarity | 2024–26 | + size, profit, price | -2.43% | -1.2 | 11 |
| risk_similarity | 2024–26 | + biotech flag | -2.40% | -1.2 | 11 |
| risk_similarity | 2020–23 | alone | -2.95% | -1.7 | 16 |
| risk_similarity | 2020–23 | + size, profit, price | -2.14% | -1.7 | 16 |
| risk_similarity | 2020–23 | + biotech flag | -1.61% | -1.3 | 16 |

## Would it cut losers?

Dropping the least similar fifth each quarter (combined similarity):

- 2024–26: it would have dropped 33% of the big losers and 28% of the big winners (20% of each if it were random). Average 3-month move vs SPY: -0.93% for all filings, -2.01% after dropping changers.
- 2020–23: it would have dropped 30% of the big losers and 29% of the big winners (20% of each if it were random). Average 3-month move vs SPY: +1.13% for all filings, +0.41% after dropping changers.

