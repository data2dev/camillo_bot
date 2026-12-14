import csv
from dataclasses import dataclass
from datetime import date
from math import isfinite
from pathlib import Path

from collectors.prices import snapshot_close
from collectors.sec import Edgar


@dataclass(frozen=True)
class CapEstimate:
    ticker: str
    snapshot: date
    shares: int
    shares_date: date
    filing_date: date
    close: float

    @property
    def market_cap(self) -> float:
        return self.shares * self.close


def estimate_market_cap(case: dict, snapshot: date, edgar: Edgar, cache: Path) -> CapEstimate:
    ticker = case["ticker"]
    shares, shares_date, filing_date = edgar.shares_as_of(case["cik"], snapshot)
    close = snapshot_close(ticker, shares_date, snapshot, cache)
    return CapEstimate(ticker, snapshot, shares, shares_date, filing_date, close)


def load_cap_estimates(path: Path, snapshot: date) -> dict[str, CapEstimate]:
    estimates = {}
    with path.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            estimate = CapEstimate(
                row["ticker"], date.fromisoformat(row["snapshot"]), int(row["shares"]),
                date.fromisoformat(row["shares_date"]), date.fromisoformat(row["filing_date"]),
                float(row["close"]),
            )
            if (
                estimate.ticker in estimates
                or estimate.snapshot != snapshot
                or not estimate.shares_date <= estimate.filing_date <= snapshot
                or estimate.shares <= 0
                or not isfinite(estimate.close)
                or estimate.close <= 0
            ):
                raise ValueError(f"Invalid market-cap snapshot for {estimate.ticker}")
            estimates[estimate.ticker] = estimate
    return estimates
