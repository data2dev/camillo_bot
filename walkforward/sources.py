"""Network sources for the walk-forward test: Nasdaq calendar, SEC, Wikidata, Wikipedia, Trends RSS, GitHub."""

import json
import logging
import os
import re
from datetime import date
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from backtest.wikipedia import daily_views, resolve_article
from collectors.sec import SUBMISSIONS
from utils.http import JsonClient
from walkforward import rules

LOG = logging.getLogger("walkforward.sources")
NASDAQ = "https://api.nasdaq.com/api/calendar/earnings?date={day}"
ALPHA_VANTAGE = "https://www.alphavantage.co/query"
NASDAQ_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0 Safari/537.36")
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
TRENDS_RSS = "https://trends.google.com/trending/rss?geo=US"


def _agent():
    contact = os.environ.get("WIKIMEDIA_CONTACT", "").strip() or os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    return "CamilloBotWalkForward/1.0 (research, ~1 request/s" + (f"; {contact}" if contact else "") + ")"


def current_targets(entity: dict, prop: str) -> list[str]:
    """Item ids a statement points to, skipping deprecated statements and those with an end time (P582)."""
    targets = []
    for claim in entity.get("claims", {}).get(prop, []):
        if claim.get("rank") == "deprecated" or claim.get("qualifiers", {}).get("P582"):
            continue
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
        if isinstance(value, dict) and value.get("id"):
            targets.append(value["id"])
    return targets


class Sources:
    def __init__(self, cache):
        self.cache = cache
        agent = _agent()
        self.wiki = JsonClient(cache / "wikipedia", agent, interval=1.0)
        self.pageviews = JsonClient(cache / "pageviews", agent, interval=1.0)
        self.wikidata = JsonClient(cache / "wikidata", agent, interval=1.0)
        self.edgar = JsonClient(cache / "sec", f"Camillo Bot Research {os.environ.get('SEC_CONTACT_EMAIL', '')}")
        # api.nasdaq.com tends to hang, rather than refuse, requests that lack browser-like headers.
        self.nasdaq = JsonClient(cache / "nasdaq", NASDAQ_AGENT, interval=1.0, headers={
            "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9",
            "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"})
        self._tickers = None
        self._nasdaq_down = False
        self._av = None

    # ------------------------------------------------------------ Nasdaq earnings calendar

    def earnings_calendar(self, day: date) -> list[dict]:
        """Nasdaq's listing for the day; Alpha Vantage once Nasdaq times out and a key is set."""
        if not self._nasdaq_down:
            try:
                payload = self.nasdaq.get(NASDAQ.format(day=day.isoformat()), max_age=6 * 3600)
                return (payload.get("data") or {}).get("rows") or []
            except OSError:
                if not os.environ.get("ALPHAVANTAGE_API_KEY", "").strip():
                    raise
                self._nasdaq_down = True
        return self._alpha_vantage().get(day, [])

    def _alpha_vantage(self) -> dict[date, list[dict]]:
        """One EARNINGS_CALENDAR call per run (the free key allows 25 a day), as Nasdaq-shaped rows."""
        if self._av is None:
            key = os.environ["ALPHAVANTAGE_API_KEY"].strip()
            url = f"{ALPHA_VANTAGE}?{urlencode({'function': 'EARNINGS_CALENDAR', 'horizon': '3month', 'apikey': key})}"
            with urlopen(Request(url, headers={"User-Agent": _agent()}), timeout=60) as response:
                text = response.read().decode("utf-8")
            self._av = rules.parse_alpha_vantage(text)
            LOG.info("Nasdaq timed out; using the Alpha Vantage calendar (%d rows over %d dates)",
                     sum(len(v) for v in self._av.values()), len(self._av))
        return self._av

    def market_cap(self, ticker: str) -> float | None:
        """Current market cap from Yahoo, for calendar rows that carry none (Alpha Vantage)."""
        import yfinance as yf
        try:
            value = yf.Ticker(ticker).fast_info["marketCap"]
        except Exception:  # missing quote data: the event is screened out
            return None
        return float(value) if value else None

    # ------------------------------------------------------------ SEC

    def cik(self, ticker: str) -> str | None:
        if self._tickers is None:
            data = self.edgar.get("https://www.sec.gov/files/company_tickers.json", max_age=86400)
            self._tickers = {row["ticker"].upper(): str(row["cik_str"]) for row in data.values()}
        return self._tickers.get(ticker.upper().replace("/", "-").replace(".", "-")) or self._tickers.get(ticker.upper())

    def submissions(self, cik: str) -> dict:
        return self.edgar.get(f"{SUBMISSIONS}CIK{int(cik):010d}.json", max_age=86400)

    def earnings_8k(self, cik: str, around: date, days: int = 3):
        """Item 2.02 8-Ks filed within `days` of the scheduled date, nearest first."""
        recent = self.edgar.get(f"{SUBMISSIONS}CIK{int(cik):010d}.json", max_age=3600)["filings"]["recent"]
        keys = ("form", "items", "filingDate", "reportDate", "acceptanceDateTime", "accessionNumber")
        found = []
        for form, items, filed, report_date, accepted, accession in zip(*(recent[k] for k in keys)):
            if form != "8-K" or "2.02" not in re.split(r"[,;\s]+", items):
                continue
            filing = date.fromisoformat(filed)
            if abs((filing - around).days) <= days:
                found.append((abs((filing - around).days), filing, report_date, accepted, accession))
        return [row[1:] for row in sorted(found)]

    # ------------------------------------------------------------ Wikidata products

    # The SPARQL query service timed out from GitHub runners, so this uses the regular Wikidata API:
    # CirrusSearch's haswbstatement for lookups by value, and wbgetentities for claims and sitelinks.

    def _wd(self, **params):
        params.update(format="json", formatversion=2)
        return self.wikidata.get(f"{WIKIDATA_API}?{urlencode(params)}", max_age=86400)

    def _search(self, query: str, limit: int = 50) -> list[str]:
        result = self._wd(action="query", list="search", srsearch=query, srnamespace=0, srlimit=limit)
        return [hit["title"] for hit in result["query"]["search"]]

    def _entities(self, ids: list[str], props: str) -> dict:
        found = {}
        for i in range(0, len(ids), 50):
            found.update(self._wd(action="wbgetentities", ids="|".join(ids[i:i + 50]), props=props,
                                  sitefilter="enwiki")["entities"])
        return found

    def company_items(self, cik: str) -> list[str]:
        """Wikidata items whose SEC CIK (P5531) matches, in either padded or plain form."""
        for value in (f"{int(cik):010d}", str(int(cik))):
            hits = self._search(f"haswbstatement:P5531={value}")
            if hits:
                return hits
        return []

    def product_candidates(self, cik: str, ticker: str, limit: int) -> list[tuple[str, str]]:
        """(relation, enwiki title) for the company and its brands, subsidiaries and products."""
        companies = self.company_items(cik)
        related: list[tuple[str, str]] = []
        forward = {"P1716": "2 brand", "P355": "3 subsidiary", "P1056": "5 product"}
        reverse = {"P749": "3 subsidiary", "P127": "4 owned", "P176": "6 manufactured"}
        for company, entity in self._entities(companies, "claims").items():
            related.append(("1 company", company))
            for prop, rel in forward.items():
                related += [(rel, q) for q in current_targets(entity, prop)]
            for prop, rel in reverse.items():
                hits = self._search(f"haswbstatement:{prop}={company} -haswbstatement:P31=Q5")
                # Keep only items whose link to the company has not ended (no end time, not deprecated).
                for item, other in self._entities(hits, "claims").items():
                    if company in current_targets(other, prop):
                        related.append((rel, item))
        best: dict[str, str] = {}
        for rel, item in related:
            best[item] = min(rel, best.get(item, rel))
        titles = {q: e.get("sitelinks", {}).get("enwiki", {}).get("title")
                  for q, e in self._entities(sorted(best), "sitelinks").items()}
        result, seen = [], set()
        for item, rel in sorted(best.items(), key=lambda kv: (kv[1], titles.get(kv[0]) or "")):
            title = titles.get(item)
            if not title or title in seen or title.startswith("List of"):
                continue
            seen.add(title)
            result.append((rel[2:], title))
        return result[:limit]

    # ------------------------------------------------------------ Wikipedia

    def resolve(self, seeds: list[str]):
        return resolve_article(self.wiki, seeds)

    def views(self, titles: list[str], start: date, end: date) -> dict[date, int]:
        total: dict[date, int] = {}
        for title in titles:
            for day, count in daily_views(self.pageviews, title, start, end).items():
                total[day] = total.get(day, 0) + count
        return total

    def total_views(self, title: str, start: date, end: date) -> int:
        return sum(daily_views(self.pageviews, title, start, end).values())

    # ------------------------------------------------------------ Google Trends "Trending now" RSS

    @staticmethod
    def trending_rss() -> str:
        request = Request(TRENDS_RSS, headers={"User-Agent": _agent()})
        with urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8")

    # ------------------------------------------------------------ prices

    def closes(self, ticker: str, start: date, end: date):
        from collectors.prices import adjusted_closes
        return adjusted_closes(ticker, start, end, self.cache / "prices")


class GitHubIssues:
    """Minimal REST client for the run's own repository. Does nothing without a token (dry runs)."""

    def __init__(self, repo: str | None, token: str | None):
        self.repo, self.token = repo, token

    @property
    def enabled(self):
        return bool(self.repo and self.token)

    def _call(self, method, path, body=None):
        request = Request(f"https://api.github.com/repos/{self.repo}{path}", method=method,
                          data=json.dumps(body).encode() if body is not None else None,
                          headers={"Authorization": f"Bearer {self.token}",
                                   "Accept": "application/vnd.github+json",
                                   "User-Agent": "camillo-bot-walkforward"})
        with urlopen(request, timeout=30) as response:
            return json.load(response)

    def open(self, title, body):
        if not self.enabled:
            return ""
        try:
            issue = self._call("POST", "/issues", {"title": title, "body": body, "labels": ["walk-forward"]})
        except HTTPError as error:  # the label may not exist and cannot be created with this token
            if error.code != 422:
                raise
            issue = self._call("POST", "/issues", {"title": title, "body": body})
        return str(issue["number"])

    def comment(self, number, body, close=False):
        if not self.enabled or not number:
            return
        self._call("POST", f"/issues/{number}/comments", {"body": body})
        if close:
            self._call("PATCH", f"/issues/{number}", {"state": "closed"})
