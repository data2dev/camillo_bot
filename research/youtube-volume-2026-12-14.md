# YouTube volume tests against Google Trends (pre-registered)

Written on December 14, 2026, before collecting any data for these tests. The rules below are locked. Every case is recorded, including skips.

The earlier YouTube study looked for buying language on a fixed set of older videos and found too little baseline data to score most cases. These two tests use broader, cheaper measures on the four products already scored with daily Google Trends.

## Cases

The windows match the daily Trends replay: 35 completed days ending the day before the entry session. The last 7 days are the recent week and the 28 days before them are the baseline.

| Case | Ticker | Earnings release | Entry close | Search query | Title or comment must contain | Trends ratio | Trends rule | Return vs SPY |
|---|---|---|---|---|---|---:|---|---:|
| Barbie | MAT | 2023-07-26 | 2023-07-25 | Barbie | barbie | 6.26× | Signal | +0.98 pp |
| iPhone 16 | AAPL | 2024-10-31 | 2024-10-30 | iPhone 16 | iphone 16 | 0.73× | No signal | −1.58 pp |
| Nike Vomero 18 | NKE | 2025-03-20 | 2025-03-19 | Nike Vomero 18 | vomero | 1.15× | No signal | −6.66 pp |
| GTA 6 | TTWO | 2026-11-09 | 2026-11-06 | GTA 6 | gta 6, gta vi or grand theft auto vi | 2.07× | Signal | +2.56 pp |

## Test A: new videos per week

For each of the five 7-day weeks, run one YouTube search limited to videos published in that week, ordered by view count, English relevance. The measure is the search's reported `totalResults` for that week. YouTube describes this number as an estimate, so the run also records how many of the 50 returned videos actually name the product in the title or description.

**Rule:** the recent week's count is at least **2×** the mean of the four baseline weeks, with a baseline above zero.

## Test B: distinct commenters who name the product

For each week, take the 10 most-viewed videos from that week's search whose title or description names the product. Collect top-level comments posted during that same week, reading up to 15 pages of comments per video. Count distinct commenters whose comment names the product, with no purchase-language filter. Edited comments are kept here because the test does not depend on wording.

**Rule:** the recent week's distinct commenters are at least **2×** the baseline weekly mean, and the baseline mean is at least **5** commenters. A lower baseline is recorded as insufficient data.

## How to read the result

Trends already sorted all four cases the right way: both signals beat SPY and both non-signals lagged it. So on these four cases YouTube cannot improve on Trends. It can only agree or disagree.

- If a YouTube measure **agrees with Trends on all four cases**, it is worth keeping as a source that can run automatically. The YouTube Data API is official, while Google Trends has no official API.
- If **both measures disagree with Trends on any case**, YouTube is a dead end for this project.
- Four cases are too few to estimate accuracy, so neither outcome counts as evidence that the signal makes money.
