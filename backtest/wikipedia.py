"""Wikipedia pageviews as a stand-in for Google Trends before consumer earnings.

The plan, universe and rules are fixed in research/wikipedia-pageviews-plan-2026-12-14.md.

    python -m backtest.wikipedia collect --out data/backtest/wikipedia   # needs network + SEC_CONTACT_EMAIL
    python -m backtest.wikipedia score data/backtest/wikipedia            # offline, from saved CSVs
"""

import argparse
import csv
import os
import random
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from math import comb
from pathlib import Path
from statistics import mean, median
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
EVENT_START = date(2022, 1, 1)
EVENT_END = date(2026, 12, 11)
VIEWS_START = date(2020, 11, 1)
SEED = 20261214
PERMUTATIONS = 10_000
MIN_SIGNALS = 20

# Ticker -> list of articles; each article is a list of seed titles, first existing wins.
UNIVERSE = {
    "CROX": [["Crocs"]],
    "DECK": [["Hoka (company)", "Hoka One One"], ["UGG (brand)", "Ugg (brand)"]],
    "ELF": [["E.l.f. Cosmetics", "E.l.f. Beauty"]],
    "CELH": [["Celsius Holdings"]],
    "DUOL": [["Duolingo"]],
    "HIMS": [["Hims & Hers Health"]],
    "RBLX": [["Roblox"]],
    "CAVA": [["Cava (restaurant)", "Cava Group", "Cava (restaurant chain)"]],
    "WING": [["Wingstop"]],
    "BROS": [["Dutch Bros", "Dutch Bros. Coffee", "Dutch Bros Coffee"]],
    "LULU": [["Lululemon", "Lululemon Athletica"]],
    "ANF": [["Abercrombie & Fitch"]],
    "CMG": [["Chipotle Mexican Grill"]],
    "SHAK": [["Shake Shack"]],
    "PTON": [["Peloton Interactive"]],
}

EVENT_FIELDS = ("ticker", "filing", "report_date", "accepted", "accession", "timing", "entry", "exit",
                "exit5", "stock_ret", "spy_ret", "stock_ret5", "spy_ret5", "status")
FEATURE_FIELDS = ("mean7", "mean28", "median7", "median28", "ratio", "median_ratio",
                  "yoy_mean28", "yoy_prior28", "yoy_ratio")


# ---------------------------------------------------------------- pure logic

def reaction_timing(filing: date, report_date: str, accepted: str, strict=True):
    """Return "same", "next", or None when the release time cannot be read from the 8-K."""
    if strict and report_date != filing.isoformat():
        return None
    stamp = datetime.fromisoformat(accepted.replace("Z", "+00:00")).astimezone(EASTERN)
    if stamp.date() != filing:
        return None
    if stamp.time() < time(9, 30):
        return "same"
    if stamp.time() >= time(16):
        return "next"
    return None


def window_features(views: dict, last_day: date):
    """Features from the 35 days ending last_day, plus the year-over-year 28-day comparison."""
    def series(end, days):
        return [views.get(end - timedelta(days=offset), 0) for offset in range(days - 1, -1, -1)]

    recent, base = series(last_day, 7), series(last_day - timedelta(days=7), 28)
    last28 = series(last_day, 28)
    prior_year = series(last_day - timedelta(days=365), 28)
    features = {
        "mean7": mean(recent), "mean28": mean(base),
        "median7": median(recent), "median28": median(base),
        "yoy_mean28": mean(last28), "yoy_prior28": mean(prior_year),
    }
    features["ratio"] = features["mean7"] / features["mean28"] if features["mean28"] > 0 else None
    features["median_ratio"] = features["median7"] / features["median28"] if features["median28"] > 0 else None
    features["yoy_ratio"] = (features["yoy_mean28"] / features["yoy_prior28"]
                             if features["yoy_prior28"] > 0 else None)
    return features


def binomial_tail(wins: int, n: int) -> float:
    """One-sided P(X >= wins) for X ~ Binomial(n, 0.5)."""
    return sum(comb(n, k) for k in range(wins, n + 1)) / 2**n if n else 1.0


def permutation_p(signal: list, other: list, rounds=PERMUTATIONS, seed=SEED) -> float:
    """One-sided p-value that signal events have a higher mean than the rest."""
    if not signal or not other:
        return 1.0
    pooled, k = signal + other, len(signal)
    observed = mean(signal) - mean(other)
    rng = random.Random(seed)
    hits = 0
    for _ in range(rounds):
        rng.shuffle(pooled)
        if mean(pooled[:k]) - mean(pooled[k:]) >= observed - 1e-12:
            hits += 1
    return (hits + 1) / (rounds + 1)


def ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for position in range(i, j + 1):
            result[order[position]] = (i + j) / 2 + 1
        i = j + 1
    return result


def spearman(x, y):
    if len(x) < 3:
        return None
    rx, ry = ranks(x), ranks(y)
    mx, my = mean(rx), mean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    var = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return cov / var if var else None


RULES = {
    "primary: 7d mean >= 2x prior 28d": ("ratio", 2.0, ""),
    "variant 1: 7d mean >= 1.5x": ("ratio", 1.5, ""),
    "variant 2: 7d mean >= 3x": ("ratio", 3.0, ""),
    "variant 3: 7d median >= 2x 28d median": ("median_ratio", 2.0, ""),
    "variant 4: 28d mean >= 1.5x same 28d last year": ("yoy_ratio", 1.5, ""),
    "variant 5: primary signal, hold 5 more sessions": ("ratio", 2.0, "5"),
}


def as_float(value):
    return None if value in ("", None) else float(value)


def evaluate_rule(rows, feature, threshold, horizon, statuses=("ok",)):
    signal, other, skipped, tickers = [], [], 0, set()
    for row in rows:
        value = as_float(row.get(feature))
        stock, spy = as_float(row[f"stock_ret{horizon}"]), as_float(row[f"spy_ret{horizon}"])
        if row["status"] not in statuses or value is None or stock is None or spy is None:
            skipped += 1
            continue
        excess = stock - spy
        if value >= threshold:
            signal.append(excess)
            tickers.add(row["ticker"])
        else:
            other.append(excess)
    return signal, other, skipped, tickers


def summary(values):
    if not values:
        return "–", "–", "–"
    wins = sum(v > 0 for v in values)
    return f"{wins}/{len(values)} ({wins / len(values):.0%})", f"{mean(values):+.2%}", f"{median(values):+.2%}"


def score(directory: Path):
    with (directory / "events.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    lines = ["# Wikipedia pageviews earnings backtest: results", ""]
    statuses = defaultdict(int)
    for row in rows:
        statuses[row["status"]] += 1
    lines.append(f"Events found: {len(rows)} Item 2.02 8-Ks from {len({r['ticker'] for r in rows})} companies, "
                 f"{EVENT_START} to {EVENT_END}. Status counts: "
                 + ", ".join(f"{k} {v}" for k, v in sorted(statuses.items())) + ".")
    lines += ["", "Excess return = stock minus SPY, entry close to exit close. Win = beat SPY.", "",
              "| Rule | Scored | Signals | Companies | Signal wins | Signal mean | Signal median "
              "| Non-signal wins | Non-signal mean | All-event wins | All-event mean | Binomial p | Permutation p |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, (feature, threshold, horizon) in RULES.items():
        signal, other, skipped, tickers = evaluate_rule(rows, feature, threshold, horizon)
        sw, smean, smed = summary(signal)
        ow, omean, _ = summary(other)
        aw, amean, _ = summary(signal + other)
        wins = sum(v > 0 for v in signal)
        flag = " (inconclusive, under 20 signals)" if len(signal) < MIN_SIGNALS else ""
        lines.append(f"| {name}{flag} | {len(signal) + len(other)} | {len(signal)} | {len(tickers)} | {sw} | {smean} "
                     f"| {smed} | {ow} | {omean} | {aw} | {amean} | {binomial_tail(wins, len(signal)):.3f} "
                     f"| {permutation_p(signal, other):.3f} |")
    relaxed = ("ok", "report_date_mismatch")
    lines += ["", "Exploratory (added after the first run): the pre-registered timing check skips 8-Ks whose report "
                  "date differs from the filing date, which removed every Wingstop event. This table also keeps "
                  "those events when the acceptance time is clearly premarket or after hours.", "",
              "| Rule | Scored | Signals | Signal wins | Signal mean | Non-signal mean | Permutation p |",
              "|---|---|---|---|---|---|---|"]
    for name, (feature, threshold, horizon) in RULES.items():
        signal, other, _, _ = evaluate_rule(rows, feature, threshold, horizon, relaxed)
        sw, smean, _ = summary(signal)
        lines.append(f"| {name} | {len(signal) + len(other)} | {len(signal)} | {sw} | {smean} "
                     f"| {summary(other)[1]} | {permutation_p(signal, other):.3f} |")
    scored = [r for r in rows if r["status"] == "ok" and as_float(r["ratio"]) is not None]
    ratio = [as_float(r["ratio"]) for r in scored]
    excess = [as_float(r["stock_ret"]) - as_float(r["spy_ret"]) for r in scored]
    rho = spearman(ratio, excess)
    rho_abs = spearman(ratio, [abs(v) for v in excess])
    fmt = lambda v: "–" if v is None else f"{v:+.3f}"  # noqa: E731
    lines += ["", f"Across {len(scored)} scored events: Spearman(7d/28d ratio, excess return) = {fmt(rho)}; "
                  f"Spearman(ratio, absolute excess return) = {fmt(rho_abs)}.", "",
              "## Primary-rule signals", "",
              "| Ticker | Filing | Entry | Exit | 7d mean | 28d mean | Ratio | Stock | SPY | Excess |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in scored:
        if as_float(r["ratio"]) >= 2.0:
            stock, spy = as_float(r["stock_ret"]), as_float(r["spy_ret"])
            lines.append(f"| {r['ticker']} | {r['filing']} | {r['entry']} | {r['exit']} | {float(r['mean7']):,.0f} "
                         f"| {float(r['mean28']):,.0f} | {float(r['ratio']):.2f} | {stock:+.2%} | {spy:+.2%} "
                         f"| {stock - spy:+.2%} |")
    lines += ["", "## Per-company primary rule", "",
              "| Ticker | Scored | Signals | All-event wins | All-event mean | Max ratio |", "|---|---|---|---|---|---|"]
    for ticker in UNIVERSE:
        own = [r for r in scored if r["ticker"] == ticker]
        values = [as_float(r["stock_ret"]) - as_float(r["spy_ret"]) for r in own]
        aw, amean, _ = summary(values)
        top = max((as_float(r["ratio"]) for r in own), default=None)
        lines.append(f"| {ticker} | {len(own)} | {sum(as_float(r['ratio']) >= 2 for r in own)} | {aw} | {amean} "
                     f"| {'–' if top is None else f'{top:.2f}'} |")
    report = "\n".join(lines) + "\n"
    (directory / "report.md").write_text(report, encoding="utf-8")
    print(report)
    return report


# ---------------------------------------------------------------- collection

def _client(cache, agent):
    from utils.http import JsonClient
    # Wikimedia throttles unidentified clients hard; stay at about one request per second.
    return JsonClient(cache, agent, interval=1.0)


def patient_get(client, url, rounds=6):
    """JsonClient already retries four times; keep waiting out Wikimedia 429s beyond that."""
    import time as clock
    for attempt in range(rounds):
        try:
            return client.get(url)
        except HTTPError as error:
            if error.code != 429 or attempt == rounds - 1:
                raise
            clock.sleep(90)


def resolve_article(wiki, seeds):
    for seed in seeds:
        params = {"action": "query", "format": "json", "formatversion": 2, "redirects": 1, "titles": seed,
                  "prop": "redirects", "rdnamespace": 0, "rdlimit": "max"}
        page, redirects = None, []
        while True:
            payload = patient_get(wiki, "https://en.wikipedia.org/w/api.php?" + urlencode(params))
            pages = payload["query"]["pages"]
            if pages[0].get("missing") or pages[0].get("invalid"):
                break
            page = pages[0]["title"]
            redirects += [item["title"] for item in pages[0].get("redirects", [])]
            if "continue" not in payload:
                break
            params.update(payload["continue"])
        if page:
            return seed, page, sorted(set(redirects))
    raise ValueError(f"No Wikipedia article exists for any of {seeds}")


def daily_views(views_client, title, start, end):
    url = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/"
           f"{quote(title.replace(' ', '_'), safe='')}/daily/{start:%Y%m%d}00/{end:%Y%m%d}00")
    try:
        items = patient_get(views_client, url)["items"]
    except HTTPError as error:
        if error.code == 404:  # no recorded views for this title in the range
            return {}
        raise
    return {datetime.strptime(item["timestamp"][:8], "%Y%m%d").date(): item["views"] for item in items}


def collect(out: Path, cache: Path, today: date):
    from collectors.prices import adjusted_closes
    from collectors.sec import SUBMISSIONS

    out.mkdir(parents=True, exist_ok=True)
    contact = os.environ.get("WIKIMEDIA_CONTACT", "").strip()
    agent = ("PageviewsEarningsBacktest/0.2 (one-off research backtest, ~1 request/s"
             + (f"; {contact}" if contact else "") + ") Python-urllib")
    wiki = _client(cache / "wikipedia", agent)
    views_client = _client(cache / "pageviews", agent)
    edgar = _client(cache / "sec", f"Camillo Bot Research {os.environ['SEC_CONTACT_EMAIL']}")
    views_end = today - timedelta(days=1)

    article_rows, views_by_ticker = [], {}
    for ticker, articles in UNIVERSE.items():
        total = defaultdict(int)
        for seeds in articles:
            seed, page, redirects = resolve_article(wiki, seeds)
            titles = [page, *redirects]
            print(f"{ticker}: {page} + {len(redirects)} redirects", flush=True)
            article_rows.append((ticker, seed, page, len(redirects), "|".join(redirects)))
            for title in titles:
                for day, count in daily_views(views_client, title, VIEWS_START, views_end).items():
                    total[day] += count
        views_by_ticker[ticker] = dict(total)
    with (out / "articles.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("ticker", "seed", "resolved_title", "redirect_count", "redirects"))
        writer.writerows(article_rows)
    with (out / "pageviews.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("ticker", "date", "views"))
        for ticker, views in views_by_ticker.items():
            writer.writerows((ticker, day, views[day]) for day in sorted(views))

    tickers = {row["ticker"]: row["cik_str"] for row in edgar.get(
        "https://www.sec.gov/files/company_tickers.json", max_age=86400).values()}
    benchmark = adjusted_closes("SPY", EVENT_START - timedelta(days=14), today, cache / "prices")
    sessions = sorted(benchmark)
    rows = []
    for ticker in UNIVERSE:
        closes = adjusted_closes(ticker, sessions[0], today, cache / "prices")
        filings = edgar.get(f"{SUBMISSIONS}CIK{int(tickers[ticker]):010d}.json", max_age=86400)["filings"]
        tables = [filings["recent"]]
        for archive in filings["files"]:
            if archive["filingTo"] >= EVENT_START.isoformat() and archive["filingFrom"] <= EVENT_END.isoformat():
                tables.append(edgar.get(f"{SUBMISSIONS}{archive['name']}"))
        keys = ("form", "items", "filingDate", "reportDate", "acceptanceDateTime", "accessionNumber")
        seen = set()
        filings_list = sorted({row for table in tables for row in zip(*(table[key] for key in keys), strict=True)})
        for form, items, filed, report_date, accepted, accession in filings_list:
            if form != "8-K" or "2.02" not in re.split(r"[,;\s]+", items) or accession in seen:
                continue
            seen.add(accession)
            filing = date.fromisoformat(filed)
            if not EVENT_START <= filing <= EVENT_END:
                continue
            rows.append(build_event(ticker, filing, report_date, accepted, accession,
                                    sessions, benchmark, closes, views_by_ticker[ticker]))
    with (out / "events.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=EVENT_FIELDS + FEATURE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def build_event(ticker, filing, report_date, accepted, accession, sessions, benchmark, closes, views):
    row = dict.fromkeys(EVENT_FIELDS + FEATURE_FIELDS, "")
    row.update(ticker=ticker, filing=filing, report_date=report_date, accepted=accepted, accession=accession)
    timing = reaction_timing(filing, report_date, accepted)
    mismatch = timing is None and reaction_timing(filing, report_date, accepted, strict=False) is not None
    if mismatch:  # exploratory: acceptance time is clear, only the 8-K report date differs
        timing = reaction_timing(filing, report_date, accepted, strict=False)
    row["timing"] = timing or "ambiguous"
    before = bisect_left(sessions, filing)
    if not before:
        row["status"] = "no_prior_session"
        return row
    entry = sessions[before - 1]
    row["entry"] = entry
    row.update({k: "" if v is None else (f"{v:.6g}" if isinstance(v, float) else v)
                for k, v in window_features(views, entry - timedelta(days=1)).items()})
    if timing is None:
        row["status"] = "ambiguous_timing"
        return row
    index = bisect_left(sessions, filing) if timing == "same" else bisect_right(sessions, filing)
    if timing == "same" and (index == len(sessions) or sessions[index] != filing):
        row["status"] = "release_not_a_session"
        return row
    if index >= len(sessions):
        row["status"] = "exit_after_data"
        return row
    exit_day = sessions[index]
    row["exit"] = exit_day
    if entry not in closes or exit_day not in closes:
        row["status"] = "missing_price"
        return row
    row["stock_ret"] = f"{closes[exit_day] / closes[entry] - 1:.6f}"
    row["spy_ret"] = f"{benchmark[exit_day] / benchmark[entry] - 1:.6f}"
    if index + 5 < len(sessions) and sessions[index + 5] in closes:
        exit5 = sessions[index + 5]
        row["exit5"] = exit5
        row["stock_ret5"] = f"{closes[exit5] / closes[entry] - 1:.6f}"
        row["spy_ret5"] = f"{benchmark[exit5] / benchmark[entry] - 1:.6f}"
    row["status"] = "report_date_mismatch" if mismatch else "ok"  # a rule whose baseline is zero skips the event in evaluate_rule
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("collect")
    live.add_argument("--out", type=Path, default=Path("data/backtest/wikipedia"))
    live.add_argument("--cache", type=Path, default=Path("data/cache"))
    live.add_argument("--today", type=date.fromisoformat, default=date.today())
    replay = commands.add_parser("score")
    replay.add_argument("directory", type=Path, nargs="?", default=Path("data/backtest/wikipedia"))
    args = parser.parse_args()
    if args.command == "collect":
        collect(args.out, args.cache, args.today)
        score(args.out)
    else:
        score(args.directory)


if __name__ == "__main__":
    main()
