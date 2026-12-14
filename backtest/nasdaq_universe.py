import csv
from datetime import date
from urllib.request import urlopen

import yaml

from backtest.sp500_universe import csv_url, normalize_ticker, sp500_metadata, write_universe
from signals.trends import months

PRIMARY = "https://raw.githubusercontent.com/shardul0701/NQ100-Survivorship-bias-data-2004-2026/"
CROSSCHECK = "https://raw.githubusercontent.com/unliftedq/index-constitution/"
SEC_TICKERS = (
    "https://www.sec.gov/files/company_tickers.json",
    "https://www.sec.gov/files/company_tickers_exchange.json",
)


def archived_membership(config):
    archive = f"{PRIMARY}{config['nasdaq_revision']}/src/nasdaq_100_ticker_history"
    years = {}
    for year in range(config["evaluation_start"].year, config["evaluation_end"].year + 1):
        with urlopen(f"{archive}/n100-ticker-changes-{year}.yaml", timeout=45) as response:
            table = yaml.safe_load(response.read())
        if table["year"] != year:
            raise ValueError(f"Unexpected Nasdaq-100 archive year: {table['year']}")
        years[year] = table
    return years


def membership_snapshots(config, archive, crosscheck):
    intervals = [
        (date.fromisoformat(row["opt_in"]), date.fromisoformat(row["opt_out"]) if row["opt_out"] else None,
         normalize_ticker(row["symbol"]))
        for row in crosscheck
    ]
    for anchor in months(config["evaluation_start"], config["evaluation_end"]):
        year = archive[anchor.year]
        event_day = date(anchor.year, 1, 1)
        members = {normalize_ticker(ticker) for ticker in year["tickers_on_Jan_1"]}
        for effective, event in sorted(year.get("changes", {}).items(), key=lambda item: str(item[0])):
            effective = date.fromisoformat(str(effective))
            if effective > anchor:
                break
            members.difference_update(normalize_ticker(ticker) for ticker in event.get("difference", []))
            members.update(normalize_ticker(ticker) for ticker in event.get("union", []))
            event_day = effective
        other = {ticker for start, end, ticker in intervals if start <= anchor and (end is None or anchor < end)}
        if members != other or not 99 <= len(members) <= 104:
            differences = ", ".join(sorted(members ^ other))
            raise ValueError(f"Nasdaq-100 membership validation failed for {anchor}: {differences}")
        yield anchor, event_day, members


def sec_ticker_map(client):
    try:
        companies = client.get(SEC_TICKERS[0], max_age=86400)
        return {normalize_ticker(row["ticker"]): str(row["cik_str"]) for row in companies.values()}
    except (OSError, KeyError, ValueError):
        companies = client.get(SEC_TICKERS[1], max_age=86400)
        return {
            normalize_ticker(row["ticker"]): str(row["cik"])
            for row in (dict(zip(companies["fields"], values, strict=True)) for values in companies["data"])
        }


def prepare_nasdaq(config, output, shards, overrides, client):
    source = f"{CROSSCHECK}{config['crosscheck_revision']}"
    intervals = csv_url(f"{source}/history/nasdaq100.csv")
    snapshots = list(membership_snapshots(config, archived_membership(config), intervals))
    names = {normalize_ticker(row["symbol"]): row["name"] for row in csv_url(f"{source}/security/us.csv")}
    metadata = sp500_metadata(config)
    sec = sec_ticker_map(client)
    symbols = set().union(*(symbols for _, _, symbols in snapshots))
    for ticker in symbols:
        if not metadata[ticker] and ticker in sec:
            metadata[ticker].append((date.today(), {"CIK": sec[ticker], "Security": names[ticker]}))
    count = write_universe(output, snapshots, metadata, shards, overrides)
    with (output / "universe.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    for month, _, _ in snapshots:
        expected = set(config["exclude_ciks"][month.year])
        excluded = {
            int(row["cik"]) for row in rows
            if row["month"] == month.isoformat() and row["cik"] and int(row["cik"]) in expected
        }
        if excluded != expected:
            raise ValueError(f"Expected ten excluded issuers for {month}, matched {len(excluded)}")
    return count
