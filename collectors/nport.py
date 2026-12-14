from datetime import date
from xml.etree import ElementTree

FUND_TICKERS = "https://www.sec.gov/files/company_tickers_mf.json"
SUBMISSIONS = "https://data.sec.gov/submissions/"
DOCUMENTS = "https://www.sec.gov/Archives/edgar/data/"


def fund_identity(client, ticker):
    data = client.get(FUND_TICKERS, max_age=86400)
    matches = {
        (int(row["cik"]), row["seriesId"])
        for values in data["data"]
        if (row := dict(zip(data["fields"], values, strict=True)))["symbol"] == ticker
    }
    if len(matches) != 1:
        raise ValueError(f"SEC fund directory did not uniquely identify {ticker}")
    return matches.pop()


def portfolio_xml(document, series):
    root = ElementTree.fromstring(document)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    info = root.find(".//genInfo")
    if info is None or info.findtext("seriesId") != series:
        return None
    report_date = date.fromisoformat(info.findtext("repPdDate") or info.findtext("repPdEnd"))
    holdings = []
    for item in root.findall(".//invstOrSec"):
        if item.findtext("assetCat") != "EC":
            continue
        identifier = item.find(".//ticker")
        ticker = (identifier.get("value") or identifier.text) if identifier is not None else ""
        holdings.append({
            "name": item.findtext("name", "").strip(),
            "title": item.findtext("title", "").strip(),
            "cusip": item.findtext("cusip", "").strip(),
            "ticker": (ticker or "").strip(),
            "value_usd": float(item.findtext("valUSD", "0")),
        })
    return report_date, holdings


def fund_portfolios(client, ticker, start, end):
    cik, series = fund_identity(client, ticker)
    submissions = client.get(f"{SUBMISSIONS}CIK{cik:010d}.json", max_age=86400)["filings"]
    tables = [submissions["recent"]]
    for archive in submissions["files"]:
        if archive["filingFrom"] <= end.isoformat() and archive["filingTo"] >= start.isoformat():
            tables.append(client.get(f"{SUBMISSIONS}{archive['name']}"))
    candidates = set()
    for table in tables:
        dates = table["filingDate"]
        for form, filed, reported, accession, document in zip(
            table["form"], dates, table["reportDate"], table["accessionNumber"], table["primaryDocument"],
            strict=True,
        ):
            if form not in {"NPORT-P", "NPORT-P/A"} or not start.isoformat() <= filed <= end.isoformat():
                continue
            candidates.add((filed, reported, accession, document, form))
    found, portfolios = set(), []
    for filed, reported, accession, document, form in sorted(candidates):
        if reported and reported in found and form == "NPORT-P":
            continue
        url = f"{DOCUMENTS}{cik}/{accession.replace('-', '')}/{document.rsplit('/', 1)[-1]}"
        xml = client.get(url, decode=lambda response: response.read().decode("utf-8-sig"))
        result = portfolio_xml(xml, series)
        if result is None:
            continue
        report_date, holdings = result
        filed_date = date.fromisoformat(filed)
        if report_date > filed_date or len(holdings) < 150:
            raise ValueError(
                f"Unexpected {ticker} holdings in {accession}: {len(holdings)} equities, "
                f"portfolio date {report_date}, filed {filed_date}"
            )
        if reported:
            found.add(reported)
        portfolios.append((filed_date, report_date, accession, url, holdings))
    if not portfolios:
        raise ValueError(f"No N-PORT holdings were found for {ticker} in the evaluation window")
    return portfolios
