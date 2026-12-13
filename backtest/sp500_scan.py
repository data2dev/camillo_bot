import logging
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import isfinite, prod
from urllib.error import HTTPError

from collectors.prices import price_history
from signals.trends import detect, month_end, months, shift_month

LOG = logging.getLogger(__name__)
COVERAGE_FIELDS = (
    "ticker", "cik", "company", "sector", "term", "month", "membership_date", "metadata_date",
    "market_cap", "market_cap_date", "eligibility", "signal_status", "detail",
)
TRADE_FIELDS = (
    "ticker", "cik", "company", "sector", "term", "market_cap", "market_cap_date", "signal_date",
    "sustained_growth_ratio", "filing_date", "report_date", "entry_rule", "exit_rule", "entry_date", "exit_date",
    "holding_sessions", "entry_price", "exit_price", "stock_return", "benchmark_return",
    "excess_return", "win", "max_drawdown", "drawdown_peak_date", "drawdown_trough_date",
    "drawdown_status", "status",
)
VGT_THRESHOLDS = (1.25, 1.50, 1.75, 2.00)
THRESHOLD_TRADE_FIELDS = ("threshold", *TRADE_FIELDS)


def mention_history(edgar, term, start, end, forms, saved=None):
    """Use dated hits only for complete search pages. Otherwise get exact monthly totals."""
    saved = saved or {}
    counts = {month: count for month, count in saved.items() if start <= month <= end}
    window_start = start
    while window_start <= end:
        window_end = min(shift_month(window_start, 5), end)
        dates = [month for month in months(window_start, window_end) if month not in counts]
        if not dates:
            window_start = shift_month(window_end, 1)
            continue
        if len(dates) > 1:
            try:
                page = edgar.search(term, window_start, month_end(window_end), forms)
                grouped = bucket_complete_page(page, window_start, window_end)
                if grouped is not None:
                    counts.update({month: grouped[month] for month in dates})
                    window_start = shift_month(window_end, 1)
                    continue
            except (KeyError, ValueError):
                LOG.info("Using monthly totals for %s from %s through %s", term, window_start, window_end)
        counts.update({
            month: edgar.mention_count(term, month, month_end(month), forms) for month in dates
        })
        window_start = shift_month(window_end, 1)
    return counts


def bucket_complete_page(page, start, end):
    total, hits = page["total"], page.get("hits", [])
    if total.get("relation") != "eq" or len(hits) != total["value"]:
        return None
    try:
        filing_dates = [date.fromisoformat(row["_source"]["file_date"]) for row in hits]
    except (KeyError, TypeError, ValueError):
        return None
    if any(day < start or day > month_end(end) for day in filing_dates):
        return None
    return Counter(day.replace(day=1) for day in filing_dates)


def price_inputs(ticker, first_day, cache):
    frame = price_history(ticker, first_day, date.today(), cache, adjusted=False)
    if frame.empty or not {"Close", "Adj Close", "Stock Splits"}.issubset(frame.columns):
        raise ValueError("Historical closes, adjusted closes or split data are unavailable")
    raw, adjusted, splits = {}, {}, {}
    for day, close, total_return, split in zip(
        frame.index, frame["Close"], frame["Adj Close"], frame["Stock Splits"], strict=True,
    ):
        session = day.date()
        if isfinite(close) and close > 0:
            raw[session] = float(close)
        if isfinite(total_return) and total_return > 0:
            adjusted[session] = float(total_return)
        if isfinite(split) and split > 0:
            splits[session] = float(split)
    return raw, adjusted, splits


def historical_cap(edgar, cik, snapshot, raw_prices, splits):
    shares, shares_date, _ = edgar.shares_as_of(cik, snapshot)
    # Yahoo historical Close uses the latest split basis. Bring the quote back
    # to the share-count basis, including any split between measurement and snapshot.
    share_basis = prod(ratio for day, ratio in splits.items() if day > shares_date)
    return shares * raw_prices[snapshot] * share_basis


def trade_drawdown(prices, sessions):
    if not sessions or any(day not in prices for day in sessions):
        return None, None, None
    peak_date = worst_peak = trough = sessions[0]
    peak = prices[peak_date]
    worst = 0.0
    for day in sessions:
        close = prices[day]
        if close > peak:
            peak, peak_date = close, day
        drawdown = close / peak - 1
        if drawdown < worst:
            worst, worst_peak, trough = drawdown, peak_date, day
    return worst, worst_peak, trough


def exit_rule_name(settings):
    return "first_session_after_report" if settings.get("exit_after_report_date") else "fifth_session_after_filing"


def late_trade(member, signal, filings, reports, prices, benchmark, sessions, settings):
    row = {key: member[key] for key in ("ticker", "cik", "company", "sector", "term")}
    row.update(
        market_cap=member["market_cap"], market_cap_date=member.get("market_cap_date"),
        signal_date=signal.available,
        sustained_growth_ratio=signal.sustained_ratio, entry_rule="before_earnings",
        exit_rule=exit_rule_name(settings),
    )
    filing_index = bisect_right(filings, signal.available)
    if (
        filing_index == len(filings)
        or (filings[filing_index] - signal.available).days > settings["max_days_to_earnings"]
    ):
        return {**row, "status": "no_item_2_02_in_window"}
    filing = filings[filing_index]
    reported = reports[filing]
    row.update(filing_date=filing, report_date=reported)
    if reported is None or reported > filing:
        return {**row, "status": "no_usable_report_date"}
    entry_index = bisect_left(sessions, reported) - 1
    exit_reference = reported if settings.get("exit_after_report_date") else filing
    exit_index = bisect_right(sessions, exit_reference) + settings["post_earnings_sessions"] - 1
    if entry_index < 0 or sessions[entry_index] <= signal.available:
        return {**row, "status": "signal_unavailable_at_entry"}
    entry = sessions[entry_index]
    exit_day = sessions[exit_index] if exit_index < len(sessions) else None
    row.update(entry_date=entry, exit_date=exit_day)
    if exit_day is None or entry not in prices or exit_day not in prices:
        return {**row, "status": "missing_entry_or_exit_price"}
    stock_return = prices[exit_day] / prices[entry] - 1
    benchmark_return = benchmark[exit_day] / benchmark[entry] - 1
    excess = stock_return - benchmark_return
    walk = sessions[entry_index:exit_index + 1]
    drawdown, peak, trough = trade_drawdown(prices, walk)
    row.update(
        status="scored", holding_sessions=exit_index - entry_index,
        entry_price=prices[entry], exit_price=prices[exit_day],
        stock_return=stock_return, benchmark_return=benchmark_return,
        excess_return=excess, win=int(stock_return > 0 and excess > 0),
        max_drawdown=drawdown, drawdown_peak_date=peak, drawdown_trough_date=trough,
        drawdown_status="complete" if drawdown is not None else "missing_daily_prices",
    )
    return row


def scan_member(members, config, settings, edgar, price_cache, benchmark, saved_counts=None, grid=None):
    ticker, cik, term = (members[0][key] for key in ("ticker", "cik", "term"))
    coverage = {
        row["month"]: {key: row[key] for key in COVERAGE_FIELDS if key in row} for row in members
    }
    if not cik:
        for row in coverage.values():
            row.update(eligibility="metadata_missing", signal_status="unscanned")
        return list(coverage.values()), [], {}
    in_scope = {}
    for month, row in coverage.items():
        if int(cik) in config["exclude_ciks"][month.year]:
            row.update(eligibility="top_ten_excluded", signal_status="out_of_scope")
        else:
            in_scope[month] = row
    priced_months = coverage if config.get("mark_excluded_caps") else in_scope
    if not priced_months:
        return list(coverage.values()), [], {}

    first_snapshot = min(config["share_snapshots"].values())
    try:
        raw, prices, splits = price_inputs(ticker, first_snapshot - timedelta(days=180), price_cache)
    except (LookupError, OSError, ValueError, RuntimeError) as error:
        LOG.warning("%s prices: %s", ticker, error)
        raw, prices, splits = {}, {}, {}
    years = {}
    floor = config.get("cap_floor", settings["market_cap"]["minimum"])
    no_cap_status = "eligible" if floor is None else "cap_unverified"
    for year in sorted({month.year for month in priced_months}):
        snapshot = config["share_snapshots"][year]
        if snapshot not in raw:
            years[year] = (None, no_cap_status, "No price on the market-cap snapshot date")
            continue
        try:
            cap = historical_cap(edgar, cik, snapshot, raw, splits)
        except (LookupError, OSError, RuntimeError, ValueError) as error:
            if isinstance(error, HTTPError) and error.code in {403, 429}:
                raise
            years[year] = (None, no_cap_status, str(error))
            continue
        eligibility = "eligible" if floor is None or cap >= floor else "below_cap_floor"
        years[year] = (cap, eligibility, "")
    for month, row in priced_months.items():
        cap, _, detail = years[month.year]
        row.update(market_cap=cap, market_cap_date=config["share_snapshots"][month.year], detail=detail)
    for month, row in in_scope.items():
        cap, eligibility, detail = years[month.year]
        row.update(
            market_cap=cap, eligibility=eligibility, detail=detail,
            signal_status="out_of_scope" if eligibility == "below_cap_floor" else "no_signal",
        )
    candidate_months = [month for month, row in in_scope.items() if row["eligibility"] != "below_cap_floor"]
    if not candidate_months:
        return list(coverage.values()), [], {}
    warmup = 12 + settings["rolling_months"] + settings["persistence_months"] - 1
    try:
        counts = mention_history(
            edgar, term, shift_month(min(candidate_months), -warmup),
            shift_month(max(candidate_months), -1), settings["forms"], saved_counts,
        )
    except HTTPError:
        raise
    except (LookupError, OSError, ValueError, RuntimeError) as error:
        for month in candidate_months:
            coverage[month].update(signal_status="unscanned", detail=str(error))
        return list(coverage.values()), [], {}

    signals = {signal.available: signal for signal in detect(counts, settings)}
    active_signals = [month for month in candidate_months if month in signals]
    grid_events = []
    if grid is not None:
        known_months = {month for month in candidate_months if coverage[month]["market_cap"] is not None}
        for ratio in VGT_THRESHOLDS:
            events = (
                signals.values() if ratio == settings["min_yoy_ratio"]
                else detect(counts, {**settings, "min_yoy_ratio": ratio})
            )
            grid_events.extend((ratio, signal) for signal in events if signal.available in known_months)
    if not active_signals and not grid_events:
        return list(coverage.values()), [], counts

    trades = []
    for month in active_signals:
        row = coverage[month]
        row["signal_status"] = "signal" if row["eligibility"] == "eligible" else "signal_cap_unverified"
        if row["eligibility"] != "eligible":
            trades.append({
                **{key: row[key] for key in ("ticker", "cik", "company", "sector", "term")},
                "signal_date": month, "sustained_growth_ratio": signals[month].sustained_ratio,
                "status": "cap_unverified",
            })
    tradable = {month for month in active_signals if coverage[month]["eligibility"] == "eligible"}
    if not tradable and not grid_events:
        return list(coverage.values()), trades, counts

    try:
        reports = edgar.earnings_reports(
            cik, ticker, settings["evaluation_start"], settings["as_of"], historical_ticker=True,
        )
    except HTTPError:
        raise
    except (LookupError, OSError, ValueError, RuntimeError) as error:
        for month in sorted(tradable):
            row = coverage[month]
            row.update(signal_status="earnings_data_unavailable", detail=str(error))
            trades.append({
                **{key: row[key] for key in (
                    "ticker", "cik", "company", "sector", "term", "market_cap", "market_cap_date",
                )},
                "signal_date": month, "sustained_growth_ratio": signals[month].sustained_ratio,
                "status": "earnings_data_unavailable",
            })
        for ratio, signal in grid_events:
            row = coverage[signal.available]
            grid.append({
                **{key: row[key] for key in (
                    "ticker", "cik", "company", "sector", "term", "market_cap", "market_cap_date",
                )},
                "threshold": ratio, "signal_date": signal.available,
                "sustained_growth_ratio": signal.sustained_ratio, "status": "earnings_data_unavailable",
            })
        return list(coverage.values()), trades, counts

    filings, sessions = sorted(reports), sorted(benchmark)
    for month in sorted(tradable):
        member = coverage[month]
        trade = late_trade(member, signals[month], filings, reports, prices, benchmark, sessions, settings)
        member["signal_status"] = "signal_scored" if trade["status"] == "scored" else trade["status"]
        trades.append(trade)
    baseline = {trade["signal_date"]: trade for trade in trades}
    for ratio, signal in grid_events:
        if ratio == settings["min_yoy_ratio"]:
            trade = baseline[signal.available]
        else:
            trade = late_trade(
                coverage[signal.available], signal, filings, reports, prices, benchmark, sessions, settings,
            )
        grid.append({**trade, "threshold": ratio})
    return list(coverage.values()), trades, counts
