from datetime import date, timedelta
from math import isfinite
from pathlib import Path


def adjusted_closes(ticker: str, start: date, end: date, cache: Path) -> dict[date, float]:
    import yfinance as yf

    cache.mkdir(parents=True, exist_ok=True)
    yf.set_tz_cache_location(str(cache))
    frame = yf.Ticker(ticker).history(
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),
        auto_adjust=True,
        actions=False,
        timeout=30,
    )
    if frame.empty or "Close" not in frame:
        raise ValueError(f"No adjusted price history returned for {ticker}")
    closes = {}
    for index, price in frame["Close"].items():
        if isfinite(price) and price > 0:
            closes[index.date()] = float(price)
    if not closes:
        raise ValueError(f"No valid adjusted closing prices returned for {ticker}")
    return closes
