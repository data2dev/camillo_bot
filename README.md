# Camillo Bot

Camillo Bot is a personal research project for testing whether observable changes in demand or adoption show up before public-company earnings or market returns. The eventual monitor favors a small number of well-supported alerts for human review.

## Review and CI

GitHub Actions runs the offline tests on Python 3.11 and 3.12 on pushes and pull requests. CI needs no SEC contact or market data. For the initial review, push `codex/sec-backtest` and open a pull request into `main`.

## Run the SEC backtest in GitHub Actions

1. On GitHub, add `SEC_CONTACT_EMAIL` under **Settings → Secrets and variables → Actions → New repository secret**. Use a real contact address for the EDGAR User-Agent.
2. Once this code is on the repository's default branch, open **Actions → SEC backtest → Run workflow** and choose the cohort.
3. Read the run summary and download the `sec-backtest` artifact. It contains the Markdown report, one row per evaluated month in `events.csv`, and the input snapshots `counts.csv`, `earnings.csv`, and `prices.csv`. Check **Data errors** if the workflow fails after collecting some inputs.

The workflow uses EDGAR full-text hit counts, 8-K Item 2.02 filings, and Yahoo Finance adjusted closes. All thresholds and dates are in [settings.yaml](config/settings.yaml), and ticker/term mappings are in [backtest_cases.yaml](config/backtest_cases.yaml).

- **Original** covers MongoDB (MDB), Datadog (DDOG), and Elasticsearch (ESTC), with 2023–24 calibration and a 2025 holdout.
- **Expanded** tests 15 previously untested U.S. public software companies across developer tools, cloud infrastructure, cybersecurity, and enterprise applications. The universe was chosen before running these cases, using companies already public by the end of 2021 with recognizable terms to search. It uses the same thresholds, with 2023–24 calibration, 2025 replication on new companies, and January–June 2026 holdout signal dates. Data through December 11, 2026 gives late signals time to reach the defined earnings and exit window. The selected-company sample can miss delisted and failed firms.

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

Use `--cohort original` when replaying the original three-company artifact.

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

## Automated walk-forward test (Wikipedia + Google Trends)

The **Walk-forward** workflow tests the rule from the Wikipedia pageviews study on new earnings releases: Wikipedia views and Google Trends both up 1.5× or more year over year before the entry close. The frozen protocol is in [research/walk-forward-plan-2026-12-14.md](research/walk-forward-plan-2026-12-14.md) and the settings are in [config/walkforward.yaml](config/walkforward.yaml).

It runs on a schedule once this file is on `main`, and keeps its state on the `walkforward-data` branch (`events.csv`, `report.md`, saved inputs, the Trends RSS log and uploaded Trends files). Each run:

1. Reads the Nasdaq earnings calendar for the next two weeks and registers consumer companies (SEC SIC code and market cap screen, plus the 15 backtest companies). For new companies it looks up brands and products on Wikidata and keeps the most-viewed Wikipedia articles as the measured products and the Trends terms.
2. Logs Google Trends' "Trending now" RSS feed and any matches with upcoming events (exploratory).
3. On each entry day, checks Wikipedia pageviews. When the rule fires, it opens a GitHub issue with the exact Trends chart link. Download the CSV and upload it through the issue's link before 3:45 p.m. ET.
4. After each release, scores the trade against SPY and updates `report.md`.

It needs the `SEC_CONTACT_EMAIL` secret, which the SEC backtest already uses. Run it by hand from **Actions → Walk-forward → Run workflow**, with `dry_run` to try it without opening issues or saving state. Offline, `python -m walkforward.run --ledger <folder> --report` rebuilds the report from a ledger checkout.
