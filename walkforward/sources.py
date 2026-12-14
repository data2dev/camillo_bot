"""Network sources for the walk-forward test: Nasdaq calendar, SEC, Wikidata, Wikipedia, Trends RSS, GitHub."""

import json
import os
import re
from datetime import date
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from backtest.wikipedia import daily_views, resolve_article
from collectors.sec import SUBMISSIONS
from utils.http import JsonClient

NASDAQ = "https://api.nasdaq.com/api/calendar/earnings?date={day}"
WIKIDATA = "https://query.wikidata.org/sparql"
TRENDS_RSS = "https://trends.google.com/trending/rss?geo=US"
EXCHANGES = ("wd:Q13677", "wd:Q82059")  # NYSE, Nasdaq


def _agent():
    contact = os.environ.get("WIKIMEDIA_CONTACT", "").strip() or os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    return "CamilloBotWalkForward/1.0 (research, ~1 request/s" + (f"; {contact}" if contact else "") + ")"


class Sources:
    def __init__(self, cache):
        self.cache = cache
        agent = _agent()
        self.wiki = JsonClient(cache / "wikipedia", agent, interval=1.0)
        self.views = JsonClient(cache / "pageviews", agent, interval=1.0)
        self.wikidata = JsonClient(cache / "wikidata", agent, interval=1.0,
                                   headers={"Accept": "application/sparql-results+json"})
        self.edgar = JsonClient(cache / "sec", f"Camillo Bot Research {os.environ.get('SEC_CONTACT_EMAIL', '')}")
        self.nasdaq = JsonClient(cache / "nasdaq", "Mozilla/5.0", interval=1.0,
                                 headers={"Accept": "application/json"})
        self._tickers = None

    # ------------------------------------------------------------ Nasdaq earnings calendar

    def earnings_calendar(self, day: date) -> list[dict]:
        payload = self.nasdaq.get(NASDAQ.format(day=day.isoformat()), max_age=6 * 3600)
        return (payload.get("data") or {}).get("rows") or []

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

    def _sparql(self, query: str):
        url = f"{WIKIDATA}?{urlencode({'query': query, 'format': 'json'})}"
        return self.wikidata.get(url, max_age=86400)["results"]["bindings"]

    def company_items(self, cik: str, ticker: str) -> list[str]:
        """Wikidata items for the issuer, matched by SEC CIK or by NYSE/Nasdaq ticker."""
        # Two indexed lookups instead of one UNION, which times out on the query service.
        query = f"""SELECT DISTINCT ?company WHERE {{
  VALUES ?cik {{ "{int(cik):010d}" "{int(cik)}" }} ?company wdt:P5531 ?cik . }}"""
        found = self._sparql(query)
        if not found:
            query = f"""SELECT DISTINCT ?company WHERE {{
  ?st pq:P249 "{ticker}" . ?company p:P414 ?st . ?st ps:P414 ?ex .
  VALUES ?ex {{ {' '.join(EXCHANGES)} }} }}"""
            found = self._sparql(query)
        return sorted({b["company"]["value"].rsplit("/", 1)[-1] for b in found})

    def product_candidates(self, cik: str, ticker: str, limit: int) -> list[tuple[str, str]]:
        """(relation, enwiki title) for the company and its brands, subsidiaries and products."""
        companies = self.company_items(cik, ticker)
        if not companies:
            return []
        values = " ".join(f"wd:{q}" for q in companies)
        query = f"""
SELECT DISTINCT ?rel ?title WHERE {{
  VALUES ?company {{ {values} }}
  {{ ?company wdt:P31 ?type . BIND(?company AS ?item) BIND("1 company" AS ?rel) }}
  UNION {{ ?company wdt:P1716 ?item . BIND("2 brand" AS ?rel) }}
  UNION {{ ?company wdt:P355 ?item . BIND("3 subsidiary" AS ?rel) }}
  UNION {{ ?item wdt:P749 ?company . BIND("3 subsidiary" AS ?rel) }}
  UNION {{ ?item wdt:P127 ?company . BIND("4 owned" AS ?rel) }}
  UNION {{ ?company wdt:P1056 ?item . BIND("5 product" AS ?rel) }}
  UNION {{ ?item wdt:P176 ?company . BIND("6 manufactured" AS ?rel) }}
  FILTER(BOUND(?item))
  FILTER NOT EXISTS {{ ?item wdt:P31 wd:Q5 }}
  ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title .
}} LIMIT 500"""
        seen, result = set(), []
        for binding in sorted(self._sparql(query), key=lambda b: (b["rel"]["value"], b["title"]["value"])):
            title = binding["title"]["value"]
            if title in seen or title.startswith("List of"):
                continue
            seen.add(title)
            result.append((binding["rel"]["value"][2:], title))
        return result[:limit]

    # ------------------------------------------------------------ Wikipedia

    def resolve(self, seeds: list[str]):
        return resolve_article(self.wiki, seeds)

    def views(self, titles: list[str], start: date, end: date) -> dict[date, int]:
        total: dict[date, int] = {}
        for title in titles:
            for day, count in daily_views(self.views, title, start, end).items():
                total[day] = total.get(day, 0) + count
        return total

    def total_views(self, title: str, start: date, end: date) -> int:
        return sum(daily_views(self.views, title, start, end).values())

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
