# Camillo Bot

Camillo Bot is a personal research project for testing whether observable changes in demand or adoption show up before public-company earnings or market returns. The eventual monitor favors a small number of well-supported alerts for human review.

## Review and CI

GitHub Actions runs the offline tests on Python 3.11 and 3.12 on pushes and pull requests. CI needs no SEC contact or market data. For the initial review, push `codex/sec-backtest` and open a pull request into `main`.

## Run the SEC backtest in GitHub Actions

1. On GitHub, add `SEC_CONTACT_EMAIL` under **Settings → Secrets and variables → Actions → New repository secret**. Use a real contact address for the EDGAR User-Agent.
2. Once this code is on the repository's default branch, open **Actions → SEC backtest → Run workflow**.
3. Read the run summary and download the `sec-backtest` artifact. It contains the Markdown report, one row per evaluated month in `events.csv`, and the input snapshots `counts.csv`, `earnings.csv`, and `prices.csv`. Check **Data errors** if the workflow fails after collecting some inputs.

The workflow evaluates MongoDB (MDB), Datadog (DDOG), and Elasticsearch (ESTC) using EDGAR full-text hit counts, 8-K Item 2.02 filings, and Yahoo Finance adjusted closes. The 2023–24 calibration rows and 2025 holdout rows are reported separately. All thresholds and dates are in [settings.yaml](config/settings.yaml), and ticker/term mappings are in [backtest_cases.yaml](config/backtest_cases.yaml).

A signal fires after the trailing three completed months have at least 1.5× the hits from the same months a year earlier for two months in a row, subject to minimum counts. Each episode triggers once. The report compares the stock's return with SPY over the same dates, then compares signal months with other months for those stocks. Look at the number of scored holdout signals, earnings lead times, and both comparisons before drawing a conclusion. This is a small retrospective case study. EDGAR hits can include duplicate filings and self-mentions, and the filings are only a proxy for release dates.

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
python -m backtest.run_backtest sec \
  --counts sec-backtest/counts.csv \
  --earnings sec-backtest/earnings.csv \
  --prices sec-backtest/prices.csv
```

The SEC cache and generated reports are local files. Keep live credentials in GitHub Actions secrets or your local environment. See [ROADMAP.md](ROADMAP.md) for the YouTube backtest and later monitoring work.
