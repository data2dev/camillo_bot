"""Test whether a three-month run-up versus VGT precedes weaker earnings trades."""

import argparse
from bisect import bisect_left, bisect_right
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import StatisticsError, correlation, mean, median

from backtest.report import format_percent, write_csv
from backtest.sp500_report import read_csv
from backtest.tech_sizing import load_marks, metrics, portfolio
from backtest.vgt_next_earnings import select_events
from collectors.prices import adjusted_closes
from signals.trends import shift_month

THRESHOLD = 0.20
PERIOD_BREAK = date(2025, 1, 1)


def lookback_window(entry, sessions):
    last = bisect_left(sessions, entry) - 1
    if last < 0:
        return None
    end = sessions[last]
    old_month = shift_month(end, -3)
    anchor = old_month.replace(day=min(end.day, monthrange(old_month.year, old_month.month)[1]))
    first = bisect_right(sessions, anchor) - 1
    if first >= 0:
        return sessions[first], end
    return None


def prior_returns(trade, sessions, stock, benchmark):
    window = lookback_window(trade.entry, sessions)
    if window is None or any(day not in stock for day in window):
        return None
    start, end = window
    return start, end, stock[end] / stock[start] - 1, benchmark[end] / benchmark[start] - 1


def correlations(rows):
    prior = [row["prior_excess"] for row in rows]
    later = [row["earnings_excess"] for row in rows]

    def ranks(values):
        groups = defaultdict(list)
        for index, value in enumerate(values):
            groups[value].append(index)
        result = [0.0] * len(values)
        cursor = 1
        for value in sorted(groups):
            positions = groups[value]
            rank = cursor + (len(positions) - 1) / 2
            for index in positions:
                result[index] = rank
            cursor += len(positions)
        return result

    try:
        return correlation(prior, later), correlation(ranks(prior), ranks(later))
    except StatisticsError:
        return None, None


def runup_rows(trades, get_prices):
    start = min(trade.entry for trade in trades) - timedelta(days=110)
    benchmark = get_prices("VGT", start, max(trade.exit for trade in trades))
    sessions = sorted(benchmark)
    by_ticker = defaultdict(list)
    for trade in trades:
        by_ticker[trade.ticker].append(trade)
    rows, quotes, missing = [], {}, []
    for symbol, group in sorted(by_ticker.items()):
        first = min(trade.entry for trade in group) - timedelta(days=110)
        try:
            prices = get_prices(symbol, first, max(trade.exit for trade in group))
        except (OSError, RuntimeError, ValueError):
            prices = {}
        quotes[symbol] = prices
        for trade in group:
            prior = prior_returns(trade, sessions, prices, benchmark)
            if prior is None or trade.entry not in benchmark or trade.exit not in benchmark:
                missing.append((symbol, trade.entry, "Missing pre-entry or VGT quotes"))
                continue
            first_close, last_close, stock, vgt = prior
            vgt_earnings = benchmark[trade.exit] / benchmark[trade.entry] - 1
            rows.append({
                "trade": trade, "lookback_start": first_close, "lookback_end": last_close,
                "stock_runup": stock, "vgt_runup": vgt, "prior_excess": stock - vgt,
                "earnings_stock": trade.stock_return, "earnings_vgt": vgt_earnings,
                "earnings_excess": trade.stock_return - vgt_earnings,
            })
    return rows, quotes, sessions, missing


def stats(label, rows):
    stock = [row["earnings_stock"] for row in rows]
    excess = [row["earnings_excess"] for row in rows]
    count = len(rows)
    return (label, count, sum(value > 0 for value in stock),
            sum(raw > 0 and net > 0 for raw, net in zip(stock, excess, strict=True)),
            mean(stock) if count else None, mean(excess) if count else None, median(excess) if count else None)


def buckets(rows):
    bands = (("≤0 pp", float("-inf"), 0), ("0–10 pp", 0, 0.10),
             ("10–20 pp", 0.10, THRESHOLD), (">20 pp", THRESHOLD, float("inf")))
    return [stats(name, [row for row in rows if low < row["prior_excess"] <= high])
            for name, low, high in bands]


def write_study(output, trades, get_prices):
    rows, quotes, sessions, missing = runup_rows(trades, get_prices)
    marks, gaps = load_marks(trades, sessions, lambda ticker, start, end: quotes[ticker])
    matched = {row["trade"] for row in rows if row["trade"] in marks}
    skipped = {row["trade"] for row in rows if row["prior_excess"] > THRESHOLD and row["trade"] in matched}
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "runups.csv", (
        "ticker", "entry", "exit", "lookback_start", "lookback_end", "stock_runup", "vgt_runup",
        "prior_excess", "earnings_stock", "earnings_vgt", "earnings_excess",
    ), (
        (row["trade"].ticker, row["trade"].entry, row["trade"].exit,
         *(row[key] for key in ("lookback_start", "lookback_end", "stock_runup", "vgt_runup", "prior_excess",
                                "earnings_stock", "earnings_vgt", "earnings_excess"))) for row in rows
    ))
    write_csv(output / "coverage_gaps.csv", ("ticker", "entry", "status"),
              [*missing, *((trade.ticker, trade.entry, issue) for trade, issue in gaps.items())])

    pearson, spearman = correlations(rows)
    lines = [
        "# Three-month VGT-relative run-up before earnings", "",
        f"Matched pre-entry and event returns for {len(rows)}/{len(trades)} trades. "
        f"Matched daily portfolio paths for {len(matched)}/{len(trades)} trades.",
        "Three calendar months end at the close immediately before the strategy enters. "
        "Relative returns are differences in adjusted-close returns versus VGT.",
        "The 20-point screen is a fixed exploratory cutoff. The VGT trade sample has already been studied.",
        "", "| Three-month lead over VGT | Trades | Gained | Gained and beat VGT | Mean stock return | "
        "Mean vs. VGT | Median vs. VGT |", "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, count, positive, wins, stock, avg, mid in buckets(rows):
        lines.append(f"| {name} | {count} | {positive} | {wins} | {format_percent(stock)} | "
                     f"{format_percent(avg)} | {format_percent(mid)} |")
    if pearson is not None:
        lines.extend(["", f"Correlation between prior VGT-relative return and earnings VGT-relative return. "
                      f"Pearson {pearson:+.2f}. Spearman {spearman:+.2f}."])

    lines += ["", "## Check by entry year", "",
              "| Period and run-up | Trades | Gained | Mean stock return | Mean vs. VGT |",
              "|---|---:|---:|---:|---:|"]
    for period, chosen in (("2024", [row for row in rows if row["trade"].entry < PERIOD_BREAK]),
                           ("2025–26", [row for row in rows if row["trade"].entry >= PERIOD_BREAK])):
        for name, group in (("up to 20 pp", [row for row in chosen if row["prior_excess"] <= THRESHOLD]),
                            ("over 20 pp", [row for row in chosen if row["prior_excess"] > THRESHOLD])):
            _, count, positive, _, stock, net, _ = stats(name, group)
            lines.append(f"| {period}, {name} | {count} | {positive} | "
                         f"{format_percent(stock)} | {format_percent(net)} |")
    lines += ["", "## Portfolio", "",
              "| 100% equal-split rule | Trades | Gross return | Max daily drawdown |",
              "|---|---:|---:|---:|"]
    portfolio_rows = []
    for label, chosen in (("All comparable trades", matched), ("Skip stocks ahead of VGT by >20 pp", matched - skipped)):
        ordered = sorted(chosen, key=lambda trade: (trade.entry, trade.exit, trade.ticker))
        daily = list(portfolio(dict.fromkeys(ordered, 1.0), marks, sessions))
        count, total, drawdown, _, _ = metrics(daily, chosen, sessions[0], sessions[-1])
        portfolio_rows.append((label, count, total, drawdown))
        lines.append(f"| {label} | {count} | {format_percent(total)} | {format_percent(drawdown)} |")
    write_csv(output / "portfolios.csv", ("rule", "trades", "gross_return", "max_drawdown"), portfolio_rows)

    lines += ["", "## Largest run-ups", "",
              "| Ticker | Entry | Prior vs. VGT | Earnings stock return | Earnings vs. VGT |",
              "|---|---|---:|---:|---:|"]
    for row in sorted(rows, key=lambda item: -item["prior_excess"])[:12]:
        trade = row["trade"]
        lines.append(f"| {trade.ticker} | {trade.entry} | {format_percent(row['prior_excess'])} | "
                     f"{format_percent(row['earnings_stock'])} | {format_percent(row['earnings_excess'])} |")
    lines.extend(["", "Drawdowns use the daily portfolio with overlapping positions normalized at each close. "
                  "Gross returns omit costs and cash interest.", ""])
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    if not rows or not matched:
        raise ValueError("No comparable VGT trades")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    trades = [event.trade for event in select_events(read_csv(args.source / "trades.csv"))]
    if not trades:
        raise ValueError("No eligible VGT trades")
    cache = Path(".cache/vgt-runup")
    write_study(args.output, trades, lambda symbol, start, end: adjusted_closes(symbol, start, end, cache))


if __name__ == "__main__":
    main()
