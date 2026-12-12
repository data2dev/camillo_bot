import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean

from backtest.sec import evaluation_periods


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


def signal_quality(rows):
    baselines = defaultdict(list)
    signals = []
    for row in rows:
        if row.excess_return is None:
            continue
        if row.signal:
            signals.append(row)
        else:
            baselines[row.ticker].append(row.excess_return)
    ticker_baselines = {ticker: mean(returns) for ticker, returns in baselines.items()}
    matched = [
        row.excess_return - ticker_baselines[row.ticker]
        for row in signals if row.ticker in ticker_baselines
    ]
    return (
        len({row.ticker for row in signals}),
        f"{sum(row.stock_return > 0 for row in signals)}/{len(signals)}" if signals else "—",
        f"{sum(row.excess_return > 0 for row in signals)}/{len(signals)}" if signals else "—",
        len(matched),
        format_percent(mean(matched) if matched else None),
    )


def write_report(output, settings, cases, outcomes, errors, sources):
    output.mkdir(parents=True, exist_ok=True)
    stage = "Partial run" if errors else "Completed run"
    periods = evaluation_periods(settings)
    period_dates = ", ".join(f"{label} from {day}" for label, day in periods.items())
    lines = [
        "# SEC mention backtest", "",
        f"**{stage}.** Inputs: {sources}. Data cutoff: {settings['as_of']}.", "",
        f"Evaluation: {period_dates}, through {settings['evaluation_end']}. "
        "Trades that exit in a later period are excluded from returns. "
        f"Cohort size: {len(cases)}. The cases were selected retrospectively.", "",
        "## Results", "",
        "| Period | Group | Observations | Scored | Positive excess returns | Mean excess return |",
        "|---|---|---:|---:|---:|---:|",
    ]
    by_period = {
        period: [row for row in outcomes if row.period == period] for period in periods
    }
    for period, period_rows in by_period.items():
        for is_signal, label in ((True, "SEC signals"), (False, "Other months (baseline)")):
            rows = [row for row in period_rows if (row.signal is not None) == is_signal]
            lines.append(f"| {period} | {label} | {summary(rows)} |")
    lines += [
        "", "## Signal quality", "",
        "| Period | Tickers with scored signals | Positive stock returns | Beat benchmark | "
        "Signals with same-ticker baseline | Mean lift over same-ticker baseline |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for period, period_rows in by_period.items():
        quality = " | ".join(str(value) for value in signal_quality(period_rows))
        lines.append(f"| {period} | {quality} |")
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
        "Same-ticker lift subtracts the mean benchmark-adjusted return in other months "
        "for the same stock and period from each scored signal. A small selected sample and overlapping "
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
