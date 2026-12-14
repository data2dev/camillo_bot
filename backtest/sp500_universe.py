import csv
import hashlib
import io
import re
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.request import urlopen

from backtest.report import write_csv
from signals.trends import months

FIELDS = ("ticker", "cik", "company", "sector", "term", "month", "membership_date", "metadata_date", "shard")
DATAHUB = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/"
ARCHIVE = "https://raw.githubusercontent.com/fja05680/sp500/"
ARCHIVE_FILE = "S%26P%20500%20Historical%20Components%20%26%20Changes%20(Updated).csv"


def csv_url(url):
    with urlopen(url, timeout=45) as response:
        body = response.read().decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(body)))


def normalize_ticker(ticker):
    return ticker.strip().upper().replace(".", "-")


def literal_term(name):
    suffixes = r"(?:\s*,?\s+(?:incorporated|corporation|inc|corp|limited|ltd|plc)\.?)"
    term = re.sub(suffixes + "$", "", name.strip(), flags=re.IGNORECASE).strip(" ,.")
    return term or name


def sp500_metadata(config):
    revision = config["members_revision"]
    sources = []
    for item in config["metadata"]:
        base, filename = (ARCHIVE, "sp500.csv") if item.get("archive") else (DATAHUB, "data/constituents.csv")
        sources.append((item["date"], csv_url(f"{base}{item['revision']}/{filename}")))
    sources.append((date(2026, 9, 7), csv_url(f"{ARCHIVE}{revision}/sp500.csv")))
    metadata = defaultdict(list)
    for observed, rows in sources:
        for row in rows:
            if row.get("CIK") and row.get("Symbol"):
                metadata[normalize_ticker(row["Symbol"])].append((observed, row))
    return metadata


def write_universe(output, snapshots, metadata, shards, overrides):
    output.mkdir(parents=True, exist_ok=True)
    output_rows = []
    for month, membership_date, symbols in snapshots:
        representatives = {}
        for ticker in sorted(symbols):
            candidates = metadata[ticker]
            previous = [item for item in candidates if item[0] <= month]
            if previous:
                observed, row = max(previous, key=lambda item: item[0])
            elif candidates and len({item[1]["CIK"] for item in candidates}) == 1:
                observed, row = min(candidates, key=lambda item: item[0])
            else:
                observed, row = None, {}
            cik = str(int(row["CIK"])) if row.get("CIK") else ""
            company = row.get("Security", ticker)
            key = cik or ticker
            shard = int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big") % shards
            representatives.setdefault(key, (
                ticker, cik, company, row.get("GICS Sector", ""),
                overrides.get(cik, literal_term(company)), month, membership_date, observed, shard,
            ))
        output_rows.extend(representatives.values())
    write_csv(output / "universe.csv", FIELDS, output_rows)
    return len(output_rows)


def prepare(config, output: Path, shards: int, overrides):
    revision = config["members_revision"]
    membership = csv_url(f"{ARCHIVE}{revision}/{ARCHIVE_FILE}")
    members_by_date = {date.fromisoformat(row["date"]): row["tickers"] for row in membership}
    change_days = sorted(members_by_date)
    snapshots = []
    for month in months(config["evaluation_start"], config["evaluation_end"]):
        offset = bisect_right(change_days, month) - 1
        if offset < 0 or month > change_days[-1]:
            raise ValueError(f"Membership archive does not cover {month}")
        membership_date = change_days[offset]
        symbols = {normalize_ticker(ticker) for ticker in members_by_date[membership_date].split(",")}
        if not 490 <= len(symbols) <= 510:
            raise ValueError(f"Unexpected member count ({len(symbols)}) on {month}")
        snapshots.append((month, membership_date, symbols))
    return write_universe(output, snapshots, sp500_metadata(config), shards, overrides)
