"""Replay tech earnings trades outside the sizing rule's discovery window."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from math import isclose, log10, prod
from pathlib import Path
from statistics import mean

from backtest.report import format_percent, write_csv
from backtest.sp500_report import read_csv
from collectors.prices import adjusted_closes

DISCOVERY_START = date(2024, 4, 1)
DISCOVERY_END = date(2026, 7, 31)
PRIOR_COUNT = 10
PRIOR_MEAN = 0.015
PRIOR_VARIANCE = 0.08 ** 2
FIXED_WEIGHTS = {"100% equal split": 1.0, "Fixed 50%": 0.5, "Fixed one-third": 1 / 3}
POLICIES = (*FIXED_WEIGHTS, "Reference Python", "Stated prior", "Prior closes only")


@dataclass(frozen=True)
class Trade:
    ticker: str
    entry: date
    exit: date
    market_cap: float
    stock_return: float


def eligible_trade(row):
    return (
        row["status"] == "scored" and row["sector"] == "Information Technology"
        and float(row["market_cap"] or 0) >= 10e9 and float(row["sustained_growth_ratio"] or 0) >= 1.50
    )


def select_trades(rows, include_discovery=False):
    before, discovery, after = [], [], []
    for row in rows:
        if not eligible_trade(row):
            continue
        if row["entry_rule"] != "before_earnings" or row["exit_rule"] != "first_session_after_report":
            raise ValueError("Expected the one-session-before/one-session-after earnings hold")
        trade = Trade(row["ticker"], date.fromisoformat(row["entry_date"]), date.fromisoformat(row["exit_date"]),
                      float(row["market_cap"]), float(row["stock_return"]))
        if trade.exit <= trade.entry:
            raise ValueError(f"Invalid trade dates for {trade.ticker} on {trade.entry}")
        if trade.exit < DISCOVERY_START:
            before.append(trade)
        elif include_discovery and DISCOVERY_START <= trade.entry and trade.exit <= DISCOVERY_END:
            discovery.append(trade)
        elif trade.entry > DISCOVERY_END and date.fromisoformat(row["signal_date"]) > DISCOVERY_END:
            after.append(trade)
    result = {}
    groups = [("Before discovery", before), ("After discovery", after)]
    if include_discovery:
        groups.insert(1, ("Discovery comparator", discovery))
    for label, group in groups:
        if len(set(group)) != len(group):
            raise ValueError(f"Duplicate trades in {label}")
        result[label] = sorted(group, key=lambda trade: (trade.entry, trade.exit, trade.ticker))
    return result


def target_weight(trade, history, policy):
    if policy in FIXED_WEIGHTS:
        return FIXED_WEIGHTS[policy]
    strict = policy == "Prior closes only"
    closed = [old for old in history if old.exit < trade.entry or (not strict and old.exit == trade.entry)]
    prior_variance = 0.0 if policy == "Reference Python" else PRIOR_VARIANCE
    edge, variance, tilt = PRIOR_MEAN, PRIOR_VARIANCE, 0.0
    if closed:
        count = PRIOR_COUNT + len(closed)
        edge = (PRIOR_COUNT * PRIOR_MEAN + sum(old.stock_return for old in closed)) / count
        squared = (PRIOR_COUNT - 1) * prior_variance + PRIOR_COUNT * (PRIOR_MEAN - edge) ** 2
        squared += sum((old.stock_return - edge) ** 2 for old in closed)
        variance = squared / (count - 1)
        if policy != "Reference Python":
            closed.sort(key=lambda old: (old.exit, old.entry, old.ticker))
        recent = closed[-2:]
        posterior = (2 * edge + sum(old.stock_return for old in recent)) / (2 + len(recent))
        tilt = -2.5 * (posterior - edge)
    cap_score = min(1.0, max(0.0, log10(trade.market_cap / 10e9)))
    stock_variance = variance * (1.60 - 0.90 * cap_score)
    if stock_variance == 0:
        # Continuous limit at a positive, constant estimated return.
        return 0.75 if edge > 0 else min(0.75, max(0.25, tilt))
    base = 0.14 * max(0.0, edge / stock_variance)
    return min(0.75, max(0.25, base + tilt))


def load_marks(trades, sessions, get_prices):
    """Normalize adjusted-close paths and check they reproduce the saved trade return."""
    best = defaultdict(dict)
    for trade in trades:
        best[trade.ticker][trade] = [day for day in sessions if trade.entry <= day <= trade.exit]
    marks, missing = {}, {}
    for ticker, by_trade in sorted(best.items()):
        needing_quotes = [trade for trade, dates in by_trade.items() if len(dates) > 2]
        prices, error = {}, None
        if needing_quotes:
            try:
                prices = get_prices(ticker, min(t.entry for t in needing_quotes), max(t.exit for t in needing_quotes))
            except (OSError, RuntimeError, ValueError) as failure:
                error = str(failure)
        for trade, dates in by_trade.items():
            if not dates or (dates[0], dates[-1]) != (trade.entry, trade.exit):
                missing[trade] = "Entry or exit missing from the RSP session calendar"
            elif len(dates) == 2:
                marks[trade] = {trade.entry: 1.0, trade.exit: 1.0 + trade.stock_return}
            elif any(day not in prices for day in dates):
                missing[trade] = error or "Missing adjusted close inside the trade"
            else:
                path = {day: prices[day] / prices[trade.entry] for day in dates}
                if not isclose(path[trade.exit] - 1, trade.stock_return, abs_tol=0.0005, rel_tol=0):
                    missing[trade] = "Refetched return differs from the saved trade return by more than 5 bp"
                    continue
                path[trade.exit] = 1.0 + trade.stock_return
                marks[trade] = path
    return marks, missing


def portfolio(targets, marks, sessions, *, contributions=None):
    """Rebalance at each session close. The new target takes effect on the next return."""
    starting, ending = defaultdict(list), defaultdict(list)
    for trade in targets:
        starting[trade.entry].append(trade)
        ending[trade.exit].append(trade)
    previous, weights, active = None, {}, {}
    equity = 1.0
    for day in sessions:
        if weights:
            moves = {trade: weight * (marks[trade][day] / marks[trade][previous] - 1)
                     for trade, weight in weights.items()}
            if contributions is not None:
                contributions[day] = {trade: equity * move for trade, move in moves.items()}
            equity *= 1 + sum(moves.values())
        for trade in ending[day]:
            del active[trade]
        for trade in starting[day]:
            active[trade] = targets[trade]
        factor = max(1.0, sum(active.values()))
        weights = {trade: raw / factor for trade, raw in active.items()}
        yield day, equity, sum(weights.values()), len(active), factor > 1.0
        previous = day


def metrics(daily, trades, start, end):
    nav, peak, worst = 1.0, 1.0, 0.0
    exposure, capped = [], 0
    before = [equity for day, equity, *_ in daily if day < start]
    opening = before[-1] if before else 1.0
    for day, equity, gross, positions, normalized in daily:
        if start <= day <= end:
            nav = equity / opening
            peak = max(peak, nav)
            worst = min(worst, nav / peak - 1)
            if positions:
                exposure.append(gross)
            capped += normalized
    count = sum(start <= trade.entry <= end for trade in trades)
    return count, nav - 1, worst, mean(exposure) if exposure else None, capped


def window_return(trades, *, include_touching):
    """Diagnostic that assigns equal weights to each connected trade window."""
    windows = []
    end = date.min
    for trade in sorted(trades, key=lambda item: item.entry):
        overlaps = trade.entry < end or (include_touching and trade.entry == end)
        if not overlaps:
            windows.append([])
        windows[-1].append(trade.stock_return)
        end = max(end, trade.exit)
    return prod(1 + mean(window) for window in windows) - 1, len(windows)


def write_study(output, rows, get_prices, *, include_discovery=False, source="sp500_research"):
    groups = select_trades(rows, include_discovery)
    output.mkdir(parents=True, exist_ok=True)
    daily_rows, weights, coverage, price_rows, results = [], [], [], [], []
    headers = [
        "# Tech position sizing outside the discovery window", "",
        ("Historical VGT cohort (including the archived Alphabet and Meta additions)"
         if source == "vgt" else "Historical S&P 500 Information Technology")
        + " trades with cap at least $10B and sustained growth at least 1.50×.",
        "The comparison uses the same short earnings hold, daily close marks and zero-leverage overlap rule for all policies.",
        "Gross compounded results assume zero cash interest and no trading costs.",
        "Adaptive weights can use saved returns from earlier unmarked trades after those trades close. "
        "All portfolios use identical marked trades.", "",
    ]
    for period, candidates in groups.items():
        if not candidates:
            headers.append(f"- {period}: no eligible trades in the supplied artifact.")
            continue
        start, end = min(t.entry for t in candidates), max(t.exit for t in candidates)
        sessions = sorted(get_prices("RSP", start, end))
        marks, missing = load_marks(candidates, sessions, get_prices)
        headers.append(
            f"- {period} ({start} through {end}): marked {len(marks)}/{len(candidates)} eligible trades "
            f"across {len({trade.ticker for trade in marks})} tickers."
        )
        coverage.extend((period, t.ticker, t.entry, t.exit, missing.get(t, "marked")) for t in candidates)
        price_rows.extend((period, t.ticker, t.entry, day, price) for t, path in marks.items() for day, price in path.items())
        if not marks:
            continue
        average = mean(trade.stock_return for trade in marks)
        wins = sum(trade.stock_return > 0 for trade in marks)
        worst_return = min(trade.stock_return for trade in marks)
        worst_trade_dd = 0
        for path in marks.values():
            peak = 1.0
            for close in path.values():
                peak = max(peak, close)
                worst_trade_dd = min(worst_trade_dd, close / peak - 1)
        headers.append(
            f"- {period} raw stock outcomes: {wins}/{len(marks)} positive, "
            f"mean {format_percent(average)}, worst return {format_percent(worst_return)}, "
            f"worst individual drawdown {format_percent(worst_trade_dd)}."
        )
        if include_discovery:
            strict, strict_count = window_return(marks, include_touching=False)
            inclusive, inclusive_count = window_return(marks, include_touching=True)
            headers.append(
                f"- {period} equal-weight window diagnostic: {format_percent(strict)} in {strict_count} windows "
                f"with strict overlap, {format_percent(inclusive)} in {inclusive_count} windows when entry on "
                "another trade's exit date also joins the window."
            )
        periods = [(period, start, end)]
        if period == "Before discovery" and start < date(2022, 1, 1) <= end:
            periods += [
                ("2020–21", start, date(2021, 12, 31)),
                ("2022–Mar 2024", date(2022, 1, 1), end),
            ]
        for policy in POLICIES:
            targets = {trade: target_weight(trade, candidates, policy) for trade in marks}
            weights.extend((period, policy, t.ticker, t.entry, t.exit, t.market_cap, w) for t, w in targets.items())
            daily = list(portfolio(targets, marks, sessions))
            daily_rows.extend((period, policy, *row) for row in daily)
            results.extend((label, policy, *metrics(daily, marks, first, last)) for label, first, last in periods)

    fields = ("period", "policy", "trade_count", "total_return", "max_drawdown", "mean_invested_close", "normalized_closes")
    write_csv(output / "summary.csv", fields, results)
    write_csv(output / "daily.csv", ("period", "policy", "date", "equity", "exposure", "positions", "normalized"), daily_rows)
    write_csv(output / "weights.csv", ("period", "policy", "ticker", "entry", "exit", "market_cap", "target"), weights)
    write_csv(output / "coverage.csv", ("period", "ticker", "entry", "exit", "status"), coverage)
    write_csv(output / "marks.csv", ("period", "ticker", "entry", "date", "normalized_close"), price_rows)
    headers += [
        "", "| Period | Sizing | Trades entered | Gross return | Max drawdown | Mean invested exposure | Normalized closes |",
        "|---|---|---:|---:|---:|---:|---:|",
        *(f"| {period} | {policy} | {count} | {format_percent(total)} | {format_percent(dd)} | "
          f"{format_percent(exposure)} | {capped} |"
          for period, policy, count, total, dd, exposure, capped in results),
        "", "Reference Python uses ten constant 1.5% pseudo-returns after the first trade closes and chooses recent "
        "eligible trades in entry order. Stated prior preserves the 8% sample standard deviation of the virtual "
        "observations and orders recent trades by exit. Prior closes only also excludes same-day closes.",
        "The two earlier subperiods carry forward weights and holdings across the boundary.",
        "The window diagnostic assigns equal capital across a completed window in hindsight and compounds window returns.",
        "Fixed one-third was added after observing the stated-prior policy's exposure as a descriptive comparison.",
        "The two ranges on either side of discovery are independent cold starts.", "",
    ]
    (output / "report.md").write_text("\n".join(headers), encoding="utf-8")
    if not results:
        raise ValueError("No eligible trades with complete portfolio marks")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trades", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path(".cache/tech-sizing"))
    parser.add_argument("--include-discovery", action="store_true", help="Add the seen sample as a diagnostic comparator")
    parser.add_argument("--source", choices=("sp500_research", "vgt"), default="sp500_research")
    args = parser.parse_args()
    write_study(args.output, read_csv(args.trades),
                lambda ticker, start, end: adjusted_closes(ticker, start, end, args.cache),
                include_discovery=args.include_discovery, source=args.source)


if __name__ == "__main__":
    main()
