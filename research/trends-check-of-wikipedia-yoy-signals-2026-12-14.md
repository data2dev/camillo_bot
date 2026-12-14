# Google Trends check of the 34 year-over-year Wikipedia signals (registered Dec 14, 2026)

These are all 34 pre-registered-sample events where the Wikipedia year-over-year rule fired (28-day mean ≥ 1.5× the same 28 days a year earlier) in [the pageviews backtest](wikipedia-pageviews-results-2026-12-14.md). Fixed before any file was downloaded.

**Export:** Google Trends Explore, United States, Web Search, All categories, the custom range below. Each range is 400 days ending the last completed day before the entry close, so Trends returns weekly data on one scale for both years. DECK uses one chart comparing Hoka and UGG; the two columns are summed. Save each file as the name in the File column, plus `.csv`.

**Rule:** take the weekly rows whose full week ends on or before the range end. Current = mean of the last 4 such weeks. Prior = mean of the 4 weeks starting exactly 52 weeks earlier. Trends confirms the signal when current ≥ 1.5× prior. A "<1" value counts as 0.

**Terms:** brand names, matching the six-case retro where it applies (elf cosmetics, Celsius energy drink, Hims, UGG). Returns are the entry-to-exit closes in the pageviews events file. The question is whether Trends-confirmed signals beat SPY more often than unconfirmed ones (Wikipedia result: 17 of 34).

| # | File | Term | Date range | Wikipedia YoY | Excess vs SPY |
|---|---|---|---|---|---|
| 1 | DECK_2023-05-25 | Hoka + UGG | [2022-04-19 to 2023-05-23](https://trends.google.com/trends/explore?date=2022-04-19%202023-05-23&geo=US&q=Hoka,UGG) | 1.63× | +3.5% |
| 2 | DECK_2023-07-27 | Hoka + UGG | [2022-06-21 to 2023-07-25](https://trends.google.com/trends/explore?date=2022-06-21%202023-07-25&geo=US&q=Hoka,UGG) | 1.57× | -4.6% |
| 3 | DECK_2025-01-30 | Hoka + UGG | [2023-12-26 to 2025-01-28](https://trends.google.com/trends/explore?date=2023-12-26%202025-01-28&geo=US&q=Hoka,UGG) | 1.52× | -19.0% |
| 4 | ELF_2023-05-24 | elf cosmetics | [2022-04-18 to 2023-05-22](https://trends.google.com/trends/explore?date=2022-04-18%202023-05-22&geo=US&q=elf%20cosmetics) | 1.53× | +22.4% |
| 5 | ELF_2023-11-01 | elf cosmetics | [2022-09-26 to 2023-10-30](https://trends.google.com/trends/explore?date=2022-09-26%202023-10-30&geo=US&q=elf%20cosmetics) | 1.80× | +2.8% |
| 6 | ELF_2024-02-06 | elf cosmetics | [2023-01-01 to 2024-02-04](https://trends.google.com/trends/explore?date=2023-01-01%202024-02-04&geo=US&q=elf%20cosmetics) | 2.02× | -4.0% |
| 7 | ELF_2026-05-20 | elf cosmetics | [2025-04-14 to 2026-05-18](https://trends.google.com/trends/explore?date=2025-04-14%202026-05-18&geo=US&q=elf%20cosmetics) | 4.48× | -1.0% |
| 8 | CELH_2025-05-06 | Celsius energy drink | [2024-03-31 to 2025-05-04](https://trends.google.com/trends/explore?date=2024-03-31%202025-05-04&geo=US&q=Celsius%20energy%20drink) | 5.57× | +5.6% |
| 9 | CELH_2025-08-07 | Celsius energy drink | [2024-07-02 to 2025-08-05](https://trends.google.com/trends/explore?date=2024-07-02%202025-08-05&geo=US&q=Celsius%20energy%20drink) | 1.85× | +17.4% |
| 10 | DUOL_2024-05-08 | Duolingo | [2023-04-03 to 2024-05-06](https://trends.google.com/trends/explore?date=2023-04-03%202024-05-06&geo=US&q=Duolingo) | 1.51× | -20.0% |
| 11 | DUOL_2022-05-12 | Duolingo | [2021-04-06 to 2022-05-10](https://trends.google.com/trends/explore?date=2021-04-06%202022-05-10&geo=US&q=Duolingo) | 1.69× | +40.2% |
| 12 | DUOL_2025-02-27 | Duolingo | [2024-01-23 to 2025-02-25](https://trends.google.com/trends/explore?date=2024-01-23%202025-02-25&geo=US&q=Duolingo) | 5.35× | -19.2% |
| 13 | HIMS_2023-02-27 | Hims | [2022-01-20 to 2023-02-23](https://trends.google.com/trends/explore?date=2022-01-20%202023-02-23&geo=US&q=Hims) | 1.63× | +15.4% |
| 14 | HIMS_2023-05-08 | Hims | [2022-03-31 to 2023-05-04](https://trends.google.com/trends/explore?date=2022-03-31%202023-05-04&geo=US&q=Hims) | 1.71× | -11.1% |
| 15 | HIMS_2023-11-06 | Hims | [2022-09-29 to 2023-11-02](https://trends.google.com/trends/explore?date=2022-09-29%202023-11-02&geo=US&q=Hims) | 1.63× | +7.0% |
| 16 | HIMS_2024-05-06 | Hims | [2023-03-30 to 2024-05-02](https://trends.google.com/trends/explore?date=2023-03-30%202024-05-02&geo=US&q=Hims) | 1.74× | +8.5% |
| 17 | HIMS_2024-08-05 | Hims | [2023-06-29 to 2024-08-01](https://trends.google.com/trends/explore?date=2023-06-29%202024-08-01&geo=US&q=Hims) | 1.99× | -2.0% |
| 18 | HIMS_2024-11-04 | Hims | [2023-09-28 to 2024-10-31](https://trends.google.com/trends/explore?date=2023-09-28%202024-10-31&geo=US&q=Hims) | 1.91× | +0.4% |
| 19 | HIMS_2025-02-24 | Hims | [2024-01-18 to 2025-02-20](https://trends.google.com/trends/explore?date=2024-01-18%202025-02-20&geo=US&q=Hims) | 5.74× | -18.2% |
| 20 | HIMS_2025-05-05 | Hims | [2024-03-28 to 2025-05-01](https://trends.google.com/trends/explore?date=2024-03-28%202025-05-01&geo=US&q=Hims) | 2.86× | +22.6% |
| 21 | RBLX_2022-05-10 | Roblox | [2021-04-04 to 2022-05-08](https://trends.google.com/trends/explore?date=2021-04-04%202022-05-08&geo=US&q=Roblox) | 2.01× | -1.2% |
| 22 | RBLX_2024-02-07 | Roblox | [2023-01-02 to 2024-02-05](https://trends.google.com/trends/explore?date=2023-01-02%202024-02-05&geo=US&q=Roblox) | 1.73× | +9.4% |
| 23 | RBLX_2024-05-09 | Roblox | [2023-04-04 to 2024-05-07](https://trends.google.com/trends/explore?date=2023-04-04%202024-05-07&geo=US&q=Roblox) | 1.76× | -22.6% |
| 24 | CAVA_2023-08-15 | Cava | [2022-07-10 to 2023-08-13](https://trends.google.com/trends/explore?date=2022-07-10%202023-08-13&geo=US&q=Cava) | 1.79× | -0.0% |
| 25 | CAVA_2023-11-07 | Cava | [2022-10-02 to 2023-11-05](https://trends.google.com/trends/explore?date=2022-10-02%202023-11-05&geo=US&q=Cava) | 1.67× | -9.4% |
| 26 | CAVA_2024-05-28 | Cava | [2023-04-20 to 2024-05-23](https://trends.google.com/trends/explore?date=2023-04-20%202024-05-23&geo=US&q=Cava) | 2.07× | +6.9% |
| 27 | CAVA_2024-11-12 | Cava | [2023-10-08 to 2024-11-10](https://trends.google.com/trends/explore?date=2023-10-08%202024-11-10&geo=US&q=Cava) | 1.77× | -0.1% |
| 28 | LULU_2023-06-01 | Lululemon | [2022-04-26 to 2023-05-30](https://trends.google.com/trends/explore?date=2022-04-26%202023-05-30&geo=US&q=Lululemon) | 1.76× | +7.7% |
| 29 | LULU_2023-08-31 | Lululemon | [2022-07-26 to 2023-08-29](https://trends.google.com/trends/explore?date=2022-07-26%202023-08-29&geo=US&q=Lululemon) | 3.73× | +7.2% |
| 30 | LULU_2024-03-21 | Lululemon | [2023-02-14 to 2024-03-19](https://trends.google.com/trends/explore?date=2023-02-14%202024-03-19&geo=US&q=Lululemon) | 1.85× | -14.2% |
| 31 | ANF_2026-03-04 | Abercrombie | [2025-01-27 to 2026-03-02](https://trends.google.com/trends/explore?date=2025-01-27%202026-03-02&geo=US&q=Abercrombie) | 1.53× | -4.3% |
| 32 | CMG_2025-04-23 | Chipotle | [2024-03-18 to 2025-04-21](https://trends.google.com/trends/explore?date=2024-03-18%202025-04-21&geo=US&q=Chipotle) | 1.70× | +1.5% |
| 33 | PTON_2022-02-08 | Peloton | [2021-01-03 to 2022-02-06](https://trends.google.com/trends/explore?date=2021-01-03%202022-02-06&geo=US&q=Peloton) | 314.85× | +24.5% |
| 34 | PTON_2024-02-01 | Peloton | [2022-12-27 to 2024-01-30](https://trends.google.com/trends/explore?date=2022-12-27%202024-01-30&geo=US&q=Peloton) | 1.57× | -25.6% |


## Scores (Dec 14, 2026)

All 34 files arrived (numbered 1–34 in the upload, matching # above). Each file's terms and date range were checked against this table before scoring. Weekly rows are labeled by week start (Sunday); the partial final week is excluded.

| # | File | Term | Wikipedia YoY | Trends last 4 weeks | Trends same 4 weeks a year earlier | Trends YoY | Confirmed (≥1.5×) | Excess vs SPY |
|---|---|---|---|---|---|---|---|---|
| 1 | DECK_2023-05-25 | Hoka + UGG | 1.63× | 29.5 | 19.8 | 1.49× | No | +3.5% |
| 2 | DECK_2023-07-27 | Hoka + UGG | 1.57× | 32.2 | 22.5 | 1.43× | No | -4.6% |
| 3 | DECK_2025-01-30 | Hoka + UGG | 1.52× | 51.8 | 50.2 | 1.03× | No | -19.0% |
| 4 | ELF_2023-05-24 | elf cosmetics | 1.53× | 50.0 | 28.5 | 1.75× | Yes | +22.4% |
| 5 | ELF_2023-11-01 | elf cosmetics | 1.80× | 26.0 | 25.5 | 1.02× | No | +2.8% |
| 6 | ELF_2024-02-06 | elf cosmetics | 2.02× | 43.8 | 39.8 | 1.10× | No | -4.0% |
| 7 | ELF_2026-05-20 | elf cosmetics | 4.48× | 46.0 | 33.5 | 1.37× | No | -1.0% |
| 8 | CELH_2025-05-06 | Celsius energy drink | 5.57× | 55.8 | 64.8 | 0.86× | No | +5.6% |
| 9 | CELH_2025-08-07 | Celsius energy drink | 1.85× | 43.5 | 20.8 | 2.10× | Yes | +17.4% |
| 10 | DUOL_2024-05-08 | Duolingo | 1.51× | 91.2 | 77.2 | 1.18× | No | -20.0% |
| 11 | DUOL_2022-05-12 | Duolingo | 1.69× | 90.8 | 37.2 | 2.44× | Yes | +40.2% |
| 12 | DUOL_2025-02-27 | Duolingo | 5.35× | 68.5 | 48.2 | 1.42× | No | -19.2% |
| 13 | HIMS_2023-02-27 | Hims | 1.63× | 95.5 | 53.8 | 1.78× | Yes | +15.4% |
| 14 | HIMS_2023-05-08 | Hims | 1.71× | 87.8 | 50.0 | 1.75× | Yes | -11.1% |
| 15 | HIMS_2023-11-06 | Hims | 1.63× | 92.0 | 74.8 | 1.23× | No | +7.0% |
| 16 | HIMS_2024-05-06 | Hims | 1.74× | 64.8 | 58.2 | 1.11× | No | +8.5% |
| 17 | HIMS_2024-08-05 | Hims | 1.99× | 62.8 | 49.8 | 1.26× | No | -2.0% |
| 18 | HIMS_2024-11-04 | Hims | 1.91× | 65.2 | 48.8 | 1.34× | No | +0.4% |
| 19 | HIMS_2025-02-24 | Hims | 5.74× | 56.2 | 29.8 | 1.89× | Yes | -18.2% |
| 20 | HIMS_2025-05-05 | Hims | 2.86× | 41.5 | 28.0 | 1.48× | No | +22.6% |
| 21 | RBLX_2022-05-10 | Roblox | 2.01× | 70.0 | 67.8 | 1.03× | No | -1.2% |
| 22 | RBLX_2024-02-07 | Roblox | 1.73× | 63.5 | 72.0 | 0.88× | No | +9.4% |
| 23 | RBLX_2024-05-09 | Roblox | 1.76× | 59.2 | 64.5 | 0.92× | No | -22.6% |
| 24 | CAVA_2023-08-15 | Cava | 1.79× | 54.2 | 40.5 | 1.34× | No | -0.0% |
| 25 | CAVA_2023-11-07 | Cava | 1.67× | 47.2 | 39.2 | 1.20× | No | -9.4% |
| 26 | CAVA_2024-05-28 | Cava | 2.07× | 79.2 | 51.8 | 1.53× | Yes | +6.9% |
| 27 | CAVA_2024-11-12 | Cava | 1.77× | 75.5 | 51.8 | 1.46× | No | -0.1% |
| 28 | LULU_2023-06-01 | Lululemon | 1.76× | 43.5 | 36.5 | 1.19× | No | +7.7% |
| 29 | LULU_2023-08-31 | Lululemon | 3.73× | 48.2 | 48.8 | 0.99× | No | +7.2% |
| 30 | LULU_2024-03-21 | Lululemon | 1.85× | 34.5 | 34.2 | 1.01× | No | -14.2% |
| 31 | ANF_2026-03-04 | Abercrombie | 1.53× | 34.8 | 37.0 | 0.94× | No | -4.3% |
| 32 | CMG_2025-04-23 | Chipotle | 1.70× | 82.8 | 77.2 | 1.07× | No | +1.5% |
| 33 | PTON_2022-02-08 | Peloton | 314.85× | 73.5 | 76.8 | 0.96× | No | +24.5% |
| 34 | PTON_2024-02-01 | Peloton | 1.57× | 75.2 | 82.8 | 0.91× | No | -25.6% |

| Group | Events | Beat SPY | Mean excess | Median excess |
|---|---|---|---|---|
| Trends confirmed | 7 | 5 (71%) | +10.42% | +15.38% |
| Not confirmed | 27 | 12 (44%) | −1.72% | −0.08% |
| All 34 Wikipedia YoY signals | 34 | 17 (50%) | +0.78% | +0.18% |

One-sided permutation p-value for confirmed vs not confirmed mean excess: 0.030 (10,000 shuffles, seed 20261214). Spearman correlation of the Trends YoY ratio with excess return across the 34: +0.25.

**Reading.** This is the first positive split in the project, but it is thin. Seven events from five companies, three of them Hims. The largest, Duolingo May 2022 (+40.2%), carries much of the mean; without it the six confirmed average +5.5% and four of six beat SPY. Several near misses sit just under the cutoff (DECK 1.49×, HIMS 1.48× at +22.6%). This is also the third look at the same 34-event pool. Whether Trends adds anything beyond Wikipedia cannot be told from here, because Trends was only checked where Wikipedia already fired. The next step is to test the combined rule on events it has not seen, either the 2018–2021 reports for these 15 companies or live reports from now on.
