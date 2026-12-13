"""Collect and replay Google Trends earnings study inputs."""

import argparse
import csv
import os
import re
import sys
from bisect import bisect_left, bisect_right
from datetime import date, datetime, time, timedelta
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

from collectors.prices import adjusted_closes
from collectors.sec import SUBMISSIONS
from utils.http import JsonClient

CASES = {"TTWO": ("0000946581", "GTA 6"), "OC": ("0001370946", "roof repair")}
PRODUCT_EVENTS = {
    "MAT": ("0000063276", date(2023, 7, 26)),
    "AAPL": ("0000320193", date(2024, 10, 31)),
    "NKE": ("0000320187", date(2025, 3, 20)),
    "TTWO": ("0000946581", date(2026, 11, 9)),
}
START = date(2022, 1, 1)
EASTERN = ZoneInfo("America/New_York")
# Item 2.02 and Exhibit 99.1 date this earnings release July 26 despite the
# earlier report date on the cover page of this multi-item filing.
# https://www.sec.gov/Archives/edgar/data/63276/000162828023025710/matq22023exhibit991.htm
CONFIRMED_RELEASES = {"0001628280-23-025710": "2023-07-26"}


def collect(end, cache, products=False):
    contact = os.environ["SEC_CONTACT_EMAIL"]
    edgar = JsonClient(cache / "sec", f"Camillo Bot Research {contact}")
    benchmark = adjusted_closes("SPY", START - timedelta(days=7), end, cache / "prices")
    sessions = sorted(benchmark)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("ticker", "filing", "report_date", "accepted", "accession", "entry", "same_day",
                     "next_day", "stock_same", "spy_same", "stock_next", "spy_next"))
    issuers = PRODUCT_EVENTS if products else CASES
    for ticker, (cik, _) in issuers.items():
        closes = adjusted_closes(ticker, sessions[0], end, cache / "prices")
        filings = edgar.get(f"{SUBMISSIONS}CIK{cik}.json", max_age=86400)["filings"]
        tables = [filings["recent"]]
        for archive in filings["files"]:
            if archive["filingTo"] >= START.isoformat() and archive["filingFrom"] <= end.isoformat():
                tables.append(edgar.get(f"{SUBMISSIONS}{archive['name']}"))
        keys = ("form", "items", "filingDate", "reportDate", "acceptanceDateTime", "accessionNumber")
        rows = sorted(row for table in tables for row in zip(*(table[key] for key in keys), strict=True))
        for form, items, filed, report_date, accepted, accession in rows:
            if form != "8-K" or "2.02" not in re.split(r"[,;\s]+", items):
                continue
            release = date.fromisoformat(filed)
            if not START <= release <= end:
                continue
            if products and release != PRODUCT_EVENTS[ticker][1]:
                continue
            before = bisect_left(sessions, release)
            after = bisect_right(sessions, release)
            if not before or after == len(sessions) or release not in benchmark:
                continue
            entry, next_day = sessions[before - 1], sessions[after]
            writer.writerow((ticker, release, report_date, accepted, accession, entry, release, next_day,
                             closes[release] / closes[entry] - 1, benchmark[release] / benchmark[entry] - 1,
                             closes[next_day] / closes[entry] - 1, benchmark[next_day] / benchmark[entry] - 1))


def previous_month(day):
    return (day.replace(day=1) - timedelta(days=1)).replace(day=1)


def read_months(path, term):
    with path.open(newline="", encoding="utf-8-sig") as file:
        rows = csv.DictReader(file)
        months = {}
        for row in rows:
            month = date.fromisoformat(row["Time"])
            if month.day != 1 or month in months:
                raise ValueError(f"Expected one observation per month in {path}")
            months[month] = int(row[term])
    return months


def reaction_timing(row):
    # A delayed filing does not establish the public announcement time.
    release_date = CONFIRMED_RELEASES.get(row["accession"], row["report_date"])
    if release_date != row["filing"]:
        return None
    accepted = datetime.fromisoformat(row["accepted"].replace("Z", "+00:00")).astimezone(EASTERN)
    if accepted.date().isoformat() != row["filing"]:
        return None
    if accepted.time() < time(9, 30):
        return "same"
    if accepted.time() >= time(16):
        return "next"
    return None


def score_products(events, exports):
    with events.open(newline="") as file:
        earnings = {row["ticker"]: row for row in csv.DictReader(file)}
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("ticker", "earnings", "entry", "exit", "coverage", "peak_dates",
                     "recent_mean", "baseline_mean", "ratio", "qualifies", "stock_return", "excess_vs_spy"))
    for ticker, path in zip(PRODUCT_EVENTS, exports, strict=True):
        row = earnings[ticker]
        timing = reaction_timing(row)
        entry = date.fromisoformat(row["entry"])
        with path.open(newline="", encoding="utf-8-sig") as file:
            dates = {}
            reader = csv.reader(file)
            next(reader)
            for day, value in reader:
                observed = date.fromisoformat(day)
                if observed in dates:
                    raise ValueError(f"Duplicate observation for {day} in {path}")
                dates[observed] = int(value)
        peak = max(dates.values())
        peak_dates = " ".join(str(day) for day in sorted(dates) if dates[day] == peak)
        required = [entry - timedelta(days=offset) for offset in range(35, 0, -1)]
        baseline, recent, ratio, qualifies = "", "", "", ""
        coverage = "incomplete_daily_window"
        if all(day in dates for day in required):
            baseline = mean(dates[day] for day in required[:28])
            recent = mean(dates[day] for day in required[28:])
            coverage = "complete" if baseline else "zero_baseline"
            if baseline:
                ratio = recent / baseline
                qualifies = ratio >= 2
        ret = float(row[f"stock_{timing}"]) if timing else ""
        excess = ret - float(row[f"spy_{timing}"]) if timing else ""
        writer.writerow((ticker, row["filing"], entry, row[f"{timing}_day"] if timing else "",
                         coverage, peak_dates, recent, baseline, ratio, qualifies, ret, excess))


def score(events, gta, roofing):
    months = {ticker: read_months(path, CASES[ticker][1])
              for ticker, path in (("TTWO", gta), ("OC", roofing))}
    with events.open(newline="") as file:
        rows = sorted(csv.DictReader(file), key=lambda row: (row["ticker"], row["filing"]))
    print("ticker,earnings,entry,exit,source_month,interest,comparison_interest,above_baseline,stock_return,excess_vs_spy")
    groups = {}
    for row in rows:
        ticker = row["ticker"]
        series = months[ticker]
        timing = reaction_timing(row)
        if timing is None:
            print(f"Excluded {ticker} {row['filing']}: ambiguous release timing", file=sys.stderr)
            continue
        entry = date.fromisoformat(row["entry"])
        month = previous_month(entry)
        if month not in series:
            continue
        if ticker == "OC":
            comparison = series.get(month.replace(year=month.year - 1))
        else:
            earlier = sorted(day for day in series if day < month)[-3:]
            comparison = mean(series[day] for day in earlier) if len(earlier) == 3 else None
        ret = float(row[f"stock_{timing}"])
        excess = ret - float(row[f"spy_{timing}"])
        label = ""
        if comparison is not None:
            above = series[month] > comparison
            label = str(above)
            groups.setdefault((ticker, above), []).append(excess)
        print(f"{ticker},{row['filing']},{entry},{row[timing + '_day']},{month},{series[month]},"
              f"{'' if comparison is None else f'{comparison:.3f}'},{label},{ret:.6f},{excess:.6f}")
    for (ticker, above), returns in sorted(groups.items()):
        wins = sum(ret > 0 for ret in returns)
        print(f"{ticker} above baseline={above}: {wins}/{len(returns)} beat SPY, "
              f"mean excess {mean(returns):+.2%}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("collect")
    live.add_argument("--end", type=date.fromisoformat, default=date.today())
    live.add_argument("--cache", type=Path, default=Path("data/cache"))
    live.add_argument("--products", action="store_true")
    replay = commands.add_parser("score")
    replay.add_argument("events", type=Path)
    replay.add_argument("gta", type=Path)
    replay.add_argument("roofing", type=Path)
    products = commands.add_parser("score-products")
    products.add_argument("events", type=Path)
    products.add_argument("exports", type=Path, nargs=4, metavar="CSV",
                          help="Barbie, iPhone, Nike and GTA 6 exports in that order")
    args = parser.parse_args()
    if args.command == "collect":
        collect(args.end, args.cache, args.products)
    elif args.command == "score":
        score(args.events, args.gta, args.roofing)
    else:
        score_products(args.events, args.exports)


if __name__ == "__main__":
    main()
