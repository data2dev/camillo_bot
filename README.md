# Camillo Bot

Camillo Bot is a personal research project for testing whether observable changes in demand or adoption show up before public-company earnings or market returns. The eventual monitor favors a small number of well-supported alerts for human review.

## Review and CI

GitHub Actions runs the offline tests on Python 3.11 and 3.12 on pushes and pull requests. CI needs no SEC contact or market data. For the initial review, push `codex/sec-backtest` and open a pull request into `main`.

## Run the SEC backtest in GitHub Actions

1. On GitHub, add `SEC_CONTACT_EMAIL` under **Settings → Secrets and variables → Actions → New repository secret**. Use a real contact address for the EDGAR User-Agent.
2. Once this code is on the repository's default branch, open **Actions → SEC backtest → Run workflow** and choose the cohort.
3. Read the run summary and download the `sec-backtest` artifact. It contains the Markdown report, one row per evaluated month in `events.csv`, and the input snapshots `counts.csv`, `earnings.csv`, and `prices.csv`. Check **Data errors** if the workflow fails after collecting some inputs.

To retry an incomplete run, select the same cohort and enter the earlier run ID under `resume_run`. Use a run with the same search settings. The workflow reuses saved counts and requests the missing months. With `replay_inputs` checked, it replays the input snapshots from a complete run without fetching data.

The workflow uses EDGAR full-text hit counts, 8-K Item 2.02 filings, and Yahoo Finance adjusted closes. All thresholds and dates are in [settings.yaml](config/settings.yaml), and ticker/term mappings are in [backtest_cases.yaml](config/backtest_cases.yaml).

Current research excludes the ten largest U.S. issuers by market cap at the start of the cohort's evaluation window. Small, mid, large, and large_fresh are the active cohorts. Original, expanded, and broad preserve the historical experiments.

- **Original** covers MongoDB (MDB), Datadog (DDOG), and Elasticsearch (ESTC), with 2023–24 calibration and a 2025 holdout.
- **Expanded** tests 15 previously untested U.S. public software companies across developer tools, cloud infrastructure, cybersecurity, and enterprise applications. The universe was chosen before running these cases, using companies already public by the end of 2021 with recognizable terms to search. It uses the same thresholds, with 2023–24 calibration, 2025 replication on new companies, and January–June 2026 holdout signal dates. Data through December 11, 2026 gives late signals time to reach the defined earnings and exit window. The selected-company sample can miss delisted and failed firms.
- **Broad** adds 20 previously untested U.S. public companies from mature software, networking, cybersecurity, and semiconductor businesses. It uses 2022–23 for initial training and compares the fixed 1.5× rule with annual recalibration on January 2024 through June 2026 signals. Each January, it selects among 1.5×, 1.75×, and 2.0× using only completed trades and a conservative estimate of the win rate. A win requires a positive stock return and a return above SPY. Quarterly results and threshold decisions are included in the artifact. The retrospective cohort favors firms that survived to the present.
- **Small** screens a separate, retrospectively chosen list of 13 technology companies for an estimated market cap of $300 million to $2 billion as of December 31, 2024. The estimate uses shares outstanding already disclosed by that date and the closing price. It tests 1.25× growth for two consecutive months against 1.50× for two months on January 2025 through June 2026 signal dates. It uses IWM as the small-cap benchmark and the same holding period. The report includes eligibility and `market_caps.csv`, which is also needed for an offline replay. This cohort is a case study with survivorship bias.
- **Mid** applies the same dates, thresholds, and holding rule to 18 other technology candidates screened for a $2 billion to $10 billion cap as of December 31, 2024. It uses IJH as the mid-cap benchmark and the same dated share-count methodology. Like the small-cap test, it uses a retrospectively selected universe of surviving companies.
- **Large** uses 1.50× growth for two consecutive months as its primary rule. It tests 20 technology candidates worth at least $10 billion at year-end 2024 and excludes the top-ten issuers, with no other upper size limit. It uses RSP, the equal-weight S&P 500 ETF, as a benchmark. Its entry comparison uses the trading close before the Item 2.02 8-K report date and keeps the original exit. The report date is a proxy for the earnings release date, and the replay does not verify when the earnings date was publicly scheduled.
- **Large fresh** repeats the large-cap setup on 24 previously untested public technology and related companies. It shares the historical evaluation dates, cap snapshot, and benchmarks with the original large-cap cohort.

The broad report also compares 1.25× growth and one-month persistence separately against the original rule. Event matching uses the same ticker and earnings filing, so advancing an existing signal is tracked separately from finding a new event. This is an exploratory comparison on the existing sample.

The broad report tests two versus three consecutive qualifying months at 1.25× and 1.50×. Each monthly ratio already uses three months of filings, so the windows overlap. At the 1.25× floor it also bins each first alert into one of six growth tiers, using the lowest ratio in its qualifying streak. The artifact includes `growth_tiers.csv` for event-level review.

A signal fires after the trailing three completed months have at least 1.5× the hits from the same months a year earlier for two months in a row, subject to minimum counts. Each episode triggers once. For a rare-signal strategy, examine how many signals had positive stock returns and beat SPY, how many companies produced those signals, and how the signals compare with the same stocks' other months. EDGAR hits can include duplicate filings and self-mentions, and the filings are only a proxy for release dates.

## Run locally

Use Python 3.11 or newer. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m backtest.run_backtest sec
```

The live command reads `SEC_CONTACT_EMAIL` from the environment and writes to `data/backtest/sec/`. To replay the downloaded artifact without network access or credentials, extract it to a separate directory and pass the three snapshots:

```bash
python -m backtest.run_backtest sec --cohort expanded \
  --counts sec-backtest/counts.csv \
  --earnings sec-backtest/earnings.csv \
  --prices sec-backtest/prices.csv
```

Use the same cohort as the downloaded artifact.

The SEC cache and generated reports are local files. Keep live credentials in GitHub Actions secrets or your local environment. See [ROADMAP.md](ROADMAP.md) for the YouTube backtest and later monitoring work.

## YouTube demand-signal backtest

The first study tests historical demand language for Medicube, Labubu, and Barbie, with Dubai chocolate as the issuer-materiality control and three comparison products. Product names, video queries, and cutoffs are fixed in [backtest_cases.yaml](config/backtest_cases.yaml). Barbie uses its July 21, 2023 release day as the cutoff. The other product trials use July 1, 2025 as an exploratory calendar cutoff.

In **Actions → SEC backtest**, select `cohort=youtube`. Live collection uses the `YOUTUBE_API_KEY` repository Actions secret for a Google Cloud project with YouTube Data API v3 enabled. The workflow stores the selected video IDs before fetching any comments. To replay a collection run, set `youtube_replay_run` to its run ID. Local replay uses the downloaded `youtube-backtest` folder:

```bash
python -m backtest.youtube --replay /path/to/youtube-backtest
```

The panel defaults to five relevant videos from different channels, all published before the first observation week. Set `youtube_panel_size` in Actions to use up to 20 videos per case in a live run. The same videos supply six baseline weeks and six review weeks. The scanner counts distinct authors each week and flags explicit purchase intent and attendance plans tied to the named product in the same sentence. It records scarcity and bearish language separately. An alert requires demand share to reach twice the baseline in two consecutive weeks, with minimum author and channel counts fixed in [settings.yaml](config/settings.yaml). The case report shows total and demand author-weeks for both periods.

The artifact includes the protocol, video IDs, timestamped top-level comments, retrieval coverage, weekly measures, and case results. Unavailable videos, disabled comments, and histories cut short by pagination remain visible in coverage. The scoring panel uses fully retrieved histories and excludes edited text. The historical search and comment data reflect content that still survives, and the language rules cover English phrases. The report evaluates signal timing and issuer linkage against the case labels. Stock returns and the issuer's financial exposure require a separate study.

## Monthly Google Trends earnings study

Run **Actions → SEC backtest** with `cohort=trends` to collect SEC earnings filings and adjusted closing returns for Take-Two (TTWO), Owens Corning (OC), and SPY. Download `trends-earnings-inputs` and score it locally with monthly Google Trends exports containing `Time` and the respective search terms.

```bash
python -m backtest.trends score trends-events.csv gta6.csv roofing.csv > scored.csv
```

The score uses the previous completed calendar month as of the entry close. It compares `GTA 6` with its preceding three months and `roof repair` with the same month one year earlier. It reports results relative to SPY over the same dates, with entry at the close preceding the filing date. It uses the SEC acceptance time as a proxy for the first reaction session and excludes filings with a different report date or an intraday acceptance. Downloaded Trends exports give retrospective interest scores from a single snapshot. The study measures earnings-window stock performance and leaves the relationship with segment sales open.

For the daily consumer-product comparison, collect the event inputs with `cohort=trends_products`, then run:

```bash
python -m backtest.trends score-products trends-events.csv barbie.csv iphone.csv nike.csv gta62.csv
```

Each case needs 35 consecutive daily observations ending the day before entry. The latest seven days qualify if their average is at least twice the preceding 28-day average, with a positive baseline. The output also records peak dates within each export. Google Trends scales each export to its own peak, so those dates describe the selected chart range.

## S&P 500 backtest

Select `sp500` in **Actions → SEC backtest → Run workflow**. The `sp500_pilot` option checks the workflow on six known names. Leave it off for the historical index universe. The initial full run can take hours. Workers share the SEC work across two jobs at a time with at most approximately six request starts per second in aggregate. The workflow caches requests by shard, backs off on transient errors, and ends a shard's SEC collection if a rate limit persists or access is denied.

For S&P 500 runs, set `replay_inputs` and enter an earlier run ID to rebuild the combined report from its shard artifacts. Use the same `sp500_pilot` setting as the source run. Rebuilding skips live data collection.

The configured run covers January 2024–June 2026 signal dates, with no threshold tuning across that window. It uses $10B+ estimated capitalization and the dated top-ten issuer exclusion at the prior year-end, monthly historical membership, 1.50× growth for two months, and **only** entry at the close before the 8-K report date. Exit is the fifth trading close after the filing, with RSP as the benchmark. The report date is a release-date proxy. Comparing with an earnings calendar archived before each entry would test the ability to schedule a live trade.

Download the `sp500-backtest` artifact:

- `trades.csv` contains the issuer, sector, signal/earnings/entry/exit dates, raw and benchmark-relative returns, per-trade daily-close maximum drawdown and its peak/trough dates, and unscored statuses. Numerical returns and drawdowns are decimals.
- `summary.csv` groups means, medians, win counts, frequency and drawdown concentration by ticker, sector and quarter. Drawdown shares describe the sum of trade drawdown magnitudes, a different measure from portfolio drawdown.
- `coverage.csv` records eligibility and scan status for every historical issuer-month requested, including missing metadata, cap, price or shard data. `counts.csv` retains the monthly signal inputs.

Membership uses a pinned [historical reconstruction](https://github.com/fja05680/sp500) and issuer/sector data from [DataHub](https://github.com/datasets/s-and-p-500-companies) and [Wikipedia](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies). Membership and derived sector metadata retain their source attribution under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Some historical names lack public price coverage or delisting proceeds. Keep those cases visible when interpreting the priced subset.

### Sector transfer and recession study

From the study branch, select **Actions → SEC backtest → Run workflow** and choose `sp500_research`. Start with `sp500_pilot` to check collection and reporting on six names. Turn it off for research results. The full scan covers January 2020 through June 2026 and can take hours. Leave `replay_inputs` unchecked for collection. Set `reuse_sp500_counts_run` to an available completed S&P 500 run, such as [48999752419](https://github.com/data2dev/camillo_bot/actions/runs/48999752419), to reuse matching SEC counts while rescoring the short hold. To rebuild the report later, set `replay_inputs` and `resume_run` to a completed **study** run with the matching pilot setting.

```bash
gh workflow run backtest.yml --ref codex/sec-sector-regime \
  -f cohort=sp500_research -f sp500_pilot=true
```

- **Fixed rule.** Use 1.50× EDGAR growth for two months and an inclusive $10B floor at the prior year-end. Buy at the close of the trading session immediately before earnings and sell at the close of the first trading session after. The 8-K Item 2.02 report date proxies for earnings. A win requires both a gain and a return above RSP over the same dates. As with the other index studies, a dated advance earnings announcement still needs verification.
- **Sector transfer.** Compare GICS sectors and the supplier groups defined in [the study config](config/sp500_research.yaml) over January 2024–June 2026. The issuer list flags data-center equipment, electrical and construction suppliers, power and nuclear suppliers, and data-center real estate. Compare tagged issuers with other members of their own sectors and check counts by issuer and signal year. The list reflects current knowledge of their businesses, so historical results are exploratory. Membership is dated and controls the months a name can contribute.
- **Recession and slowdown.** The full window includes the two recession months from the [NBER chronology](https://www.nber.org/research/data/us-business-cycle-expansions-and-contractions), March and April 2020. Outside the recession, the study labels labor-market slowdown when the [real-time Sahm indicator](https://fred.stlouisfed.org/series/SAHMREALTIME) is at least 0.30 percentage points, using the observation two months earlier. This cutoff groups labor-market deterioration for research. Compare the regime when the signal arrived with the regime when the trade entered. A single recession and sparse sector samples limit generalization.
- **Top ten.** The 2024–26 exclusions come from the existing S&P 500 configuration. For 2020–23, the study ranks January members by available prior-year-end cap estimates, with coverage and exclusions in `early_top_ten.csv`. Missing prices, share counts, and estimation across share classes can affect the ranking. A pilot may have too few names to rank the early years.

The `sp500_research-backtest` artifact adds `sector_regime_results.csv`, `sector_regime_trades.csv`, `early_top_ten.csv` and the FRED input snapshot to the usual coverage and trade CSVs. The report keeps unpriced signals and limited samples visible. Use the current window for discovery and reserve later data for validation before promoting a sector or supplier group to alerts.

### Test technology position sizing outside April 2024–July 2026

Select `tech_sizing` and set `resume_run` to a completed `sp500_research` run. To check the original VGT comparison, choose `tech_sizing_source=vgt` and use a completed VGT run. The replay keeps trades with $10B+ cap, 1.50× sustained growth and the short earnings hold. The periods start independently. The April 2024–July 2026 period is included as a diagnostic comparison with the earlier and later samples.

Compare 100% equal split, fixed 50% and one-third sizing, the reference Python sizing, sizing with the stated 8% prior standard deviation and recency by exit date, and that same rule using only earlier session closes. Each portfolio uses the same marked trades. Daily closing exposure is proportionally capped at 100%, with unused capital in cash. The `tech-position-sizing` artifact includes daily equity, target weights, quote coverage and marked prices. Gross numbers exclude costs and cash interest. The two historical subperiods share the same continuous earlier simulation.

### Review the filings behind industrial alerts

Run **SEC backtest** with `cohort=filing_audit` and `resume_run` set to a completed `sp500_research` run. Enable `sp500_pilot` for a sample of eight issuers. The audit uses one scored alert per issuer from the transfer period. It samples up to six distinct accessions from each of the two comparable periods that feed the signal's monthly checks, using available EDGAR search pages. Selection is deterministic and independent of trade returns.

The `industrial-filing-audit` artifact includes exact-term excerpts linked to SEC documents, source issuer and filing dates, a return-free review sheet, a separate trade outcome file, and retrieval and search coverage. Language cues flag possible purchasing, delivery, adverse demand and routine disclosures. A reviewer should verify the counterparty, what actually happened, when the filing was public, and the scale of the event. For confidence in a live alert, prioritize independent evidence of a completed commercial action that matters to the target issuer, and count repeated disclosures about one action once. Compare outcomes only after reviewing the filing evidence and reserve later data for validation.

#### Independent demand confirmation test

Set `filing_holdout=true` to hold the 2024–26 discovery alerts aside and review up to 16 distinct issuers with scored Industrial alerts from 2020–23. The source study already measured those trades. Their filing text is held out from the conviction-rule pilot. The audit uses up to eight distinct external accessions per alert from the four completed months behind the two qualifying growth checks. Sampling uses identifiers and leaves outcomes out of the review.

Freeze the labels before opening the outcome file. A confirmed alert requires a customer or independent buyer to identify the target as the supplier, describe an affirmative new order, delivery, or deployment in the reviewed window, and give a dollar amount, unit count, or comparable disclosed program scale that a reviewer can inspect. The filing must precede the signal. Record one decision per alert and preserve the source. Use `unconfirmed` when readable sampled evidence contains no qualifying statement and `unresolved` when a plausible statement cannot be verified or the filing coverage is too incomplete. Compare win rate, mean stock return and mean return above RSP across the labeled groups. An empty confirmed group estimates test coverage only.

## Nasdaq-100 comparison

Select `nasdaq100` in the same workflow to test January 2024–June 2026 signals at 1.50× for two consecutive months. Buy at the close of the trading session before the 8-K report date, sell at the close of the trading session after that date, and compare returns with RSP. The cohort uses historical Nasdaq-100 membership and the ten issuer exclusions in `config/nasdaq100.yaml` for each prior year-end. Market cap is reported where available. Membership is the size screen. The workflow checks all monthly snapshots against two pinned [historical](https://github.com/shardul0701/NQ100-Survivorship-bias-data-2004-2026) [archives](https://github.com/unliftedq/index-constitution).

Set `reuse_sp500_counts_run` to a completed S&P 500 report run ID to reuse SEC counts for matching issuers, exact search terms, and months. Set `resume_run` to reuse counts from a prior Nasdaq-100 run. Files with the same schemas, including trades and drawdowns, are in the `nasdaq100-backtest` artifact.

## VGT comparison

See the [VGT short-hold earnings baseline](research/vgt-earnings-baseline.md) for the signal rules, the trade convention, and the archived reproduction steps.

Select `vgt` in the SEC backtest workflow. The test uses the last Vanguard Information Technology ETF (VGT) N-PORT portfolio publicly filed by each signal date from January 2024 through June 2026. Alphabet and Meta are added before excluding the ten largest issuers at each prior year-end, with no additional cap floor. The SEC rule is 1.50× for two consecutive months. Entry and exit are the closing prices on the trading sessions immediately before and after the 8-K report date. The benchmark is RSP.

The artifact includes `fund_holdings.csv` with filing links, portfolio dates, CUSIPs and identity matches. It uses a public OpenFIGI CUSIP lookup for holdings that cannot be matched by their reported ticker or exact normalized issuer name. `market_caps.csv` includes one row per historical issuer and signal year, including exclusions and unverified estimates. The same cap and valuation date are available in the coverage and trade CSVs. Valuations use closing prices and share counts disclosed by the prior year-end. A portfolio filing can lag changes in actual ETF holdings, and removed holdings may lack historical quotes.

`cap_results.csv` compares saved trades below and above $10 billion across the full sample and by signal year. It also includes narrower size bands and a separate row for trades without a verified cap.

Enable `vgt_threshold_grid` to rescan at 1.25×, 1.50×, 1.75× and 2.00× with the same persistence and earnings hold. Set `resume_run` to a full VGT run to reuse its membership snapshot and monthly SEC counts. `threshold_results.csv` compares the four thresholds in each size band and shows annual results for the flat 1.50× rule and a size-based rule. The size-based thresholds are 2.00× under $2B, 1.75× at $2B to under $10B, 1.50× at $10B to under $50B and 1.25× at $50B and up. Both rules use issuers with a prior year-end cap estimate. `threshold_trades.csv` includes each fixed threshold's signals and trade outcomes, and `size_policy_trades.csv` includes the selected policy's trades.

## Automated walk-forward test (Wikipedia + Google Trends)

The **Walk-forward** workflow tests the rule from the Wikipedia pageviews study on new earnings releases: Wikipedia views and Google Trends both up 1.5× or more year over year before the entry close. The frozen protocol is in [research/walk-forward-plan-2026-12-14.md](research/walk-forward-plan-2026-12-14.md) and the settings are in [config/walkforward.yaml](config/walkforward.yaml).

It runs on a schedule once this file is on `main`, and keeps its state on the `walkforward-data` branch (`events.csv`, `report.md`, saved inputs, the Trends RSS log and uploaded Trends files). Each run:

1. Reads the Nasdaq earnings calendar for the next two weeks and registers consumer companies (SEC SIC code and market cap screen, plus the 15 backtest companies). For new companies it looks up brands and products on Wikidata and keeps the most-viewed Wikipedia articles as the measured products and the Trends terms.
2. Logs Google Trends' "Trending now" RSS feed and any matches with upcoming events (exploratory).
3. On each entry day, checks Wikipedia pageviews. When the rule fires, it opens a GitHub issue with the exact Trends chart link. Download the CSV and upload it through the issue's link before 3:45 p.m. ET.
4. After each release, scores the trade against SPY and updates `report.md`.

It needs the `SEC_CONTACT_EMAIL` secret, which the SEC backtest already uses. Nasdaq's calendar has timed out from GitHub's servers since December 17, 2026. With an `ALPHAVANTAGE_API_KEY` secret (a [free Alpha Vantage key](https://www.alphavantage.co/support/#api-key)), the run switches to Alpha Vantage's earnings calendar when Nasdaq times out, with one request per run. Run it by hand from **Actions → Walk-forward → Run workflow**, with `dry_run` to try it without opening issues or saving state. Offline, `python -m walkforward.run --ledger <folder> --report` rebuilds the report from a ledger checkout.
