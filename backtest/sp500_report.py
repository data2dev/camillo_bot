import csv
from collections import Counter, defaultdict
from pathlib import Path
from shutil import copyfile
from statistics import mean, median

from backtest.report import format_percent, write_csv
from backtest.sector_research import historical_exclusions, load_sahm_series, research_report
from backtest.sp500_scan import (
    COVERAGE_FIELDS, THRESHOLD_TRADE_FIELDS, TRADE_FIELDS, VGT_THRESHOLDS, exit_rule_name,
)

SUMMARY_FIELDS = (
    "group", "value", "member_months", "eligible_months", "scanned_eligible_months", "signals",
    "scored_trades", "wins", "mean_return", "median_return", "mean_excess_return",
    "median_excess_return", "drawdowns_observed", "mean_max_drawdown", "median_max_drawdown",
    "worst_max_drawdown", "drawdowns_at_least_20pct", "drawdown_sum_share",
)
CAP_FIELDS = (
    "period", "market_cap_band", "signals", "scored_trades", "positive_trades", "wins",
    "mean_return", "median_return", "mean_excess_return", "median_excess_return",
    "median_max_drawdown", "worst_max_drawdown",
)
VGT_CAP_BANDS = (
    ("Under $2B", 0, 2_000_000_000),
    ("$2B to under $10B", 2_000_000_000, 10_000_000_000),
    ("$10B to under $50B", 10_000_000_000, 50_000_000_000),
    ("$50B and up", 50_000_000_000, float("inf")),
)
CAP_POLICY_THRESHOLDS = (2.00, 1.75, 1.50, 1.25)


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def summarize(coverage, trades):
    eligible = [row for row in coverage if row["eligibility"] == "eligible"]
    scored = [row for row in trades if row["status"] == "scored"]
    returns = [float(row["stock_return"]) for row in scored]
    excess = [float(row["excess_return"]) for row in scored]
    drawdowns = [float(row["max_drawdown"]) for row in scored if row["max_drawdown"]]
    return (
        len(coverage), len(eligible), sum(row["signal_status"] != "unscanned" for row in eligible),
        sum(row["status"] != "cap_unverified" for row in trades),
        len(scored), sum(int(row["win"]) for row in scored),
        mean(returns) if returns else None, median(returns) if returns else None,
        mean(excess) if excess else None, median(excess) if excess else None,
        len(drawdowns), mean(drawdowns) if drawdowns else None,
        median(drawdowns) if drawdowns else None, min(drawdowns) if drawdowns else None,
        sum(value <= -0.2 for value in drawdowns),
    )


def quarter(day):
    return f"{day[:4]}-Q{(int(day[5:7]) - 1) // 3 + 1}"


def deduplicate_trades(trades):
    seen = set()
    for row in sorted(trades, key=lambda item: (item["signal_date"], item["ticker"])):
        if row["status"] == "scored":
            key = (row["cik"], row["filing_date"], row["entry_date"])
            if key in seen:
                fields = (
                    "stock_return", "benchmark_return", "excess_return", "win", "max_drawdown",
                    "drawdown_peak_date", "drawdown_trough_date", "drawdown_status",
                )
                row.update(dict.fromkeys(fields, ""))
                row["status"] = "duplicate_earnings_trade"
            seen.add(key)
        yield row


def group_rows(coverage, trades):
    def drawdown_sum(rows):
        return sum(abs(float(row["max_drawdown"])) for row in rows if row["max_drawdown"])

    total_dd = drawdown_sum(trades)
    yield ("all", "all", *summarize(coverage, trades), 1.0 if total_dd else None)
    for field in ("ticker", "sector", "quarter", "month"):
        cap_groups, trade_groups = defaultdict(list), defaultdict(list)
        for row in coverage:
            key = time_key(field, row["month"]) if field in {"month", "quarter"} else row[field]
            cap_groups[key or "Unknown"].append(row)
        for row in trades:
            key = time_key(field, row["signal_date"]) if field in {"month", "quarter"} else row[field]
            trade_groups[key or "Unknown"].append(row)
        for key in sorted(cap_groups.keys() | trade_groups.keys()):
            selected = trade_groups[key]
            yield (field, key, *summarize(cap_groups[key], selected),
                   drawdown_sum(selected) / total_dd if total_dd else None)


def time_key(field, day):
    return quarter(day) if field == "quarter" else day[:7]


def write_market_caps(output, coverage):
    annual = defaultdict(dict)
    for row in coverage:
        year = row["month"][:4]
        key = row["cik"] or row["ticker"]
        existing = annual[year].get(key)
        if existing is None or (row.get("market_cap") and not existing.get("market_cap")):
            annual[year][key] = row
    columns = (
        "year", "ticker", "cik", "company", "sector", "market_cap_date", "market_cap",
        "rank_among_known_caps", "eligibility", "detail",
    )
    output_rows = []
    checks = []
    for year, members in sorted(annual.items()):
        ordered = sorted(
            members.values(),
            key=lambda row: (-float(row.get("market_cap") or 0), row["ticker"]),
        )
        known_excluded = [
            float(row["market_cap"]) for row in ordered
            if row.get("market_cap") and row["eligibility"] == "top_ten_excluded"
        ]
        cutoff = min(known_excluded, default=float("inf"))
        over_cutoff = [
            row["ticker"] for row in ordered
            if row["eligibility"] == "eligible" and float(row.get("market_cap") or 0) > cutoff
        ]
        checks.append((year, len(known_excluded), over_cutoff))
        for rank, row in enumerate(ordered, 1):
            result = {**row, "year": year, "rank_among_known_caps": rank if row.get("market_cap") else None}
            output_rows.append([result.get(field) for field in columns])
    write_csv(output / "market_caps.csv", columns, output_rows)
    return checks


def cap_results(trades):
    known = [(float(row["market_cap"]), row) for row in trades if row.get("market_cap")]
    wide_bands = (
        ("Under $10B", 0, 10_000_000_000),
        ("$10B and up", 10_000_000_000, float("inf")),
    )

    def result(period, label, rows):
        stats = dict(zip(SUMMARY_FIELDS[2:-1], summarize([], rows), strict=True))
        positive = sum(row["status"] == "scored" and float(row["stock_return"]) > 0 for row in rows)
        return {
            **stats, "period": period, "market_cap_band": label, "positive_trades": positive,
        }

    for label, low, high in (*wide_bands, *VGT_CAP_BANDS):
        yield result("All", label, [row for cap, row in known if low <= cap < high])
    yield result("All", "Cap unavailable", [row for row in trades if not row.get("market_cap")])
    for year in sorted({row["signal_date"][:4] for row in trades}):
        for label, low, high in wide_bands:
            yield result(year, label, [
                row for cap, row in known if low <= cap < high and row["signal_date"].startswith(year)
            ])


def cap_report(output, trades):
    rows = list(cap_results(trades))
    write_csv(output / "cap_results.csv", CAP_FIELDS, ([row[field] for field in CAP_FIELDS] for row in rows))
    lines = [
        "## VGT returns by market cap", "",
        "This exploratory comparison reuses the original VGT trades and the preceding year-end "
        "cap estimate for each issuer. The $10B-and-up row includes both higher-cap bands. "
        "A win means a positive stock return and a return above RSP.", "",
        "| Period | Market cap | Signals | Scored | Positive | Wins | Mean return | Median return | "
        "Mean vs. RSP | Median max drawdown | Worst max drawdown |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        counts = [str(row[key]) for key in ("signals", "scored_trades", "positive_trades", "wins")]
        returns = [
            format_percent(row[key])
            for key in ("mean_return", "median_return", "mean_excess_return",
                        "median_max_drawdown", "worst_max_drawdown")
        ]
        lines.append("| " + " | ".join([row["period"], row["market_cap_band"], *counts, *returns]) + " |")
    return [*lines, ""]


def threshold_report(output, trades, years):
    fields = (
        "signals", "scored_trades", "wins", "mean_return", "median_return", "mean_excess_return",
        "median_max_drawdown", "worst_max_drawdown",
    )
    fixed = {
        ratio: list(deduplicate_trades(dict(row) for row in trades if float(row["threshold"]) == ratio))
        for ratio in VGT_THRESHOLDS
    }
    adaptive = list(deduplicate_trades(
        dict(row) for (_, low, high), ratio in zip(VGT_CAP_BANDS, CAP_POLICY_THRESHOLDS, strict=True)
        for row in trades if float(row["threshold"]) == ratio and low <= float(row["market_cap"]) < high
    ))
    columns = ("period", "market_cap_band", "rule", *fields)
    results = []

    def add(period, band, rule, rows):
        stats = dict(zip(SUMMARY_FIELDS[2:-1], summarize([], rows), strict=True))
        results.append((period, band, rule, *(stats[field] for field in fields)))

    for period in ("All", *years):
        for label, rows in (("Flat 1.50×", fixed[1.50]), ("Size-based", adaptive)):
            add(period, "All verified caps", label, [
                row for row in rows if period == "All" or row["signal_date"].startswith(period)
            ])
    for label, low, high in VGT_CAP_BANDS:
        for ratio, rows in fixed.items():
            add("All", label, f"{ratio:.2f}×", [row for row in rows if low <= float(row["market_cap"]) < high])
    write_csv(output / "threshold_results.csv", columns, results)
    for filename, rows in (
        ("threshold_trades.csv", [row for arm in fixed.values() for row in arm]),
        ("size_policy_trades.csv", adaptive),
    ):
        write_csv(output / filename, THRESHOLD_TRADE_FIELDS, (
            [row.get(field) for field in THRESHOLD_TRADE_FIELDS] for row in rows
        ))
    lines = [
        "## Growth thresholds by market cap", "",
        "Both policies require a preceding year-end cap estimate. The size-based rule uses 2.00× "
        "below $2B, 1.75× from $2B to under $10B, 1.50× from $10B to under $50B, and "
        "1.25× at $50B and up. Each threshold tracks its own two-month streak. "
        "The year shown is the year of the signal. This is an exploratory replay.", "",
        "| Period | Size | Rule | Signals | Wins / trades | Mean | Median | Mean vs. RSP | Median DD | Worst DD |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for period, band, rule, signals, scored, wins, *returns in results:
        formatted = " | ".join(format_percent(value) for value in returns)
        lines.append(f"| {period} | {band} | {rule} | {signals} | {wins}/{scored} | {formatted} |")
    return [*lines, ""]


def combine(inputs: Path, output: Path, expected, config, pilot, threshold_grid=False, macro_series=None):
    output.mkdir(parents=True, exist_ok=True)
    coverage, trades, counts = [], [], []
    grid = []
    for directory in (inputs, *sorted(inputs.iterdir())):
        if not directory.is_dir() or not (directory / "coverage.csv").exists():
            continue
        coverage.extend(read_csv(directory / "coverage.csv"))
        trades.extend(read_csv(directory / "trades.csv"))
        counts.extend(read_csv(directory / "counts.csv"))
        if threshold_grid:
            grid.extend(read_csv(directory / "threshold_trades.csv"))
    expected_exit = exit_rule_name(config)
    if any(
        row["status"] == "scored" and row.get("exit_rule", "fifth_session_after_filing") != expected_exit
        for row in (*trades, *grid)
    ):
        raise ValueError("Saved trades use a different exit rule. Run the scan again, reusing the saved counts.")
    key = lambda row: (row["ticker"], row["cik"], row["month"])
    seen = {key(row) for row in coverage}
    if len(seen) != len(coverage):
        raise ValueError("Duplicate issuer-month coverage rows in shard output")
    missing = [row for row in expected if key(row) not in seen]
    if threshold_grid and missing:
        raise ValueError(f"Threshold grid is missing shard results for {len(missing)} issuer-months")
    if seen.difference(key(row) for row in expected):
        raise ValueError("Unexpected issuer-month coverage rows in shard output")
    for row in missing:
        coverage.append({
            **{field: row[field] for field in COVERAGE_FIELDS if field in row},
            "eligibility": "unknown", "signal_status": "unscanned", "detail": "Shard output not available",
        })
    if macro_series is not None:
        trades, exclusions = historical_exclusions(coverage, trades, config)
    trades = list(deduplicate_trades(trades))
    for filename, columns, records in (
        ("coverage.csv", COVERAGE_FIELDS, sorted(coverage, key=lambda row: (row["month"], row["ticker"]))),
        ("trades.csv", TRADE_FIELDS, sorted(trades, key=lambda row: (row["signal_date"], row["ticker"]))),
        ("counts.csv", ("ticker", "cik", "term", "month", "count"), counts),
    ):
        write_csv(output / filename, columns, ([row.get(field) for field in columns] for row in records))
    groups = list(group_rows(coverage, trades))
    write_csv(output / "summary.csv", SUMMARY_FIELDS, groups)
    records = [dict(zip(SUMMARY_FIELDS, row, strict=True)) for row in groups]
    totals = records[0]
    eligible, scanned, signals, scored, wins = (
        totals[field] for field in ("eligible_months", "scanned_eligible_months", "signals", "scored_trades", "wins")
    )
    stage = "Pilot" if pilot else "Full historical-universe run"
    caps = Counter(row["eligibility"] for row in coverage)
    trade_status = Counter(row["status"] for row in trades)
    index_name = config.get("index_name", "S&P 500")
    no_cap_floor = "cap_floor" in config and config["cap_floor"] is None
    exit_rule = (
        "the first trading session after the report date"
        if config.get("exit_after_report_date") else "the fifth session after the filing"
    )
    lines = [
        f"# {index_name} SEC backtest", "",
        f"**{stage}.** Signal dates from {config['evaluation_start']} through {config['evaluation_end']}.",
        "Buy at the close of the session before the 8-K report date and sell at the close of "
        f"{exit_rule}. Use RSP as the benchmark. A win gains money and beats RSP.", "",
        f"- Historical issuer-months: {len(coverage):,}. Missing shard results: {len(missing):,}.",
        f"- Known eligible issuer-months: {eligible:,}. SEC coverage: {scanned:,}/{eligible:,}.",
        f"- Known eligible signals: {signals:,}. Scored trades: {scored:,}. Wins: {wins:,}.",
        f"- Mean stock return: {format_percent(totals['mean_return'])}. "
        f"Median: {format_percent(totals['median_return'])}. "
        f"Mean vs. RSP: {format_percent(totals['mean_excess_return'])}.",
        f"- Daily-close drawdowns available: {totals['drawdowns_observed']:,}/{scored:,}. "
        f"Median max drawdown: {format_percent(totals['median_max_drawdown'])}. "
        f"Worst: {format_percent(totals['worst_max_drawdown'])}.", "",
        "## Quarterly results", "",
        "| Quarter | Known eligible signals | Scored trades | Wins | Mean return | Median return |",
        "|---|---:|---:|---:|---:|---:|",
        *(
            f"| {row['value']} | {row['signals']} | {row['scored_trades']} | {row['wins']} | "
            f"{format_percent(row['mean_return'])} | {format_percent(row['median_return'])} |"
            for row in records if row["group"] == "quarter"
        ),
        "",
        "## Coverage", "",
        "| Eligibility | Issuer-months |", "|---|---:|",
        *(f"| {status} | {amount:,} |" for status, amount in sorted(caps.items())),
        "", "| Signal outcome | Signals |", "|---|---:|",
        *(f"| {status} | {amount:,} |" for status, amount in sorted(trade_status.items())),
        "", "## Limitations", "",
        "Membership is reconstructed from dated public snapshots. A name removed later remains "
        "eligible while its archived membership lasts. Some removed or renamed stocks lack Yahoo "
        "history, a dated market cap or a usable earnings report. These rows remain in coverage, "
        "and observed but unscored signals remain in trades. Results cover the priced subset.",
        "The year-end market cap and pinned top-ten exclusions apply for each calendar year. "
        "Shares outstanding are taken from disclosures filed by that snapshot.",
        "The report date is an earnings-date proxy. Historically announced earnings schedules, "
        "delisting proceeds and trading costs are outside these observed returns.",
        "Maximum drawdown is each trade's worst peak-to-trough move on daily adjusted closes, "
        "including entry and exit. Drawdown shares in summary.csv use the sum of observed "
        "trade drawdown magnitudes, so they describe concentration rather than portfolio drawdown.",
        "If two signals would enter the same issuer on the same date for the same filing, "
        "both signals are listed and the backtest counts one trade.",
        "",
    ]
    if no_cap_floor:
        identified = [row for row in coverage if row["eligibility"] == "eligible"]
        known_caps = [float(row["market_cap"]) for row in identified if row.get("market_cap")]
        below = sum(value < 10_000_000_000 for value in known_caps)
        lines += [
            "## Market-cap coverage", "",
            "Historical membership and the annual ten-issuer exclusion determine eligibility. "
            "The study uses no additional market-cap floor.",
            f"Estimated caps are available for {len(known_caps):,}/{len(identified):,} eligible "
            f"issuer-months. Of the known estimates, {below:,} are below $10 billion.", "",
        ]
    if config.get("fund_ticker"):
        checks = write_market_caps(output, coverage)
        unresolved = Counter(
            (row["ticker"], row["detail"]) for row in coverage if row["eligibility"] == "unknown"
        )
        lines += [
            "The universe uses the latest Vanguard N-PORT portfolio publicly filed by each "
            "signal date, with Alphabet and Meta added before the ten-issuer exclusion.",
            "Unmatched holdings retain their CUSIPs and stay visible in coverage. "
            "Market caps are estimated in USD at the preceding year-end.",
            f"Market caps were available for {sum(bool(row.get('market_cap')) for row in coverage):,}"
            f"/{len(coverage):,} total issuer-months, including the excluded names. "
            "See market_caps.csv for one row per historical issuer and year.", "",
            "| Signal year | Excluded issuers with cap estimates | Included tickers above the smallest verified exclusion |",
            "|---|---:|---|",
            *(f"| {year} | {known} | {', '.join(tickers) if tickers else '—'} |"
              for year, known, tickers in checks),
            "",
        ]
        if unresolved:
            lines += ["### Other unscanned rows", ""]
            lines += [
                f"- {ticker}, {count} issuer-months. {detail}"
                for (ticker, detail), count in unresolved.most_common(10)
            ]
            lines.append("")
        lines += cap_report(output, trades)
    elif no_cap_floor:
        lines += [
            "Monthly membership matched the pinned historical reconstructions from "
            "shardul0701/NQ100-Survivorship-bias-data-2004-2026 and unliftedq/index-constitution. "
            "Additional issuer identifiers come from the SEC ticker directory.", "",
        ]
    else:
        lines += ["Membership and sector/issuer metadata come from fja05680/sp500 and DataHub, "
                  "derived from Wikipedia.", ""]
    if threshold_grid:
        lines += threshold_report(output, grid, sorted({row["month"][:4] for row in expected}))
    if macro_series is not None:
        lines += research_report(output, coverage, trades, load_sahm_series(macro_series), config["research"], exclusions)
        snapshot = output / "sahm_realtime.csv"
        if macro_series.resolve() != snapshot.resolve():
            copyfile(macro_series, snapshot)
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{stage}: {len(coverage)} issuer-months, {signals} known signals, {scored} priced")
    if macro_series is not None and (missing or not scanned):
        raise ValueError("Research report is incomplete. Check missing shards and eligible SEC coverage.")
