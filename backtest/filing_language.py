"""Do big winners and big losers talk differently in their SEC filings?

``collect`` samples U.S. companies at random, reads their 10-K and 10-Q filings and their
earnings press releases (8-K Item 2.02, Exhibit 99), and records stock moves against SPY.
``analyze`` compares the language of the biggest winners and losers. Anything found in the
discovery years is then checked, unchanged, on the holdout years.

Three views keep look-ahead out of the predictive tests:

* ``report_before_reaction``: the last 10-K/10-Q filed before an earnings release, against the
  stock's reaction to that release.
* ``report_then_3_months``: a 10-K/10-Q against the stock's return over the next 63 sessions,
  starting the session after it was filed.
* ``release_on_reaction``: the earnings press release itself, against the reaction to it. This
  one is descriptive only: the text and the move arrive together.
"""

import argparse
import csv
import gzip
import json
import logging
import os
import random
import re
import sys
import time
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from signals.filing_text import PHRASE_GROUPS, cosine, features, html_to_text, term_counts, tokens
from utils.config import load_section

LOG = logging.getLogger(__name__)
TICKERS = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS = "https://data.sec.gov/submissions/"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data/"
FEATURES = ["words", "words_per_sentence", "complex_word_share", "number_share", *PHRASE_GROUPS, "net_tone"]
REPORT_FEATURES = [*FEATURES, "similarity_yoy"]
VIEWS = {
    "report_before_reaction": "Last 10-K/10-Q before the earnings release vs the reaction to that release",
    "report_then_3_months": "10-K/10-Q vs the next 3 months (63 sessions) after it was filed",
    "release_on_reaction": "Earnings press release vs the reaction to it (same day, descriptive only)",
}
EXHIBIT_99 = re.compile(r"(ex|exhibit)[-_ ]?99|dex99|ex99", re.IGNORECASE)


class Sec:
    """Plain EDGAR client with one rate limit across hosts (SEC asks for at most 10 per second)."""

    def __init__(self, user_agent: str, interval: float):
        self.headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip"}
        self.interval = interval
        self.next_request = 0.0
        self.requests = 0

    def get_bytes(self, url: str) -> bytes:
        for attempt in range(5):
            time.sleep(max(0.0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + self.interval
            self.requests += 1
            try:
                with urlopen(Request(url, headers=self.headers), timeout=60) as response:
                    body = response.read()
                    if response.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    return body
            except HTTPError as error:
                if error.code not in {403, 429, 500, 502, 503, 504} or attempt == 4:
                    raise
            except (URLError, TimeoutError, ConnectionError):
                if attempt == 4:
                    raise
            delay = 2 ** (attempt + 1)
            LOG.warning("Retrying %s in %ss", url, delay)
            time.sleep(delay)
        raise RuntimeError("unreachable")

    def get_json(self, url: str):
        return json.loads(self.get_bytes(url))

    def get_text(self, url: str) -> str:
        return self.get_bytes(url).decode("utf-8", errors="replace")


# ---------------------------------------------------------------- windows


def reaction_window(sessions: list[date], release: date):
    """Close before the release day to the close after it: covers premarket and after-close releases."""
    before = bisect_left(sessions, release)
    after = bisect_right(sessions, release)
    if before == 0 or after >= len(sessions):
        return None
    return sessions[before - 1], sessions[after]


def drift_window(sessions: list[date], filed: date, length: int):
    start = bisect_right(sessions, filed)
    if start + length >= len(sessions):
        return None
    return sessions[start], sessions[start + length]


def excess_return(closes, benchmark, entry, exit_):
    if not all(day in prices for day in (entry, exit_) for prices in (closes, benchmark)):
        return None
    stock = closes[exit_] / closes[entry] - 1
    market = benchmark[exit_] / benchmark[entry] - 1
    return stock, market, stock - market


def latest_report_before(reports: list[tuple[date, str]], release: date, lookback_days: int):
    """The last 10-K/10-Q filed strictly before the release date, if recent enough."""
    position = bisect_left(reports, (release, "")) - 1
    if position < 0:
        return None
    filed, accession = reports[position]
    return accession if (release - filed).days <= lookback_days else None


def prior_year_match(history: list[tuple[date, str, Counter]], filed: date, form: str):
    for earlier, earlier_form, counts in reversed(history):
        if earlier_form == form and 300 <= (filed - earlier).days <= 430:
            return counts
    return None


def pick_exhibit(names: list[str]):
    candidates = sorted(
        name for name in names
        if EXHIBIT_99.search(name) and name.lower().endswith((".htm", ".html", ".txt"))
    )
    preferred = [name for name in candidates if re.search(r"99[-_.]?0?1(?!\d)", name)]
    return (preferred or candidates or [None])[0]


# ---------------------------------------------------------------- collection


def filing_rows(sec: Sec, cik: int, start: date, end: date):
    submission = sec.get_json(f"{SUBMISSIONS}CIK{cik:010d}.json")
    tables = [submission["filings"]["recent"]]
    for archive in submission["filings"]["files"]:
        if archive["filingTo"] >= start.isoformat() and archive["filingFrom"] <= end.isoformat():
            tables.append(sec.get_json(f"{SUBMISSIONS}{archive['name']}"))
    keys = ("form", "items", "filingDate", "accessionNumber", "primaryDocument")
    rows = []
    for table in tables:
        for form, items, filed, accession, document in zip(*(table[key] for key in keys), strict=True):
            day = date.fromisoformat(filed)
            if start <= day <= end:
                rows.append((day, form, items, accession, document))
    return submission, sorted(set(rows))


def eligible(submission, rows, settings) -> bool:
    if submission.get("entityType") != "operating" or str(submission.get("sic")) in {"6770", ""}:
        return False
    annual_years = {day.year for day, form, *_ in rows if form == "10-K"}
    first, last = settings["docs_start"].year, settings["as_of"].year
    events = sum(1 for day, form, items, *_ in rows
                 if form == "8-K" and "2.02" in re.split(r"[,;\s]+", items) and day >= settings["events_start"])
    return first in annual_years and last in annual_years and events >= settings["min_events"]


def sample_universe(sec: Sec, settings, out: Path):
    listing = sec.get_json(TICKERS)
    fields = listing["fields"]
    first_ticker = {}
    for record in listing["data"]:
        row = dict(zip(fields, record))
        if row["exchange"] not in {"Nasdaq", "NYSE"} or not re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", row["ticker"]):
            continue
        first_ticker.setdefault(int(row["cik"]), (row["ticker"], row["name"], row["exchange"]))
    ciks = sorted(first_ticker)
    random.Random(settings["seed"]).shuffle(ciks)
    chosen, checked = [], 0
    for cik in ciks[: settings["max_candidates"]]:
        if len(chosen) >= settings["sample_size"]:
            break
        checked += 1
        try:
            submission, rows = filing_rows(sec, cik, settings["docs_start"], settings["as_of"])
        except (HTTPError, URLError, ValueError, KeyError) as error:
            LOG.warning("Skipping CIK %s: %s", cik, error)
            continue
        if eligible(submission, rows, settings):
            ticker, name, exchange = first_ticker[cik]
            chosen.append({"cik": cik, "ticker": ticker, "name": name, "exchange": exchange,
                           "sic": submission.get("sic", ""), "sic_description": submission.get("sicDescription", ""),
                           "rows": rows})
    with (out / "universe.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("cik", "ticker", "name", "exchange", "sic", "sic_description"))
        for company in chosen:
            writer.writerow([company[key] for key in ("cik", "ticker", "name", "exchange", "sic", "sic_description")])
    LOG.info("Universe: %s eligible of %s checked (seed %s)", len(chosen), checked, settings["seed"])
    return chosen, checked


def document_url(cik: int, accession: str, name: str) -> str:
    return f"{ARCHIVES}{cik}/{accession.replace('-', '')}/{name}"


def collect(settings, out: Path):
    from collectors.prices import adjusted_closes

    contact = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact):
        raise ValueError("Set SEC_CONTACT_EMAIL to a real contact email for live EDGAR requests")
    out.mkdir(parents=True, exist_ok=True)
    sec = Sec(f"Camillo Bot Research {contact}", settings["request_interval"])
    universe, checked = sample_universe(sec, settings, out)
    price_start = settings["docs_start"] - timedelta(days=10)
    price_end = settings["as_of"] + timedelta(days=150)
    cache = out.parent / "cache"
    benchmark = adjusted_closes("SPY", price_start, min(price_end, date.today()), cache / "prices")
    sessions = sorted(benchmark)

    doc_fields = ["accession", "kind", "cik", "ticker", "form", "filed", *REPORT_FEATURES,
                  "drift_entry", "drift_exit", "drift_return", "drift_spy", "drift_excess"]
    event_fields = ["cik", "ticker", "sic", "release", "entry", "exit", "return", "spy", "excess",
                    "report_accession", "release_accession"]
    raw_terms = out / "terms-raw.jsonl.gz"
    errors = []
    with (out / "documents.csv").open("w", newline="") as doc_file, \
            (out / "events.csv").open("w", newline="") as event_file, \
            gzip.open(raw_terms, "wt", encoding="utf-8") as term_file:
        documents = csv.DictWriter(doc_file, doc_fields)
        events = csv.DictWriter(event_file, event_fields)
        documents.writeheader()
        events.writeheader()
        for number, company in enumerate(universe, 1):
            cik, ticker = company["cik"], company["ticker"]
            LOG.info("[%s/%s] %s (%s requests so far)", number, len(universe), ticker, sec.requests)
            try:
                closes = adjusted_closes(ticker, price_start, min(price_end, date.today()), cache / "prices")
            except Exception as error:  # yfinance raises many types
                errors.append((ticker, "prices", str(error)[:200]))
                continue
            reports, history = [], []
            for filed, form, items, accession, document in company["rows"]:
                if form not in {"10-K", "10-Q"} or not document:
                    continue
                try:
                    text = html_to_text(sec.get_text(document_url(cik, accession, document)))
                except (HTTPError, URLError, TimeoutError, ConnectionError) as error:
                    errors.append((ticker, accession, str(error)[:200]))
                    continue
                words = tokens(text)
                if len(words) < 2_000:
                    errors.append((ticker, accession, f"only {len(words)} words"))
                    continue
                row = {"accession": accession, "kind": "report", "cik": cik, "ticker": ticker,
                       "form": form, "filed": filed, **features(text)}
                unigrams = Counter(word for word in words if len(word) > 2)
                earlier = prior_year_match(history, filed, form)
                row["similarity_yoy"] = cosine(unigrams, earlier) if earlier is not None else ""
                history.append((filed, form, unigrams))
                history = history[-8:]
                window = drift_window(sessions, filed, settings["drift_sessions"])
                if window and filed >= settings["events_start"] and filed <= settings["as_of"]:
                    moved = excess_return(closes, benchmark, *window)
                    if moved:
                        row.update(drift_entry=window[0], drift_exit=window[1], drift_return=moved[0],
                                   drift_spy=moved[1], drift_excess=moved[2])
                documents.writerow(row)
                term_file.write(json.dumps({"id": accession, "kind": "report", "cik": cik,
                                            "terms": term_counts(words)}) + "\n")
                reports.append((filed, accession))
            reports.sort()

            seen = set()
            for release, form, items, accession, _ in company["rows"]:
                if form != "8-K" or "2.02" not in re.split(r"[,;\s]+", items):
                    continue
                if release < settings["events_start"] or release in seen:
                    continue
                seen.add(release)
                window = reaction_window(sessions, release)
                moved = excess_return(closes, benchmark, *window) if window else None
                if not moved:
                    continue
                event = {"cik": cik, "ticker": ticker, "sic": company["sic"], "release": release,
                         "entry": window[0], "exit": window[1], "return": moved[0], "spy": moved[1],
                         "excess": moved[2],
                         "report_accession": latest_report_before(reports, release,
                                                                  settings["report_lookback_days"]) or "",
                         "release_accession": ""}
                try:
                    folder = sec.get_json(document_url(cik, accession, "index.json"))
                    exhibit = pick_exhibit([item["name"] for item in folder["directory"]["item"]])
                    if exhibit:
                        text = html_to_text(sec.get_text(document_url(cik, accession, exhibit)))
                        words = tokens(text)
                        if len(words) >= 150:
                            documents.writerow({"accession": accession, "kind": "release", "cik": cik,
                                                "ticker": ticker, "form": "8-K", "filed": release,
                                                **features(text)})
                            term_file.write(json.dumps({"id": accession, "kind": "release", "cik": cik,
                                                        "terms": term_counts(words)}) + "\n")
                            event["release_accession"] = accession
                except (HTTPError, URLError, TimeoutError, ConnectionError, KeyError, ValueError) as error:
                    errors.append((ticker, accession, str(error)[:200]))
                events.writerow(event)
            doc_file.flush()
            event_file.flush()

    with (out / "errors.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("ticker", "item", "error"))
        writer.writerows(errors)
    filter_terms(raw_terms, out / "terms.jsonl.gz", settings["min_term_companies"])
    raw_terms.unlink()
    (out / "collection.json").write_text(json.dumps({
        "seed": settings["seed"], "candidates_checked": checked, "companies": len(universe),
        "sec_requests": sec.requests, "errors": len(errors), "collected_on": date.today().isoformat(),
    }, indent=2))


def filter_terms(source: Path, target: Path, min_companies: int):
    """Keep only terms used by at least ``min_companies`` different companies (per document kind)."""
    def records():
        with gzip.open(source, "rt", encoding="utf-8") as file:
            for line in file:
                yield json.loads(line)

    frequency = Counter()
    for record in records():
        frequency.update((record["kind"], term) for term in record["terms"])
    candidates = {key for key, count in frequency.items() if count >= min_companies}
    del frequency
    companies = defaultdict(set)
    for record in records():
        for term in record["terms"]:
            key = (record["kind"], term)
            if key in candidates and len(companies[key]) < min_companies:
                companies[key].add(record["cik"])
    keep = {key for key, bucket in companies.items() if len(bucket) >= min_companies}
    del companies, candidates
    with gzip.open(source, "rt", encoding="utf-8") as file, gzip.open(target, "wt", encoding="utf-8") as output:
        for line in file:
            record = json.loads(line)
            record["terms"] = {term: count for term, count in record["terms"].items()
                               if (record["kind"], term) in keep}
            output.write(json.dumps(record) + "\n")


# ---------------------------------------------------------------- statistics


def ranks(values):
    import numpy as np

    values = np.asarray(values, dtype=float)
    order = values.argsort(kind="mergesort")
    ranked = np.empty(len(values))
    ranked[order] = np.arange(1, len(values) + 1)
    unique, inverse, counts = np.unique(values, return_inverse=True, return_counts=True)
    sums = np.bincount(inverse, weights=ranked)
    return (sums / counts)[inverse]


def spearman(x, y):
    import numpy as np

    if len(x) < 3:
        return None
    rx, ry = ranks(x), ranks(y)
    if rx.std() == 0 or ry.std() == 0:
        return None
    return float(np.corrcoef(rx, ry)[0, 1])


def mann_whitney_z(first, second):
    """Normal approximation; positive when ``first`` tends to be larger."""
    from math import sqrt

    n1, n2 = len(first), len(second)
    if not n1 or not n2:
        return None
    ranked = ranks(list(first) + list(second))
    u = ranked[:n1].sum() - n1 * (n1 + 1) / 2
    sd = sqrt(n1 * n2 * (n1 + n2 + 1) / 12)
    return float((u - n1 * n2 / 2) / sd) if sd else None


def quarterly_ic(rows, feature, outcome, min_per_quarter=20):
    """Average within-quarter rank correlation and its t-stat across quarters (Fama-MacBeth style)."""
    from statistics import mean, stdev
    from math import sqrt

    quarters = defaultdict(list)
    for row in rows:
        quarters[row["quarter"]].append((row[feature], row[outcome]))
    ics = []
    for pairs in quarters.values():
        if len(pairs) >= min_per_quarter:
            ic = spearman([p[0] for p in pairs], [p[1] for p in pairs])
            if ic is not None:
                ics.append(ic)
    if len(ics) < 3:
        return None, None, len(ics), None
    spread = stdev(ics)
    t = mean(ics) / (spread / sqrt(len(ics))) if spread else None
    same_sign = sum((ic > 0) == (mean(ics) > 0) for ic in ics) / len(ics)
    return mean(ics), t, len(ics), same_sign


def benjamini_hochberg(p_values):
    order = sorted(range(len(p_values)), key=lambda index: p_values[index])
    adjusted = [1.0] * len(p_values)
    running = 1.0
    for position in range(len(order) - 1, -1, -1):
        index = order[position]
        running = min(running, p_values[index] * len(p_values) / (position + 1))
        adjusted[index] = running
    return adjusted


def two_sided_p(z):
    from math import erfc, sqrt

    return erfc(abs(z) / sqrt(2)) if z is not None else 1.0


# ---------------------------------------------------------------- analysis


def quarter_of(day: date) -> str:
    return f"{day.year}Q{(day.month - 1) // 3 + 1}"


def load_view_rows(out: Path, settings):
    documents = {}
    with (out / "documents.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            documents[row["accession"]] = row
    with (out / "events.csv").open(newline="") as file:
        events = list(csv.DictReader(file))

    def numeric(source, names):
        values = {}
        for name in names:
            if source.get(name, "") == "":
                return None
            values[name] = float(source[name])
        return values

    views = {name: [] for name in VIEWS}
    for event in events:
        day = date.fromisoformat(event["release"])
        base = {"date": day, "quarter": quarter_of(day), "outcome": float(event["excess"]),
                "ticker": event["ticker"], "cik": event["cik"]}
        if event["report_accession"] in documents:
            values = numeric(documents[event["report_accession"]], FEATURES)
            if values:
                similarity = documents[event["report_accession"]]["similarity_yoy"]
                values["similarity_yoy"] = float(similarity) if similarity else None
                views["report_before_reaction"].append({**base, **values, "doc": event["report_accession"]})
        if event["release_accession"] in documents:
            values = numeric(documents[event["release_accession"]], FEATURES)
            if values:
                views["release_on_reaction"].append({**base, **values, "doc": event["release_accession"]})
    for document in documents.values():
        if document["kind"] != "report" or not document["drift_excess"]:
            continue
        day = date.fromisoformat(document["filed"])
        values = numeric(document, FEATURES)
        if values:
            values["similarity_yoy"] = float(document["similarity_yoy"]) if document["similarity_yoy"] else None
            views["report_then_3_months"].append({
                "date": day, "quarter": quarter_of(day), "outcome": float(document["drift_excess"]),
                "ticker": document["ticker"], "cik": document["cik"], "doc": document["accession"], **values})
    for name in views:
        for row in views[name]:
            row["period"] = "holdout" if row["date"] <= settings["holdout_end"] else "discovery"
    return views


def split_extremes(rows, share):
    """Big winners and big losers: the top and bottom ``share`` of outcomes within each quarter."""
    by_quarter = defaultdict(list)
    for row in rows:
        by_quarter[row["quarter"]].append(row)
    winners, losers = [], []
    for members in by_quarter.values():
        members = sorted(members, key=lambda row: row["outcome"])
        cut = max(1, round(len(members) * share))
        if len(members) >= 10:
            losers.extend(members[:cut])
            winners.extend(members[-cut:])
    return winners, losers


def feature_table(rows, features_list, share):
    from statistics import median

    results = []
    winners, losers = split_extremes(rows, share)
    for feature in features_list:
        usable = [row for row in rows if row.get(feature) is not None]
        w = [row[feature] for row in winners if row.get(feature) is not None]
        l = [row[feature] for row in losers if row.get(feature) is not None]
        ic, t, quarters, same_sign = quarterly_ic(usable, feature, "outcome")
        z = mann_whitney_z(w, l)
        results.append({
            "feature": feature, "n": len(usable), "winners": len(w), "losers": len(l),
            "winner_median": median(w) if w else None, "loser_median": median(l) if l else None,
            "mw_z": z, "mw_p": two_sided_p(z), "ic": ic, "ic_t": t, "quarters": quarters,
            "ic_same_sign_share": same_sign,
        })
    adjusted = benjamini_hochberg([result["mw_p"] for result in results])
    for result, q in zip(results, adjusted):
        result["mw_q"] = q
    return results


def load_term_sets(out: Path, kind: str, wanted: set[str]):
    import numpy as np

    vocabulary, documents = {}, {}
    with gzip.open(out / "terms.jsonl.gz", "rt", encoding="utf-8") as file:
        for line in file:
            record = json.loads(line)
            if record["kind"] != kind or record["id"] not in wanted:
                continue
            ids = [vocabulary.setdefault(term, len(vocabulary)) for term in record["terms"]]
            documents[record["id"]] = np.asarray(sorted(ids), dtype=np.int32)
    return vocabulary, documents


def discover_terms(train_rows, term_sets, vocabulary, share, per_side, min_companies):
    """Two-proportion z-test on document presence, big winners vs big losers."""
    import numpy as np
    from math import sqrt

    winners, losers = split_extremes([row for row in train_rows if row["doc"] in term_sets], share)
    size = len(vocabulary)

    def presence(group):
        counts = np.zeros(size)
        companies = defaultdict(set)
        for row in group:
            ids = term_sets[row["doc"]]
            counts[ids] += 1
            for term_id in ids:
                companies[int(term_id)].add(row["cik"])
        return counts, companies

    win_counts, win_companies = presence(winners)
    lose_counts, lose_companies = presence(losers)
    nw, nl = max(len(winners), 1), max(len(losers), 1)
    pw, pl = win_counts / nw, lose_counts / nl
    pooled = (win_counts + lose_counts) / (nw + nl)
    se = np.sqrt(pooled * (1 - pooled) * (1 / nw + 1 / nl))
    z = np.divide(pw - pl, se, out=np.zeros(size), where=se > 0)
    names = {index: term for term, index in vocabulary.items()}

    def top(direction, companies):
        order = np.argsort(-direction * z)
        picked = []
        for index in order:
            if direction * z[index] <= 0 or len(picked) >= per_side:
                break
            if len(companies.get(int(index), ())) >= min_companies:
                picked.append({"term": names[int(index)], "z": float(z[index]),
                               "winner_share": float(pw[index]), "loser_share": float(pl[index])})
        return picked

    return top(1, win_companies), top(-1, lose_companies), len(winners), len(losers)


def score_documents(rows, term_sets, vocabulary, winner_terms, loser_terms):
    import numpy as np

    up = np.asarray([vocabulary[item["term"]] for item in winner_terms if item["term"] in vocabulary], dtype=np.int32)
    down = np.asarray([vocabulary[item["term"]] for item in loser_terms if item["term"] in vocabulary], dtype=np.int32)
    scored = []
    for row in rows:
        ids = term_sets.get(row["doc"])
        if ids is None:
            continue
        score = (np.isin(up, ids).mean() if len(up) else 0) - (np.isin(down, ids).mean() if len(down) else 0)
        scored.append({**row, "word_score": float(score)})
    return scored


def word_study(out, rows, kind, settings):
    term_sets_vocab = load_term_sets(out, kind, {row["doc"] for row in rows})
    vocabulary, term_sets = term_sets_vocab
    results = {}
    for train, test in (("discovery", "holdout"), ("holdout", "discovery")):
        train_rows = [row for row in rows if row["period"] == train]
        test_rows = [row for row in rows if row["period"] == test]
        winner_terms, loser_terms, nw, nl = discover_terms(
            train_rows, term_sets, vocabulary, settings["extreme_share"], settings["words_per_side"],
            settings["min_extreme_companies"])
        in_sample = score_documents(train_rows, term_sets, vocabulary, winner_terms, loser_terms)
        out_sample = score_documents(test_rows, term_sets, vocabulary, winner_terms, loser_terms)
        results[train] = {
            "winner_terms": winner_terms, "loser_terms": loser_terms, "winners": nw, "losers": nl,
            "train": feature_table(in_sample, ["word_score"], settings["extreme_share"])[0],
            "test": feature_table(out_sample, ["word_score"], settings["extreme_share"])[0],
            "test_spread": decile_spread(out_sample, "word_score"),
        }
    return results


def decile_spread(rows, feature):
    """Mean outcome of the top-scoring tenth minus the bottom tenth, ranked within each quarter."""
    from statistics import mean

    by_quarter = defaultdict(list)
    for row in rows:
        by_quarter[row["quarter"]].append(row)
    high, low = [], []
    for members in by_quarter.values():
        if len(members) < 20:
            continue
        members = sorted(members, key=lambda row: row[feature])
        cut = max(1, len(members) // 10)
        low.extend(row["outcome"] for row in members[:cut])
        high.extend(row["outcome"] for row in members[-cut:])
    if not high:
        return None
    return {"top": mean(high), "bottom": mean(low), "spread": mean(high) - mean(low), "n": len(high)}


def fmt(value, spec=".2f"):
    if value is None or value == "":
        return "–"
    return format(value, spec)


def verdict(discovery, holdout):
    if discovery["ic_t"] is None or holdout["ic_t"] is None:
        return "not enough data"
    same = (discovery["ic"] > 0) == (holdout["ic"] > 0)
    if abs(discovery["ic_t"]) >= 3 and same and abs(holdout["ic_t"]) >= 2:
        return "**holds in both**"
    if abs(discovery["ic_t"]) >= 2 and same and abs(holdout["ic_t"]) >= 2:
        return "same direction in both, weak in 2024–26"
    if abs(discovery["ic_t"]) >= 2 and same and abs(holdout["ic_t"]) >= 1:
        return "same direction, weaker in holdout"
    if abs(discovery["ic_t"]) >= 2:
        return "found in 2024–26, fails holdout"
    if abs(holdout["ic_t"]) >= 2:
        return "only in 2020–23"
    return "no difference"


def analyze(out: Path, settings):
    views = load_view_rows(out, settings)
    share = settings["extreme_share"]
    lines = ["# Filing language of big winners vs big losers", ""]
    meta_path = out / "collection.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        lines.append(f"Random sample of {meta['companies']} U.S. companies (seed {meta['seed']}, "
                     f"{meta['candidates_checked']} candidates checked), collected {meta['collected_on']}. "
                     f"{meta['errors']} documents or tickers failed (see errors.csv).")
        lines.append("")
    lines += [
        f"Big winners and big losers are the top and bottom {share:.0%} of moves against SPY within each "
        "calendar quarter. Discovery is 2024–2026; the 2020–2023 holdout was not used to pick anything. "
        "**IC** is the average within-quarter rank correlation between the language measure and the move, "
        "and **t** is its t-stat across quarters. **Winners/Losers** are medians. Phrase rates are hits "
        "per 10,000 words.",
        "",
        "A result counts only if it shows up in 2024–26 (|t| ≥ 3, strict because about 50 measures are "
        "tested and 2024–26 has few quarters) and again, in the same direction, in 2020–23 (|t| ≥ 2).",
        "",
    ]
    rows_out, word_out = [], []
    for view, description in VIEWS.items():
        rows = views[view]
        names = REPORT_FEATURES if view != "release_on_reaction" else FEATURES
        lines += [f"## {description}", ""]
        if not rows:
            lines += ["No data.", ""]
            continue
        tables = {period: feature_table([row for row in rows if row["period"] == period], names, share)
                  for period in ("discovery", "holdout")}
        counts = Counter(row["period"] for row in rows)
        lines.append(f"{counts['discovery']} observations in 2024–26 and {counts['holdout']} in 2020–23 "
                     f"from {len({row['cik'] for row in rows})} companies.")
        lines.append("")
        lines.append("| Measure | Winners 24–26 | Losers 24–26 | IC 24–26 | t | IC 20–23 | t | Verdict |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for discovery, holdout in zip(tables["discovery"], tables["holdout"]):
            lines.append(
                f"| {discovery['feature']} | {fmt(discovery['winner_median'], '.3g')} | "
                f"{fmt(discovery['loser_median'], '.3g')} | {fmt(discovery['ic'], '+.3f')} | "
                f"{fmt(discovery['ic_t'], '+.1f')} | {fmt(holdout['ic'], '+.3f')} | {fmt(holdout['ic_t'], '+.1f')} | "
                f"{verdict(discovery, holdout)} |")
            for period, result in (("discovery", discovery), ("holdout", holdout)):
                rows_out.append({"view": view, "period": period, **result})
        lines.append("")
        kind = "release" if view == "release_on_reaction" else "report"
        words = word_study(out, rows, kind, settings)
        for train, result in words.items():
            test = "2020–23" if train == "discovery" else "2024–26"
            label = "2024–26" if train == "discovery" else "2020–23"
            lines.append(f"**Words picked in {label}, tested on {test}.** "
                         f"In-sample IC {fmt(result['train']['ic'], '+.3f')} (t {fmt(result['train']['ic_t'], '+.1f')}); "
                         f"out-of-sample IC {fmt(result['test']['ic'], '+.3f')} "
                         f"(t {fmt(result['test']['ic_t'], '+.1f')}).")
            spread = result["test_spread"]
            if spread:
                lines.append(f"Out of sample, the top tenth by word score moved {spread['top']:+.2%} vs SPY "
                             f"and the bottom tenth {spread['bottom']:+.2%} (spread {spread['spread']:+.2%}, "
                             f"{spread['n']} per side).")
            lines.append("")
            lines.append("Winner words: " + ", ".join(f"`{item['term']}`" for item in result["winner_terms"][:15]))
            lines.append("")
            lines.append("Loser words: " + ", ".join(f"`{item['term']}`" for item in result["loser_terms"][:15]))
            lines.append("")
            for side in ("winner_terms", "loser_terms"):
                for item in result[side]:
                    word_out.append({"view": view, "picked_in": train, "side": side.split("_")[0], **item})
    lines += [
        "## Caveats",
        "",
        "- The sample comes from companies still listed today, so firms that were delisted or went bankrupt are "
        "missing. That mostly thins out the biggest losers.",
        "- Reactions use the close before the 8-K date to the close after it, so they include one extra day of "
        "ordinary noise. Filing dates stand in for announcement dates.",
        "- Phrase counts are simple pattern matches on the whole filing, including the notes to the financial "
        "statements. They are not the Loughran-McDonald dictionaries.",
        "- Industry is not controlled. Word lists can pick up sector words (for example biotech terms) when one "
        "sector happened to have a good or bad year.",
        "",
    ]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    write_rows(out / "feature_results.csv", rows_out)
    write_rows(out / "word_results.csv", word_out)
    return "\n".join(lines)


def write_rows(path: Path, rows):
    if not rows:
        return
    with path.open("w", newline="") as file:
        fields = list(dict.fromkeys(key for row in rows for key in row))
        writer = csv.DictWriter(file, fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("collect", "analyze", "all"))
    parser.add_argument("--out", type=Path, default=Path("data/backtest/filing_language"))
    parser.add_argument("--config", type=Path, default=Path("config"))
    parser.add_argument("--sample-size", type=int)
    args = parser.parse_args()
    settings = load_section(args.config / "settings.yaml", "filing_language")
    if args.sample_size:
        settings["sample_size"] = args.sample_size
    if args.command in {"collect", "all"}:
        collect(settings, args.out)
    if args.command in {"analyze", "all"}:
        print(analyze(args.out, settings))


if __name__ == "__main__":
    sys.exit(main())
