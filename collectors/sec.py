import re
from datetime import date, timedelta
from urllib.parse import urlencode

from utils.http import JsonClient

SUBMISSIONS = "https://data.sec.gov/submissions/"
SEARCH = "https://efts.sec.gov/LATEST/search-index"
COMPANY_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/"


def validate_search(payload):
    try:
        total = payload["hits"]["total"]
        if type(total["value"]) is int and total.get("relation") in {"eq", "gte"}:
            return
    except (KeyError, TypeError):
        pass
    raise ValueError("EDGAR response has no usable hit count")


class Edgar:
    def __init__(self, client: JsonClient):
        self.client = client

    def mention_count(self, term: str, start: date, end: date, forms: list[str]) -> int:
        try:
            return self._mention_count(term, start, end, forms)
        except ValueError:
            if start == end:
                raise
            # Filing dates partition the search results. Two exact counts can
            # recover a date range that returned a malformed or capped total.
            midpoint = start + (end - start) // 2
            return self._mention_count(term, start, midpoint, forms) + self._mention_count(
                term, midpoint + timedelta(days=1), end, forms,
            )

    def _mention_count(self, term: str, start: date, end: date, forms: list[str]) -> int:
        total = self.search(term, start, end, forms)["total"]
        if total.get("relation") != "eq":
            raise ValueError(f"EDGAR returned an inexact count for {term}, {start} through {end}")
        return int(total["value"])

    def search(self, term: str, start: date, end: date, forms: list[str], offset: int = 0, cik: str | None = None) -> dict:
        query = {
            "q": f'"{term}"',
            "dateRange": "custom",
            "startdt": start.isoformat(),
            "enddt": end.isoformat(),
            "forms": ",".join(forms),
        }
        if cik:
            query["ciks"] = f"{int(cik):010d}"
        if offset:
            # Leave the first page's URL unchanged so existing caches still apply.
            query["from"] = offset
        params = urlencode(query)
        try:
            return self.client.get(f"{SEARCH}?{params}", validate=validate_search)["hits"]
        except ValueError as error:
            raise ValueError(f"{term}, {start} through {end}: {error}") from error

    def shares_as_of(self, cik: str, cutoff: date) -> tuple[int, date, date]:
        facts = self.client.get(f"{COMPANY_FACTS}CIK{int(cik):010d}.json", max_age=86400)["facts"]
        candidates = []
        for namespace, tag in (
            ("dei", "EntityCommonStockSharesOutstanding"),
            ("us-gaap", "CommonStockSharesOutstanding"),
        ):
            share_facts = facts.get(namespace, {}).get(tag, {}).get("units", {}).get("shares", [])
            for fact in share_facts:
                if fact["form"] not in {"10-K", "10-Q", "10-K/A", "10-Q/A"} or fact["val"] <= 0:
                    continue
                filed = date.fromisoformat(fact["filed"])
                measured = date.fromisoformat(fact["end"])
                if cutoff - timedelta(days=180) <= measured <= filed <= cutoff:
                    candidates.append((measured, filed, namespace == "dei", int(fact["val"])))
        if not candidates:
            raise ValueError(f"No qualifying shares outstanding filing for CIK {cik} by {cutoff}")
        measured, filed, _, shares = max(candidates)
        return shares, measured, filed

    def earnings_dates(self, cik: str, ticker: str, start: date, end: date) -> set[date]:
        return set(self.earnings_reports(cik, ticker, start, end))

    def earnings_reports(
        self, cik: str, ticker: str, start: date, end: date, *, historical_ticker: bool = False,
    ) -> dict[date, date | None]:
        submission = self.client.get(f"{SUBMISSIONS}CIK{int(cik):010d}.json", max_age=86400)
        if not historical_ticker and ticker not in submission["tickers"]:
            raise ValueError(f"EDGAR submissions for CIK {cik} do not list ticker {ticker}")
        filings = submission["filings"]
        tables = [filings["recent"]]
        for archive in filings["files"]:
            if date.fromisoformat(archive["filingTo"]) < start:
                continue
            if date.fromisoformat(archive["filingFrom"]) > end:
                continue
            tables.append(self.client.get(f"{SUBMISSIONS}{archive['name']}"))
        reports = {}
        for table in tables:
            filing_dates = table["filingDate"]
            rows = zip(
                table["form"], table["items"], filing_dates,
                table.get("reportDate", [None] * len(filing_dates)), strict=True,
            )
            for form, items, filed, reported in rows:
                if form == "8-K" and "2.02" in re.split(r"[,;\s]+", items):
                    filing_date = date.fromisoformat(filed)
                    if start <= filing_date <= end:
                        report_date = date.fromisoformat(reported) if reported else None
                        dates = reports.setdefault(filing_date, set())
                        if report_date and report_date <= filing_date:
                            dates.add(report_date)
        return {
            filing: next(iter(dates)) if len(dates) == 1 else None
            for filing, dates in reports.items()
        }
