from bisect import bisect_left
from dataclasses import dataclass
from datetime import date
from statistics import mean

from backtest.report import format_percent, write_csv
from backtest.sec import Outcome


@dataclass(frozen=True)
class EntryComparison:
    original: Outcome
    report_date: date | None
    status: str
    late_entry: date | None = None
    stock_return: float | None = None
    excess_return: float | None = None


def compare_entries(outcomes, earnings, prices, benchmark):
    sessions = sorted(benchmark)
    for row in outcomes:
        if not row.signal:
            continue
        report_date = earnings.get(row.ticker, {}).get(row.earnings)
        if row.status != "scored":
            yield EntryComparison(row, report_date, row.status)
            continue
        if report_date is None or report_date > row.earnings:
            yield EntryComparison(row, report_date, "no_usable_report_date")
            continue
        previous_session = bisect_left(sessions, report_date) - 1
        entry = sessions[previous_session] if previous_session >= 0 else None
        if entry is None or entry < row.entry:
            yield EntryComparison(row, report_date, "signal_unavailable_at_entry", entry)
            continue
        stock_prices = prices[row.ticker]
        if entry not in stock_prices:
            yield EntryComparison(row, report_date, "missing_entry_price", entry)
            continue
        stock_return = stock_prices[row.exit] / stock_prices[entry] - 1
        benchmark_return = benchmark[row.exit] / benchmark[entry] - 1
        yield EntryComparison(row, report_date, "scored", entry, stock_return, stock_return - benchmark_return)


def write_entry_comparison(output, outcomes, earnings, prices, benchmark_ticker):
    benchmark = prices.get(benchmark_ticker, {})
    rows = sorted(
        compare_entries(outcomes, earnings, prices, benchmark),
        key=lambda row: (row.original.anchor, row.original.ticker),
    )
    pairs = [row for row in rows if row.status == "scored"]
    lines = [
        "", "## Buying the session before earnings", "",
        "Enter at the adjusted close of the trading session strictly before the Item 2.02 "
        "8-K report date, provided the SEC signal is already available. The original and "
        "later entries share the same exit, the fifth session after the earnings filing. "
        "The 8-K report date is an earnings-date proxy. This replay uses historical report "
        "dates without checking when they were first publicly scheduled. Returns exclude costs.", "",
        f"Scored both entries for {len(pairs)} of {len(rows)} signals.", "",
        "| Entry rule | Stock gains | Gains beating benchmark | Mean stock return | Mean excess return |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, trades in (
        ("First session after signal", [row.original for row in pairs]),
        ("Session before earnings", pairs),
    ):
        stock_returns = [trade.stock_return for trade in trades]
        excess_returns = [trade.excess_return for trade in trades]
        gains = sum(stock > 0 for stock in stock_returns)
        wins = sum(stock > 0 and excess > 0 for stock, excess in zip(stock_returns, excess_returns))
        stock_mean = format_percent(mean(stock_returns) if pairs else None)
        excess_mean = format_percent(mean(excess_returns) if pairs else None)
        lines.append(f"| {label} | {gains}/{len(pairs)} | {wins}/{len(pairs)} | {stock_mean} | {excess_mean} |")
    lines += [
        "", f"| Ticker | Signal | Report date | Original entry | Later entry | Exit | "
        f"Original return | Later return | Later return vs. {benchmark_ticker} | Status |",
        "|---|---|---|---|---|---|---:|---:|---:|---|",
    ]
    for row in rows:
        trade = row.original
        lines.append(
            f"| {trade.ticker} | {trade.anchor} | {row.report_date or '—'} | {trade.entry or '—'} | "
            f"{row.late_entry or '—'} | {trade.exit or '—'} | {format_percent(trade.stock_return)} | "
            f"{format_percent(row.stock_return)} | {format_percent(row.excess_return)} | {row.status} |"
        )
    with (output / "report.md").open("a", encoding="utf-8") as report:
        report.write("\n".join([*lines, ""]))
    write_csv(
        output / "entry_timing.csv",
        ("ticker", "signal_date", "filing_date", "report_date", "original_entry", "late_entry", "exit",
         "original_stock_return", "original_excess_return", "late_stock_return", "late_excess_return", "status"),
        (
            (row.original.ticker, row.original.anchor, row.original.earnings, row.report_date,
             row.original.entry, row.late_entry, row.original.exit, row.original.stock_return,
             row.original.excess_return, row.stock_return, row.excess_return, row.status)
            for row in rows
        ),
    )
