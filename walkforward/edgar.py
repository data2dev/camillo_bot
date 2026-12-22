"""Live walk-forward of the EDGAR "own filings, all forms" rule on the VGT universe.

Protocol: research/edgar-walk-forward-plan-2026-12-14.md. The signal, trade and pass mark are the
ones in research/edgar-robustness-2026-12-14.md (addendum 1, "Own filings, all forms").

Runs once per Eastern day inside `python -m walkforward.run`. State lives in <ledger>/edgar/:

    universe/YYYY-MM.csv   VGT holdings for the month, cap estimate, eligibility, frozen search term
    caps/YYYY.csv          prior year-end market-cap estimates and the derived top ten
    counts.csv             own-filing full-text hits per issuer and completed month
    alerts.csv             every alert and its trade, with status and returns
    baseline.csv           every earnings report of an eligible issuer (the no-signal pool)
    report.md
"""

import csv
import logging
import os
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

import yaml

from backtest.edgar_tests import (
    CAP_FLOOR, DRAWS, FORMS, MIN_TRADES, PASS_MARGIN, PASS_P, SEED, SETTINGS, detect_generic, permutation,
    sum_measure,
)
from signals.trends import month_end, shift_month

LOG = logging.getLogger("walkforward.edgar")
EASTERN = ZoneInfo("America/New_York")
CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

GO_LIVE = date(2026, 12, 1)      # first signal month tracked
COUNT_LAG_DAYS = 3               # count a month only from the 3rd of the next month (index lag)
HISTORY_MONTHS = 16              # enough for the current check and the previous one
TOP_TEN_EXTRA = ("GOOGL", "META")  # ranked for the top ten, never traded (not Information Technology)

UNIVERSE_FIELDS = ("month", "ticker", "cik", "company", "term", "portfolio_date", "market_cap", "eligible", "reason")
CAP_FIELDS = ("year", "ticker", "cik", "snapshot", "market_cap", "top_ten", "error")
COUNT_FIELDS = ("ticker", "cik", "term", "month", "count", "pulled_at")
ALERT_FIELDS = ("ticker", "cik", "term", "signal_date", "current", "prior", "sustained_ratio", "registered_at",
                "filing_date", "report_date", "entry_date", "exit_date", "stock_return", "benchmark_return",
                "excess_return", "win", "status")
BASE_FIELDS = ("ticker", "cik", "filing_date", "report_date", "entry_date", "exit_date", "stock_return",
               "benchmark_return", "excess_return", "win", "status")


# ---------------------------------------------------------------- pure logic


def top_ten(caps: dict[str, float], size=10) -> set[str]:
    return {cik for cik, _ in sorted(caps.items(), key=lambda kv: (-kv[1], kv[0]))[:size]}


def eligibility(cap: float | None, cik: str, excluded: set[str]) -> tuple[bool, str]:
    if cap is None:
        return False, "no cap estimate"
    if str(int(cik)) in excluded:
        return False, "top ten"
    if cap < CAP_FLOOR:
        return False, "below $10B"
    return True, ""


def months_needed(month: date) -> list[date]:
    """Completed months needed to evaluate the checks available at `month` and the month before."""
    return [shift_month(month, -k) for k in range(1, HISTORY_MONTHS + 1)]


def alerts_from_counts(counts: dict[date, int]):
    """(signal_date, current, prior, sustained) for every alert in the stored history."""
    available = set(counts)
    return list(detect_generic(available, sum_measure(counts), SETTINGS))


def plan_trade(alert_date: date, reports: dict[date, date | None], sessions: list[date]):
    """The first Item 2.02 filing after the alert within 183 days, and its entry and exit sessions."""
    for filing in sorted(reports):
        if filing <= alert_date:
            continue
        if (filing - alert_date).days > SETTINGS["max_days_to_earnings"]:
            return {"status": "no_item_2_02_in_window"}
        reported = reports[filing]
        row = {"filing_date": filing, "report_date": reported}
        if reported is None or reported > filing:
            return {**row, "status": "no_usable_report_date"}
        entry_index = bisect_left(sessions, reported) - 1
        exit_index = bisect_right(sessions, reported)
        if entry_index < 0 or exit_index >= len(sessions):
            return {**row, "status": "awaiting_prices"}
        entry, exit_day = sessions[entry_index], sessions[exit_index]
        row.update(entry_date=entry, exit_date=exit_day)
        if entry <= alert_date:
            return {**row, "status": "signal_unavailable_at_entry"}
        return {**row, "status": "planned"}
    return {"status": "awaiting_report"}


def score_trade(row: dict, prices: dict[date, float], benchmark: dict[date, float]) -> dict:
    entry, exit_day = row["entry_date"], row["exit_date"]
    if entry not in prices or exit_day not in prices or entry not in benchmark or exit_day not in benchmark:
        return {**row, "status": "missing_entry_or_exit_price"}
    stock = prices[exit_day] / prices[entry] - 1
    bench = benchmark[exit_day] / benchmark[entry] - 1
    return {**row, "stock_return": stock, "benchmark_return": bench, "excess_return": stock - bench,
            "win": int(stock > 0 and stock - bench > 0), "status": "scored"}


# ---------------------------------------------------------------- storage


def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def write_rows(path: Path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in fields})


def as_date(value):
    return date.fromisoformat(value) if value else None


# ---------------------------------------------------------------- live steps


class EdgarWalkForward:
    def __init__(self, ledger_root: Path, cache: Path, now: datetime):
        from backtest.sp500 import sec_client
        from collectors.sec import Edgar

        self.root = ledger_root / "edgar"
        self.cache = cache
        self.now = now
        self.today = now.astimezone(EASTERN).date()
        self.client = sec_client(cache / "edgar")
        self.edgar = Edgar(self.client)
        vgt = yaml.safe_load((CONFIG_DIR / "vgt.yaml").read_text(encoding="utf-8"))
        cases = yaml.safe_load((CONFIG_DIR / "backtest_cases.yaml").read_text(encoding="utf-8"))
        self.dated_top_ten = {int(y): {str(c) for c in ciks} for y, ciks in vgt["exclude_ciks"].items()}
        self.overrides = {str(int(r["cik"])): r["term"] for g in cases.values() for r in g if "cik" in r}
        self._prices = {}

    # -- universe --------------------------------------------------------

    def universe(self, month: date) -> list[dict]:
        path = self.root / "universe" / f"{month:%Y-%m}.csv"
        if path.exists():
            return read_rows(path)
        from backtest.sp500_universe import literal_term, normalize_ticker
        from backtest.vgt_universe import SEC_COMPANIES, name_key, resolve_holding, single_issuer
        from collectors.nport import fund_portfolios
        from collectors.openfigi import cusip_symbols

        portfolios = [p for p in fund_portfolios(self.client, "VGT", month - timedelta(days=200), month)
                      if p[0] <= month]
        if not portfolios:
            raise ValueError(f"No public VGT portfolio filed by {month}")
        filed, effective, _, _, holdings = max(portfolios, key=lambda p: (p[1], p[0], p[2]))
        directory = self.client.get(SEC_COMPANIES, max_age=86400)
        tickers = {normalize_ticker(r["ticker"]): (normalize_ticker(r["ticker"]), str(r["cik_str"]), r["title"])
                   for r in directory.values()}
        names = defaultdict(set)
        for item in tickers.values():
            names[name_key(item[2])].add(item)
        unresolved = {h["cusip"] for h in holdings if not resolve_holding(h, names, tickers)}
        mapping = cusip_symbols(unresolved) if unresolved else {}
        issuers = {}
        for holding in holdings:
            resolved = resolve_holding(holding, names, tickers) or single_issuer({
                tickers[s] for t in mapping.get(holding["cusip"], set()) if (s := normalize_ticker(t)) in tickers})
            if resolved:
                issuers.setdefault(resolved[1], (resolved[0], resolved[2]))
        caps, excluded = self.caps(month.year, issuers, tickers)
        rows = []
        for cik, (ticker, company) in sorted(issuers.items(), key=lambda kv: kv[1][0]):
            ok, reason = eligibility(caps.get(cik), cik, excluded)
            rows.append({"month": month, "ticker": ticker, "cik": cik, "company": company,
                         "term": self.overrides.get(str(int(cik)), literal_term(company)),
                         "portfolio_date": effective, "market_cap": caps.get(cik), "eligible": int(ok),
                         "reason": reason})
        write_rows(path, UNIVERSE_FIELDS, rows)
        LOG.info("EDGAR universe %s: %d holdings, %d eligible (VGT portfolio %s)",
                 f"{month:%Y-%m}", len(rows), sum(r["eligible"] for r in rows), effective)
        return read_rows(path)

    def caps(self, year: int, issuers: dict, tickers: dict):
        """Prior year-end cap estimates for every holding, frozen per year, and the top ten."""
        from backtest.sp500_scan import historical_cap, price_inputs

        path = self.root / "caps" / f"{year}.csv"
        saved = {r["cik"]: r for r in read_rows(path)}
        extra = {tickers[t][1]: (t, tickers[t][2]) for t in TOP_TEN_EXTRA if t in tickers}
        rows = list(saved.values())
        for cik, (ticker, _) in {**issuers, **extra}.items():
            if cik in saved:
                continue
            row = {"year": year, "ticker": ticker, "cik": cik, "snapshot": "", "market_cap": "", "error": ""}
            try:
                raw, _, splits = price_inputs(ticker, date(year - 1, 11, 15), self.cache / "prices")
                snapshot = max(d for d in raw if d <= date(year - 1, 12, 31))
                row.update(snapshot=snapshot, market_cap=historical_cap(self.edgar, cik, snapshot, raw, splits))
            except Exception as error:  # recorded; the issuer is ineligible without a cap
                row["error"] = str(error)[:200]
            rows.append(row)
        values = {r["cik"]: float(r["market_cap"]) for r in rows if r["market_cap"] not in ("", None)}
        excluded = self.dated_top_ten.get(year) or top_ten(values)
        excluded = {str(int(c)) for c in excluded}
        for row in rows:
            row["top_ten"] = int(str(int(row["cik"])) in excluded)
        write_rows(path, CAP_FIELDS, rows)
        return values, excluded

    # -- counts and alerts -------------------------------------------------

    def update_counts(self, eligible: list[dict], month: date) -> dict:
        path = self.root / "counts.csv"
        rows = read_rows(path)
        have = {(r["cik"], r["term"], r["month"]) for r in rows}
        for issuer in eligible:
            for needed in months_needed(month):
                key = (issuer["cik"], issuer["term"], needed.isoformat())
                if key in have:
                    continue
                if self.today < month_end(needed) + timedelta(days=COUNT_LAG_DAYS):
                    continue
                total = self.edgar.search(issuer["term"], needed, month_end(needed), FORMS, cik=issuer["cik"])["total"]
                if total.get("relation") != "eq":
                    raise ValueError(f"inexact count for {issuer['ticker']} {needed}")
                rows.append({"ticker": issuer["ticker"], "cik": issuer["cik"], "term": issuer["term"],
                             "month": needed.isoformat(), "count": int(total["value"]),
                             "pulled_at": self.now.isoformat()})
                have.add(key)
            write_rows(path, COUNT_FIELDS, rows)  # save as we go; a timeout keeps finished issuers
        by_issuer = defaultdict(dict)
        for r in rows:
            by_issuer[r["cik"], r["term"]][date.fromisoformat(r["month"])] = int(r["count"])
        return by_issuer

    def register_alerts(self, eligible, counts, month):
        path = self.root / "alerts.csv"
        alerts = read_rows(path)
        known = {(a["cik"], a["signal_date"]) for a in alerts}
        for issuer in eligible:
            history = counts.get((issuer["cik"], issuer["term"]), {})
            for signal_date, current, prior, ratio in alerts_from_counts(history):
                if signal_date != month or signal_date < GO_LIVE or (issuer["cik"], signal_date.isoformat()) in known:
                    continue
                alerts.append({"ticker": issuer["ticker"], "cik": issuer["cik"], "term": issuer["term"],
                               "signal_date": signal_date.isoformat(), "current": current, "prior": prior,
                               "sustained_ratio": round(ratio, 4), "registered_at": self.now.isoformat(),
                               "status": "awaiting_report"})
                LOG.info("EDGAR alert: %s (%s) %s/%s = %.2fx", issuer["ticker"], issuer["term"], current, prior, ratio)
        write_rows(path, ALERT_FIELDS, alerts)
        return alerts

    # -- trades and baseline ------------------------------------------------

    def prices(self, ticker):
        if ticker not in self._prices:
            from backtest.sp500_scan import price_inputs
            try:
                _, adjusted, _ = price_inputs(ticker, GO_LIVE - timedelta(days=30), self.cache / "prices")
            except Exception as error:
                LOG.warning("%s prices: %s", ticker, error)
                adjusted = {}
            self._prices[ticker] = adjusted
        return self._prices[ticker]

    def benchmark(self):
        if "RSP" not in self._prices:
            from collectors.prices import adjusted_closes
            self._prices["RSP"] = adjusted_closes("RSP", GO_LIVE - timedelta(days=30), self.today, self.cache / "prices")
        return self._prices["RSP"]

    def update_trades(self, alerts):
        sessions = sorted(self.benchmark())
        for alert in alerts:
            if alert["status"] not in {"awaiting_report", "awaiting_prices", "planned"}:
                continue
            signal = date.fromisoformat(alert["signal_date"])
            reports = self.edgar.earnings_reports(alert["cik"], alert["ticker"], signal,
                                                  signal + timedelta(days=SETTINGS["max_days_to_earnings"] + 1),
                                                  historical_ticker=True)
            plan = plan_trade(signal, reports, sessions)
            if plan["status"] == "awaiting_report" and self.today > signal + timedelta(days=SETTINGS["max_days_to_earnings"]):
                plan["status"] = "no_item_2_02_in_window"
            for key in ("filing_date", "report_date", "entry_date", "exit_date"):
                alert[key] = plan.get(key, alert.get(key))
            if plan["status"] != "planned":
                alert["status"] = plan["status"]
                continue
            registered = datetime.fromisoformat(alert["registered_at"]).astimezone(EASTERN).date()
            if plan["entry_date"] <= registered:
                alert["status"] = "registered_after_entry"
                continue
            scored = score_trade(plan, self.prices(alert["ticker"]), self.benchmark())
            alert.update({k: scored.get(k, alert.get(k)) for k in ALERT_FIELDS if k in scored})
        write_rows(self.root / "alerts.csv", ALERT_FIELDS, alerts)

    def update_baseline(self, universe_by_month: dict[date, dict]):
        """Every earnings report since go-live whose issuer was eligible in its entry month."""
        path = self.root / "baseline.csv"
        rows = {(r["cik"], r["filing_date"]): r for r in read_rows(path)}
        sessions = sorted(self.benchmark())
        issuers = {(r["ticker"], r["cik"]) for rows_ in universe_by_month.values() for r in rows_.values()
                   if r["eligible"] == "1"}
        for ticker, cik in sorted(issuers):
            reports = self.edgar.earnings_reports(cik, ticker, self.today - timedelta(days=60), self.today,
                                                  historical_ticker=True)
            for filing, reported in sorted(reports.items()):
                key = (cik, filing.isoformat())
                if key in rows and rows[key]["status"] in {"scored", "not_eligible", "before_go_live"}:
                    continue
                if (reported or filing) < date(2026, 12, 15):
                    rows[key] = {"ticker": ticker, "cik": cik, "filing_date": filing, "report_date": reported,
                                 "status": "before_go_live"}
                    continue
                plan = plan_trade(filing - timedelta(days=1), {filing: reported}, sessions)
                row = {"ticker": ticker, "cik": cik, **{k: plan.get(k) for k in BASE_FIELDS if k in plan}}
                if plan["status"] == "signal_unavailable_at_entry":
                    plan["status"] = "planned"
                if plan["status"] != "planned":
                    row["status"] = plan["status"]
                elif plan["entry_date"] < date(2026, 12, 15):
                    row["status"] = "before_go_live"
                elif universe_by_month.get(plan["entry_date"].replace(day=1), {}).get(cik, {}).get("eligible") != "1":
                    row["status"] = "not_eligible"
                else:
                    row = {**row, **score_trade(plan, self.prices(ticker), self.benchmark())}
                    row = {k: row.get(k) for k in BASE_FIELDS}
                    row.update(ticker=ticker, cik=cik)
                rows[key] = row
        write_rows(path, BASE_FIELDS, sorted(rows.values(), key=lambda r: (str(r.get("filing_date")), r["ticker"])))

    # -- report -------------------------------------------------------------

    def report(self):
        return write_report(self.root, self.now)

    def run(self):
        state = self.root / "last_run.txt"
        if state.exists() and state.read_text().strip() == self.today.isoformat():
            LOG.info("EDGAR walk-forward already ran today")
            return
        month = self.today.replace(day=1)
        universe_by_month = {}
        for anchor in sorted({GO_LIVE, shift_month(month, -1), month}):
            if anchor >= GO_LIVE:
                universe_by_month[anchor] = {r["cik"]: r for r in self.universe(anchor)}
        eligible = [r for r in universe_by_month[month].values() if r["eligible"] == "1"]
        counts = self.update_counts(eligible, month)
        alerts = self.register_alerts(eligible, counts, month)
        self.update_trades(alerts)
        self.update_baseline(universe_by_month)
        self.report()
        state.write_text(self.today.isoformat() + "\n", encoding="utf-8")


def _num(rows, field):
    return [float(r[field]) for r in rows]


def write_report(root: Path, now: datetime) -> str:
    alerts = read_rows(root / "alerts.csv")
    baseline = [r for r in read_rows(root / "baseline.csv") if r["status"] == "scored"]
    trades = [r for r in alerts if r["status"] == "scored"]
    for rows in (trades, baseline):
        for r in rows:
            r["win"], r["excess_return"], r["stock_return"] = int(r["win"]), float(r["excess_return"]), float(r["stock_return"])
    rate = lambda rows: sum(r["win"] for r in rows) / len(rows) if rows else None  # noqa: E731
    p_wins, p_excess = permutation(trades, baseline, DRAWS, SEED) if trades and len(trades) <= len(baseline) else (None, None)
    if len(trades) < MIN_TRADES:
        verdict = f"Inconclusive until {MIN_TRADES} trades are scored ({len(trades)} so far)."
    elif rate(trades) - rate(baseline) >= PASS_MARGIN and p_wins is not None and p_wins < PASS_P:
        verdict = "Edge (passes the pre-registered mark)."
    else:
        verdict = "No demonstrated edge."
    fmt = lambda v, f: "–" if v is None else format(v, f)  # noqa: E731
    lines = [
        "# EDGAR walk-forward: own filings, all forms (VGT universe)", "",
        f"Updated {now:%Y-%m-%d %H:%M} UTC. Protocol: `research/edgar-walk-forward-plan-2026-12-14.md`. "
        "Win = positive return that also beats RSP, entry close before the report date to the first close after it.",
        "",
        "| Group | Events | Won and beat RSP | Mean return | Mean vs RSP |", "|---|---|---|---|---|",
        f"| Signal trades | {len(trades)} | {sum(r['win'] for r in trades)} ({fmt(rate(trades), '.0%')}) | "
        f"{fmt(mean(_num(trades, 'stock_return')) if trades else None, '+.2%')} | "
        f"{fmt(mean(_num(trades, 'excess_return')) if trades else None, '+.2%')} |",
        f"| No-signal pool | {len(baseline)} | {sum(r['win'] for r in baseline)} ({fmt(rate(baseline), '.0%')}) | "
        f"{fmt(mean(_num(baseline, 'stock_return')) if baseline else None, '+.2%')} | "
        f"{fmt(mean(_num(baseline, 'excess_return')) if baseline else None, '+.2%')} |",
        "", f"Permutation p (wins) = {fmt(p_wins, '.3f')}, p (vs RSP) = {fmt(p_excess, '.3f')}.", "",
        f"**Verdict:** {verdict}", "", "## Alerts", "",
        "| Ticker | Term | Signal | Current / prior | Ratio | Report | Entry | Exit | Return | vs RSP | Status |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for a in sorted(alerts, key=lambda r: r["signal_date"], reverse=True):
        ret = f"{float(a['stock_return']):+.2%}" if a.get("stock_return") else ""
        exc = f"{float(a['excess_return']):+.2%}" if a.get("excess_return") else ""
        lines.append(f"| {a['ticker']} | {a['term']} | {a['signal_date']} | {a['current']} / {a['prior']} | "
                     f"{a['sustained_ratio']} | {a.get('report_date', '')} | {a.get('entry_date', '')} | "
                     f"{a.get('exit_date', '')} | {ret} | {exc} | {a['status']} |")
    text = "\n".join(lines) + "\n"
    root.mkdir(parents=True, exist_ok=True)
    (root / "report.md").write_text(text, encoding="utf-8")
    return text


def run(ledger_root: Path, cache: Path, now: datetime):
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", os.environ.get("SEC_CONTACT_EMAIL", "").strip()):
        raise ValueError("Set SEC_CONTACT_EMAIL for the EDGAR walk-forward")
    EdgarWalkForward(ledger_root, cache, now).run()
