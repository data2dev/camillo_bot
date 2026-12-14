from dataclasses import dataclass
from datetime import date, timedelta


def shift_month(month: date, offset: int) -> date:
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def months(start: date, end: date):
    month = start.replace(day=1)
    while month <= end:
        yield month
        month = shift_month(month, 1)


@dataclass(frozen=True)
class Signal:
    available: date
    current: int
    prior: int
    sustained_ratio: float

    @property
    def ratio(self) -> float:
        return self.current / self.prior


def detect(counts: dict[date, int], settings: dict):
    """Yield one signal when each sustained growth episode reaches persistence."""
    window = settings["rolling_months"]
    required = settings["persistence_months"]
    streak = 0
    sustained_ratio = 0.0
    for month in sorted(counts):
        current_months = [shift_month(month, -i) for i in range(window)]
        prior_months = [shift_month(item, -12) for item in current_months]
        if not all(item in counts for item in current_months + prior_months):
            streak = 0
            continue
        current = sum(counts[item] for item in current_months)
        prior = sum(counts[item] for item in prior_months)
        if (
            prior >= settings["min_prior_count"]
            and current >= settings["min_current_count"]
            and current / prior >= settings["min_yoy_ratio"]
        ):
            ratio = current / prior
            sustained_ratio = min(sustained_ratio, ratio) if streak else ratio
            streak += 1
            if streak == required:
                yield Signal(shift_month(month, 1), current, prior, sustained_ratio)
        else:
            streak = 0


def month_end(month: date) -> date:
    return shift_month(month, 1) - timedelta(days=1)
