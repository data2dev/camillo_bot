from bisect import bisect_right
from dataclasses import dataclass
from datetime import date

from signals.trends import Signal, detect, months


@dataclass(frozen=True)
class Outcome:
    ticker: str
    period: str
    anchor: date
    signal: Signal | None
    status: str
    earnings: date | None = None
    entry: date | None = None
    exit: date | None = None
    stock_return: float | None = None
    excess_return: float | None = None


def evaluate(ticker, counts, earnings_dates, prices, benchmark, settings):
    signals = {signal.available: signal for signal in detect(counts, settings)}
    earnings_dates = sorted(earnings_dates)
    sessions = sorted(benchmark)
    for anchor in months(settings["evaluation_start"], settings["evaluation_end"]):
        signal = signals.get(anchor)
        period = "holdout" if anchor >= settings["holdout_start"] else "calibration"
        identity = (ticker, period, anchor, signal)
        earnings_index = bisect_right(earnings_dates, anchor)
        if earnings_index == len(earnings_dates):
            yield Outcome(*identity, "no_item_2_02_in_window")
            continue
        earnings = earnings_dates[earnings_index]
        if (earnings - anchor).days > settings["max_days_to_earnings"]:
            yield Outcome(*identity, "no_item_2_02_in_window")
            continue
        first_entry = bisect_right(sessions, anchor)
        exit_index = bisect_right(sessions, earnings) + settings["post_earnings_sessions"] - 1
        entry = sessions[first_entry] if first_entry < len(sessions) else None
        exit_day = sessions[exit_index] if exit_index < len(sessions) else None
        if entry is None or exit_day is None:
            yield Outcome(*identity, "missing_prices", earnings, entry, exit_day)
        elif entry >= earnings:
            yield Outcome(*identity, "no_pre_earnings_session", earnings, entry, exit_day)
        elif period == "calibration" and exit_day >= settings["holdout_start"]:
            yield Outcome(*identity, "crosses_holdout_boundary", earnings, entry, exit_day)
        elif entry not in prices or exit_day not in prices:
            yield Outcome(*identity, "missing_prices", earnings, entry, exit_day)
        else:
            stock_return = prices[exit_day] / prices[entry] - 1
            benchmark_return = benchmark[exit_day] / benchmark[entry] - 1
            yield Outcome(
                *identity, "scored", earnings, entry, exit_day,
                stock_return, stock_return - benchmark_return,
            )
