"""Robustness tests for the VGT EDGAR baseline.

See research/edgar-robustness-2026-12-14.md for the pre-registered rules.
"""

import argparse
import gzip
import hashlib
import io
import logging
import random
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, median
from urllib.error import HTTPError

from backtest.report import write_csv
from backtest.sp500_report import read_csv
from signals.trends import month_end, months, shift_month

LOG = logging.getLogger(__name__)

FORMS = ["10-K", "10-Q", "8-K", "20-F", "6-K"]
VOLUME_FORMS = {form for base in FORMS for form in (base, f"{base}/A")}
SETTINGS = {
    "rolling_months": 3, "persistence_months": 2, "min_current_count": 10,
    "min_prior_count": 5, "min_yoy_ratio": 1.5, "max_days_to_earnings": 183,
}
CAP_FLOOR = 10e9
SECTOR = "Information Technology"
# The archived scan counted months from September 2022 so the first possible
# alert is January 2024. Mirror that range exactly.
HIT_START, HIT_END = date(2022, 9, 1), date(2026, 5, 1)
VOLUME_START = date(2021, 7, 1)
SIGNAL_START, SIGNAL_END = date(2024, 1, 1), date(2026, 6, 1)
DISCOVERY_START, DISCOVERY_END = date(2024, 4, 1), date(2026, 7, 31)
OOS_SIGNAL_START, OOS_SIGNAL_END = date(2020, 1, 1), date(2023, 12, 1)
OOS_ENTRY_START, OOS_EXIT_BEFORE = date(2020, 1, 1), date(2024, 4, 1)
OOS_HIT_START, OOS_HIT_END = date(2018, 9, 1), date(2023, 11, 1)
PASS_MARGIN, PASS_P, MIN_TRADES = 0.10, 0.05, 20
DRAWS, SEED = 20_000, 20261214
PAGE_LIMIT = 9_000
MASTER_INDEX = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{quarter}/master.{suffix}"

HIT_FIELDS = ("ticker", "cik", "term", "month", "doc_id", "adsh", "file_date", "form", "filer_ciks", "items")
PULL_FIELDS = ("ticker", "cik", "term", "month", "reported_total", "retrieved", "status")
EVENT_FIELDS = (
    "ticker", "cik", "filing_date", "report_date", "entry_date", "exit_date",
    "stock_return", "benchmark_return", "excess_return", "win", "status",
)
TRADE_FIELDS = (
    "test", "ticker", "cik", "term", "signal_date", "current", "prior", "sustained_ratio",
    "filing_date", "report_date", "entry_date", "exit_date", "stock_return", "excess_return", "win", "status",
)


# ---------------------------------------------------------------- universe

def qualifies(row, top_ten=None):
    if row.get("eligibility") != "eligible" or row.get("sector") != SECTOR:
        return False
    if float(row.get("market_cap") or 0) < CAP_FLOOR:
        return False
    if top_ten is not None and int(row["cik"] or 0) in top_ten.get(date.fromisoformat(row["month"]).year, set()):
        return False
    return True


def derive_top_ten(coverage, size=10):
    """Rank issuers by their prior year-end cap estimate in each January."""
    # Caps are fixed per prior year-end, so any month of the year gives the same
    # ranking. Use the first covered month (the universe can start after January).
    first = {}
    for row in coverage:
        month = date.fromisoformat(row["month"])
        first[month.year] = min(first.get(month.year, month), month)
    ranked = defaultdict(dict)
    for row in coverage:
        month = date.fromisoformat(row["month"])
        if month == first[month.year] and row.get("cik") and row.get("market_cap"):
            ranked[month.year][int(row["cik"])] = float(row["market_cap"])
    return {
        year: {cik for cik, _ in sorted(caps.items(), key=lambda item: -item[1])[:size]}
        for year, caps in ranked.items()
    }


def issuer_groups(coverage, top_ten=None):
    """(ticker, cik, term) -> {month: qualifies} for issuers that ever qualify."""
    groups = defaultdict(dict)
    for row in coverage:
        if not row.get("cik"):
            continue
        groups[row["ticker"], row["cik"], row["term"]][date.fromisoformat(row["month"])] = qualifies(row, top_ten)
    return {key: value for key, value in groups.items() if any(value.values())}


def shard_of(cik, shards):
    return int.from_bytes(hashlib.sha256(cik.encode()).digest()[:4], "big") % shards


# ---------------------------------------------------------------- EDGAR hits

def fetch_hits(edgar, term, start, end, forms=FORMS, cik=None):
    """Return every full-text hit in a filing-date range, splitting ranges EDGAR caps."""
    extra = {"cik": cik} if cik else {}
    page = edgar.search(term, start, end, forms, **extra)
    total = page["total"]
    if total.get("relation") != "eq" or total["value"] > PAGE_LIMIT:
        if start == end:
            raise ValueError(f"{term} on {start} has more hits than one search can page through")
        middle = start + (end - start) // 2
        first, first_total = fetch_hits(edgar, term, start, middle, forms, cik)
        second, second_total = fetch_hits(edgar, term, middle + timedelta(days=1), end, forms, cik)
        return first + second, first_total + second_total
    expected = total["value"]
    hits = {row["_id"]: row for row in page.get("hits", [])}
    while len(hits) < expected:
        more = edgar.search(term, start, end, forms, offset=len(hits), **extra).get("hits", [])
        before = len(hits)
        hits.update((row["_id"], row) for row in more)
        if len(hits) == before:
            break
    return list(hits.values()), expected


def hit_row(key, month, hit):
    source = hit["_source"]
    filers = sorted({int(cik) for cik in source.get("ciks", []) if str(cik).strip()})
    return (
        *key, month.isoformat(), hit["_id"], source.get("adsh", hit["_id"].split(":")[0]),
        source.get("file_date", ""), source.get("form", ""), ";".join(map(str, filers)),
        ";".join(str(item) for item in source.get("items") or []),
    )


def collect(reference, output, shard, shards, edgar, own=False, start=HIT_START, end=HIT_END,
            derive=False, label=""):
    coverage = read_csv(reference / "coverage.csv")
    groups = sorted(issuer_groups(coverage, derive_top_ten(coverage) if derive else None))
    output.mkdir(parents=True, exist_ok=True)
    hits, pulls = [], []
    stopped = None
    for key in groups:
        ticker, cik, term = key
        if shard_of(cik, shards) != shard:
            continue
        LOG.info("Shard %s: %s (%s)", shard, ticker, term)
        for month in months(start, end):
            if stopped:
                pulls.append((*key, month.isoformat(), "", 0, stopped))
                continue
            try:
                rows, total = fetch_hits(edgar, term, month, month_end(month), cik=cik if own else None)
            except HTTPError as error:
                status = f"http_{error.code}"
                if error.code in {403, 429}:
                    stopped = f"stopped_after_{status}"
                pulls.append((*key, month.isoformat(), "", 0, status))
                continue
            except (KeyError, OSError, ValueError) as error:
                pulls.append((*key, month.isoformat(), "", 0, f"error: {error}"[:200]))
                continue
            hits.extend(hit_row(key, month, hit) for hit in rows)
            status = "complete" if len(rows) == total else "incomplete"
            pulls.append((*key, month.isoformat(), total, len(rows), status))
    prefix = f"own_{label}_" if own else ""
    write_csv(output / f"{prefix}hits.csv", HIT_FIELDS, hits)
    write_csv(output / f"{prefix}pulls.csv", PULL_FIELDS, pulls)
    done = sum(row[-1] == "complete" for row in pulls)
    print(f"Shard {shard} {prefix or 'all'}: {done}/{len(pulls)} issuer-months complete, {len(hits)} hits")


# ---------------------------------------------------------------- filing volume

def quarters(start, end):
    seen = []
    for month in months(start, end):
        item = (month.year, (month.month - 1) // 3 + 1)
        if item not in seen:
            seen.append(item)
    return seen


def parse_master(text):
    counts = Counter()
    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) != 5 or parts[2] not in VOLUME_FORMS:
            continue
        try:
            filed = date.fromisoformat(parts[3])
        except ValueError:
            continue
        counts[filed.replace(day=1).isoformat()] += 1
    return dict(counts)


def filing_volume(client, start, end):
    volume = {}
    for year, quarter in quarters(start, end):
        url = MASTER_INDEX.format(year=year, quarter=quarter, suffix="gz")
        try:
            counts = client.get(url, decode=lambda response: parse_master(
                gzip.GzipFile(fileobj=io.BytesIO(response.read())).read().decode("latin-1")))
        except HTTPError as error:
            if error.code != 404:
                raise
            url = MASTER_INDEX.format(year=year, quarter=quarter, suffix="idx")
            counts = client.get(url, decode=lambda response: parse_master(response.read().decode("latin-1")))
        volume.update({date.fromisoformat(month): count for month, count in counts.items()})
    return {month: volume.get(month, 0) for month in months(start, end)}


# ---------------------------------------------------------------- earnings events

def issuer_events(reports, prices, benchmark, ticker, cik):
    sessions = sorted(benchmark)
    for filing, reported in sorted(reports.items()):
        row = {"ticker": ticker, "cik": cik, "filing_date": filing, "report_date": reported}
        if reported is None or reported > filing:
            yield {**row, "status": "no_usable_report_date"}
            continue
        entry_index = bisect_left(sessions, reported) - 1
        exit_index = bisect_right(sessions, reported)
        if entry_index < 0 or exit_index >= len(sessions):
            yield {**row, "status": "outside_price_history"}
            continue
        entry, exit_day = sessions[entry_index], sessions[exit_index]
        row.update(entry_date=entry, exit_date=exit_day)
        if entry not in prices or exit_day not in prices:
            yield {**row, "status": "missing_entry_or_exit_price"}
            continue
        stock = prices[exit_day] / prices[entry] - 1
        bench = benchmark[exit_day] / benchmark[entry] - 1
        yield {
            **row, "stock_return": stock, "benchmark_return": bench, "excess_return": stock - bench,
            "win": int(stock > 0 and stock - bench > 0), "status": "scored",
        }


def collect_events(groups, edgar, price_cache, benchmark, start, end):
    from backtest.sp500_scan import price_inputs

    events = []
    for ticker, cik in sorted({(ticker, cik) for ticker, cik, _ in groups}):
        try:
            reports = edgar.earnings_reports(cik, ticker, start, end, historical_ticker=True)
        except HTTPError:
            raise
        except (LookupError, OSError, ValueError, RuntimeError) as error:
            events.append({"ticker": ticker, "cik": cik, "status": f"earnings_unavailable: {error}"[:200]})
            continue
        try:
            _, prices, _ = price_inputs(ticker, start - timedelta(days=30), price_cache)
        except (LookupError, OSError, ValueError, RuntimeError) as error:
            LOG.warning("%s prices: %s", ticker, error)
            prices = {}
        events.extend(issuer_events(reports, prices, benchmark, ticker, cik))
    return events


def load_events(path):
    rows = []
    for row in read_csv(path):
        for field in ("filing_date", "report_date", "entry_date", "exit_date"):
            row[field] = date.fromisoformat(row[field]) if row.get(field) else None
        for field in ("stock_return", "benchmark_return", "excess_return"):
            row[field] = float(row[field]) if row.get(field) else None
        row["win"] = int(row["win"]) if row.get("win") else None
        rows.append(row)
    return rows


def pool(events, groups, entry_start, entry_end, exit_end, fallback=None):
    """No-signal baseline: every scored event whose entry month qualifies."""
    by_issuer = defaultdict(dict)
    for (ticker, cik, _), qualifying in groups.items():
        for month, flag in qualifying.items():
            by_issuer[ticker, cik][month] = by_issuer[ticker, cik].get(month, False) or flag
    chosen = {}
    for event in events:
        if event["status"] != "scored":
            continue
        if not (entry_start <= event["entry_date"] <= entry_end and event["exit_date"] <= exit_end):
            continue
        months_ok = by_issuer.get((event["ticker"], event["cik"]), {})
        anchor = event["entry_date"].replace(day=1)
        if anchor not in months_ok and fallback is not None and anchor > fallback:
            anchor = fallback
        if months_ok.get(anchor):
            chosen[event["cik"], event["filing_date"]] = event
    return sorted(chosen.values(), key=lambda row: (row["entry_date"], row["ticker"]))


# ---------------------------------------------------------------- signals

def detect_generic(available_months, measure, settings=SETTINGS):
    """Same streak logic as signals.trends.detect with a pluggable measure."""
    window, required = settings["rolling_months"], settings["persistence_months"]
    streak, sustained = 0, 0.0
    for month in sorted(available_months):
        current_months = [shift_month(month, -i) for i in range(window)]
        prior_months = [shift_month(item, -12) for item in current_months]
        if not all(item in available_months for item in current_months + prior_months):
            streak = 0
            continue
        current, prior, ratio = measure(current_months, prior_months)
        if (
            prior >= settings["min_prior_count"] and current >= settings["min_current_count"]
            and ratio is not None and ratio >= settings["min_yoy_ratio"]
        ):
            sustained = min(sustained, ratio) if streak else ratio
            streak += 1
            if streak == required:
                yield shift_month(month, 1), current, prior, sustained
        else:
            streak = 0


def sum_measure(counts):
    def measure(current_months, prior_months):
        current = sum(counts[month] for month in current_months)
        prior = sum(counts[month] for month in prior_months)
        return current, prior, current / prior if prior else None
    return measure


def filer_measure(filers):
    def measure(current_months, prior_months):
        current = len(set().union(*(filers[month] for month in current_months)))
        prior = len(set().union(*(filers[month] for month in prior_months)))
        return current, prior, current / prior if prior else None
    return measure


def normalized_measure(counts, volume):
    def measure(current_months, prior_months):
        current = sum(counts[month] for month in current_months)
        prior = sum(counts[month] for month in prior_months)
        current_volume = sum(volume[month] for month in current_months)
        prior_volume = sum(volume[month] for month in prior_months)
        if not prior or not current_volume or not prior_volume:
            return current, prior, None
        return current, prior, (current / current_volume) / (prior / prior_volume)
    return measure


def hit_measures(hits, pulls, volume):
    """Per (ticker, cik, term): complete months and the three test measures."""
    complete = defaultdict(set)
    for row in pulls:
        if row["status"] == "complete":
            complete[row["ticker"], row["cik"], row["term"]].add(date.fromisoformat(row["month"]))
    every = defaultdict(lambda: defaultdict(int))
    external = defaultdict(lambda: defaultdict(int))
    filers = defaultdict(lambda: defaultdict(set))
    for row in hits:
        key = row["ticker"], row["cik"], row["term"]
        month = date.fromisoformat(row["month"])
        owners = {int(item) for item in row["filer_ciks"].split(";") if item}
        every[key][month] += 1
        if int(row["cik"]) not in owners:
            external[key][month] += 1
            filers[key][month].update(owners)
    measures = {}
    for key, available in complete.items():
        counts = {month: every[key][month] for month in available}
        outside = {month: external[key][month] for month in available}
        distinct = {month: filers[key][month] for month in available}
        measures[key] = {
            "available": available,
            "All hits (recount)": sum_measure(counts),
            "Other companies' filings only": sum_measure(outside),
            "Distinct other filers": filer_measure(distinct),
            "Normalized by filing volume": normalized_measure(counts, volume),
        }
    return measures


GOVERNANCE_ITEMS = {"5.02", "5.03", "5.07", "9.01"}


def hit_items(row):
    return {item.strip() for item in (row.get("items") or "").split(";") if item.strip()}


def is_8k(row):
    return row["form"].startswith("8-K")


OWN_TESTS = {
    "Own filings, all forms": lambda row: True,
    "Own 8-K only": is_8k,
    "Own 10-K and 10-Q only": lambda row: row["form"].split("/")[0] in {"10-K", "10-Q"},
}
# Addendum 2: descriptive drop-one breakdown of the all-forms rule.
BREAKDOWN = {
    "Own minus 8-Ks": lambda row: not is_8k(row),
    "Own minus 10-Ks and 10-Qs": lambda row: row["form"].split("/")[0] not in {"10-K", "10-Q"},
    "Own minus Item 2.02 8-Ks": lambda row: not (is_8k(row) and "2.02" in hit_items(row)),
    "Own minus governance-only 8-Ks": lambda row: not (
        is_8k(row) and hit_items(row) and hit_items(row) <= GOVERNANCE_ITEMS),
}
OWN_VARIANTS = {**OWN_TESTS, **BREAKDOWN}


def load_pulls(directory, prefix=""):
    hits, pulls = [], []
    if directory is None or not directory.exists():
        return hits, pulls
    for folder in sorted(path for path in [directory, *directory.rglob("*")] if path.is_dir()):
        if (folder / f"{prefix}pulls.csv").exists():
            hits.extend(read_csv(folder / f"{prefix}hits.csv"))
            pulls.extend(read_csv(folder / f"{prefix}pulls.csv"))
    return hits, pulls


def own_measures(hits, pulls):
    complete = defaultdict(set)
    for row in pulls:
        if row["status"] == "complete":
            complete[row["ticker"], row["cik"], row["term"]].add(date.fromisoformat(row["month"]))
    counts = {name: defaultdict(lambda: defaultdict(int)) for name in OWN_VARIANTS}
    for row in hits:
        key = row["ticker"], row["cik"], row["term"]
        owners = {int(item) for item in row["filer_ciks"].split(";") if item}
        if int(row["cik"]) not in owners:
            continue
        month = date.fromisoformat(row["month"])
        for name, keep in OWN_VARIANTS.items():
            if keep(row):
                counts[name][key][month] += 1
    measures = {}
    for key, available in complete.items():
        measures[key] = {"available": available}
        for name in OWN_VARIANTS:
            measures[key][name] = sum_measure({month: counts[name][key][month] for month in available})
    return measures


def score_measures(groups, by_issuer, measures, names, signal_start, signal_end, keep):
    trades = defaultdict(list)
    for key, qualifying in sorted(groups.items()):
        if key not in measures:
            continue
        available = measures[key]["available"]
        for name in names:
            found = list(detect_generic(available, measures[key][name]))
            trades[name].extend(signal_trades(
                name, key, found, by_issuer.get(key[:2], []), qualifying, signal_start, signal_end))
    deduped = {name: dedupe(rows) for name, rows in trades.items()}
    scored = {name: [trade for trade in rows if keep(trade)] for name, rows in deduped.items()}
    return scored, deduped


def events_by_issuer(events):
    grouped = defaultdict(list)
    for event in events:
        if event.get("filing_date"):
            grouped[event["ticker"], event["cik"]].append(event)
    for rows in grouped.values():
        rows.sort(key=lambda row: row["filing_date"])
    return grouped


def signal_trades(test, key, signals, issuer_events_sorted, qualifying, signal_start, signal_end):
    ticker, cik, term = key
    filings = [event["filing_date"] for event in issuer_events_sorted]
    for available, current, prior, ratio in signals:
        if not (signal_start <= available <= signal_end) or not qualifying.get(available):
            continue
        row = {
            "test": test, "ticker": ticker, "cik": cik, "term": term, "signal_date": available,
            "current": current, "prior": prior, "sustained_ratio": round(ratio, 4),
        }
        index = bisect_right(filings, available)
        if index == len(filings) or (filings[index] - available).days > SETTINGS["max_days_to_earnings"]:
            yield {**row, "status": "no_item_2_02_in_window"}
            continue
        event = issuer_events_sorted[index]
        row.update({field: event.get(field) for field in (
            "filing_date", "report_date", "entry_date", "exit_date", "stock_return", "excess_return", "win",
        )})
        if event["status"] != "scored":
            yield {**row, "status": event["status"]}
        elif event["entry_date"] <= available:
            yield {**row, "status": "signal_unavailable_at_entry"}
        else:
            yield {**row, "status": "scored"}


def in_window(trade, entry_start, entry_end, exit_end):
    return (
        trade["status"] == "scored" and entry_start <= trade["entry_date"] <= entry_end
        and trade["exit_date"] <= exit_end
    )


def dedupe(trades):
    seen, kept = set(), []
    for trade in sorted(trades, key=lambda row: (row["signal_date"], row["ticker"])):
        if trade["status"] == "scored":
            identity = trade["cik"], trade["filing_date"]
            if identity in seen:
                trade = {**trade, "status": "duplicate_earnings_trade"}
            seen.add(identity)
        kept.append(trade)
    return kept


# ---------------------------------------------------------------- statistics

def permutation(observed, population, draws=DRAWS, seed=SEED):
    """Share of random same-size draws that match or beat observed wins and mean excess."""
    count = len(observed)
    if not count or count > len(population):
        return None, None
    wins = sum(row["win"] for row in observed)
    excess = mean(row["excess_return"] for row in observed)
    pool_wins = [row["win"] for row in population]
    pool_excess = [row["excess_return"] for row in population]
    rng = random.Random(seed)
    indices = range(len(population))
    hit_wins = hit_excess = 0
    for _ in range(draws):
        sample = rng.sample(indices, count)
        hit_wins += sum(pool_wins[i] for i in sample) >= wins
        hit_excess += mean(pool_excess[i] for i in sample) >= excess
    return (hit_wins + 1) / (draws + 1), (hit_excess + 1) / (draws + 1)


def summary(rows):
    if not rows:
        return {"n": 0, "wins": 0, "rate": None, "mean": None, "excess": None}
    return {
        "n": len(rows), "wins": sum(row["win"] for row in rows),
        "rate": sum(row["win"] for row in rows) / len(rows),
        "mean": mean(row["stock_return"] for row in rows),
        "excess": mean(row["excess_return"] for row in rows),
    }


def verdict(signal, baseline, p_wins):
    if signal["n"] < MIN_TRADES:
        return "Inconclusive (fewer than 20 trades)"
    if signal["rate"] - baseline["rate"] >= PASS_MARGIN and p_wins is not None and p_wins < PASS_P:
        return "Edge"
    return "No demonstrated edge"


def pct(value, points=False):
    if value is None:
        return "—"
    return f"{value * 100:+.2f} pp" if points else f"{value:+.2%}"


def table_row(label, rows, population):
    stats, base = summary(rows), summary(population)
    p_wins, p_excess = permutation(rows, population)
    rate = f"{stats['wins']}/{stats['n']} ({stats['rate']:.0%})" if stats["n"] else "0/0"
    return (
        f"| {label} | {rate} | {pct(stats['mean'])} | {pct(stats['excess'], True)} | "
        f"{'—' if p_wins is None else f'{p_wins:.3f}'} | {'—' if p_excess is None else f'{p_excess:.3f}'} | "
        f"{verdict(stats, base, p_wins)} |"
    )


STATS_HEAD = (
    "| Rule | Trades | Mean return | Median return | Mean vs RSP | Median vs RSP | Worst trade | "
    "Compounded (equal-weight windows) | Max drawdown |",
    "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
)


def trade_stats(label, rows):
    """Per-trade averages plus a compounded equity curve over connected trade windows."""
    if not rows:
        return f"| {label} | 0 | — | — | — | — | — | — | — |"
    windows, end = [], date.min
    for row in sorted(rows, key=lambda item: (item["entry_date"], item["exit_date"])):
        if row["entry_date"] >= end:
            windows.append([])
        windows[-1].append(row["stock_return"])
        end = max(end, row["exit_date"])
    equity = peak = 1.0
    drawdown = 0.0
    for window in windows:
        equity *= 1 + mean(window)
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    returns = [row["stock_return"] for row in rows]
    excess = [row["excess_return"] for row in rows]
    return (
        f"| {label} | {len(rows)} | {pct(mean(returns))} | {pct(median(returns))} | {pct(mean(excess), True)} | "
        f"{pct(median(excess), True)} | {pct(min(returns))} | {pct(equity - 1)} ({len(windows)} windows) | "
        f"{pct(drawdown)} |"
    )


def stats_section(title, entries):
    return [
        "", f"### Trade statistics: {title}", "",
        "Compounded return puts 100% in each connected window of overlapping trades, split equally, with no costs. "
        "Max drawdown is measured on that compounded curve at each window close.", "",
        *STATS_HEAD, *(trade_stats(label, rows) for label, rows in entries),
    ]


TABLE_HEAD = (
    "| Rule | Won and beat RSP | Mean return | Mean vs RSP | p (wins) | p (vs RSP) | Verdict |",
    "|---|---:|---:|---:|---:|---:|---|",
)


# ---------------------------------------------------------------- report

def as_trade_rows(trades):
    return [[trade.get(field, "") for field in TRADE_FIELDS] for trade in trades]


def in_sample(reference, hits_dir, events, volume, output):
    coverage = read_csv(reference / "coverage.csv")
    groups = issuer_groups(coverage)
    population = pool(events, groups, DISCOVERY_START, DISCOVERY_END, DISCOVERY_END)
    by_issuer = defaultdict(list)
    for event in events:
        if event.get("filing_date"):
            by_issuer[event["ticker"], event["cik"]].append(event)
    for rows in by_issuer.values():
        rows.sort(key=lambda row: row["filing_date"])

    reference_trades = [
        row for row in read_csv(reference / "trades.csv")
        if row["status"] == "scored" and row["sector"] == SECTOR
        and float(row["market_cap"] or 0) >= CAP_FLOOR and float(row["sustained_growth_ratio"] or 0) >= 1.5
        and DISCOVERY_START <= date.fromisoformat(row["entry_date"])
        and date.fromisoformat(row["exit_date"]) <= DISCOVERY_END
    ]
    archived = [
        {"win": int(row["win"]), "stock_return": float(row["stock_return"]),
         "excess_return": float(row["excess_return"]), "cik": row["cik"],
         "filing_date": date.fromisoformat(row["filing_date"]),
         "entry_date": date.fromisoformat(row["entry_date"]), "exit_date": date.fromisoformat(row["exit_date"])}
        for row in reference_trades
    ]
    signal_keys = {(row["cik"], row["filing_date"]) for row in archived}
    no_signal = [row for row in population if (row["cik"], row["filing_date"]) not in signal_keys]

    saved = defaultdict(dict)
    for row in read_csv(reference / "counts.csv"):
        saved[row["ticker"], row["cik"], row["term"]][date.fromisoformat(row["month"])] = int(row["count"])

    hits, pulls = [], []
    for directory in sorted(path for path in [hits_dir, *hits_dir.rglob("*")] if path.is_dir()):
        if (directory / "pulls.csv").exists():
            hits.extend(read_csv(directory / "hits.csv"))
            pulls.extend(read_csv(directory / "pulls.csv"))
    measures = hit_measures(hits, pulls, volume)

    tests = defaultdict(list)
    for key, qualifying in sorted(groups.items()):
        issuer = by_issuer.get(key[:2], [])
        counts = saved.get(key, {})
        rule = list(detect_generic(set(counts), sum_measure(counts)))
        tests["Original hit counts (rescored)"].extend(
            signal_trades("Original hit counts (rescored)", key, rule, issuer, qualifying, SIGNAL_START, SIGNAL_END))
        if key not in measures:
            continue
        available = measures[key]["available"]
        for name, measure in measures[key].items():
            if name == "available":
                continue
            found = list(detect_generic(available, measure))
            tests[name].extend(signal_trades(name, key, found, issuer, qualifying, SIGNAL_START, SIGNAL_END))
    scored = {}
    all_trades = []
    for name, trades in tests.items():
        trades = dedupe(trades)
        all_trades.extend(trades)
        scored[name] = [
            trade for trade in trades if in_window(trade, DISCOVERY_START, DISCOVERY_END, DISCOVERY_END)
        ]
    write_csv(output / "in_sample_trades.csv", TRADE_FIELDS, as_trade_rows(all_trades))
    write_csv(output / "in_sample_events.csv", EVENT_FIELDS,
              [[row.get(field, "") for field in EVENT_FIELDS] for row in population])

    # Pull coverage and reconciliation against the archived counts.
    pull_status = Counter(row["status"].split(":")[0] for row in pulls)
    matches = total = 0
    for row in pulls:
        if row["status"] != "complete":
            continue
        key = row["ticker"], row["cik"], row["term"]
        month = date.fromisoformat(row["month"])
        if month in saved.get(key, {}):
            total += 1
            matches += int(row["reported_total"]) == saved[key][month]
    measured = {key for key in measures}
    base = summary(population)
    lines = [
        "## In-sample tests (April 2024 to July 2026)", "",
        f"Qualifying issuers: {len(groups)}. Issuers with complete hit pulls for at least one month: {len(measured)}.",
        f"Hit pulls by status: {dict(sorted(pull_status.items()))}. "
        f"Monthly totals matching the archived counts: {matches}/{total}.",
        "",
        "### Test 1: no-signal baseline", "",
        f"Every Item 2.02 report from a qualifying issuer with a trade inside the window: **{base['n']} events, "
        f"{base['wins']} won and beat RSP ({(base['rate'] or 0):.0%})**, mean return {pct(base['mean'])}, "
        f"mean vs RSP {pct(base['excess'], True)}.",
        "",
        *TABLE_HEAD,
        table_row("Archived 43 signal trades", archived, population),
        table_row("No-signal events only (vs full pool)", no_signal, population),
        "",
        f"Archived signal trades found in the event pool: {sum(key in {(r['cik'], r['filing_date']) for r in population} for key in signal_keys)}/{len(signal_keys)}.",
        "",
        "### Tests 2 and 3: changing what the signal counts", "",
        "Each rule is compared with the same no-signal pool. p-values come from 20,000 random draws of the same size.",
        "",
        *TABLE_HEAD,
    ]
    for name in (
        "Original hit counts (rescored)", "All hits (recount)", "Other companies' filings only",
        "Distinct other filers", "Normalized by filing volume",
    ):
        lines.append(table_row(name, scored.get(name, []), population))
    own_hits, own_pulls = load_pulls(hits_dir, "own_in_sample_")
    own = own_measures(own_hits, own_pulls)
    own_scored, own_trades = score_measures(
        groups, by_issuer, own, list(OWN_VARIANTS), SIGNAL_START, SIGNAL_END,
        lambda trade: in_window(trade, DISCOVERY_START, DISCOVERY_END, DISCOVERY_END))
    for name, trades in own_trades.items():
        all_trades.extend(trades)
    write_csv(output / "in_sample_trades.csv", TRADE_FIELDS, as_trade_rows(all_trades))
    # Entity-filter pulls should reproduce the own hits inside the full pulls.
    full_own = defaultdict(int)
    for row in hits:
        if int(row["cik"]) in {int(item) for item in row["filer_ciks"].split(";") if item}:
            full_own[row["ticker"], row["cik"], row["term"], row["month"]] += 1
    entity = defaultdict(int)
    for row in own_hits:
        entity[row["ticker"], row["cik"], row["term"], row["month"]] += 1
    both = [
        (row["ticker"], row["cik"], row["term"], row["month"]) for row in own_pulls if row["status"] == "complete"
    ]
    full_complete = {
        (row["ticker"], row["cik"], row["term"], row["month"]) for row in pulls if row["status"] == "complete"
    }
    compared = [key for key in both if key in full_complete]
    agree = sum(full_own[key] == entity[key] for key in compared)
    lines += [
        "", "### Addendum: own filings by form (in-sample)", "",
        f"Own-filing pulls by status: {dict(sorted(Counter(r['status'].split(':')[0] for r in own_pulls).items()))}. "
        f"Entity-filter counts matching the own hits in the full pulls: {agree}/{len(compared)} issuer-months.",
        "",
        *TABLE_HEAD,
        *(table_row(name, own_scored.get(name, []), population) for name in OWN_VARIANTS),
    ]
    lines += stats_section("April 2024 to July 2026", [
        ("Archived 43 signal trades", archived),
        ("Own filings, all forms", own_scored.get("Own filings, all forms", [])),
        ("No-signal pool (every report)", population),
    ])
    lines += ["", "Unscored signals by status:", ""]
    for name, trades in tests.items():
        status = Counter(trade["status"] for trade in dedupe(trades))
        outside = sum(
            trade["status"] == "scored" and not in_window(trade, DISCOVERY_START, DISCOVERY_END, DISCOVERY_END)
            for trade in trades
        )
        lines.append(f"- {name}: {dict(sorted(status.items()))}; scored but outside the window: {outside}")
    return lines, {name: (summary(own_scored.get(name, [])), summary(population),
                          permutation(own_scored.get(name, []), population)[0]) for name in OWN_VARIANTS}, \
        own_scored.get("Own filings, all forms", [])


def out_of_sample(oos_dir, events, output, hits_dir=None):
    coverage = read_csv(oos_dir / "coverage.csv")
    top_ten = derive_top_ten(coverage)
    groups = issuer_groups(coverage, top_ten)
    population = pool(
        events, groups, OOS_ENTRY_START, OOS_EXIT_BEFORE - timedelta(days=1),
        OOS_EXIT_BEFORE - timedelta(days=1), fallback=date(2023, 12, 1),
    )
    trades, skipped = [], Counter()
    for row in read_csv(oos_dir / "trades.csv"):
        signal = date.fromisoformat(row["signal_date"])
        cik = int(row["cik"] or 0)
        if cik in top_ten.get(signal.year, set()):
            skipped["top_ten_excluded"] += 1
            continue
        if row["sector"] != SECTOR or float(row.get("market_cap") or 0) < CAP_FLOOR:
            skipped["not_it_or_below_10b"] += 1
            continue
        if row["status"] != "scored":
            skipped[row["status"]] += 1
            continue
        if date.fromisoformat(row["exit_date"]) >= OOS_EXIT_BEFORE:
            skipped["exit_in_discovery_window"] += 1
            continue
        trades.append({
            "ticker": row["ticker"], "signal_date": signal, "entry_date": date.fromisoformat(row["entry_date"]),
            "exit_date": date.fromisoformat(row["exit_date"]),
            "win": int(row["win"]), "stock_return": float(row["stock_return"]),
            "excess_return": float(row["excess_return"]),
        })
    write_csv(output / "oos_trades.csv", ("ticker", "signal_date", "entry_date", "stock_return", "excess_return", "win"),
              [[t["ticker"], t["signal_date"], t["entry_date"], t["stock_return"], t["excess_return"], t["win"]]
               for t in trades])
    write_csv(output / "oos_events.csv", EVENT_FIELDS,
              [[row.get(field, "") for field in EVENT_FIELDS] for row in population])
    write_csv(output / "oos_top_ten.csv", ("year", "cik"),
              [(year, cik) for year, ciks in sorted(top_ten.items()) for cik in sorted(ciks)])
    base = summary(population)
    by_year = defaultdict(list)
    for trade in trades:
        by_year[trade["signal_date"].year].append(trade)
    lines = [
        "## Test 4: out-of-sample run (signals January 2020 to December 2023)", "",
        "2018 and 2019 are skipped: VGT's public N-PORT portfolios begin in late 2019.",
        f"Qualifying issuers: {len(groups)}. Derived top-ten exclusions by year: "
        f"{ {year: len(ciks) for year, ciks in sorted(top_ten.items())} }.",
        f"No-signal pool: **{base['n']} events, {base['wins']} won and beat RSP "
        f"({(base['rate'] or 0):.0%})**, mean vs RSP {pct(base['excess'], True)}.",
        f"Signals not scored or not eligible: {dict(sorted(skipped.items()))}.",
        "",
        *TABLE_HEAD,
        table_row("Frozen VGT rule, 2020–2023 signals", trades, population),
    ]
    for year, rows in sorted(by_year.items()):
        lines.append(table_row(f"  Signals in {year}", rows, population))
    own_hits, own_pulls = load_pulls(hits_dir, "own_oos_")
    own = own_measures(own_hits, own_pulls)
    own_scored, own_trades = score_measures(
        groups, events_by_issuer(events), own, list(OWN_VARIANTS), OOS_SIGNAL_START, OOS_SIGNAL_END,
        lambda trade: in_window(trade, OOS_ENTRY_START, OOS_EXIT_BEFORE - timedelta(days=1),
                                OOS_EXIT_BEFORE - timedelta(days=1)))
    write_csv(output / "oos_own_trades.csv", TRADE_FIELDS,
              as_trade_rows([trade for rows in own_trades.values() for trade in rows]))
    lines += [
        "", "### Addendum: own filings by form (out-of-sample)", "",
        f"Own-filing pulls by status: {dict(sorted(Counter(r['status'].split(':')[0] for r in own_pulls).items()))}.",
        "",
        *TABLE_HEAD,
        *(table_row(name, own_scored.get(name, []), population) for name in OWN_VARIANTS),
    ]
    lines += stats_section("2020 to 2023 signals", [
        ("Frozen VGT rule", trades),
        ("Own filings, all forms", own_scored.get("Own filings, all forms", [])),
        ("No-signal pool (every report)", population),
    ])
    return lines, {name: (summary(own_scored.get(name, [])), base,
                          permutation(own_scored.get(name, []), population)[0]) for name in OWN_VARIANTS}, \
        own_scored.get("Own filings, all forms", [])


def report(args):
    from collectors.prices import adjusted_closes
    from collectors.sec import Edgar
    from backtest.sp500 import sec_client

    args.output.mkdir(parents=True, exist_ok=True)
    client = sec_client(args.cache / "edgar")
    edgar = Edgar(client)
    lines = ["# EDGAR robustness tests for the VGT baseline", "",
             "Rules were fixed before running: research/edgar-robustness-2026-12-14.md.", ""]
    benchmark = adjusted_closes("RSP", date(2019, 10, 1), date(2026, 12, 11), args.cache / "prices")

    coverage = read_csv(args.reference / "coverage.csv")
    groups = issuer_groups(coverage)
    events = collect_events(groups, edgar, args.cache / "prices", benchmark, date(2023, 10, 1), date(2026, 12, 11))
    write_csv(args.output / "events_in_sample_all.csv", EVENT_FIELDS,
              [[row.get(field, "") for field in EVENT_FIELDS] for row in events])
    events = load_events(args.output / "events_in_sample_all.csv")
    volume = filing_volume(client, VOLUME_START, HIT_END)
    write_csv(args.output / "filing_volume.csv", ("month", "filings"), sorted(volume.items()))
    sample_lines, sample_own, sample_trades = in_sample(args.reference, args.hits, events, volume, args.output)
    lines += sample_lines

    if args.oos:
        oos_coverage = read_csv(args.oos / "coverage.csv")
        oos_groups = issuer_groups(oos_coverage, derive_top_ten(oos_coverage))
        oos_events = collect_events(
            oos_groups, edgar, args.cache / "prices", benchmark, date(2019, 12, 1), date(2024, 6, 30))
        write_csv(args.output / "events_oos_all.csv", EVENT_FIELDS,
                  [[row.get(field, "") for field in EVENT_FIELDS] for row in oos_events])
        oos_lines, oos_own, oos_trades = out_of_sample(
            args.oos, load_events(args.output / "events_oos_all.csv"), args.output, args.hits)
        lines += [""] + oos_lines
        lines += ["", "## Own-filing variants: both windows (pre-registered addendum)", "",
                  "A variant counts only if it passes in both windows.", ""]
        for name in OWN_VARIANTS:
            if name in BREAKDOWN and name == next(iter(BREAKDOWN)):
                lines += ["", "Form breakdown (descriptive, addendum 2). Removing a group that carries the edge "
                          "should weaken the rule in both windows:", ""]
            calls = [verdict(*sample_own[name]), verdict(*oos_own[name])]
            final = "Passes both" if calls == ["Edge", "Edge"] else (
                "Overfit: in-sample only" if calls[0] == "Edge" else "Fails")
            sample_stats, oos_stats = sample_own[name][0], oos_own[name][0]
            rates = (f" Win rate {sample_stats['rate'] or 0:.0%} ({sample_stats['n']} trades) and "
                     f"{oos_stats['rate'] or 0:.0%} ({oos_stats['n']} trades).")
            lines.append(f"- {name}: 2024–26 {calls[0].lower()}, 2020–23 {calls[1].lower()}. **{final}.**{rates}")
        from backtest.loss_controls import loss_control_section

        lines += loss_control_section(edgar, args.cache / "prices", sample_trades, oos_trades, args.output)
    else:
        lines += ["", "## Test 4: out-of-sample run", "", "Not run: no out-of-sample scan was supplied."]
    text = "\n".join(lines) + "\n"
    (args.output / "report.md").write_text(text, encoding="utf-8")
    print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    pull = sub.add_parser("collect")
    pull.add_argument("--reference", type=Path, required=True)
    pull.add_argument("--output", type=Path, required=True)
    pull.add_argument("--shard", type=int, required=True)
    pull.add_argument("--shards", type=int, required=True)
    pull.add_argument("--cache", type=Path, default=Path(".cache/edgar-tests"))
    pull.add_argument("--oos", type=Path, help="vgt_oos results; also pull own filings for 2018-2023")
    build = sub.add_parser("report")
    build.add_argument("--reference", type=Path, required=True)
    build.add_argument("--hits", type=Path, required=True)
    build.add_argument("--oos", type=Path)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--cache", type=Path, default=Path(".cache/edgar-tests"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.command == "collect":
        from backtest.sp500 import sec_client
        from collectors.sec import Edgar

        edgar = Edgar(sec_client(args.cache / "edgar"))
        collect(args.reference, args.output, args.shard, args.shards, edgar)
        collect(args.reference, args.output, args.shard, args.shards, edgar, own=True, label="in_sample")
        if args.oos and (args.oos / "coverage.csv").exists():
            collect(args.oos, args.output, args.shard, args.shards, edgar, own=True,
                    start=OOS_HIT_START, end=OOS_HIT_END, derive=True, label="oos")
    else:
        report(args)


if __name__ == "__main__":
    main()
