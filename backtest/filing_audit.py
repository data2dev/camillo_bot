"""Sample the EDGAR documents behind scored industrial mention alerts."""

import argparse
import hashlib
import re
from collections import Counter
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

from backtest.sp500 import read_csv, sec_client, write_records
from collectors.sec import Edgar
from signals.trends import month_end, shift_month
from utils.config import load_section

SOURCE = "https://www.sec.gov/Archives/edgar/data"
FILING_ID = re.compile(r"(\d{10}-\d{2}-\d{6}):([\w-][\w.-]*)", re.ASCII)
BLOCKS = {"br", "div", "li", "p", "td", "tr", "h1", "h2", "h3", "h4"}
HIDDEN = {"script", "style", "ix:header", "ix:hidden"}
LABELS = {
    "Adverse or uncertain demand language": r"\b(?:cancell?ations?|cancell?ed|deferr?ed|delayed|order decline|"
    r"reduced demand|weaker demand|lost (?:the |a )?(?:contract|order))\b",
    "Commercial activity language": r"\b(?:awarded|purchase orders?|purchased|"
    r"placed (?:an |a |new )?orders?|orders? for|ordered|signed (?:a |the )?contract|"
    r"deployed|installed|delivered|selected .{1,45} to supply|backlog)\b",
    "Routine disclosure language": r"\b(?:peer group|compensation peer|comparable compan|trademarks?|"
    r"beneficial ownership|shares of common stock|investment portfolio|index component)\w*",
}
FIELDS = (
    "ticker", "signal_date", "window", "term", "file_date", "form", "accession", "document",
    "filers", "origin", "url", "status", "cue", "excerpt", "review_label", "review_note",
)


class FilingText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in HIDDEN:
            self.hidden.append(tag)
        elif tag in BLOCKS and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        elif tag in BLOCKS and not self.hidden:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def decode_filing(response):
    # Keep retrieval bounded. Plain text is also accepted by the HTML parser.
    limit = 12_000_000
    body = response.read(limit + 1)
    if not body or len(body) > limit:
        raise ValueError("Filing size outside the supported range")
    parser = FilingText()
    parser.feed(body.decode(response.headers.get_content_charset() or "utf-8", errors="replace"))
    return "".join(parser.parts)


def sample_key(value):
    return hashlib.sha256(value.encode()).hexdigest(), value


def sample_events(rows, limit, holdout=False):
    def in_period(day):
        return "2020-01-01" <= day < "2024-01-01" if holdout else day >= "2024-01-01"

    eligible = sorted(
        (row for row in rows if row["status"] == "scored" and row["sector"] == "Industrials"
         and in_period(row["signal_date"])),
        key=lambda row: sample_key(f'{row["cik"]}:{row["signal_date"]}'),
    )
    unique = {}
    for row in eligible:
        unique.setdefault(row["cik"], row)
    return list(unique.values())[:limit], len(eligible)


def review_windows(anchor, rolling_months, persistence_months):
    width = rolling_months + persistence_months - 1
    return {
        label: [shift_month(anchor, -offset - year_offset) for offset in range(width, 0, -1)]
        for label, year_offset in (("Current", 0), ("Prior year", 12))
    }


def candidates(edgar, term, months, forms, *, through=None):
    totals, truncated, by_accession = [], 0, {}
    for month in months:
        end = min(month_end(month), through) if through else month_end(month)
        if end < month:
            continue
        page = edgar.search(term, month, end, forms)
        total = page["total"]
        hits = page["hits"]
        totals.append(total["value"])
        truncated += total["relation"] != "eq" or len(hits) < total["value"]
        for hit in sorted(hits, key=lambda row: row.get("_id", "")):
            match = FILING_ID.fullmatch(hit.get("_id", ""))
            source = hit.get("_source", {})
            filed = source.get("file_date", "")
            if not match or not month.isoformat() <= filed <= end.isoformat():
                continue
            accession, document = match.groups()
            ciks = [str(int(cik)) for cik in source.get("ciks", []) if str(cik).isdigit()]
            if not ciks:
                continue
            by_accession.setdefault(accession, {
                "accession": accession, "document": document, "file_date": filed,
                "form": source.get("form", ""), "ciks": ciks,
                "filers": " / ".join(source.get("display_names", []) or ciks),
                "url": f"{SOURCE}/{ciks[0]}/{accession.replace('-', '')}/{quote(document)}",
            })
    return by_accession, sum(totals), truncated


def excerpts(text, term, limit=3, *, prioritize=False):
    phrase = r"(?<!\w)" + r"\s+".join(map(re.escape, term.split())) + r"(?!\w)"
    matches = []
    seen = set()
    for block in text.splitlines():
        block = " ".join(block.split())
        match = re.search(phrase, block, re.IGNORECASE)
        if not match:
            continue
        start = max(0, match.start() - 140)
        end = min(len(block), match.end() + 180)
        fragment = block[start:end]
        if fragment in seen:
            continue
        seen.add(fragment)
        # Context is a review cue. Terms and verbs in the same block can refer
        # to different parties, transactions, or dates.
        cue = next((label for label, pattern in LABELS.items() if re.search(pattern, fragment, re.I)),
                   "Other context")
        matches.append((cue, f"… {fragment} …"))
        if not prioritize and len(matches) == limit:
            break
    if prioritize:
        matches.sort(key=lambda item: (
            item[0] == "Commercial activity language",
            bool(re.search(r"\$\s*\d|\b\d+\s+(?:units|vehicles|engines|systems|aircraft)\b", item[1], re.I)),
        ), reverse=True)
    return matches[:limit]


def audit(edgar, trades, settings, output, max_events, filings_per_window, holdout=False):
    events, pool_size = sample_events(trades, max_events, holdout)
    if not events:
        raise ValueError("The source artifact has no scored Industrials signals in the selected window")
    output.mkdir(parents=True, exist_ok=True)
    window_rows, filing_rows = [], []
    archives_denied = False
    for event in events:
        identity = {key: event[key] for key in ("ticker", "signal_date", "term")}
        target = str(int(event["cik"]))
        anchor = date.fromisoformat(event["signal_date"])
        for window, dates in review_windows(anchor, settings["rolling_months"],
                                           settings["persistence_months"]).items():
            if holdout and window != "Current":
                continue
            hits, reported_total, truncated = candidates(edgar, event["term"], dates, settings["forms"])
            if holdout:
                hits = {accession: hit for accession, hit in hits.items() if target not in hit["ciks"]}
            window_rows.append({
                **identity, "window": window, "start": dates[0], "end": month_end(dates[-1]),
                "reported_hits": reported_total, "unique_accessions_on_returned_pages": len(hits),
                "months_searched": len(dates), "truncated_months": truncated,
            })
            for accession in sorted(hits, key=sample_key)[:filings_per_window]:
                hit = hits[accession].copy()
                ciks = hit.pop("ciks")
                origin = "Self or co-filer" if target in ciks else "Other filer"
                row = {**identity, **hit, "window": window, "origin": origin}
                if archives_denied:
                    filing_rows.append({**row, "status": "archive_access_paused"})
                    continue
                try:
                    text = edgar.client.get(hit["url"], decode=decode_filing)
                except (OSError, ValueError, LookupError) as error:
                    status = f"http_{error.code}" if isinstance(error, HTTPError) else type(error).__name__
                    filing_rows.append({**row, "status": status})
                    archives_denied = status in {"http_403", "http_429"}
                    continue
                found = excerpts(text, event["term"], limit=1 if holdout else 3, prioritize=holdout)
                if not found:
                    filing_rows.append({**row, "status": "exact_text_unavailable"})
                filing_rows.extend({**row, "status": "excerpt", "cue": cue, "excerpt": fragment}
                                   for cue, fragment in found)

    write_records(output / "windows.csv", (
        "ticker", "signal_date", "term", "window", "start", "end", "reported_hits",
        "unique_accessions_on_returned_pages", "months_searched", "truncated_months",
    ), window_rows)
    write_records(output / "filing_review.csv", FIELDS, filing_rows)
    # Publish outcomes in a separate file so reviewers can label with returns hidden.
    fields = ("ticker", "signal_date", "win", "stock_return", "excess_return")
    write_records(output / "trade_outcomes.csv", fields,
                  [{key: row[key] for key in fields} for row in events])
    write_report(output, events, pool_size, filing_rows, window_rows, holdout)
    return sum(row["status"] == "excerpt" for row in filing_rows)


def write_report(output, events, pool_size, rows, windows, holdout=False):
    excerpts_by_document = {}
    statuses, cues = Counter(), Counter()
    for row in rows:
        key = row["ticker"], row["signal_date"], row["window"], row["accession"]
        if key not in excerpts_by_document:
            statuses[row["window"], row["origin"], row["status"]] += 1
        # Count each cue at most once per filing. Cues can overlap.
        found = excerpts_by_document.setdefault(key, set())
        if row["status"] == "excerpt" and row["cue"] not in found:
            cues[row["window"], row["origin"], row["cue"]] += 1
            found.add(row["cue"])

    pool_note = f" from {pool_size} scored trades" if pool_size is not None else ""
    lines = [
        "# Industrials EDGAR filing context", "",
        f"Reviewed a deterministic sample of {len(events)} issuers{pool_note}.",
        "Each issuer contributes one alert. Sampling does not use trade returns.",
        f"Monthly hit lists were truncated in {sum(int(row['truncated_months']) for row in windows)} "
        f"of {sum(int(row['months_searched']) for row in windows)} issuer-month searches.",
        "Each accession contributes one sampled document per issuer and window. "
        + ("Holdout review samples external filers and exports one prioritized exact-term block per document."
           if holdout else "Text review uses up to three exact-term blocks per document."),
        "A filer outside the target issuer is a lead for independent corroboration. Verify "
        "its relationship to the target, the direction of demand and the underlying event before relying on it.", "",
        "| Window | Filer | Retrieval status | Filings |", "|---|---|---|---:|",
        *(f"| {window} | {origin} | {status} | {count} |"
          for (window, origin, status), count in sorted(statuses.items())),
        "", "| Window | Filer | Language cue | Filings |", "|---|---|---|---:|",
        *(f"| {window} | {origin} | {cue} | {count} |"
          for (window, origin, cue), count in sorted(cues.items())), "",
        "## Filing excerpts", "",
    ]
    if holdout:
        documents = Counter((ticker, signal, window, status) for
                            (ticker, signal, window, _), status in {
                                (row["ticker"], row["signal_date"], row["window"], row["accession"]): row["status"]
                                for row in rows
                            }.items())
        for row in windows:
            ticker, signal = row["ticker"], row["signal_date"]
            counts = ", ".join(f"{count} {status}" for (symbol, day, _, status), count in sorted(documents.items())
                               if (symbol, day) == (ticker, signal)) or "no candidate documents"
            lines.append(f"- **{ticker} {signal} coverage**: {counts}; "
                         f"{row['truncated_months']} truncated monthly pages.")
    selected = set()
    for row in rows:
        if row["status"] != "excerpt" or row["window"] != "Current":
            continue
        key = row["ticker"], row["cue"]
        if not holdout and key in selected:
            continue
        selected.add(key)
        ticker, filed, url = row["ticker"], row["file_date"], row["url"]
        excerpt = row["excerpt"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        identity = f"{ticker} {row['signal_date']}" if holdout else ticker
        lines.append(f"- **{identity}**, {filed}, {row['origin']}, {row['cue']}. {excerpt} [SEC filing]({url})")
    lines += [
        "", "## Review before comparing returns", "",
        "Label the actual statement as independent demand, adverse demand, routine/ambiguous, or self-reported. "
        "Record the buyer, action, date and any disclosed scale. Count several reports of the same order as one event. "
        "Use trade_outcomes.csv after labeling. The audit is exploratory. Validate a frozen rule on a fresh sample.", "",
    ]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--trades", type=Path)
    mode.add_argument("--replay", action="store_true", help="Rebuild the report from audit CSVs")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path(".cache/filing-audit"))
    parser.add_argument("--max-events", type=int, choices=range(1, 51), default=8)
    parser.add_argument("--filings-per-window", type=int, choices=range(1, 21), default=6)
    parser.add_argument("--holdout", action="store_true", help="Audit 2020–23 industrial alerts")
    args = parser.parse_args()
    if args.replay:
        write_report(args.output, read_csv(args.output / "trade_outcomes.csv"), None,
                     read_csv(args.output / "filing_review.csv"), read_csv(args.output / "windows.csv"), args.holdout)
        return 0
    count = audit(Edgar(sec_client(args.cache)), read_csv(args.trades),
                  load_section(Path("config/settings.yaml"), "sec"),
                  args.output, args.max_events, args.filings_per_window, args.holdout)
    print(f"Extracted {count} review excerpts")
    return 0 if count else 1


if __name__ == "__main__":
    raise SystemExit(main())
