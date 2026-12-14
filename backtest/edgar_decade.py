"""Own-filings rule on 2010-2019 tech. Plan: research/edgar-own-filings-2010s-plan-2026-12-14.md"""

import argparse
import logging
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import yaml

from backtest import edgar_tests as et
from backtest.report import write_csv
from backtest.sp500_report import read_csv

LOG = logging.getLogger(__name__)
START, END = date(2010, 1, 1), date(2019, 12, 1)
ENTRY_END = date(2019, 12, 31)
EXIT_END = date(2020, 6, 30)
HIT_START, HIT_END = date(2008, 9, 1), date(2019, 11, 1)
# Last trading session of each prior year.
SNAPSHOTS = {
    2010: date(2009, 12, 31), 2011: date(2010, 12, 31), 2012: date(2011, 12, 30), 2013: date(2012, 12, 31),
    2014: date(2013, 12, 31), 2015: date(2014, 12, 31), 2016: date(2015, 12, 31), 2017: date(2016, 12, 30),
    2018: date(2017, 12, 29), 2019: date(2018, 12, 31),
}
AUGMENT = {"GOOGL", "GOOG", "FB", "META"}
COVERAGE_FIELDS = ("ticker", "cik", "company", "sector", "term", "month", "market_cap", "eligibility", "detail")


def tech_rows(universe):
    """Monthly S&P 500 members classed as IT, plus Alphabet and Meta (IT before September 2018)."""
    kept, missing = [], Counter()
    for row in universe:
        month = row["month"][:4]
        if not row["cik"]:
            missing[month] += 1
            continue
        if row["sector"] == et.SECTOR or row["ticker"] in AUGMENT:
            kept.append({**row, "sector": et.SECTOR})
    return kept, missing


def prepare(config_dir, output):
    from backtest.sp500_universe import prepare as prepare_sp500

    with (config_dir / "sp500.yaml").open(encoding="utf-8") as source:
        config = yaml.safe_load(source)
    with (config_dir / "sp500_research.yaml").open(encoding="utf-8") as source:
        research = yaml.safe_load(source)
    with (config_dir / "backtest_cases.yaml").open(encoding="utf-8") as source:
        cohorts = yaml.safe_load(source)
    overrides = {
        str(int(row["cik"])): row["term"] for group in cohorts.values() for row in group if "cik" in row
    }
    config.update(evaluation_start=START, evaluation_end=END)
    config["metadata"] = research["earlier_metadata"] + config["metadata"]
    output.mkdir(parents=True, exist_ok=True)
    prepare_sp500(config, output, 1, overrides)
    universe = read_csv(output / "universe.csv")
    kept, missing = tech_rows(universe)
    write_csv(output / "tech_universe.csv", tuple(kept[0]), [list(row.values()) for row in kept])
    total = Counter(row["month"][:4] for row in universe)
    lines = [f"{year}: {missing[year]}/{total[year]} member-months without a dated CIK and sector"
             for year in sorted(total)]
    (output / "universe_coverage.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Tech issuer-months: {len(kept)}")
    print("\n".join(lines))


def caps(universe_dir, output, edgar, price_cache):
    from backtest.sp500_scan import historical_cap, price_inputs

    rows = read_csv(universe_dir / "tech_universe.csv")
    groups = defaultdict(list)
    for row in rows:
        groups[row["ticker"], row["cik"]].append(row)
    coverage = []
    for (ticker, cik), members in sorted(groups.items()):
        try:
            raw, _, splits = price_inputs(ticker, date(2009, 6, 1), price_cache)
        except Exception as error:  # noqa: BLE001 - recorded in coverage
            raw, splits, failure = {}, {}, f"prices: {error}"[:200]
        else:
            failure = ""
        year_caps = {}
        for year, snapshot in SNAPSHOTS.items():
            if failure or snapshot not in raw:
                year_caps[year] = (None, failure or "no close on the snapshot date")
                continue
            try:
                year_caps[year] = (historical_cap(edgar, cik, snapshot, raw, splits), "")
            except Exception as error:  # noqa: BLE001 - recorded in coverage
                year_caps[year] = (None, f"{error}"[:200])
        for row in members:
            cap, detail = year_caps[int(row["month"][:4])]
            coverage.append((ticker, cik, row["company"], row["sector"], row["term"], row["month"],
                             cap if cap is not None else "", "eligible", detail))
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "coverage.csv", COVERAGE_FIELDS, coverage)
    known = sum(bool(row[6]) for row in coverage)
    print(f"Caps known for {known}/{len(coverage)} tech issuer-months across {len(groups)} issuers")


def vgt_comparison(label, rows, vgt):
    """Same trades measured against VGT instead of RSP: wins need a gain that beats VGT."""
    usable = [row for row in rows if row["entry_date"] in vgt and row["exit_date"] in vgt]
    if not usable:
        return f"| {label} | 0 | — | — | — |"
    excess = [row["stock_return"] - (vgt[row["exit_date"]] / vgt[row["entry_date"]] - 1) for row in usable]
    wins = sum(row["stock_return"] > 0 and gap > 0 for row, gap in zip(usable, excess))
    ordered = sorted(excess)
    middle = ordered[len(ordered) // 2] if len(ordered) % 2 else (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2
    return (f"| {label} | {len(usable)} | {wins}/{len(usable)} ({wins / len(usable):.0%}) | "
            f"{et.pct(sum(excess) / len(excess), True)} | {et.pct(middle, True)} |")


def report(reference, hits_dir, output, edgar, cache):
    from collectors.prices import adjusted_closes

    coverage = read_csv(reference / "coverage.csv")
    top_ten = et.derive_top_ten(coverage)
    groups = et.issuer_groups(coverage, top_ten)
    benchmark = adjusted_closes("RSP", date(2009, 6, 1), EXIT_END + timedelta(days=10), cache / "prices")
    events = et.collect_events(groups, edgar, cache / "prices", benchmark, date(2009, 12, 1), EXIT_END)
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "events_all.csv", et.EVENT_FIELDS,
              [[row.get(field, "") for field in et.EVENT_FIELDS] for row in events])
    events = et.load_events(output / "events_all.csv")
    population = et.pool(events, groups, START, ENTRY_END, EXIT_END)
    hits, pulls = et.load_pulls(hits_dir, "own_decade_")
    measures = et.own_measures(hits, pulls)
    name = "Own filings, all forms"
    scored, trades = et.score_measures(
        groups, et.events_by_issuer(events), measures, [name], START, END,
        lambda trade: et.in_window(trade, START, ENTRY_END, EXIT_END))
    rule = scored.get(name, [])
    write_csv(output / "trades.csv", et.TRADE_FIELDS, et.as_trade_rows(trades.get(name, [])))
    write_csv(output / "pool.csv", et.EVENT_FIELDS,
              [[row.get(field, "") for field in et.EVENT_FIELDS] for row in population])

    status = Counter(row["status"].split(":")[0] for row in pulls)
    by_year_pulls = defaultdict(Counter)
    for row in pulls:
        by_year_pulls[row["month"][:4]][row["status"].split(":")[0]] += 1
    base = et.summary(population)
    p_wins, _ = et.permutation(rule, population)
    universe_note = ""
    note_path = reference / "universe_coverage.txt"
    if note_path.exists():
        universe_note = note_path.read_text(encoding="utf-8").strip()
    known_caps = sum(bool(row["market_cap"]) for row in coverage)
    lines = [
        "# Own-filings rule on 2010–2019 tech", "",
        "Plan fixed before running: research/edgar-own-filings-2010s-plan-2026-12-14.md.", "",
        f"Tech issuer-months: {len(coverage)}, with caps for {known_caps}. Qualifying issuers: {len(groups)}. "
        f"Top-ten exclusions by year: { {year: len(ciks) for year, ciks in sorted(top_ten.items())} }.",
        f"Own-filing pulls by status: {dict(sorted(status.items()))}.",
        "Pulls by year: " + "; ".join(
            f"{year} {dict(sorted(counts.items()))}" for year, counts in sorted(by_year_pulls.items())),
        "",
        f"No-signal pool: **{base['n']} events, {base['wins']} won and beat RSP ({(base['rate'] or 0):.0%})**, "
        f"mean vs RSP {et.pct(base['excess'], True)}.", "",
        *et.TABLE_HEAD,
        et.table_row("Own filings, all forms, 2010–2019", rule, population),
    ]
    by_year = defaultdict(list)
    for trade in rule:
        by_year[trade["signal_date"].year].append(trade)
    for year, rows in sorted(by_year.items()):
        lines.append(et.table_row(f"  Signals in {year}", rows, population))
    lines += et.stats_section("2010 to 2019", [("Own filings, all forms", rule), ("No-signal pool", population)])
    vgt = adjusted_closes("VGT", date(2009, 6, 1), EXIT_END + timedelta(days=10), cache / "prices")
    lines += [
        "", "### Against VGT instead of RSP", "",
        "Same trades and pool, benchmarked to the tech ETF itself over the same two closes.", "",
        "| Group | Trades | Won and beat VGT | Mean vs VGT | Median vs VGT |",
        "|---|---:|---:|---:|---:|",
        vgt_comparison("Own filings, all forms", rule, vgt),
        vgt_comparison("No-signal pool", population, vgt),
    ]
    unscored = Counter(trade["status"] for trade in trades.get(name, []))
    lines += ["", f"Signals by status: {dict(sorted(unscored.items()))}. Scored inside the window: {len(rule)}.",
              "", "## Universe coverage (member-months without a dated CIK and sector)", "", universe_note]
    text = "\n".join(lines) + "\n"
    (output / "report.md").write_text(text, encoding="utf-8")
    print(text)
    return p_wins


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    step = sub.add_parser("prepare")
    step.add_argument("--config", type=Path, default=Path("config"))
    step.add_argument("--output", type=Path, required=True)
    step = sub.add_parser("caps")
    step.add_argument("--universe", type=Path, required=True)
    step.add_argument("--output", type=Path, required=True)
    step.add_argument("--cache", type=Path, default=Path(".cache/edgar-decade"))
    step = sub.add_parser("collect")
    step.add_argument("--reference", type=Path, required=True)
    step.add_argument("--output", type=Path, required=True)
    step.add_argument("--shard", type=int, required=True)
    step.add_argument("--shards", type=int, required=True)
    step.add_argument("--cache", type=Path, default=Path(".cache/edgar-decade"))
    step = sub.add_parser("report")
    step.add_argument("--reference", type=Path, required=True)
    step.add_argument("--hits", type=Path, required=True)
    step.add_argument("--output", type=Path, required=True)
    step.add_argument("--cache", type=Path, default=Path(".cache/edgar-decade"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.command == "prepare":
        prepare(args.config, args.output)
        return
    from backtest.sp500 import sec_client
    from collectors.sec import Edgar

    edgar = Edgar(sec_client(args.cache / "edgar"))
    if args.command == "caps":
        caps(args.universe, args.output, edgar, args.cache / "prices")
    elif args.command == "collect":
        et.collect(args.reference, args.output, args.shard, args.shards, edgar, own=True,
                   start=HIT_START, end=HIT_END, derive=True, label="decade")
    else:
        report(args.reference, args.hits, args.output, edgar, args.cache)


if __name__ == "__main__":
    main()
