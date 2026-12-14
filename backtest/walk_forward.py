from dataclasses import dataclass
from datetime import date
from math import sqrt

from backtest.sec import Outcome


@dataclass(frozen=True)
class Decision:
    year: int
    ratio: float
    training_wins: int
    training_scored: int


def is_win(row: Outcome) -> bool:
    """A win makes money and beats the benchmark over the same window."""
    return row.stock_return > 0 and row.excess_return > 0


def wilson_lower_bound(wins: int, total: int) -> float:
    proportion = wins / total
    z = 1.96
    denominator = 1 + z**2 / total
    center = proportion + z**2 / (2 * total)
    margin = z * sqrt((proportion * (1 - proportion) + z**2 / (4 * total)) / total)
    return (center - margin) / denominator


def annual_decisions(outcomes_by_ratio, *, first_year, last_year, fixed_ratio, min_scored):
    signals_by_ratio = {
        ratio: [row for row in rows if row.signal and row.status == "scored"]
        for ratio, rows in outcomes_by_ratio.items()
    }
    for year in range(first_year, last_year + 1):
        boundary = date(year, 1, 1)
        completed = {
            ratio: [row for row in rows if row.exit < boundary]
            for ratio, rows in signals_by_ratio.items()
        }
        stats = {
            ratio: (sum(is_win(row) for row in rows), len(rows))
            for ratio, rows in completed.items()
        }
        eligible = [ratio for ratio, (_, count) in stats.items() if count >= min_scored]
        ratio = max(
            eligible,
            key=lambda ratio: (wilson_lower_bound(*stats[ratio]), ratio == fixed_ratio, ratio),
            default=fixed_ratio,
        )
        yield Decision(year, ratio, *stats[ratio])
