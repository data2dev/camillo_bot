# Google Trends walk-forward watchlist for December 14–18, 2026

The terms below were selected before inspecting this week's Trends charts. Nike repeats the product used in the earlier study for a new earnings event. Olive Garden and Carnival Cruise Line add two consumer-facing brands with direct exposure to their respective issuers.

| Company | Fixed U.S. Web Search term | Earnings schedule | Entry close | Last day included in search data | Planned exit close |
| --- | --- | --- | --- | --- | --- |
| Nike (NKE) | Nike Vomero 18 | Thu Dec 17, 4:15 p.m. ET, issuer-confirmed | Wed Dec 16 | Tue Dec 15 | Fri Dec 18 |
| Darden (DRI) | Olive Garden | Fri Dec 18, premarket on exchange calendar | Thu Dec 17 | Wed Dec 16 | Fri Dec 18 |
| Carnival (CCL) | Carnival Cruise Line | Fri Dec 18, premarket on exchange calendar | Thu Dec 17 | Wed Dec 16 | Fri Dec 18 |

## Entry decision

On each entry day, export the single term from Google Trends Explore using United States, Web Search, All categories, and a daily custom window ending on the date in the final column. [Nike CSV chart](https://trends.google.com/trends/explore?date=2026-11-11%202026-12-15&geo=US&q=Nike%20Vomero%2018) · [Darden CSV chart](https://trends.google.com/trends/explore?date=2026-11-12%202026-12-16&geo=US&q=Olive%20Garden) · [Carnival CSV chart](https://trends.google.com/trends/explore?date=2026-11-12%202026-12-16&geo=US&q=Carnival%20Cruise%20Line)

Record the export time, the latest seven-day mean, the preceding 28-day mean, and the decision before the entry close. The case qualifies when both windows are complete, the baseline is positive, and the latest mean is at least twice the baseline. Record every case, including skips and missing data. Keep the original CSV.

Confirm the issuer's earnings schedule before the entry. Measure the hypothetical trade from the prior session's close through the first close that can react to the earnings, and compare against SPY over the same window. For a premarket release that is the release-day close. For an after-hours release it is the following session's close. Record the same price window for skips so the test can compare the entry decision against trading every event.

The calendar dates and release times were checked before the week began. [Calendar source verification](https://github.com/data2dev/camillo_bot/actions/runs/49181596310) · [Nike announcement](https://investors.nike.com/news-events/press-releases/detail/580/nike-inc-announces-second-quarter-fiscal-2027-earnings-and-conference-call) · [Nasdaq earnings calendar](https://www.nasdaq.com/market-activity/earnings?date=2026-12-18)

The Nasdaq calendar also lists Dave & Buster's (PLAY) after hours on Monday, December 14. It is outside the prospective watchlist because its December 11 entry close preceded registration. It can be replayed separately with the `Dave & Buster's` search term and data ending December 10. [Monday calendar check](https://github.com/data2dev/camillo_bot/actions/runs/49183105275)
