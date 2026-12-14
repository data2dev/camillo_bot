"""Compare saved short-hold returns after filing evidence labels are frozen."""

import argparse
from collections import Counter
from pathlib import Path
from statistics import mean

from backtest.report import format_percent
from backtest.sp500_report import read_csv

LABELS = ("confirmed", "unconfirmed", "unresolved")


def alert_key(row):
    return row["ticker"], row["signal_date"]


def compare(labels, outcomes, filings):
    labeled = {alert_key(row): row for row in labels}
    returns = {alert_key(row): row for row in outcomes}
    if (not labeled or len(labeled) != len(labels) or len(returns) != len(outcomes)
            or labeled.keys() != returns.keys()):
        raise ValueError("Require exactly one frozen label for each audited alert")
    external_documents = {
        (*alert_key(row), row["url"]) for row in filings
        if row["window"] == "Current" and row["origin"] == "Other filer" and row["status"] == "excerpt"
    }
    groups = {label: [] for label in LABELS}
    for key, row in labeled.items():
        label = row["label"]
        if label not in groups or not row["reason"].strip():
            raise ValueError(f"Missing review decision or reason for {key}")
        if label == "confirmed" and (*key, row["source_url"]) not in external_documents:
            raise ValueError(f"Confirmed alert {key} must cite a reviewed external filing")
        groups[label].append(returns[key])
    counts = Counter(row["label"] for row in labels)
    lines = [
        "# Independent demand confirmation test", "",
        "Industrial signals from 2020–23. Win requires a positive stock return and outperformance of RSP.",
        "Outcomes use the short hold, from the close before the 8-K report date to the close after.", "",
        "| Filing review | Scored trades | Wins | Mean stock return | Mean vs. RSP |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, rows in groups.items():
        wins = sum(int(row["win"]) for row in rows)
        stock = mean(float(row["stock_return"]) for row in rows) if rows else None
        excess = mean(float(row["excess_return"]) for row in rows) if rows else None
        lines.append(f"| {label.title()} | {len(rows)} | {wins if rows else '—'} | "
                     f"{format_percent(stock)} | {format_percent(excess)} |")
    lines += ["", f"The confirmed group contains {counts['confirmed']}/{len(labels)} reviewed alerts."]
    if not groups["confirmed"] or not groups["unconfirmed"]:
        lines.append("Both groups need scored trades to estimate the rule's effect on returns or win rate.")
    lines.append("Unconfirmed labels apply to the sampled filing text. Unresolved cases stay outside the comparison.")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--audit-dir", type=Path, required=True)
    args = parser.parse_args()
    report = compare(read_csv(args.labels), read_csv(args.audit_dir / "trade_outcomes.csv"),
                     read_csv(args.audit_dir / "filing_review.csv"))
    (args.audit_dir / "confirmation_results.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
