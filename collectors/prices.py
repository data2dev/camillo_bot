from datetime import date, timedelta
from math import isfinite, prod
from pathlib import Path


def price_history(ticker: str, start: date, end: date, cache: Path, *, adjusted: bool):
    import yfinance as yf

    cache.mkdir(parents=True, exist_ok=True)
    yf.set_tz_cache_location(str(cache))
    return yf.Ticker(ticker).history(
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),
        auto_adjust=adjusted,
        actions=not adjusted,
        timeout=30,
    )


def adjusted_closes(ticker: str, start: date, end: date, cache: Path) -> dict[date, float]:
    frame = price_history(ticker, start, end, cache, adjusted=True)
    if frame.empty or "Close" not in frame:
        raise ValueError(f"No adjusted price history returned for {ticker}")
    closes = {}
    for index, price in frame["Close"].items():
        if isfinite(price) and price > 0:
            closes[index.date()] = float(price)
    if not closes:
        raise ValueError(f"No valid adjusted closing prices returned for {ticker}")
    return closes


def snapshot_close(ticker: str, shares_date: date, snapshot: date, cache: Path) -> float:
    frame = price_history(ticker, shares_date, date.today(), cache, adjusted=False)
    if frame.empty or "Stock Splits" not in frame:
        raise ValueError(f"No historical closing price and split data for {ticker}")
    split_events = {
        index.date(): float(ratio) for index, ratio in frame["Stock Splits"].items() if ratio
    }
    if any(day <= snapshot for day in split_events):
        raise ValueError(f"A stock split between the shares date and snapshot prevents estimating {ticker}")
    # Yahoo's unadjusted Close still reflects subsequent stock splits. Restore
    # the price per share that was quoted at the snapshot.
    later_split_factor = prod(split_events.values())
    for index, value in frame["Close"].items():
        if index.date() == snapshot and isfinite(value) and value > 0:
            return float(value) * later_split_factor
    raise ValueError(f"No valid closing price on {snapshot} for {ticker}")
