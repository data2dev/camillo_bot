import argparse
import csv
import logging
import os
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.error import HTTPError

import yaml

from backtest.nasdaq_universe import prepare_nasdaq
from backtest.report import write_csv
from backtest.sp500_report import combine, read_csv
from backtest.sp500_scan import COVERAGE_FIELDS, THRESHOLD_TRADE_FIELDS, TRADE_FIELDS, scan_member
from backtest.sp500_universe import prepare
from backtest.vgt_universe import prepare_vgt
from collectors.prices import adjusted_closes
from collectors.sec import Edgar
from utils.config import load_section
from utils.http import JsonClient

LOG = logging.getLogger(__name__)
PILOTS = {
    "sp500": {"ADI", "APH", "CDW", "FIS", "GEN", "STX"},
    "nasdaq100": {"ADI", "CDW", "MELI", "MRVL", "STX", "WBD"},
    "vgt": {"AAPL", "ADI", "APH", "CDW", "IBM", "MRVL", "STX", "ZBRA"},
    "vgt_oos": {"AAPL", "ADI", "APH", "CDW", "IBM", "MRVL", "STX", "ZBRA"},
    "sp500_research": {"ADI", "CAT", "CEG", "ETN", "VRT", "VST"},
}


def write_records(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def skipped_rows(members, detail):
    return [
        {**{key: row[key] for key in COVERAGE_FIELDS if key in row},
         "eligibility": "unknown", "signal_status": "unscanned", "detail": detail}
        for row in members
    ]


def sec_client(cache):
    contact = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact):
        raise ValueError("Set SEC_CONTACT_EMAIL for live EDGAR requests")
    return JsonClient(cache, f"Camillo Bot Research {contact}", interval=0.34, shared_queue=True)


def load_saved_counts(path):
    saved = defaultdict(dict)
    if path:
        for row in read_csv(path):
            key = row["cik"], row["term"]
            month = date.fromisoformat(row["month"])
            count = int(row["count"])
            if count < 0 or saved[key].get(month, count) != count:
                raise ValueError(f"Unusable saved count for {key} in {month}")
            saved[key][month] = count
    return saved


def execute_shard(args, config, settings):
    edgar = Edgar(sec_client(args.cache / "edgar"))
    saved = load_saved_counts(args.reuse_counts)
    args.output.mkdir(parents=True, exist_ok=True)
    price_cache = args.cache / "prices"
    benchmark = adjusted_closes(
        settings["benchmark"], settings["evaluation_start"], settings["as_of"], price_cache,
    )
    groups = defaultdict(list)
    for row in read_csv(args.universe):
        if int(row["shard"]) == args.shard and (not args.pilot or row["ticker"] in PILOTS[args.index]):
            row["month"] = date.fromisoformat(row["month"])
            groups[row["ticker"], row["cik"], row["term"]].append(row)
    coverage, trades, counts = [], [], []
    grid = [] if args.threshold_grid else None
    stopped = False
    for (ticker, cik, term), members in sorted(groups.items()):
        if stopped:
            coverage.extend(skipped_rows(members, "SEC access paused after a denial or rate limit"))
            continue
        LOG.info("Shard %s: %s (%s)", args.shard, ticker, term)
        try:
            stock_coverage, stock_trades, history = scan_member(
                members, config, settings, edgar, price_cache, benchmark, saved.get((cik, term)), grid,
            )
        except HTTPError as error:
            detail = f"{error.url.split('/')[2]} returned HTTP {error.code}"
            stopped = error.code in {403, 429}
            LOG.warning("%s: %s", ticker, detail)
            coverage.extend(skipped_rows(members, detail))
        except (LookupError, OSError, ValueError, RuntimeError) as error:
            LOG.warning("%s: %s", ticker, error)
            coverage.extend(skipped_rows(members, str(error)))
        else:
            coverage.extend(stock_coverage)
            trades.extend(stock_trades)
            counts.extend((ticker, cik, term, month, count) for month, count in sorted(history.items()))
    write_records(args.output / "coverage.csv", COVERAGE_FIELDS, coverage)
    write_records(args.output / "trades.csv", TRADE_FIELDS, trades)
    if grid is not None:
        write_records(args.output / "threshold_trades.csv", THRESHOLD_TRADE_FIELDS, grid)
    write_csv(args.output / "counts.csv", ("ticker", "cik", "term", "month", "count"), counts)
    print(f"Shard {args.shard}: {len(groups)} ticker/issuer queries, {len(coverage)} company-months, {len(trades)} signals")


def main():
    parser = argparse.ArgumentParser(description="Run historical index SEC signals and score the pre-earnings entry.")
    parser.add_argument("--config", type=Path, default=Path("config"))
    parser.add_argument("--index", choices=PILOTS, default="sp500")
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("prepare")
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--shards", type=int, default=24, choices=range(1, 33))
    scan = subparsers.add_parser("scan")
    scan.add_argument("--universe", type=Path, required=True)
    scan.add_argument("--output", type=Path, required=True)
    scan.add_argument("--cache", type=Path, default=Path(".cache/sp500"))
    scan.add_argument("--shard", type=int, required=True)
    scan.add_argument("--pilot", action="store_true")
    scan.add_argument("--reuse-counts", type=Path)
    scan.add_argument("--threshold-grid", action="store_true")
    report = subparsers.add_parser("combine")
    report.add_argument("--universe", type=Path, required=True)
    report.add_argument("--inputs", type=Path, required=True)
    report.add_argument("--output", type=Path, required=True)
    report.add_argument("--pilot", action="store_true")
    report.add_argument("--threshold-grid", action="store_true")
    report.add_argument("--macro-series", type=Path, help="FRED SAHMREALTIME CSV for sp500_research")
    args = parser.parse_args()
    if getattr(args, "threshold_grid", False) and args.index != "vgt":
        parser.error("--threshold-grid requires --index vgt")
    if args.command == "combine" and (args.index == "sp500_research") != bool(args.macro_series):
        parser.error("--macro-series is required for sp500_research combine only")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    with (args.config / "sp500.yaml").open(encoding="utf-8") as source:
        config = yaml.safe_load(source)
    if args.index == "sp500_research":
        with (args.config / "sp500_research.yaml").open(encoding="utf-8") as source:
            research_config = yaml.safe_load(source)
        config["metadata"] = research_config.pop("earlier_metadata") + config["metadata"]
        config["share_snapshots"].update(research_config.pop("share_snapshots"))
        # The early exclusions are derived from the completed January cap snapshot.
        for year in config["share_snapshots"].keys() - config["exclude_ciks"].keys():
            config["exclude_ciks"][year] = []
        config.update(research_config)
    elif args.index != "sp500":
        with (args.config / f"{args.index}.yaml").open(encoding="utf-8") as source:
            config.update(yaml.safe_load(source))
    if args.command == "prepare":
        with (args.config / "backtest_cases.yaml").open(encoding="utf-8") as source:
            cohorts = yaml.safe_load(source)
        overrides = {
            str(int(row["cik"])): row["term"]
            for group in cohorts.values() for row in group if "cik" in row
        }
        if args.index in {"sp500", "sp500_research"}:
            count = prepare(config, args.output, args.shards, overrides)
        else:
            build = prepare_nasdaq if args.index == "nasdaq100" else prepare_vgt
            count = build(config, args.output, args.shards, overrides, sec_client(args.output / "edgar"))
        print(f"Prepared {count} issuer-month rows")
    elif args.command == "scan":
        settings = load_section(args.config / "settings.yaml", "sec")
        settings.update(load_section(args.config / "settings.yaml", "sec_large"))
        settings.update({key: config[key] for key in ("evaluation_start", "evaluation_end", "as_of")})
        settings.update({
            key: config[key] for key in ("post_earnings_sessions", "exit_after_report_date") if key in config
        })
        execute_shard(args, config, settings)
    else:
        expected = [row for row in read_csv(args.universe) if not args.pilot or row["ticker"] in PILOTS[args.index]]
        combine(args.inputs, args.output, expected, config, args.pilot, args.threshold_grid, args.macro_series)


if __name__ == "__main__":
    main()
