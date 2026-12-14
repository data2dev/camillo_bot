import csv
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta

from backtest.report import write_csv
from backtest.sp500_universe import normalize_ticker, sp500_metadata, write_universe
from collectors.nport import fund_portfolios
from collectors.openfigi import cusip_symbols
from signals.trends import months

SEC_COMPANIES = "https://www.sec.gov/files/company_tickers.json"


def name_key(name):
    normalized = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", normalized.lower().replace("&", " and "))
    if words and words[0] == "the":
        words.pop(0)
    if len(words) >= 2 and words[-2] == "class":
        words = words[:-2]
    suffixes = {"incorporated", "inc", "corporation", "corp", "company", "co", "plc", "ltd", "limited"}
    while words and words[-1] in suffixes:
        words.pop()
    return "".join(words)


def single_issuer(candidates):
    if candidates and len({cik for _, cik, _ in candidates}) == 1:
        return min(candidates)
    return None


def resolve_holding(holding, names, tickers):
    ticker = normalize_ticker(holding["ticker"])
    if ticker in tickers:
        return tickers[ticker]
    key = name_key(holding["name"])
    return single_issuer(names.get(key, set()))


def prepare_vgt(config, output, shards, overrides, client):
    start = config["evaluation_start"]
    portfolios = fund_portfolios(
        client, config["fund_ticker"], start - timedelta(days=190), config["evaluation_end"],
    )
    directory = client.get(SEC_COMPANIES, max_age=86400)
    meta = sp500_metadata(config)
    active = {
        normalize_ticker(row["ticker"]): (
            normalize_ticker(row["ticker"]), str(row["cik_str"]), row["title"],
        ) for row in directory.values()
    }
    names = defaultdict(set)
    known_tickers = dict(active)
    for ticker, entries in meta.items():
        for _, row in entries:
            item = ticker, str(int(row["CIK"])), row["Security"]
            known_tickers.setdefault(ticker, item)
            names[name_key(item[2])].add(item)
    for _, item in active.items():
        names[name_key(item[2])].add(item)

    unresolved = {
        holding["cusip"]
        for _, _, _, _, holdings in portfolios for holding in holdings
        if not resolve_holding(holding, names, known_tickers)
    }
    cusip_mapping = cusip_symbols(unresolved)
    snapshots, raw_holdings = [], {}
    for anchor in months(start, config["evaluation_end"]):
        available = [row for row in portfolios if row[0] <= anchor]
        if not available and config.get("skip_months_before_first_portfolio") and not snapshots:
            print(f"Skipped {anchor}: no public {config['fund_ticker']} portfolio filed yet")
            continue
        if not available:
            raise ValueError(f"No public {config['fund_ticker']} portfolio snapshot by {anchor}")
        filed, effective, accession, url, holdings = max(available, key=lambda row: (row[1], row[0], row[2]))
        if anchor - effective > timedelta(days=180):
            raise ValueError(f"Portfolio snapshot {effective} is stale for {anchor}")
        symbols = set(config["include_symbols"])
        for holding in holdings:
            resolved = resolve_holding(holding, names, known_tickers)
            status = "ticker_or_exact_name"
            if resolved is None:
                candidates = {
                    known_tickers[symbol]
                    for ticker in cusip_mapping.get(holding["cusip"], set())
                    if (symbol := normalize_ticker(ticker)) in known_tickers
                }
                resolved = single_issuer(candidates)
                status = "cusip_and_ticker"
            if resolved:
                ticker, cik, company = resolved
            else:
                ticker = f"CUSIP:{holding['cusip'] or name_key(holding['name'])}"
                cik, company = "", holding["name"]
            symbols.add(ticker)
            if not meta[ticker]:
                meta[ticker].append((filed, {
                    "CIK": cik, "Security": company, "GICS Sector": "Information Technology",
                }))
            raw_holdings[accession, holding["cusip"], holding["name"]] = (
                effective, filed, accession, url, holding["cusip"], holding["name"], holding["value_usd"],
                ticker, cik, status if cik else "issuer_unresolved",
            )
        for ticker in config["include_symbols"]:
            if not meta[ticker] and ticker in active:
                _, cik, company = active[ticker]
                meta[ticker].append((filed, {
                    "CIK": cik, "Security": company, "GICS Sector": "Communication Services",
                }))
        snapshots.append((anchor, effective, symbols))
    count = write_universe(output, snapshots, meta, shards, overrides)
    write_csv(
        output / "fund_holdings.csv",
        ("portfolio_date", "filing_date", "accession", "source_url", "cusip", "holding_name", "value_usd",
         "ticker", "cik", "mapping_status"),
        raw_holdings.values(),
    )
    with (output / "universe.csv").open(encoding="utf-8", newline="") as source:
        universe = list(csv.DictReader(source))
    for anchor, _, _ in snapshots:
        excluded = set(config["exclude_ciks"][anchor.year])
        match = {
            int(row["cik"]) for row in universe if row["month"] == anchor.isoformat()
            and row["cik"] and int(row["cik"]) in excluded
        }
        if match != excluded:
            raise ValueError(f"Unmatched top-ten issuers for {anchor}: {sorted(excluded - match)}")
    print(f"Matched {sum(bool(row['cik']) for row in universe)}/{len(universe)} issuer-month identities")
    return count
