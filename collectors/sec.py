import re
from datetime import date
from urllib.parse import urlencode

from utils.http import JsonClient

SUBMISSIONS = "https://data.sec.gov/submissions/"
SEARCH = "https://efts.sec.gov/LATEST/search-index"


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
        params = urlencode({
            "q": f'"{term}"',
            "dateRange": "custom",
            "startdt": start.isoformat(),
            "enddt": end.isoformat(),
            "forms": ",".join(forms),
        })
        try:
            total = self.client.get(f"{SEARCH}?{params}", validate=validate_search)["hits"]["total"]
        except ValueError as error:
            raise ValueError(f"{term}, {start} through {end}: {error}") from error
        if total.get("relation") != "eq":
            raise ValueError(f"EDGAR returned an inexact count for {term}, {start} through {end}")
        return int(total["value"])

    def earnings_dates(self, cik: str, ticker: str, start: date, end: date) -> set[date]:
        submission = self.client.get(f"{SUBMISSIONS}CIK{int(cik):010d}.json", max_age=86400)
        if ticker not in submission["tickers"]:
            raise ValueError(f"EDGAR submissions for CIK {cik} do not list ticker {ticker}")
        filings = submission["filings"]
        tables = [filings["recent"]]
        for archive in filings["files"]:
            if date.fromisoformat(archive["filingTo"]) < start:
                continue
            if date.fromisoformat(archive["filingFrom"]) > end:
                continue
            tables.append(self.client.get(f"{SUBMISSIONS}{archive['name']}"))
        dates = set()
        for table in tables:
            rows = zip(table["form"], table["items"], table["filingDate"], strict=True)
            for form, items, filed in rows:
                if form == "8-K" and "2.02" in re.split(r"[,;\s]+", items):
                    released = date.fromisoformat(filed)
                    if start <= released <= end:
                        dates.add(released)
        return dates
