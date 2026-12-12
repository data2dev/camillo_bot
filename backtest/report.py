import csv
from pathlib import Path
from statistics import mean


def write_csv(path: Path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(fields)
        writer.writerows(rows)


def format_percent(value):
    return f"{value:+.2%}" if value is not None else "—"


def summary(rows):
    scored = [row for row in rows if row.excess_return is not None]
    returns = [row.excess_return for row in scored]
    average = format_percent(mean(returns) if returns else None)
    positive = str(sum(value > 0 for value in returns)) if returns else "—"
    return f"{len(rows)} | {len(scored)} | {positive} | {average}"


def write_report(output, settings, cases, outcomes, errors, sources):
    output.mkdir(parents=True, exist_ok=True)
    stage = "Partial run" if errors else "Completed run"
    lines = [
        "# SEC mention backtest", "",
        f"**{stage}.** Inputs: {sources}. Data cutoff: {settings['as_of']}.", "",
        f"Evaluation: {settings['evaluation_start']} through {settings['evaluation_end']}. "
        f"Holdout begins {settings['holdout_start']}. "
        "Calibration trades that would exit in the holdout are excluded from returns. "
        "The cases were selected retrospectively.", "",
        "## Results", "",
        "| Period | Group | Observations | Scored | Positive excess returns | Mean excess return |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for period in ("calibration", "holdout"):
        for is_signal, label in ((True, "SEC signals"), (False, "Other months (baseline)")):
            rows = [
                row for row in outcomes
                if row.period == period and (row.signal is not None) == is_signal
            ]
            lines.append(f"| {period} | {label} | {summary(rows)} |")
    lines += [
        "", "## Signals by case", "",
        "| Ticker | First signal | Signals | Scored | Mean lead (calendar days) |",
        "|---|---|---:|---:|---:|",
    ]
    for case in cases:
        ticker = case["ticker"]
        rows = [row for row in outcomes if row.ticker == ticker and row.signal]
        leads = [(row.earnings - row.anchor).days for row in rows if row.earnings]
        lead = f"{mean(leads):.1f}" if leads else "—"
        first = rows[0].anchor if rows else "—"
        lines.append(f"| {ticker} | {first} | {len(rows)} | "
                     f"{sum(row.status == 'scored' for row in rows)} | {lead} |")
    lines += [
        "", "## Method", "",
        f"A signal uses {settings['rolling_months']} completed months of EDGAR hits "
        f"versus the same months a year earlier. It needs a ratio of "
        f"{settings['min_yoy_ratio']}× for {settings['persistence_months']} months, "
        f"with at least {settings['min_current_count']} current and "
        f"{settings['min_prior_count']} prior hits. Each qualifying streak triggers once.", "",
        f"Returns use adjusted closes from the first {settings['benchmark']} session "
        f"strictly after the anchor through {settings['post_earnings_sessions']} sessions "
        "strictly after the next 8-K Item 2.02 filing (or an earnings date supplied by CSV). "
        f"The filing must be within {settings['max_days_to_earnings']} days and follow entry. "
        f"Excess return subtracts the {settings['benchmark']} return over the same window. "
        "Returns exclude trading costs.", "",
        "Use the holdout rows to check whether signals beat both the benchmark and "
        "other months for these companies. A small selected sample and overlapping "
        "return windows limit that comparison. Missing outcomes are excluded from means. "
        "EDGAR hits can include duplicate filings, attachments, and self-mentions. "
        "Today's index can differ from what was searchable historically. Filing dates "
        "can lag the public release. This test covers one signal, without the "
        "materiality, independent corroboration, or consensus checks of a full alert.", "",
    ]
    if errors:
        lines += ["## Data errors", "", *(f"- {error}" for error in errors), ""]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    write_csv(
        output / "events.csv",
        ("ticker", "period", "anchor", "group", "hits", "prior_hits", "yoy_ratio",
         "status", "earnings", "entry", "exit", "stock_return", "excess_return"),
        (
            (row.ticker, row.period, row.anchor, "signal" if row.signal else "baseline",
             row.signal.current if row.signal else None, row.signal.prior if row.signal else None,
             row.signal.ratio if row.signal else None, row.status, row.earnings, row.entry,
             row.exit, row.stock_return, row.excess_return)
            for row in outcomes
        ),
    )
