"""Inspect the filing and price timeline behind specific VGT drawdowns."""

import argparse
import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from itertools import islice
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from zoneinfo import ZoneInfo

from backtest.filing_audit import decode_filing
from backtest.report import format_percent
from backtest.sp500 import load_saved_counts, read_csv, sec_client
from backtest.vgt_next_earnings import score, select_events
from collectors.prices import adjusted_closes
from collectors.sec import Edgar, SUBMISSIONS
from utils.config import load_section

ARCHIVE = "https://www.sec.gov/Archives/edgar/data"
ET = ZoneInfo("America/New_York")
EXHIBIT = re.compile(r"(?:ex(?:hibit)?[._-]?99[._-]?(?:1|01)|earnings[-_]?release|press[-_]?release)", re.I)
FOCUS = re.compile(
    r"sales (?:execution|segmentation|capacity|organization)|go.to.market|"
    r"annual recurring revenue|total revenue (?:was|is expected)|"
    r"subscription (?:and support )?revenue|financial outlook|"
    r"revenue (?:was|is expected|between)|raising|lowering|revising|"
    r"tariff|export (?:control|restrict|licens)|headwinds?|demand|guidance|sales cycle|"
    r"(?:expects|expect) (?:adjusted|revenue|sales)|succession|chief executive officer|"
    r"net retention|remaining performance obligations",
    re.I,
)


class ExhibitLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.href = None
        self.text = []
        self.names = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            label = " ".join(" ".join(self.text).split())
            if re.search(r"\b99\s*[.\-]\s*1\b|earnings release|press release", label, re.I):
                self.names.append(unquote(urlsplit(self.href).path.rsplit("/", 1)[-1]))
            self.href = None


def release_document(client, root, primary, archive_names):
    exhibits = sorted(name for name in archive_names if EXHIBIT.search(name))
    if exhibits:
        return exhibits[0]
    parser = ExhibitLinks()
    parser.feed(client.get(f"{root}/{quote(primary)}", decode=lambda response: response.read().decode(
        "utf-8", errors="replace",
    )))
    return next((name for name in parser.names if name in archive_names), primary)


def reports_on(submissions, client, day):
    filings = submissions["filings"]
    tables = [filings["recent"]]
    for archive in filings["files"]:
        if date.fromisoformat(archive["filingFrom"]) <= day <= date.fromisoformat(archive["filingTo"]):
            tables.append(client.get(SUBMISSIONS + archive["name"]))
    records = []
    for table in tables:
        for index, report_date in enumerate(table["reportDate"]):
            if report_date == day.isoformat() and table["form"][index] == "8-K" and re.search(
                r"\b2\.02\b", table["items"][index],
            ):
                records.append((table["accessionNumber"][index], table["acceptanceDateTime"][index],
                                table["primaryDocument"][index]))
    return sorted(records, key=lambda row: row[1])


def filing_excerpt(text):
    seen = set()
    for line in text.splitlines():
        line = " ".join(line.split())
        if len(line) >= 25 and line not in seen and FOCUS.search(line) and "forward-looking statements" not in line.lower():
            seen.add(line)
            yield line[:470]


def release(client, cik, day, *, excerpt_limit=12):
    records = reports_on(client.get(f"{SUBMISSIONS}CIK{int(cik):010d}.json"), client, day)
    if not records:
        return f"- {day}: Item 2.02 filing not found."
    accession, accepted, primary = records[0]
    accepted_at = datetime.fromisoformat(accepted.replace("Z", "+00:00")).astimezone(ET)
    root = f"{ARCHIVE}/{int(cik)}/{accession.replace('-', '')}"
    paths = client.get(f"{root}/index.json")["directory"]["item"]
    names = {item["name"] for item in paths if re.fullmatch(r"[\w.-]+\.html?", item["name"], re.I)}
    url = f"{root}/{quote(release_document(client, root, primary, names))}"
    text = client.get(url, decode=decode_filing)
    lines = [f"- {day}. 8-K accepted {accepted_at:%Y-%m-%d %H:%M %Z}. [SEC earnings filing]({url})"]
    lines.extend(f"  - {line}" for line in islice(filing_excerpt(text), excerpt_limit))
    return "\n".join(lines)


def case_report(source, tickers, edgar, settings, get_prices):
    cases = select_events(read_csv(source / "trades.csv"))
    chosen = {}
    for ticker in tickers:
        available = [event for event in cases if event.trade.ticker == ticker]
        if not available:
            raise ValueError(f"No eligible trade for {ticker}")
        chosen[ticker] = min(available, key=lambda event: event.drawdown if event.drawdown is not None else 0)
    table, followups, sessions, paths = score(
        list(chosen.values()), edgar, load_saved_counts(source / "counts.csv"), settings, get_prices,
    )
    by_ticker = {row["ticker"]: row for row in table}
    days = [event.trade.entry for event in chosen.values()]
    ends = [event.trade.exit for event in chosen.values()]
    software = get_prices("IGV", min(days), max(ends))
    lines = ["# Selected VGT earnings cases", ""]
    for ticker, event in chosen.items():
        original, row = event.trade, by_ticker[ticker]
        lines += [
            f"## {ticker}", "",
            f"- Signal {event.signal}. Original equity return {format_percent(original.stock_return)}. "
            f"Original trade drawdown {format_percent(event.drawdown)}.",
            f"- Relative price return over the 20 sessions through the close before entry "
            f"{format_percent(row['prior_20_session_excess'])}.",
            f"- Next report {row['next_report']}. Next trade return {format_percent(row.get('next_return'))}. "
            f"{row.get('fresh_alert_status', 'Alert status unavailable')}.", "",
        ]
        for label, trade in (("Original", original), ("Next", followups.get(original))):
            if trade is None:
                continue
            prices = paths[ticker]
            lines.append(f"- {label} trade price path (adjusted closes)")
            for day in sessions:
                if trade.entry <= day <= trade.exit and day in prices:
                    change = prices[day] / prices[trade.entry] - 1
                    igv = software[day] / software[trade.entry] - 1 if day in software and trade.entry in software else None
                    lines.append(f"  - {day}: {prices[day]:.2f}; from entry {format_percent(change)}; IGV {format_percent(igv)}.")
        reports = edgar.earnings_reports(
            event.cik, ticker, event.report - timedelta(days=170), event.report, historical_ticker=True,
        )
        prior = max((day for day in reports.values() if day and (event.report - day).days >= 45), default=None)
        lines += ["", "### Company disclosures", ""]
        for day in (prior, event.report, row["next_report"]):
            if day:
                try:
                    lines.append(release(edgar.client, event.cik, day))
                except (LookupError, OSError, RuntimeError, ValueError) as error:
                    lines.append(f"- {day}: exhibit unavailable ({type(error).__name__}).")
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tickers", required=True, help="Comma-separated ticker symbols")
    args = parser.parse_args()
    tickers = list(dict.fromkeys(value.strip().upper() for value in args.tickers.split(",")))
    if not all(re.fullmatch(r"[A-Z][A-Z0-9.-]{0,9}", ticker) for ticker in tickers):
        parser.error("Invalid ticker list")
    cache = Path(".cache/vgt-earnings-case")
    args.output.mkdir(parents=True, exist_ok=True)
    text = case_report(args.source, tickers, Edgar(sec_client(cache / "edgar")),
                       load_section(Path("config/settings.yaml"), "sec"),
                       lambda ticker, start, end: adjusted_closes(ticker, start, end, cache / "prices"))
    (args.output / "report.md").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
