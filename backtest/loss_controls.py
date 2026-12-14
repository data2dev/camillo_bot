"""Pre-entry filters and stops for the own-filings rule (addendum 2 of the EDGAR pre-registration)."""

import logging
from datetime import date, timedelta
from math import isfinite
from statistics import mean, median

from backtest.report import write_csv
from collectors.prices import price_history
from collectors.sec import COMPANY_FACTS

LOG = logging.getLogger(__name__)
STOPS = (0.05, 0.10, 0.15)
MAX_MEAN_DROP = 0.0025


def latest_fact(facts, tag, cutoff, forms, annual=False):
    rows = facts.get("us-gaap", {}).get(tag, {}).get("units", {}).get("USD", [])
    best = None
    for fact in rows:
        if fact.get("form") not in forms:
            continue
        filed = date.fromisoformat(fact["filed"])
        if filed >= cutoff:
            continue
        if annual:
            if fact.get("fp") != "FY" or "start" not in fact:
                continue
            days = (date.fromisoformat(fact["end"]) - date.fromisoformat(fact["start"])).days
            if not 330 <= days <= 400:
                continue
        key = (filed, fact["end"])
        if best is None or key > best[0]:
            best = (key, fact["val"])
    return None if best is None else best[1]


def fundamentals(edgar, cik, entry):
    try:
        facts = edgar.client.get(f"{COMPANY_FACTS}CIK{int(cik):010d}.json", max_age=86400)["facts"]
    except Exception as error:  # noqa: BLE001 - a missing filing history leaves the filter unknown
        LOG.warning("Company facts for %s: %s", cik, error)
        return None, None
    income = latest_fact(facts, "NetIncomeLoss", entry, {"10-K", "10-K/A"}, annual=True)
    retained = latest_fact(facts, "RetainedEarningsAccumulatedDeficit", entry, {"10-K", "10-K/A", "10-Q", "10-Q/A"})
    return income, retained


def daily_bars(ticker, cache, start, end):
    frame = price_history(ticker, start, end, cache, adjusted=False)
    bars, splits = {}, {}
    for stamp, row in frame.iterrows():
        day = stamp.date()
        close, adjusted = row.get("Close"), row.get("Adj Close")
        if row.get("Stock Splits"):
            splits[day] = float(row["Stock Splits"])
        if not (close and adjusted and isfinite(close) and isfinite(adjusted) and close > 0):
            continue
        factor = adjusted / close
        bars[day] = {
            "open": float(row["Open"]) * factor, "low": float(row["Low"]) * factor,
            "close": float(adjusted), "raw_close": float(close),
        }
    return bars, splits


def stopped_return(bars, entry, exit_day, stop):
    """Exit at the open on a gap through the stop, at the stop on an intraday touch, else at the exit close."""
    if entry not in bars or exit_day not in bars:
        return None, "missing_bars"
    base = bars[entry]["close"]
    level = base * (1 - stop)
    for day in sorted(day for day in bars if entry < day <= exit_day):
        bar = bars[day]
        if bar["open"] <= level:
            return bar["open"] / base - 1, "gap_stop"
        if bar["low"] <= level:
            return -stop, "intraday_stop"
    return bars[exit_day]["close"] / base - 1, "held"


def trade_flags(trade, bars, splits, income, retained):
    entry = trade["entry_date"]
    reverse = any(0 < ratio < 1 and entry - timedelta(days=730) < day <= entry for day, ratio in splits.items())
    low_price = entry in bars and bars[entry]["raw_close"] < 5
    loss = income is not None and income < 0
    deficit = retained is not None and retained < 0
    return {"net_loss": loss, "accumulated_deficit": deficit, "reverse_split": reverse, "under_5": low_price,
            "fundamentals_known": income is not None}


def stats(returns):
    if not returns:
        return {"n": 0, "mean": None, "median": None, "worst": None}
    return {"n": len(returns), "mean": mean(returns), "median": median(returns), "worst": min(returns)}


def fmt(value):
    return "—" if value is None else f"{value:+.2%}"


def evaluate(edgar, cache, trades, label):
    """Return per-control returns and the per-trade audit rows for one window."""
    controls = {"No control": [], "F1 avoid filter": [], "F2 unprofitable only": []}
    controls.update({f"Stop {int(stop * 100)}%": [] for stop in STOPS})
    wins = {name: 0 for name in controls}
    audit = []
    bar_cache = {}
    for trade in trades:
        ticker = trade["ticker"]
        if ticker not in bar_cache:
            try:
                bar_cache[ticker] = daily_bars(ticker, cache, date(2017, 1, 1), date(2026, 12, 11))
            except Exception as error:  # noqa: BLE001 - recorded in the audit
                LOG.warning("%s bars: %s", ticker, error)
                bar_cache[ticker] = ({}, {})
        bars, splits = bar_cache[ticker]
        income, retained = fundamentals(edgar, trade["cik"], trade["entry_date"])
        flags = trade_flags(trade, bars, splits, income, retained)
        benchmark = trade["stock_return"] - trade["excess_return"]
        base = trade["stock_return"]
        row = {"window": label, "ticker": ticker, "entry_date": trade["entry_date"], "exit_date": trade["exit_date"],
               "stock_return": base, **flags, "net_income": income, "retained_earnings": retained}

        def add(name, value):
            controls[name].append(value)
            wins[name] += int(value > 0 and value - benchmark > 0)

        add("No control", base)
        if not (flags["net_loss"] or flags["accumulated_deficit"] or flags["reverse_split"] or flags["under_5"]):
            add("F1 avoid filter", base)
        if not flags["net_loss"]:
            add("F2 unprofitable only", base)
        for stop in STOPS:
            value, status = stopped_return(bars, trade["entry_date"], trade["exit_date"], stop)
            if value is None:
                value, status = base, "no_bars_kept_planned_exit"
            row[f"stop_{int(stop * 100)}"] = value
            row[f"stop_{int(stop * 100)}_status"] = status
            add(f"Stop {int(stop * 100)}%", value)
        audit.append(row)
    return controls, wins, audit


def loss_control_section(edgar, cache, sample_trades, oos_trades, output):
    sample, sample_wins, sample_audit = evaluate(edgar, cache, sample_trades, "2024-2026")
    holdout, holdout_wins, holdout_audit = evaluate(edgar, cache, oos_trades, "2020-2023")
    audit = sample_audit + holdout_audit
    if audit:
        fields = list(audit[0])
        write_csv(output / "loss_controls.csv", fields, [[row.get(field, "") for field in fields] for row in audit])
    lines = [
        "", "## Cutting losers on the own-filings rule (pre-registered addendum 2)", "",
        "Stops keep RSP's planned return as the benchmark. Filters use only 10-K/10-Q data filed before entry.", "",
        "| Control | Window | Trades | Won | Mean return | Median return | Worst trade | Verdict |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    base_sample, base_holdout = stats(sample["No control"]), stats(holdout["No control"])
    for name in sample:
        s, h = stats(sample[name]), stats(holdout[name])
        if name == "No control":
            verdict = "Reference"
        elif h["n"] == 0 or s["n"] == 0:
            verdict = "No trades"
        else:
            helps = (
                h["mean"] > base_holdout["mean"] and h["worst"] > base_holdout["worst"]
                and s["mean"] >= base_sample["mean"] - MAX_MEAN_DROP
            )
            verdict = "Helps" if helps else "Does not help"
        for window, values, won in (("2024–26", s, sample_wins[name]), ("2020–23", h, holdout_wins[name])):
            rate = f"{won}/{values['n']} ({won / values['n']:.0%})" if values["n"] else "0/0"
            lines.append(
                f"| {name} | {window} | {values['n']} | {rate} | {fmt(values['mean'])} | {fmt(values['median'])} | "
                f"{fmt(values['worst'])} | {verdict if window == '2020–23' else ''} |"
            )
    stops = {}
    for row in audit:
        for stop in STOPS:
            key = (row["window"], int(stop * 100), row[f"stop_{int(stop * 100)}_status"])
            stops[key] = stops.get(key, 0) + 1
    flagged = {
        flag: sum(bool(row[flag]) for row in audit)
        for flag in ("net_loss", "accumulated_deficit", "reverse_split", "under_5")
    }
    known = sum(row["fundamentals_known"] for row in audit)
    lines += [
        "", f"Filter flags across {len(audit)} trades: {flagged}. Net income known before entry for {known}.",
        f"Stop outcomes: {dict(sorted(stops.items()))}.",
    ]
    return lines
