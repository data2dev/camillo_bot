"""Do the 'loser words' still predict 3-month underperformance after controlling for size,
profitability and share price?

Replays a saved filing-language run (documents.csv, events.csv, universe.csv, terms.jsonl.gz),
adds controls measured at each 10-K/10-Q filing date, and runs within-quarter regressions of the
3-month move vs SPY on the word score with and without the controls. Words are picked in one
period by the same rule as the main study and tested, unchanged, in the other.

Controls:
* market cap: unadjusted close on the last session on or before the filing date times the
  shares outstanding on that filing's cover page (XBRL dei:EntityCommonStockSharesOutstanding);
* unprofitable: net income reported in that filing (latest, longest period) is below zero;
* share price: unadjusted close (prices are un-split so reverse splits don't inflate old prices);
* a second model also adds a pharma/biotech flag (SIC 2833-2836 or 8731).
"""

import argparse
import csv
import logging
import os
import re
import sys
import time
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from math import log, sqrt
from pathlib import Path
from statistics import mean

from backtest import filing_language as study
from utils.config import load_section

LOG = logging.getLogger(__name__)
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
INCOME_TAGS = ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic")
BIOTECH_SIC = {"2833", "2834", "2835", "2836", "8731"}


# ---------------------------------------------------------------- controls


def shares_by_filing(facts) -> dict[str, float]:
    """Cover-page shares outstanding per accession, summed across share classes on the latest date."""
    entries = defaultdict(set)
    for item in facts.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}) \
            .get("units", {}).get("shares", []):
        entries[item["accn"]].add((item.get("end", ""), float(item["val"])))
    totals = {}
    for accession, values in entries.items():
        latest = max(end for end, _ in values)
        totals[accession] = sum(val for end, val in values if end == latest)
    return totals


def income_by_filing(facts) -> dict[str, float]:
    """Net income in each filing: latest period end, then the longest period."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    result = {}
    for tag in INCOME_TAGS:
        best = {}
        for item in gaap.get(tag, {}).get("units", {}).get("USD", []):
            if "start" not in item or item.get("form") not in {"10-K", "10-Q"}:
                continue
            key = (item["end"], -date.fromisoformat(item["start"]).toordinal())
            if item["accn"] not in best or key > best[item["accn"]][0]:
                best[item["accn"]] = (key, float(item["val"]))
        for accession, (_, value) in best.items():
            result.setdefault(accession, value)
    return result


def unsplit_closes(frame) -> dict[date, float]:
    """yfinance closes are split-adjusted; multiply back by every later split ratio."""
    closes = [(index.date(), float(close)) for index, close in frame["Close"].items() if close == close and close > 0]
    splits = sorted((index.date(), float(ratio)) for index, ratio in frame["Stock Splits"].items() if ratio and ratio > 0)
    raw = {}
    for day, close in closes:
        factor = 1.0
        for split_day, ratio in splits:
            if split_day > day:
                factor *= ratio
        raw[day] = close * factor
    return raw


def price_on_or_before(closes: dict[date, float], day: date):
    sessions = sorted(closes)
    position = bisect_right(sessions, day) - 1
    if position < 0 or (day - sessions[position]).days > 7:
        return None
    return closes[sessions[position]]


def collect_controls(study_dir: Path, out: Path, interval: float):
    import yfinance as yf

    contact = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact):
        raise ValueError("Set SEC_CONTACT_EMAIL to a real contact email for live EDGAR requests")
    sec = study.Sec(f"Camillo Bot Research {contact}", interval)
    with (study_dir / "universe.csv").open(newline="") as file:
        universe = {row["cik"]: row for row in csv.DictReader(file)}
    reports = defaultdict(list)
    with (study_dir / "documents.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            if row["kind"] == "report":
                reports[row["cik"]].append(row)
    out.mkdir(parents=True, exist_ok=True)
    errors = 0
    with (out / "controls.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, ["accession", "cik", "filed", "price", "shares", "market_cap",
                                       "net_income", "biotech"])
        writer.writeheader()
        for number, (cik, company) in enumerate(sorted(universe.items()), 1):
            LOG.info("[%s/%s] %s", number, len(universe), company["ticker"])
            try:
                facts = sec.get_json(FACTS.format(int(cik)))
            except Exception as error:  # missing XBRL is common for a few issuers
                LOG.warning("No company facts for %s: %s", company["ticker"], error)
                facts, errors = {}, errors + 1
            shares, income = shares_by_filing(facts), income_by_filing(facts)
            try:
                frame = yf.Ticker(company["ticker"]).history(
                    start="2018-12-01", end=date.today().isoformat(), auto_adjust=False, actions=True, timeout=30)
                closes = unsplit_closes(frame)
            except Exception as error:
                LOG.warning("No prices for %s: %s", company["ticker"], error)
                closes, errors = {}, errors + 1
            time.sleep(0.2)
            for row in reports.get(cik, []):
                filed = date.fromisoformat(row["filed"])
                price = price_on_or_before(closes, filed)
                count = shares.get(row["accession"])
                writer.writerow({
                    "accession": row["accession"], "cik": cik, "filed": filed, "price": price or "",
                    "shares": count or "", "market_cap": price * count if price and count else "",
                    "net_income": income.get(row["accession"], ""),
                    "biotech": int(str(company["sic"]) in BIOTECH_SIC),
                })
    LOG.info("Controls collected with %s company-level errors", errors)


# ---------------------------------------------------------------- regression


def percentile_ranks(values):
    ranked = study.ranks(values)
    return [(rank - 0.5) / len(values) for rank in ranked]


def winsorize(values, share=0.01):
    ordered = sorted(values)
    low = ordered[int(share * (len(ordered) - 1))]
    high = ordered[int((1 - share) * (len(ordered) - 1))]
    return [min(max(value, low), high) for value in values]


def fama_macbeth(rows, regressors, min_rows=30):
    """Per-quarter OLS of the winsorized move on the rank of the word score plus controls.
    Returns the average coefficient of each regressor and its t-stat across quarters."""
    import numpy as np

    by_quarter = defaultdict(list)
    for row in rows:
        by_quarter[row["quarter"]].append(row)
    slopes = []
    for members in by_quarter.values():
        if len(members) < min_rows:
            continue
        y = np.asarray(winsorize([row["outcome"] for row in members]))
        columns = [np.ones(len(members))]
        for name in regressors:
            values = [row[name] for row in members]
            columns.append(np.asarray(percentile_ranks(values) if name == "word_score" else values, dtype=float))
        x = np.column_stack(columns)
        if np.linalg.matrix_rank(x) < x.shape[1]:
            continue
        coefficients, *_ = np.linalg.lstsq(x, y, rcond=None)
        slopes.append(coefficients[1:])
    if len(slopes) < 3:
        return {name: (None, None) for name in regressors}, len(slopes)
    slopes = np.asarray(slopes)
    result = {}
    for index, name in enumerate(regressors):
        series = slopes[:, index]
        spread = series.std(ddof=1)
        result[name] = (float(series.mean()), float(series.mean() / (spread / sqrt(len(series)))) if spread else None)
    return result, len(slopes)


def bucket_spread(rows):
    """Within each quarter and each size half x profitable/unprofitable bucket, word-score top third
    minus bottom third. Averaged over all buckets with at least 15 filings."""
    groups = defaultdict(list)
    medians = {}
    by_quarter = defaultdict(list)
    for row in rows:
        by_quarter[row["quarter"]].append(row)
    for quarter, members in by_quarter.items():
        caps = sorted(row["log_market_cap"] for row in members)
        medians[quarter] = caps[len(caps) // 2]
    for row in rows:
        size = "large" if row["log_market_cap"] >= medians[row["quarter"]] else "small"
        groups[(row["quarter"], size, row["unprofitable"])].append(row)
    gaps = defaultdict(list)
    for (quarter, size, unprofitable), members in groups.items():
        if len(members) < 15:
            continue
        members = sorted(members, key=lambda row: row["word_score"])
        third = len(members) // 3
        top = mean(row["outcome"] for row in members[-third:])
        bottom = mean(row["outcome"] for row in members[:third])
        gaps[(size, "unprofitable" if unprofitable else "profitable")].append(top - bottom)
    return {key: (mean(values), len(values)) for key, values in sorted(gaps.items())}


def attach_controls(rows, controls):
    usable = []
    for row in rows:
        control = controls.get(row["doc"])
        if not control or not control["market_cap"] or not control["net_income"] or not control["price"]:
            continue
        market_cap, price = float(control["market_cap"]), float(control["price"])
        if market_cap <= 0 or price <= 0:
            continue
        usable.append({**row, "log_market_cap": log(market_cap), "log_price": log(price),
                       "unprofitable": int(float(control["net_income"]) < 0),
                       "biotech": int(control["biotech"])})
    return usable


def fmt(value, spec):
    return "–" if value is None else format(value, spec)


def analyze(study_dir: Path, controls_path: Path, settings, out: Path):
    with controls_path.open(newline="") as file:
        controls = {row["accession"]: row for row in csv.DictReader(file)}
    rows = study.load_view_rows(study_dir, settings)["report_then_3_months"]
    vocabulary, term_sets = study.load_term_sets(study_dir, "report", {row["doc"] for row in rows})
    coverage = sum(1 for row in rows if row["doc"] in controls and controls[row["doc"]]["market_cap"]
                   and controls[row["doc"]]["net_income"])
    lines = [
        "# Do loser words add an edge beyond size, profitability and price?", "",
        f"3-month moves vs SPY after each 10-K/10-Q, 250-company sample. Controls found for {coverage} of "
        f"{len(rows)} filings. Each row below is a within-quarter regression of the move (winsorized at 1%/99%) "
        "on the word score's percentile (0 = most loser-like, 1 = most winner-like), averaged across quarters. "
        "**Word coef** is the expected move difference between the most loser-like and the most winner-like "
        "filing; **t** is across quarters.", "",
    ]
    csv_rows = []
    specs = {
        "words only": ["word_score"],
        "+ size, profit, price": ["word_score", "log_market_cap", "unprofitable", "log_price"],
        "+ biotech flag": ["word_score", "log_market_cap", "unprofitable", "log_price", "biotech"],
    }
    for train, test in (("discovery", "holdout"), ("holdout", "discovery")):
        train_rows = [row for row in rows if row["period"] == train]
        test_rows = [row for row in rows if row["period"] == test]
        winner_terms, loser_terms, *_ = study.discover_terms(
            train_rows, term_sets, vocabulary, settings["extreme_share"], settings["words_per_side"],
            settings["min_extreme_companies"])
        scored = attach_controls(study.score_documents(test_rows, term_sets, vocabulary, winner_terms, loser_terms),
                                 controls)
        label = {"discovery": "2024–26", "holdout": "2020–23"}
        lines += [f"## Words picked in {label[train]}, tested on {label[test]} ({len(scored)} filings)", "",
                  "Loser words: " + ", ".join(f"`{item['term']}`" for item in loser_terms[:12]), "",
                  "| Model | Word coef | t | Market cap coef (t) | Unprofitable coef (t) | Price coef (t) | Quarters |",
                  "|---|---|---|---|---|---|---|"]
        for name, regressors in specs.items():
            result, quarters = fama_macbeth(scored, regressors)
            word = result["word_score"]
            extra = [result.get(key, (None, None)) for key in ("log_market_cap", "unprofitable", "log_price")]
            lines.append(f"| {name} | {fmt(word[0], '+.2%')} | {fmt(word[1], '+.1f')} | " + " | ".join(
                f"{fmt(coef, '+.3f')} ({fmt(t, '+.1f')})" for coef, t in extra) + f" | {quarters} |")
            csv_rows.append({"picked_in": train, "tested_on": test, "model": name, "quarters": quarters,
                             **{f"{key}_coef": value[0] for key, value in result.items()},
                             **{f"{key}_t": value[1] for key, value in result.items()}})
        lines += ["", "Top third minus bottom third by word score, inside each size × profitability bucket:", ""]
        for (size, profit), (gap, count) in bucket_spread(scored).items():
            lines.append(f"- {size} caps, {profit}: {gap:+.2%} on average over {count} quarters")
        lines.append("")
    (out / "controls_report.md").write_text("\n".join(lines), encoding="utf-8")
    study.write_rows(out / "controls_results.csv", csv_rows)
    return "\n".join(lines)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("collect", "analyze", "all"))
    parser.add_argument("--study", type=Path, required=True, help="Folder of a saved filing-language run")
    parser.add_argument("--out", type=Path, default=Path("data/backtest/filing_controls"))
    parser.add_argument("--config", type=Path, default=Path("config"))
    args = parser.parse_args()
    settings = load_section(args.config / "settings.yaml", "filing_language")
    if args.command in {"collect", "all"}:
        collect_controls(args.study, args.out, settings["request_interval"])
    if args.command in {"analyze", "all"}:
        print(analyze(args.study, args.out / "controls.csv", settings, args.out))


if __name__ == "__main__":
    sys.exit(main())
