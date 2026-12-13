"""Trace $10B+ VGT short-hold drawdowns into the next earnings window."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from statistics import mean

from backtest.report import format_percent, write_csv
from backtest.sp500 import load_saved_counts, read_csv, sec_client, write_records
from backtest.sp500_scan import mention_history
from backtest.tech_sizing import (
    DISCOVERY_END, DISCOVERY_START, Trade, eligible_trade, load_marks, metrics, portfolio, window_return,
)
from collectors.prices import adjusted_closes
from collectors.sec import Edgar
from signals.trends import detect, shift_month
from utils.config import load_section

AS_OF = date(2026, 12, 11)
NEXT_MIN_DAYS = 45
NEXT_MAX_DAYS = 150


@dataclass(frozen=True)
class Event:
    trade: Trade
    cik: str
    term: str
    signal: date
    report: date
    drawdown: float | None


@dataclass(frozen=True)
class Drawdown:
    peak: date
    trough: date
    recovery: date | None
    peak_equity: float
    depth: float


def drawdown_episodes(daily):
    """Yield one peak-to-trough decline per distinct underwater episode."""
    peak, peak_equity = daily[0][:2]
    trough, depth = None, 0.0
    for day, equity, *_ in daily:
        if equity >= peak_equity:
            if trough is not None:
                yield Drawdown(peak, trough, day, peak_equity, depth)
            peak, peak_equity = day, equity
            trough, depth = None, 0.0
        elif equity / peak_equity - 1 < depth:
            trough, depth = day, equity / peak_equity - 1
    if trough is not None:
        yield Drawdown(peak, trough, None, peak_equity, depth)


def drawdown_attribution(daily, contributions, table):
    followups = {(row["ticker"], row["original_entry"]): row for row in table}
    episodes, attribution = [], []
    for rank, episode in enumerate(sorted(drawdown_episodes(daily), key=lambda row: row.depth), 1):
        episodes.append((rank, episode.peak, episode.trough, episode.recovery, episode.depth))
        moves = defaultdict(float)
        for day, daily_moves in contributions.items():
            if episode.peak < day <= episode.trough:
                for trade, amount in daily_moves.items():
                    moves[trade] += amount / episode.peak_equity
        for trade, impact in sorted(moves.items(), key=lambda item: (item[1], item[0].ticker, item[0].entry)):
            next_row = followups[trade.ticker, trade.entry]
            attribution.append((
                rank, trade.ticker, trade.entry, impact, trade.stock_return,
                next_row["next_report"], next_row.get("next_return"), next_row.get("fresh_alert_status"),
            ))
    return episodes, attribution


def select_events(rows):
    events = []
    for row in rows:
        if not eligible_trade(row):
            continue
        entry = date.fromisoformat(row["entry_date"])
        exit_day = date.fromisoformat(row["exit_date"])
        if entry < DISCOVERY_START or exit_day > DISCOVERY_END:
            continue
        if row["entry_rule"] != "before_earnings" or row["exit_rule"] != "first_session_after_report":
            raise ValueError("Expected the saved short-hold VGT trades")
        drawdown = float(row["max_drawdown"]) if row["max_drawdown"] else None
        events.append(Event(
            Trade(row["ticker"], entry, exit_day, float(row["market_cap"]), float(row["stock_return"])),
            row["cik"], row["term"], date.fromisoformat(row["signal_date"]),
            date.fromisoformat(row["report_date"]), drawdown,
        ))
    return sorted(events, key=lambda event: (event.trade.entry, event.trade.ticker))


def next_report(original_report, reports):
    """Use a distinct quarterly-spaced Item 2.02 report-date proxy."""
    return min((day for day in set(reports.values())
                if day is not None and NEXT_MIN_DAYS <= (day - original_report).days <= NEXT_MAX_DAYS),
               default=None)


def next_trade(event, report, sessions, prices):
    before = bisect_left(sessions, report) - 1
    after = bisect_right(sessions, report)
    if before < 0 or after >= len(sessions):
        return None, "Missing next session"
    entry, exit_day = sessions[before], sessions[after]
    if entry < event.trade.exit:
        return None, "Original and next holding windows overlap"
    if entry not in prices or exit_day not in prices:
        return None, "Missing next-trade price"
    return Trade(event.trade.ticker, entry, exit_day, event.trade.market_cap,
                 prices[exit_day] / prices[entry] - 1), "Scored"


def fresh_signal(edgar, event, entry, settings, saved):
    end = shift_month(entry.replace(day=1), -1)
    warmup = 12 + settings["rolling_months"] + settings["persistence_months"] - 1
    start = min(min(saved, default=event.signal), shift_month(event.signal, -warmup))
    try:
        counts = mention_history(edgar, event.term, start, end, settings["forms"], saved)
    except (LookupError, OSError, RuntimeError, ValueError):
        return "Signal data unavailable", None
    alerts = {signal.available for signal in detect(counts, settings)}
    if event.signal not in alerts:
        return "Original alert did not replay", None
    renewed = min((day for day in alerts if event.signal < day <= entry), default=None)
    return ("Fresh EDGAR alert", renewed) if renewed else ("No fresh EDGAR alert", None)


def pre_entry_relative_return(entry, sessions, prices, benchmark):
    last = bisect_left(sessions, entry) - 1
    first = last - 20
    if first < 0:
        return None
    start, end = sessions[first], sessions[last]
    if start not in prices or end not in prices:
        return None
    return prices[end] / prices[start] - benchmark[end] / benchmark[start]


def score(events, edgar, saved, settings, get_prices):
    start = min(event.trade.entry for event in events) - timedelta(days=60)
    benchmark = get_prices("RSP", start, AS_OF)
    sessions = sorted(benchmark)
    by_ticker = defaultdict(list)
    for event in events:
        by_ticker[event.trade.ticker].append(event)
    paths, next_events, table = {}, {}, []
    for ticker, issuer_events in sorted(by_ticker.items()):
        begin = min(event.trade.entry for event in issuer_events) - timedelta(days=60)
        try:
            prices = get_prices(ticker, begin, AS_OF)
        except (LookupError, OSError, RuntimeError, ValueError):
            prices = {}
        paths[ticker] = prices
        by_cik = defaultdict(list)
        for event in issuer_events:
            by_cik[event.cik].append(event)
        for cik, related in by_cik.items():
            error = ""
            try:
                filings = edgar.earnings_reports(
                    cik, ticker, min(event.report for event in related), AS_OF, historical_ticker=True,
                )
            except (LookupError, OSError, RuntimeError, ValueError) as failure:
                filings, error = {}, str(failure)
            for event in related:
                report = next_report(event.report, filings)
                row = {
                    "ticker": ticker, "signal_date": event.signal,
                    "original_report": event.report, "original_entry": event.trade.entry,
                    "original_return": event.trade.stock_return, "original_drawdown": event.drawdown,
                    "prior_20_session_excess": pre_entry_relative_return(
                        event.trade.entry, sessions, prices, benchmark,
                    ),
                    "next_report": report,
                    "status": "Earnings data unavailable" if error else "No 45–150 day report",
                    "detail": error,
                }
                if report:
                    trade, status = next_trade(event, report, sessions, prices)
                    row["status"] = status
                    if trade:
                        next_events[event.trade] = trade
                        signal_status, signal_day = fresh_signal(
                            edgar, event, trade.entry, settings, saved.get((event.cik, event.term), {}),
                        )
                        excess = trade.stock_return - (benchmark[trade.exit] / benchmark[trade.entry] - 1)
                        row.update(
                            next_entry=trade.entry, next_exit=trade.exit, next_return=trade.stock_return,
                            next_excess=excess, fresh_alert_status=signal_status, fresh_alert_date=signal_day,
                            two_window_return=(1 + event.trade.stock_return) * (1 + trade.stock_return) - 1,
                        )
                table.append(row)
    return table, next_events, sessions, paths


FIELDS = (
    "ticker", "signal_date", "original_report", "original_entry", "original_return",
    "original_drawdown", "prior_20_session_excess", "next_report", "next_entry", "next_exit",
    "next_return", "next_excess", "fresh_alert_status", "fresh_alert_date", "two_window_return",
    "status", "detail",
)


def portfolio_comparison(events, followups, table, sessions, paths):
    original = [event.trade for event in events]
    all_trades = set(original) | set(followups.values())
    marks, _ = load_marks(all_trades, sessions, lambda ticker, start, end: paths[ticker])
    paired = [trade for trade in original if trade in marks and followups.get(trade) in marks]
    momentum = {(row["ticker"], row["original_entry"]): row["prior_20_session_excess"] for row in table}
    candidates = [trade for trade in original if trade in marks]
    momentum_known = [trade for trade in candidates if momentum[trade.ticker, trade.entry] is not None]
    plans = (
        ("Original equal split", candidates, 1.0),
        ("Original half sizing", candidates, 0.5),
        ("Original on matched next-report pairs", paired, 1.0),
        ("Wait one report on matched pairs", list({followups[trade] for trade in paired}), 1.0),
        ("Original where prior momentum is known", momentum_known, 1.0),
        ("Require positive 20-session relative return",
         [trade for trade in momentum_known if momentum[trade.ticker, trade.entry] > 0], 1.0),
    )
    results, trace, episodes, attribution = [], [], [], []
    for label, trades, weight in plans:
        contributions = {} if label == "Original equal split" else None
        daily = list(portfolio(dict.fromkeys(trades, weight), marks, sessions, contributions=contributions))
        if contributions is not None:
            episodes, attribution = drawdown_attribution(daily, contributions, table)
        trace.extend((label, *row) for row in daily)
        count, total, drawdown, exposure, _ = metrics(daily, trades, sessions[0], sessions[-1])
        peak, peak_day, worst, dd_start, dd_end = 1.0, sessions[0], 0.0, None, None
        for day, equity, *_ in daily:
            if equity >= peak:
                peak, peak_day = equity, day
            if equity / peak - 1 < worst:
                worst, dd_start, dd_end = equity / peak - 1, peak_day, day
        contributors = ", ".join(
            f"{trade.ticker} ({trade.stock_return:+.1%})"
            for trade in sorted(trades, key=lambda item: item.stock_return)
            if dd_start and trade.entry < dd_end and trade.exit > dd_start and trade.stock_return < 0
        )
        results.append((label, count, total, drawdown, exposure, dd_start, dd_end, contributors))
    return results, trace, episodes, attribution


def summarized(label, rows):
    scored = [row for row in rows if row["status"] == "Scored"]
    positive = sum(row["next_return"] > 0 for row in scored)
    wins = sum(row["next_return"] > 0 and row["next_excess"] > 0 for row in scored)
    recovered = sum(row["two_window_return"] >= 0 for row in scored)
    return (
        label, len(rows), len(scored), positive, wins,
        mean(row["next_return"] for row in scored) if scored else None,
        mean(row["next_excess"] for row in scored) if scored else None, recovered,
    )


def write_report(output, events, table, results, trace, episodes, attribution):
    write_records(output / "earnings_pairs.csv", FIELDS, table)
    write_csv(output / "daily.csv", ("strategy", "date", "equity", "exposure", "positions", "normalized"), trace)
    write_csv(output / "portfolios.csv", (
        "strategy", "trades", "total_return", "max_drawdown", "mean_invested_exposure",
        "drawdown_start", "drawdown_end", "losing_trades_in_drawdown",
    ), results)
    write_csv(output / "drawdowns.csv", ("rank", "peak", "trough", "recovery", "depth"), episodes)
    write_csv(output / "drawdown_attribution.csv", (
        "rank", "ticker", "entry", "portfolio_contribution", "original_trade_return",
        "next_earnings", "next_trade_return", "fresh_alert_status",
    ), attribution)
    losers = [row for row in table if row["original_return"] < 0]
    losses_with_fresh = [row for row in losers if row.get("fresh_alert_status") == "Fresh EDGAR alert"]
    losses_without_fresh = [row for row in losers if row.get("fresh_alert_status") == "No fresh EDGAR alert"]
    losses_unknown = [row for row in losers if row["status"] == "Scored"
                      and row.get("fresh_alert_status") not in {"Fresh EDGAR alert", "No fresh EDGAR alert"}]
    panels = [
        summarized("All original alerts", table),
        summarized("Original losses", losers),
        summarized("Original losses, no fresh alert", losses_without_fresh),
        summarized("Original losses, fresh alert", losses_with_fresh),
        summarized("Original losses, alert status unknown", losses_unknown),
        summarized("Original non-losses", [row for row in table if row["original_return"] >= 0]),
    ]
    window_total, windows = window_return([event.trade for event in events], include_touching=False)
    notes = ", ".join(f"{label}: {count}" for label, count in sorted(Counter(row["status"] for row in table).items()))
    lines = [
        "# VGT drawdowns and next earnings", "",
        f"{len(events)} original $10B+ VGT trades. Saved equal-weight window result {window_total:+.2%} over {windows} windows.",
        f"Follow-up coverage through {AS_OF}. {notes}.",
        f"The next event is the first distinct Item 2.02 report date {NEXT_MIN_DAYS}–{NEXT_MAX_DAYS} days later. "
        "The next trade again runs from the preceding close to the following close.",
        "A fresh alert means the same EDGAR term produces another 1.50× two-month alert before the delayed entry. "
        "The replay uses completed months and verifies the original signal. It does not recheck index membership.",
        "", "## What happened at the next earnings", "",
        "| Original events | Events | Next trades | Gained | Gained and beat RSP | Mean return | Mean vs. RSP | Two-window return nonnegative |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        *(f"| {label} | {count} | {scored} | {positive} | {wins} | {format_percent(avg)} | "
          f"{format_percent(excess)} | {recovered} |"
          for label, count, scored, positive, wins, avg, excess, recovered in panels),
        "", "## Original losing trades", "",
        "| Ticker | Original earnings | Original return | Next earnings | Next return | Next excess | Fresh signal |",
        "|---|---|---:|---|---:|---:|---|",
        *(f"| {row['ticker']} | {row['original_report']} | {format_percent(row['original_return'])} | "
          f"{row['next_report'] or '—'} | {format_percent(row.get('next_return'))} | "
          f"{format_percent(row.get('next_excess'))} | {row.get('fresh_alert_status', '—')} |"
          for row in sorted(losers, key=lambda row: row["original_return"])),
        "", "## Portfolio tests", "",
        "Portfolios are marked daily and normalize overlapping positions. The delay rule applies to every "
        "matched pair, regardless of the original outcome. Both delay comparisons use the same pairs.",
        "The historical momentum rule requires the stock to beat RSP over 20 sessions through the close "
        "before entry. It is exploratory. All results are gross and omit cash interest.",
        "", "| Strategy | Trades | Total return | Max drawdown | Invested exposure |",
        "|---|---:|---:|---:|---:|",
        *(f"| {label} | {count} | {format_percent(total)} | {format_percent(drawdown)} | {format_percent(exposure)} |"
          for label, count, total, drawdown, exposure, *_ in results),
        "",
    ]
    if results:
        _, _, _, _, _, start, end, contributors = results[0]
        lines.append(f"Original portfolio drawdown ran from {start} to {end}. Losing trades during it: {contributors}.")
    lines += [
        "", "## Individual portfolio drawdown episodes", "",
        "Each episode ends when equity regains its prior peak. Drivers are ranked by actual contribution "
        "to equity from peak to trough. Next return is the separate short trade around the following earnings.",
        "", "| Peak | Trough | Drawdown | Recovery | Biggest negative drivers and their next return |",
        "|---|---|---:|---|---|",
    ]
    drivers = defaultdict(list)
    for rank, ticker, _, impact, _, _, next_return, fresh in attribution:
        if impact < 0:
            refresh = "; fresh alert" if fresh == "Fresh EDGAR alert" else ""
            drivers[rank].append(f"{ticker} ({impact * 100:+.2f} pp; next {format_percent(next_return)}{refresh})")
    for rank, peak, trough, recovery, depth in episodes[:8]:
        detail = ", ".join(drivers[rank][:3])
        lines.append(f"| {peak} | {trough} | {format_percent(depth)} | {recovery or 'Open'} | {detail} |")
    lines.append("")
    lines += [
        "The 8-K date remains an earnings proxy. Verify announced dates before attempting to trade these windows.",
        "The result describes this already-seen VGT sample. A bounce at the next earnings cannot change "
        "an original loss already realized.", "",
    ]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path(".cache/vgt-next-earnings"))
    args = parser.parse_args()
    events = select_events(read_csv(args.source / "trades.csv"))
    if not events:
        raise ValueError("No eligible $10B+ VGT trades in the study window")
    settings = load_section(Path("config/settings.yaml"), "sec")
    table, followups, sessions, paths = score(
        events, Edgar(sec_client(args.cache / "edgar")), load_saved_counts(args.source / "counts.csv"), settings,
        lambda ticker, start, end: adjusted_closes(ticker, start, end, args.cache / "prices"),
    )
    result, trace, episodes, attribution = portfolio_comparison(events, followups, table, sessions, paths)
    args.output.mkdir(parents=True, exist_ok=True)
    write_report(args.output, events, table, result, trace, episodes, attribution)
    return 0 if followups else 1


if __name__ == "__main__":
    raise SystemExit(main())
