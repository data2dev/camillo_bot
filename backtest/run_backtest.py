import argparse
import csv
import logging
import os
import re
from collections import defaultdict
from datetime import date, timedelta
from math import isfinite
from pathlib import Path

from backtest.market_cap import estimate_market_cap, load_cap_estimates
from backtest.entry_timing import write_entry_comparison
from backtest.report import write_csv, write_market_cap_report, write_report
from backtest.sec import evaluate, evaluation_periods
from collectors.prices import adjusted_closes
from collectors.sec import Edgar
from signals.trends import month_end, months, shift_month
from utils.config import load_section
from utils.http import JsonClient

LOG = logging.getLogger(__name__)


def read_observations(path, date_field, value_field=None, convert=None, *, optional_value=False):
    observations = defaultdict(dict)
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        expected = {"ticker", date_field}
        if optional_value and value_field not in (reader.fieldnames or []):
            value_field = None
        if value_field:
            expected.add(value_field)
        if not expected.issubset(reader.fieldnames or []):
            raise ValueError(f"{path} requires columns {', '.join(sorted(expected))}")
        for row in reader:
            ticker, day = row["ticker"], date.fromisoformat(row[date_field])
            if day in observations[ticker]:
                raise ValueError(f"{path} has a duplicate observation for {ticker} on {day}")
            observations[ticker][day] = convert(row[value_field]) if value_field else None
    return observations


def count_value(value):
    count = int(value)
    if count < 0:
        raise ValueError("EDGAR counts must be nonnegative")
    return count


def price_value(value):
    price = float(value)
    if not isfinite(price) or price <= 0:
        raise ValueError("Adjusted closing prices must be positive and finite")
    return price


def validate_settings(settings):
    history, start, holdout, end, cutoff = (
        settings[name] for name in (
            "history_start", "evaluation_start", "holdout_start", "evaluation_end", "as_of",
        )
    )
    if not history < start <= holdout <= end <= cutoff <= date.today():
        raise ValueError("SEC dates must be chronological and the cutoff cannot be in the future")
    if "replication_start" in settings and not start < settings["replication_start"] < holdout:
        raise ValueError("Replication must start after calibration and before holdout")
    if any(day.day != 1 for day in (history, *evaluation_periods(settings).values())):
        raise ValueError("History and evaluation periods must start on the first of a month")
    positive_ints = (
        "rolling_months", "persistence_months", "min_prior_count", "min_current_count",
        "max_days_to_earnings", "post_earnings_sessions",
    )
    if any(type(settings[name]) is not int or settings[name] < 1 for name in positive_ints):
        raise ValueError("Window, persistence, minimum counts, and timing settings must be positive integers")
    if not isfinite(settings["min_yoy_ratio"]) or settings["min_yoy_ratio"] <= 1:
        raise ValueError("The minimum year-over-year ratio must be finite and above one")
    warmup = 12 + settings["rolling_months"] + settings["persistence_months"] - 1
    if history > shift_month(start, -warmup):
        raise ValueError(f"History must start at least {warmup} months before evaluation")
    if walk_forward := settings.get("walk_forward"):
        first_year = walk_forward["start"]
        ratios = walk_forward["ratios"]
        if not start < first_year <= end or (first_year.month, first_year.day) != (1, 1):
            raise ValueError("Annual recalibration must start on January 1 within the evaluation")
        if settings["min_yoy_ratio"] not in ratios or any(
            not isfinite(ratio) or ratio < settings["min_yoy_ratio"] for ratio in ratios
        ):
            raise ValueError("Recalibration needs the fixed ratio and ratios at least as strict")
        minimum = walk_forward["min_completed_signals"]
        if type(minimum) is not int or minimum < 1:
            raise ValueError("The number of completed training signals must be a positive integer")
    if cap := settings.get("market_cap"):
        if cap["snapshot"] >= start or not 0 < cap["minimum"] < cap.get("maximum", float("inf")):
            raise ValueError("Market-cap bounds must be positive and the snapshot must precede evaluation")


def run_sec(args):
    settings = load_section(args.config / "settings.yaml", "sec")
    case_section = "sec"
    if args.cohort != "original":
        case_section = f"sec_{args.cohort}"
        settings.update(load_section(args.config / "settings.yaml", case_section))
    cases = load_section(args.config / "backtest_cases.yaml", case_section)
    validate_settings(settings)
    start, cutoff = settings["evaluation_start"], settings["as_of"]
    count_months = list(months(
        settings["history_start"], settings["evaluation_end"].replace(day=1) - timedelta(days=1),
    ))
    count_input = read_observations(args.counts, "month", "count", count_value) if args.counts else None
    resume_counts = (
        read_observations(args.resume_counts, "month", "count", count_value)
        if args.resume_counts else {}
    )
    earnings_input = (
        read_observations(
            args.earnings, "date", "report_date",
            lambda value: date.fromisoformat(value) if value else None, optional_value=True,
        )
        if args.earnings else None
    )
    price_input = read_observations(args.prices, "date", "adjusted_close", price_value) if args.prices else None
    cap_settings = settings.get("market_cap")
    cap_input = load_cap_estimates(args.market_caps, cap_settings["snapshot"]) if args.market_caps else None
    edgar = None
    if count_input is None or earnings_input is None or (cap_settings and cap_input is None):
        contact = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact):
            raise ValueError("Set SEC_CONTACT_EMAIL to a real contact email for live EDGAR requests")
        edgar = Edgar(JsonClient(args.cache / "sec", f"Camillo Bot Research {contact}"))

    def prices_for(ticker):
        if price_input is None:
            return adjusted_closes(ticker, start, cutoff, args.cache / "prices")
        return {day: price for day, price in price_input[ticker].items() if start <= day <= cutoff}

    errors, outcomes = [], []
    cap_estimates = []
    if cap_settings:
        qualified = []
        excluded_issuers = {int(cik) for cik in cap_settings.get("excluded_issuers", {}).values()}
        maximum = cap_settings.get("maximum", float("inf"))
        for case in cases:
            ticker = case["ticker"]
            if int(case["cik"]) in excluded_issuers:
                LOG.info("Skipping %s because its issuer is outside the research universe", ticker)
                continue
            try:
                estimate = (
                    cap_input[ticker] if cap_input is not None else estimate_market_cap(
                        case, cap_settings["snapshot"], edgar, args.cache / "prices",
                    )
                )
                cap_estimates.append(estimate)
                if cap_settings["minimum"] <= estimate.market_cap <= maximum:
                    qualified.append(case)
            except (KeyError, OSError, ValueError, RuntimeError) as error:
                errors.append(f"{ticker} market cap: {error}")
        cases = qualified
        if not cases:
            errors.append("No companies qualified for the market-cap cohort")
    walk_forward = settings.get("walk_forward")
    ratios = walk_forward["ratios"] if walk_forward else [settings["min_yoy_ratio"]]
    outcomes_by_ratio = {ratio: [] for ratio in ratios}
    sensitivity = settings.get("sensitivity", {})
    sensitivity_outcomes = {label: [] for label in sensitivity}
    all_counts, all_earnings, all_prices = {}, {}, {}
    benchmark_ticker = settings["benchmark"]
    try:
        benchmark = prices_for(benchmark_ticker)
        if not benchmark:
            raise ValueError("no sessions in the evaluation window")
        all_prices[benchmark_ticker] = benchmark
    except (OSError, ValueError, RuntimeError) as error:
        errors.append(f"{benchmark_ticker} prices: {error}")
        benchmark = {}

    for case in cases:
        ticker, term = case["ticker"], case["term"]
        LOG.info("Collecting inputs for %s (%s)", ticker, term)
        try:
            if count_input is None:
                counts = all_counts.setdefault(ticker, {})
                saved = resume_counts.get(ticker, {})
                for month in count_months:
                    counts[month] = saved[month] if month in saved else edgar.mention_count(
                        term, month, month_end(month), settings["forms"],
                    )
            else:
                missing = [month for month in count_months if month not in count_input[ticker]]
                if missing:
                    raise ValueError(f"missing {len(missing)} months of counts, beginning {missing[0]}")
                counts = {month: count_input[ticker][month] for month in count_months}
            all_counts[ticker] = counts
            earnings = (
                edgar.earnings_reports(case["cik"], ticker, start, cutoff) if earnings_input is None
                else {day: value for day, value in earnings_input[ticker].items() if start <= day <= cutoff}
            )
            all_earnings[ticker] = earnings
            if not earnings:
                errors.append(f"{ticker}: no earnings dates in the evaluation and follow-up window")
            prices = prices_for(ticker)
            all_prices[ticker] = prices
            rows = list(evaluate(ticker, counts, earnings, prices, benchmark, settings))
            outcomes.extend(rows)
            for ratio in ratios:
                if ratio == settings["min_yoy_ratio"]:
                    outcomes_by_ratio[ratio].extend(rows)
                else:
                    outcomes_by_ratio[ratio].extend(evaluate(
                        ticker, counts, earnings, prices, benchmark,
                        {**settings, "min_yoy_ratio": ratio},
                    ))
            for label, overrides in sensitivity.items():
                sensitivity_outcomes[label].extend(evaluate(
                    ticker, counts, earnings, prices, benchmark, {**settings, **overrides},
                ))
            missing_prices = sum(row.status == "missing_prices" for row in rows)
            if missing_prices:
                errors.append(f"{ticker}: {missing_prices} observations are missing price coverage")
        except (KeyError, OSError, ValueError, RuntimeError) as error:
            errors.append(f"{ticker}: {error}")

    sources = ", ".join(
        f"{name} ({'CSV' if path else provider})"
        for name, path, provider in (
            ("mentions", args.counts, "EDGAR full-text with saved counts" if args.resume_counts else "EDGAR full-text"),
            ("earnings", args.earnings, "EDGAR submissions"),
            ("prices", args.prices, "Yahoo Finance"),
        )
    )
    write_report(
        args.output, settings, cases, outcomes, errors, sources, outcomes_by_ratio, sensitivity_outcomes,
    )
    if cap_settings:
        write_market_cap_report(args.output, cap_settings, cap_estimates)
    if settings.get("compare_pre_earnings_entry"):
        write_entry_comparison(args.output, outcomes, all_earnings, all_prices, benchmark_ticker)
    write_csv(
        args.output / "counts.csv", ("ticker", "month", "count"),
        ((ticker, month, count) for ticker, rows in all_counts.items() for month, count in sorted(rows.items())),
    )
    write_csv(
        args.output / "earnings.csv", ("ticker", "date", "report_date"),
        ((ticker, day, reports[day]) for ticker, reports in all_earnings.items() for day in sorted(reports)),
    )
    write_csv(
        args.output / "prices.csv", ("ticker", "date", "adjusted_close"),
        ((ticker, day, price) for ticker, rows in all_prices.items() for day, price in sorted(rows.items())),
    )
    for error in errors:
        LOG.error("%s", error)
    print(f"Report: {args.output / 'report.md'}")
    return int(bool(errors))


def main():
    parser = argparse.ArgumentParser(description="Run a Camillo Bot research backtest.")
    subcommands = parser.add_subparsers(dest="backtest", required=True)
    sec = subcommands.add_parser("sec", help="Test whether EDGAR mention growth leads earnings-period returns")
    sec.add_argument("--cohort", choices=("original", "expanded", "broad", "small", "mid", "large"), default="original")
    for name, default, help_text in (
        ("config", Path("config"), "Directory containing settings.yaml and backtest_cases.yaml"),
        ("cache", Path(".cache/backtest"), "Local HTTP and price-provider cache"),
        ("output", Path("data/backtest/sec"), "Report and CSV output directory"),
        ("earnings", None, "Replay earnings dates from an earnings CSV"),
        ("prices", None, "Replay adjusted closing prices from a prices CSV"),
        ("market-caps", None, "Replay a size-screened cohort's market-cap snapshot from a CSV"),
    ):
        sec.add_argument(f"--{name}", type=Path, default=default, help=help_text)
    counts = sec.add_mutually_exclusive_group()
    counts.add_argument("--counts", type=Path, help="Replay mentions from a complete counts CSV")
    counts.add_argument("--resume-counts", type=Path, help="Reuse counts from a previous run of the same cohort")
    args = parser.parse_args()
    if args.market_caps and args.cohort not in {"small", "mid", "large"}:
        parser.error("--market-caps requires a size-screened cohort (small, mid, or large)")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        return run_sec(args)
    except (KeyError, OSError, TypeError, ValueError) as error:
        LOG.error("%s", error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
