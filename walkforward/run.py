"""Automated walk-forward tests: the Wikipedia + Google Trends rule, and the EDGAR own-filings rule.

Protocol: research/walk-forward-plan-2026-12-14.md. Settings: config/walkforward.yaml.

    python -m walkforward.run --ledger ledger            # one scheduled pass (needs network)
    python -m walkforward.run --ledger ledger --report   # rebuild report.md offline

Each pass: register upcoming consumer earnings from the Nasdaq calendar, log the Google Trends
"Trending now" RSS feed, decide events whose entry close is due, and score events whose
reaction close has passed. Once a day it also runs the EDGAR walk-forward (walkforward/edgar.py).
State lives in the ledger folder (the walkforward-data branch).
"""

import argparse
import csv
import json
import logging
import os
import subprocess
import sys
import traceback
from bisect import bisect_left, bisect_right
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

import yaml

from backtest.wikipedia import binomial_tail, permutation_p, reaction_timing
from walkforward import rules

EASTERN = ZoneInfo("America/New_York")
CONFIG = Path(__file__).resolve().parent.parent / "config" / "walkforward.yaml"
PREVIEW_RATIO = 1.4  # heads-up issue before the entry day; the decision still uses wiki_min_yoy
LOG = logging.getLogger("walkforward")

FIELDS = (
    "id", "ticker", "company", "cohort", "earnings_date", "nasdaq_time", "market_cap", "sic",
    "registered_at", "entry", "articles", "terms", "product_source",
    "preview_ratio", "wiki_current", "wiki_prior", "wiki_ratio", "wiki_checked_at",
    "trends_file", "trends_committed_at", "trends_current", "trends_prior", "trends_ratio", "trends_last_week",
    "decision", "decided_at", "issue",
    "filing", "accepted", "timing", "exit", "stock_ret", "spy_ret", "excess", "status", "note",
)
OPEN = {"registered"}
DECIDED = {"trade", "no_trade_trends", "no_trade_wiki", "trends_missing"}


def load_config(path=CONFIG):
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["holidays"] = {date.fromisoformat(str(d)) for d in config["holidays"]}
    hh, mm = config["timing"]["decision_deadline_et"].split(":")
    config["deadline"] = time(int(hh), int(mm))
    return config


class Ledger:
    def __init__(self, root: Path):
        self.root = root
        self.path = root / "events.csv"
        self.rows: dict[str, dict] = {}
        if self.path.exists():
            with self.path.open(newline="", encoding="utf-8") as file:
                for row in csv.DictReader(file):
                    self.rows[row["id"]] = {k: row.get(k, "") for k in FIELDS}

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        ordered = sorted(self.rows.values(), key=lambda r: (r["earnings_date"], r["ticker"]))
        with self.path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(ordered)

    def write_json(self, folder, name, payload):
        target = self.root / folder / f"{name}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")

    def commit_time(self, path: Path) -> datetime | None:
        """Time the file was committed to the ledger branch, or None if it is not committed."""
        try:
            out = subprocess.run(["git", "-C", str(self.root), "log", "-1", "--format=%cI", "--",
                                  str(path.relative_to(self.root))],
                                 capture_output=True, text=True, check=True).stdout.strip()
        except (subprocess.CalledProcessError, FileNotFoundError):
            return None
        return datetime.fromisoformat(out) if out else None


def fmt(value, digits=4):
    if value is None:
        return ""
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def deadline_of(entry: date, config) -> datetime:
    return datetime.combine(entry, config["deadline"], tzinfo=EASTERN)


# ---------------------------------------------------------------- 1. register


def register(ledger, sources, config, now):
    today = now.astimezone(EASTERN).date()
    universe, holidays = config["universe"], config["holidays"]
    core = config["core"]
    known = {(r["ticker"], r["earnings_date"]) for r in ledger.rows.values()}
    days = [today + timedelta(days=k) for k in range(config["timing"]["calendar_lookahead_days"] + 1)]
    days = [d for d in days if d.weekday() < 5]
    failed, listed, registered = [], 0, 0
    for day in days:
        try:
            listing = sources.earnings_calendar(day)
        except (OSError, ValueError) as error:  # timeouts, network errors, a refused key: retried next run
            LOG.warning("Nasdaq calendar for %s unavailable: %s", day, error)
            failed.append(day)
            if len(failed) >= 2 and len(failed) == days.index(day) + 1:
                break  # the first days all failed: the service is down, try again next run
            continue
        listed += len(listing)
        for item in listing:
            ticker = (item.get("symbol") or "").strip().upper()
            if not ticker or (ticker, day.isoformat()) in known:
                continue
            row = screen(item, ticker, day, sources, universe, core)
            if row is None:
                continue
            known.add((ticker, day.isoformat()))
            moved_from = [r for r in ledger.rows.values()
                          if r["ticker"] == ticker and r["status"] in OPEN and r["earnings_date"] != day.isoformat()
                          and abs((date.fromisoformat(r["earnings_date"]) - day).days) <= 45]
            for old in moved_from:
                old.update(status="date_moved", note=f"Nasdaq now lists {day}")
            entry = rules.previous_session(day, holidays)
            lead = rules.sessions_between(today, entry, holidays)
            row.update(id=f"{ticker}_{day}", earnings_date=day.isoformat(), entry=entry.isoformat(),
                       registered_at=now.isoformat(), status="registered")
            if lead < config["timing"]["registration_lead_sessions"]:
                row.update(status="late_registration", note=f"registered {lead} sessions before entry")
            ledger.rows[row["id"]] = row
            registered += 1
    LOG.info("calendar: %d listings read for %d of %d days, %d new events registered",
             listed, len(days) - len(failed), len(days), registered)
    if failed:
        LOG.warning("Nasdaq calendar unavailable for %s", ", ".join(map(str, failed)))
    # Look up products for new events, and retry earlier lookups that failed (for example a timeout),
    # as long as the event is still far enough from its entry close.
    for row in ledger.rows.values():
        if row["status"] not in OPEN or row["articles"]:
            continue
        entry = date.fromisoformat(row["entry"])
        if rules.sessions_between(today, entry, holidays) < config["timing"]["registration_lead_sessions"]:
            row.update(status="no_articles", note=row["note"] or "products not resolved before the entry")
            continue
        try:
            attach_products(row, row["ticker"], sources, config, ledger, today)
        except Exception as error:  # keep going; the next run retries
            row["note"] = f"product lookup failed, will retry: {error}"[:300]
        LOG.info("registered %s (%s) %s: %s", row["id"], row["cohort"], row["status"], row["product_source"] or row["note"])
    marker = ledger.root / "calendar_last_ok.txt"
    if len(failed) < len(days) and not (failed and failed[0] == days[0] and len(failed) >= 2):
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(now.isoformat() + "\n", encoding="utf-8")
    elif failed:
        stamps = [r["registered_at"] for r in ledger.rows.values() if r["registered_at"]]
        if marker.exists():
            stamps.append(marker.read_text().strip())
        last_ok = max((datetime.fromisoformat(t) for t in stamps), default=None)
        # A short outage is harmless: events are registered up to 14 days ahead. Fail the run only
        # when the calendar has been unreachable for 3 days, so it gets noticed.
        if last_ok is None or now - last_ok > timedelta(days=3):
            raise RuntimeError("Nasdaq earnings calendar unreachable for 3 days; new events are not being registered")
        print(f"::warning title=Nasdaq calendar unreachable::Skipped this run; last read {last_ok:%Y-%m-%d %H:%M} UTC")


def screen(item, ticker, day, sources, universe, core):
    """Return a new ledger row if the company is in the test universe, else None."""
    cik = sources.cik(ticker)
    if cik is None:
        return None
    is_core = ticker in core
    cap = rules.parse_market_cap(item.get("marketCap"))
    in_band = lambda value: value is not None and universe["min_market_cap"] <= value <= universe["max_market_cap"]  # noqa: E731
    listed_cap = cap is not None
    if not is_core and listed_cap and not in_band(cap):
        return None
    submission = sources.submissions(cik)
    sic = submission.get("sic", "")
    if not is_core and not rules.is_consumer(sic, universe["consumer_sic"]):
        return None
    if not listed_cap:  # Alpha Vantage rows carry no market cap: look it up only for consumer names
        cap = sources.market_cap(ticker)
        LOG.info("%s: consumer SIC %s, market cap %s", ticker, sic, "unknown" if cap is None else f"${cap / 1e9:.1f}B")
        if not is_core and not in_band(cap):
            return None
    forms = set(submission["filings"]["recent"]["form"][:200])
    if not is_core and not ({"10-Q", "10-K"} & forms and "8-K" in forms):
        return None  # 20-F/6-K filers: release times cannot be read the same way
    row = dict.fromkeys(FIELDS, "")
    row.update(ticker=ticker, company=item.get("name", ""), cohort="core" if is_core else "auto",
               nasdaq_time=item.get("time", ""), market_cap=fmt(cap, 0), sic=str(sic))
    return row


def attach_products(row, ticker, sources, config, ledger, today):
    settings = config["products"]
    row["note"] = ""
    if ticker in config["core"]:
        spec = config["core"][ticker]
        articles = []
        for seeds in spec["articles"]:
            _, page, redirects = sources.resolve(seeds)
            articles.append({"title": page, "redirects": redirects})
        row.update(articles=json.dumps(articles), terms="|".join(spec["terms"]), product_source="core list")
        return
    cik = sources.cik(ticker)
    candidates = sources.product_candidates(cik, ticker, settings["max_candidates"])
    start, end = today - timedelta(days=settings["ranking_days"]), today - timedelta(days=1)
    ranking = {title: sources.total_views(title, start, end) for _, title in candidates}
    chosen = rules.choose_articles(ranking, settings["max_articles"], settings["min_share_of_top"])
    ledger.write_json("inputs", f"{row['id']}_products",
                      {"candidates": candidates, "views_ranking": ranking, "window": [start, end], "chosen": chosen})
    if not chosen:
        row.update(status="no_articles", note="no English Wikipedia article for the company or its brands")
        return
    articles = []
    for title in chosen:
        _, page, redirects = sources.resolve([title])
        articles.append({"title": page, "redirects": redirects})
    relation = dict((title, rel) for rel, title in candidates)
    row.update(articles=json.dumps(articles),
               terms="|".join(dict.fromkeys(rules.trends_term(t) for t in chosen)),
               product_source="wikidata: " + ", ".join(f"{t} ({relation.get(t, '?')})" for t in chosen))


# ---------------------------------------------------------------- 2. Trending now RSS (exploratory)


def log_rss(ledger, sources, now):
    items = rules.parse_rss(sources.trending_rss())
    month = ledger.root / "rss" / f"{now:%Y-%m}.csv"
    month.parent.mkdir(parents=True, exist_ok=True)
    new = not month.exists()
    with month.open("a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        if new:
            writer.writerow(("fetched_at", "title", "approx_traffic", "pub_date", "news"))
        for item in items:
            writer.writerow((now.isoformat(), item["title"], item["approx_traffic"], item["pub_date"], item["news"]))
    matches = ledger.root / "rss" / "matches.csv"
    new = not matches.exists()
    with matches.open("a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        if new:
            writer.writerow(("fetched_at", "event", "term", "trending_title", "approx_traffic"))
        for row in ledger.rows.values():
            if row["status"] not in OPEN or not row["terms"]:
                continue
            for item in items:
                for term in rules.rss_matches(item, row["terms"].split("|")):
                    writer.writerow((now.isoformat(), row["id"], term, item["title"], item["approx_traffic"]))
    LOG.info("logged %d trending searches", len(items))


# ---------------------------------------------------------------- 3. decide


def event_views(row, sources, last_day):
    titles = [name for article in json.loads(row["articles"]) for name in [article["title"], *article["redirects"]]]
    return sources.views(titles, last_day - timedelta(days=365 + 40), last_day)


def decide(ledger, sources, issues, config, now):
    rule = config["rule"]
    today = now.astimezone(EASTERN).date()
    for row in ledger.rows.values():
        if row["status"] not in OPEN or not row["articles"]:
            continue
        entry = date.fromisoformat(row["entry"])
        deadline = deadline_of(entry, config)
        last_day = entry - timedelta(days=1)

        if today < entry:  # heads-up before the entry day, with the data available so far
            if not row["issue"] and today >= rules.previous_session(entry, config["holidays"]):
                views = event_views(row, sources, today - timedelta(days=1))
                _, _, ratio = rules.wiki_yoy(views, today - timedelta(days=1))
                row["preview_ratio"] = fmt(ratio)
                if ratio is not None and ratio >= PREVIEW_RATIO:
                    open_issue(row, ledger, issues, config, ratio, preview=True)
            continue

        if not row["wiki_ratio"]:
            views = event_views(row, sources, last_day)
            if last_day not in views and today <= entry + timedelta(days=3):
                LOG.info("%s: pageviews for %s not published yet", row["id"], last_day)
                continue
            current, prior, ratio = rules.wiki_yoy(views, last_day)
            ledger.write_json("inputs", f"{row['id']}_pageviews", {str(k): v for k, v in sorted(views.items())})
            row.update(wiki_current=fmt(current, 1), wiki_prior=fmt(prior, 1), wiki_ratio=fmt(ratio) or "none",
                       wiki_checked_at=now.isoformat())
        ratio = float(row["wiki_ratio"]) if row["wiki_ratio"] not in ("", "none") else None

        if ratio is None or ratio < rule["wiki_min_yoy"]:
            finish(row, issues, now, "no_trade_wiki",
                   f"Final Wikipedia ratio {row['wiki_ratio']}× is below {rule['wiki_min_yoy']}×. No Trends file needed.")
            continue
        if not row["issue"]:
            open_issue(row, ledger, issues, config, ratio, preview=False)

        trends = read_trends(row, ledger, config, deadline)
        if trends is None:
            if now >= deadline:
                finish(row, issues, now, "trends_missing", "No usable Trends file was committed before the deadline.")
            continue
        current, prior, t_ratio, last_week, path, committed = trends
        row.update(trends_file=str(path.relative_to(ledger.root)), trends_committed_at=committed.isoformat(),
                   trends_current=fmt(current, 2), trends_prior=fmt(prior, 2), trends_ratio=fmt(t_ratio) or "none",
                   trends_last_week=last_week.isoformat())
        if t_ratio is not None and t_ratio >= rule["trends_min_yoy"]:
            finish(row, issues, now, "trade", f"Trends {t_ratio:.2f}× confirms. Hypothetical long from the "
                                              f"{entry} close through the first reaction close.")
        else:
            finish(row, issues, now, "no_trade_trends", f"Trends ratio {row['trends_ratio']}× is below "
                                                        f"{rule['trends_min_yoy']}×. No trade.")


def read_trends(row, ledger, config, deadline):
    folder = ledger.root / "trends" / row["id"]
    if not folder.is_dir():
        return None
    _, range_end = rules.trends_range(date.fromisoformat(row["entry"]), config["rule"]["trends_range_days"])
    usable = []
    for path in sorted(folder.glob("*.csv")):
        committed = ledger.commit_time(path)
        if committed is None or committed > deadline:
            continue
        try:
            series = rules.parse_trends_csv(path.read_text(encoding="utf-8-sig"))
            current, prior, ratio, last_week = rules.trends_yoy(series, range_end)
        except ValueError as error:
            row["note"] = f"{path.name}: {error}"[:300]
            continue
        usable.append((committed, current, prior, ratio, last_week, path))
    if not usable:
        return None
    committed, current, prior, ratio, last_week, path = max(usable)
    return current, prior, ratio, last_week, path, committed


def open_issue(row, ledger, issues, config, ratio, preview):
    entry = date.fromisoformat(row["entry"])
    start, end = rules.trends_range(entry, config["rule"]["trends_range_days"])
    terms = row["terms"].split("|")
    folder = ledger.root / "trends" / row["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "README.md").write_text(
        f"Upload the Google Trends CSV for {row['id']} here.\n\n{rules.trends_url(terms, start, end)}\n",
        encoding="utf-8")
    repo = issues.repo or "OWNER/REPO"
    deadline = deadline_of(entry, config)
    lead = ("Heads-up: pageviews are already " if preview else "Wikipedia fired: pageviews are ")
    body = (
        f"**{row['company']} ({row['ticker']})** reports {row['earnings_date']} ({row['nasdaq_time'] or 'time not given'}). "
        f"{lead}**{ratio:.2f}×** the same 28 days last year (rule: {config['rule']['wiki_min_yoy']}×).\n\n"
        f"The Trends file must be committed before **{deadline:%a %b %d, %I:%M %p} ET**.\n\n"
        f"1. Open [this Google Trends chart]({rules.trends_url(terms, start, end)}) "
        f"(United States, Web Search, {start} to {end}, terms: {', '.join(terms)}). Don't change the terms or dates.\n"
        f"2. Download the CSV from *Interest over time*.\n"
        f"3. [Upload it here](https://github.com/{repo}/upload/walkforward-data/trends/{row['id']}) "
        f"and commit directly to `walkforward-data`. Any file name works.\n\n"
        f"Articles measured: {', '.join(a['title'] for a in json.loads(row['articles']))} ({row['product_source']}). "
        f"Terms were frozen when the event was registered on {row['registered_at'][:10]}."
    )
    if preview:
        body += "\n\nThe final Wikipedia check runs on the entry day. If it ends below the rule, this issue closes."
    row["issue"] = issues.open(f"Trends file needed: {row['ticker']} earnings {row['earnings_date']}", body) or "dry-run"


def finish(row, issues, now, decision, message):
    row.update(decision=decision, decided_at=now.isoformat(), status="decided")
    if row["issue"] and row["issue"] != "dry-run":
        issues.comment(row["issue"], f"Decision: **{decision}**. {message}", close=True)


# ---------------------------------------------------------------- 4. score


def score(ledger, sources, config, now):
    today = now.astimezone(EASTERN).date()
    pending = [r for r in ledger.rows.values()
               if r["status"] == "decided" and date.fromisoformat(r["earnings_date"]) + timedelta(days=2) <= today]
    if not pending:
        return
    first = min(date.fromisoformat(r["entry"]) for r in pending) - timedelta(days=10)
    spy = sources.closes("SPY", first, today)
    sessions = sorted(spy)
    for row in pending:
        scheduled = date.fromisoformat(row["earnings_date"])
        filings = sources.earnings_8k(sources.cik(row["ticker"]), scheduled)
        if not filings:
            if today > scheduled + timedelta(days=10):
                row.update(status="no_8k", note="no Item 2.02 8-K within 3 days of the scheduled date")
            continue
        filing, report_date, accepted, accession = filings[0]
        timing = reaction_timing(filing, report_date, accepted, strict=False)
        row.update(filing=filing.isoformat(), accepted=accepted, timing=timing or "ambiguous")
        if timing is None:
            row.update(status="ambiguous_timing")
            continue
        before = bisect_left(sessions, filing)
        actual_entry = sessions[before - 1]
        index = before if timing == "same" else bisect_right(sessions, filing)
        if index >= len(sessions):
            continue  # reaction close not in the data yet
        exit_day = sessions[index]
        closes = sources.closes(row["ticker"], first, today)
        planned = date.fromisoformat(row["entry"])
        if planned not in closes or exit_day not in closes:
            row.update(status="missing_price")
            continue
        stock = closes[exit_day] / closes[planned] - 1
        bench = spy[exit_day] / spy[planned] - 1
        row.update(exit=exit_day.isoformat(), stock_ret=f"{stock:.6f}", spy_ret=f"{bench:.6f}",
                   excess=f"{stock - bench:.6f}",
                   status="scored" if actual_entry == planned else "date_changed")
        if actual_entry != planned:
            row["note"] = f"8-K filed {filing}; the entry should have been {actual_entry}"


# ---------------------------------------------------------------- 5. report


def stats(values):
    if not values:
        return "0", "–", "–", "–"
    wins = sum(v > 0 for v in values)
    return str(len(values)), f"{wins} ({wins / len(values):.0%})", f"{mean(values):+.2%}", f"{median(values):+.2%}"


def report(ledger, config, now):
    rows = list(ledger.rows.values())
    scored = [r for r in rows if r["status"] == "scored"]
    rule = config["rule"]
    lines = [
        "# Walk-forward test: Wikipedia + Google Trends year over year",
        "",
        f"Updated {now:%Y-%m-%d %H:%M} UTC. Protocol: `research/walk-forward-plan-2026-12-14.md`. "
        f"Trade = Wikipedia 28-day views ≥ {rule['wiki_min_yoy']}× last year **and** Trends last 4 weeks ≥ "
        f"{rule['trends_min_yoy']}× last year. Excess = stock minus SPY, entry close to first reaction close.",
        "",
        "## Results",
        "",
        "| Cohort | Group | Events | Beat SPY | Mean excess | Median excess |",
        "|---|---|---|---|---|---|",
    ]
    groups = [("Trade (both rose)", {"trade"}), ("Wikipedia only", {"no_trade_trends"}),
              ("Wikipedia below rule", {"no_trade_wiki"}), ("Trends file missing", {"trends_missing"})]
    for cohort, members in (("All", {"core", "auto"}), ("Core 15", {"core"}), ("Automated", {"auto"})):
        for label, decisions in groups:
            values = [float(r["excess"]) for r in scored if r["cohort"] in members and r["decision"] in decisions]
            lines.append(f"| {cohort} | {label} | " + " | ".join(stats(values)) + " |")
    trades = [float(r["excess"]) for r in scored if r["decision"] == "trade"]
    others = [float(r["excess"]) for r in scored if r["decision"] in {"no_trade_trends", "no_trade_wiki"}]
    wins = sum(v > 0 for v in trades)
    verdict = (f"Inconclusive until {rule['min_trades_for_verdict']} trades are scored ({len(trades)} so far)."
               if len(trades) < rule["min_trades_for_verdict"] else
               ("Supported" if permutation_p(trades, others) < 0.05 and mean(trades) > 0 else "Not supported")
               + " at the pre-registered test.")
    lines += ["",
              f"Trades vs other scored events, one-sided permutation p = {permutation_p(trades, others):.3f}; "
              f"trade win rate vs 50%, binomial p = {binomial_tail(wins, len(trades)):.3f}.",
              "", f"**Verdict:** {verdict}", "", "## Status counts", ""]
    counts = {}
    for r in rows:
        key = r["decision"] if r["status"] in {"decided", "scored"} else r["status"]
        counts[(r["status"], key)] = counts.get((r["status"], key), 0) + 1
    lines += ["| Status | Decision / reason | Events |", "|---|---|---|"]
    lines += [f"| {s} | {d} | {n} |" for (s, d), n in sorted(counts.items())]
    lines += ["", "## Decided events", "",
              "| Event | Cohort | Terms | Wikipedia YoY | Trends YoY | Decision | Excess | Status |",
              "|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["earnings_date"], reverse=True):
        if not r["decision"]:
            continue
        excess = f"{float(r['excess']):+.2%}" if r["excess"] else ""
        lines.append(f"| {r['id']} | {r['cohort']} | {r['terms'].replace('|', ', ')} | {r['wiki_ratio']} "
                     f"| {r['trends_ratio']} | {r['decision']} | {excess} | {r['status']} |")
    upcoming = [r for r in rows if r["status"] == "registered"]
    lines += ["", f"## Registered, awaiting decision ({len(upcoming)})", "",
              "| Event | Entry close | Terms | Product source |", "|---|---|---|---|"]
    for r in sorted(upcoming, key=lambda r: r["entry"]):
        lines.append(f"| {r['id']} | {r['entry']} | {r['terms'].replace('|', ', ')} | {r['product_source']} |")
    text = "\n".join(lines) + "\n"
    (ledger.root / "report.md").write_text(text, encoding="utf-8")
    return text


# ---------------------------------------------------------------- main


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ledger", type=Path, default=Path("ledger"))
    parser.add_argument("--cache", type=Path, default=Path("data/cache"))
    parser.add_argument("--now", type=datetime.fromisoformat, help="override the clock (UTC, for replays)")
    parser.add_argument("--report", action="store_true", help="only rebuild report.md")
    parser.add_argument("--skip", nargs="*", default=[], choices=["register", "rss", "decide", "score", "edgar"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    config = load_config()
    now = (args.now or datetime.now(timezone.utc)).replace(microsecond=0)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    ledger = Ledger(args.ledger)
    errors = []
    if not args.report:
        from walkforward.edgar import run as edgar_walkforward
        from walkforward.sources import GitHubIssues, Sources
        sources = Sources(args.cache)
        issues = GitHubIssues(os.environ.get("GITHUB_REPOSITORY"), os.environ.get("WALKFORWARD_ISSUE_TOKEN"))
        stages = [("register", lambda: register(ledger, sources, config, now)),
                  ("rss", lambda: log_rss(ledger, sources, now)),
                  ("decide", lambda: decide(ledger, sources, issues, config, now)),
                  ("score", lambda: score(ledger, sources, config, now)),
                  ("edgar", lambda: edgar_walkforward(ledger.root, args.cache, now))]
        for name, stage in stages:
            if name in args.skip:
                continue
            try:
                stage()
            except Exception:  # record the failure, keep the other stages and the ledger
                errors.append(name)
                LOG.error("stage %s failed:\n%s", name, traceback.format_exc())
            ledger.save()
    ledger.save()
    print(report(ledger, config, now))
    if errors:
        print(f"::error title=Walk-forward stages failed::{', '.join(errors)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
