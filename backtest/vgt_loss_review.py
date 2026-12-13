"""Review VGT losses and test for pre-entry customer risk language."""

import argparse
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote
from urllib.error import HTTPError

from backtest.filing_audit import candidates, decode_filing, sample_key
from backtest.report import format_percent
from backtest.sp500 import read_csv, sec_client, write_records
from backtest.tech_sizing import DISCOVERY_END
from backtest.vgt_earnings_case import ARCHIVE, release
from backtest.vgt_next_earnings import pre_entry_relative_return, select_events
from collectors.prices import adjusted_closes
from collectors.sec import Edgar, SUBMISSIONS
from signals.trends import shift_month
from utils.config import load_section

CUSTOMER_RISK = re.compile(
    r"\b(?:cancel(?:led|ed|lation|lations)?|terminat(?:ed|ing|ion|ions)|non[- ]renewal|"
    r"(?:did not|will not|declined to) renew|churn|no longer us(?:e|es|ing)|stopped using|"
    r"discontinued|switch(?:ed|ing) (?:from|away)|migrat(?:ed|ing) away|replaced|"
    r"reduc(?:ed|tion in) (?:our |its )?(?:spending|purchases|orders|usage))\b", re.I,
)


def adverse_passages(text, term):
    target = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, term.split())) + r"(?!\w)", re.I)
    seen = set()
    for block in text.splitlines():
        block = " ".join(block.split())
        for match in target.finditer(block):
            context = block[max(match.start() - 140, 0):match.end() + 150]
            if context not in seen and CUSTOMER_RISK.search(context):
                seen.add(context)
                yield f"… {context} …"


def matched_events(events):
    losses = [event for event in events if event.trade.stock_return < 0]
    available = [event for event in events if event.trade.stock_return > 0]
    pairs = []
    for loss in losses:
        if not available:
            break
        matched = min(available, key=lambda event: (
            abs(event.trade.entry - loss.trade.entry), event.trade.entry, event.trade.ticker,
        ))
        available.remove(matched)
        pairs.append(matched)
    return [*(("Loss", event) for event in losses), *(("Gain control", event) for event in pairs)]


def read_release(edgar, event, day):
    try:
        lines = release(edgar.client, event.cik, day, excerpt_limit=6).splitlines()
        return "\n".join([lines[0], *(line[:285] for line in lines[1:])])
    except (LookupError, OSError, RuntimeError, ValueError) as error:
        return f"- {day}. Filing text unavailable ({type(error).__name__})."


def issuer_updates(client, event, start):
    submission = client.get(f"{SUBMISSIONS}CIK{int(event.cik):010d}.json")
    filings = submission["filings"]["recent"]
    items = {"1.01", "1.02", "2.02", "2.05", "2.06", "5.02", "7.01"}
    for day, form, item_text, accession, document in zip(
        filings["filingDate"], filings["form"], filings["items"],
        filings["accessionNumber"], filings["primaryDocument"], strict=True,
    ):
        filed = date.fromisoformat(day)
        if start < filed < event.trade.entry and form == "8-K" and items.intersection(
            re.findall(r"\d\.\d+", item_text or ""),
        ):
            url = f"{ARCHIVE}/{int(event.cik)}/{accession.replace('-', '')}/{quote(document)}"
            yield f"- {filed}: Items {item_text}. [Pre-entry SEC filing]({url})"


def release_review(events, edgar, get_prices, output):
    start = min(event.trade.entry for event in events) - timedelta(days=60)
    benchmark = get_prices("RSP", start, DISCOVERY_END)
    sessions = sorted(benchmark)
    groups = defaultdict(list)
    for event in events:
        groups[event.trade.ticker].append(event)
    moves = {}
    for ticker, own in sorted(groups.items()):
        try:
            prices = get_prices(ticker, min(event.trade.entry for event in own) - timedelta(days=60),
                                max(event.trade.exit for event in own))
        except (RuntimeError, OSError, ValueError):
            prices = {}
        for event in own:
            relative = pre_entry_relative_return(event.trade.entry, sessions, prices, benchmark)
            through_report = (prices[event.report] / prices[event.trade.entry] - 1
                              if event.report in prices and event.trade.entry in prices else None)
            moves[event] = relative, through_report
    momentum = Counter(
        ("Positive" if event.trade.stock_return > 0 else "Nonpositive",
         "Unavailable" if relative is None else "Keep" if relative > 0 else "Skip")
        for event, (relative, _) in moves.items()
    )
    report = [
        "# VGT losing-earnings review", "",
        "| Return on original trade | Keep under pre-entry momentum | Skip | Unavailable |",
        "|---|---:|---:|---:|",
        *(f"| {outcome} | {momentum[outcome, 'Keep']} | {momentum[outcome, 'Skip']} | "
          f"{momentum[outcome, 'Unavailable']} |" for outcome in ("Positive", "Nonpositive")),
        "", "Momentum uses 20 sessions through the close before entry, relative to RSP.",
        "Filing acceptance time is an EDGAR timestamp. Price moves and reported results establish the "
        "sequence; the sources do not include a point-in-time analyst consensus.", "",
    ]
    write_records(output / "pre_entry_returns.csv",
                  ("ticker", "entry", "report", "original_return", "prior_relative_return", "through_report_close"),
                  [
                      dict(ticker=event.trade.ticker, entry=event.trade.entry, report=event.report,
                           original_return=event.trade.stock_return, prior_relative_return=relative,
                           through_report_close=through_report)
                      for event, (relative, through_report) in moves.items()
                  ])
    for event in sorted((event for event in events if event.trade.stock_return < 0),
                        key=lambda item: item.trade.stock_return):
        relative, through_report = moves[event]
        report += [
            f"## {event.trade.ticker} {event.report}", "",
            f"Original {format_percent(event.trade.stock_return)}. Through the report-date close "
            f"{format_percent(through_report)}. Pre-entry relative momentum {format_percent(relative)}.", "",
            f"RSP over the same trade window "
            f"{format_percent(benchmark[event.trade.exit] / benchmark[event.trade.entry] - 1)}.", "",
        ]
        try:
            preceding = edgar.earnings_reports(
                event.cik, event.trade.ticker, event.report - timedelta(days=160), event.report,
                historical_ticker=True,
            )
        except (LookupError, OSError, RuntimeError, ValueError):
            preceding = {}
        previous = max((day for day in preceding.values() if day and (event.report - day).days >= 45), default=None)
        if previous:
            report.append(read_release(edgar, event, previous))
        if previous and event.trade.ticker in {"PCOR", "GWRE", "AMD"}:
            try:
                updates = list(issuer_updates(edgar.client, event, previous + timedelta(days=3)))
            except (LookupError, OSError, RuntimeError, ValueError):
                updates = []
            report.extend(updates)
        report.extend([read_release(edgar, event, event.report), ""])
    return "\n".join(report)


def customer_review(events, edgar, settings, output):
    coverage, evidence = [], []
    for outcome, event in matched_events(events):
        entry_month = event.trade.entry.replace(day=1)
        months = [shift_month(entry_month, -offset) for offset in range(4, -1, -1)]
        base = {"group": outcome, "ticker": event.trade.ticker, "entry": event.trade.entry}
        summary = {**base, "external_accessions": 0, "sampled": 0, "readable": 0, "flagged": 0,
                   "truncated_months": None, "status": "Scanned"}
        coverage.append(summary)
        try:
            hits, _, truncated = candidates(
                edgar, event.term, months, settings["forms"], through=event.trade.entry - timedelta(days=1),
            )
        except (LookupError, OSError, RuntimeError, ValueError):
            summary["status"] = "Search unavailable"
            continue
        target = str(int(event.cik))
        external = {key: hit for key, hit in hits.items() if target not in hit["ciks"]}
        summary.update(external_accessions=len(external), truncated_months=truncated)
        limit = 16 if event.trade.ticker == "PCOR" else 6
        for key in sorted(external, key=sample_key)[:limit]:
            hit = external[key]
            summary["sampled"] += 1
            try:
                text = edgar.client.get(hit["url"], decode=decode_filing)
            except (LookupError, OSError, RuntimeError, ValueError) as error:
                if isinstance(error, HTTPError) and error.code in {403, 429}:
                    summary["status"] = "SEC archive access stopped"
                    break
                continue
            if not text.strip():
                continue
            summary["readable"] += 1
            excerpts = list(adverse_passages(text, event.term))
            if excerpts:
                summary["flagged"] += 1
                evidence.extend({**base, "file_date": hit["file_date"], "filers": hit["filers"],
                                 "url": hit["url"], "excerpt": excerpt} for excerpt in excerpts[:2])
        if summary["status"] == "SEC archive access stopped":
            break
    fields = ("group", "ticker", "entry", "external_accessions", "sampled", "readable", "flagged",
              "truncated_months", "status")
    write_records(output / "customer_risk_coverage.csv", fields, coverage)
    write_records(output / "customer_risk_excerpts.csv",
                  ("group", "ticker", "entry", "file_date", "filers", "url", "excerpt"), evidence)
    lines = [
        "# VGT pre-entry customer-risk filing sample", "",
        "Samples use four completed months plus filings through the day before entry, "
        "the original company search term and SEC forms. "
        "External accessions exclude the target issuer. Gain controls use nearest entry dates.",
        "The report surfaces passages to review. It does not infer that the customer actually cancelled.", "",
        "| Group | Alerts searched | External filings sampled | Retrieved text | Filing hits on risk words |",
        "|---|---:|---:|---:|---:|",
    ]
    for label in ("Loss", "Gain control"):
        selected = [row for row in coverage if row["group"] == label]
        counts = [sum(row[column] for row in selected) for column in ("sampled", "readable", "flagged")]
        lines.append(f"| {label} | {len(selected)} | {counts[0]} | {counts[1]} | {counts[2]} |")
    lines.extend(["", "## Flagged passages", ""])
    for row in evidence:
        lines.append(f"- {row['group']} {row['ticker']} {row['entry']}. Filed {row['file_date']}, "
                     f"{row['filers']}. {row['excerpt']} [SEC filing]({row['url']})")
    lines.extend(["", "## Search coverage", ""])
    for row in coverage:
        lines.append(f"- {row['group']} {row['ticker']} {row['entry']}: {row['readable']}/{row['sampled']} "
                     f"retrieved from {row['external_accessions']} external accessions; "
                     f"{row['truncated_months']} truncated months. {row['status']}.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=("loss-review", "customer-risk"))
    args = parser.parse_args()
    events = select_events(read_csv(args.source / "trades.csv"))
    if not events:
        raise ValueError("No scored $10B+ VGT trades")
    args.output.mkdir(parents=True, exist_ok=True)
    cache = Path(".cache/vgt-loss-review")
    edgar = Edgar(sec_client(cache / "edgar"))
    if args.mode == "customer-risk":
        report = customer_review(events, edgar, load_section(Path("config/settings.yaml"), "sec"), args.output)
    else:
        report = release_review(events, edgar, lambda symbol, start, end: adjusted_closes(
            symbol, start, end, cache / "prices"), args.output)
    (args.output / "report.md").write_text(report + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
