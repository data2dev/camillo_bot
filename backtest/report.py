import csv
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from backtest.sec import evaluation_periods
from backtest.walk_forward import annual_decisions, is_win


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


def win_summary(rows):
    scored = [row for row in rows if row.status == "scored"]
    wins = sum(is_win(row) for row in scored)
    count = f"{wins}/{len(scored)}" if scored else "—"
    return f"{len(rows)} | {count}"


def walk_forward_report(output, settings, outcomes_by_ratio):
    config = settings["walk_forward"]
    fixed_ratio = settings["min_yoy_ratio"]
    decisions = list(annual_decisions(
        outcomes_by_ratio, first_year=config["start"].year,
        last_year=settings["evaluation_end"].year, fixed_ratio=fixed_ratio,
        min_scored=config["min_completed_signals"],
    ))
    signal_rows = {
        ratio: [row for row in rows if row.signal] for ratio, rows in outcomes_by_ratio.items()
    }
    lines = [
        "## Annual recalibration", "",
        f"Each January, rank the configured ratios ({', '.join(map(str, config['ratios']))}) "
        "by a Wilson lower bound on the pooled historical win rate. An eligible ratio needs "
        f"at least {config['min_completed_signals']} scored signals with exits before January 1. "
        f"Use {fixed_ratio}× if none qualify and favor it on exact ties. Track each ratio's "
        "signal episodes continuously across year boundaries. A win requires both a positive "
        "stock return and a return above the benchmark. Overlapping trades can be correlated.", "",
        "| Signal quarter | Ratio | Fixed signals | Fixed wins/scored | "
        "Recalibrated signals | Recalibrated wins/scored |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    all_fixed, all_adaptive = [], []
    for decision in decisions:
        fixed = [row for row in signal_rows[fixed_ratio] if row.anchor.year == decision.year]
        adaptive = [row for row in signal_rows[decision.ratio] if row.anchor.year == decision.year]
        all_fixed.extend(fixed)
        all_adaptive.extend(adaptive)
        last_quarter = (
            (settings["evaluation_end"].month - 1) // 3 + 1
            if decision.year == settings["evaluation_end"].year else 4
        )
        for quarter in range(1, last_quarter + 1):
            fixed_rows = [row for row in fixed if (row.anchor.month - 1) // 3 + 1 == quarter]
            adaptive_rows = [row for row in adaptive if (row.anchor.month - 1) // 3 + 1 == quarter]
            lines.append(
                f"| {decision.year} Q{quarter} | {decision.ratio}× | "
                f"{win_summary(fixed_rows)} | {win_summary(adaptive_rows)} |"
            )
    lines += [f"| Total | — | {win_summary(all_fixed)} | {win_summary(all_adaptive)} |", ""]
    write_csv(
        output / "annual_thresholds.csv",
        ("year", "ratio", "training_wins", "training_scored"),
        ((item.year, item.ratio, item.training_wins, item.training_scored) for item in decisions),
    )
    write_csv(
        output / "threshold_signals.csv",
        ("ratio", "ticker", "signal_date", "status", "exit", "stock_return", "excess_return"),
        (
            (ratio, row.ticker, row.anchor, row.status, row.exit, row.stock_return, row.excess_return)
            for ratio, rows in signal_rows.items() for row in rows
        ),
    )
    return lines


def first_signals_by_earnings(rows):
    events = {}
    for row in sorted(rows, key=lambda row: row.anchor):
        if row.signal and row.earnings:
            events.setdefault((row.ticker, row.earnings), row)
    return events


def sensitivity_report(output, periods, outcomes, sensitivity_outcomes, baseline_label="Original"):
    fixed = first_signals_by_earnings(outcomes)
    lines = [
        "## Sensitivity to looser screens", "",
        "Growth and persistence vary by rule. "
        "A win requires a positive stock return and a return above the benchmark.", "",
        "| Period | Rule | Signals | Wins/scored | Mean excess return |",
        "|---|---|---:|---:|---:|",
    ]
    for period in periods:
        for label, outcomes_for_rule in ((baseline_label, outcomes), *sensitivity_outcomes.items()):
            rows = [row for row in outcomes_for_rule if row.signal and row.period == period]
            scored = [row.excess_return for row in rows if row.status == "scored"]
            average = format_percent(mean(scored) if scored else None)
            lines.append(f"| {period} | {label} | {win_summary(rows)} | {average} |")

    lines += [
        "", "Events are matched on ticker and next earnings filing across the full replay. "
        "Use the earliest signal per event and rule. Positive lead gain means the variant "
        "fired earlier. Signals without a matched earnings date are counted above.", "",
        "| Period | Rule | New earnings events | New wins/scored | "
        "Shared events | Shared events flagged earlier | Median lead gain (days) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    event_rows = []
    for label, outcomes_for_rule in sensitivity_outcomes.items():
        events = first_signals_by_earnings(outcomes_for_rule)
        for period in periods:
            period_events = {key: row for key, row in events.items() if row.period == period}
            new = [row for key, row in period_events.items() if key not in fixed]
            gains = [(fixed[key].anchor - row.anchor).days for key, row in period_events.items() if key in fixed]
            earlier = sum(gain > 0 for gain in gains)
            lead = f"{median(gains):+.1f}" if gains else "—"
            lines.append(
                f"| {period} | {label} | {win_summary(new)} | {len(gains)} | {earlier} | {lead} |"
            )
        for key, row in events.items():
            original = fixed.get(key)
            event_rows.append((
                label, row.period, row.ticker, row.earnings, row.anchor,
                original.anchor if original else None, row.status, row.stock_return, row.excess_return,
            ))
        for key, row in fixed.items():
            if key not in events:
                event_rows.append((
                    label, row.period, row.ticker, row.earnings, None, row.anchor,
                    "original_only", None, None,
                ))
    write_csv(
        output / "sensitivity_events.csv",
        ("rule", "period", "ticker", "earnings", "variant_signal", "original_signal",
         "status", "stock_return", "excess_return"),
        event_rows,
    )
    return [*lines, ""]


def growth_tier_report(output, periods, config, sensitivity_outcomes):
    thresholds = config["thresholds"]
    two_month_rule, three_month_rule = config["rules"]
    tiers = defaultdict(list)
    for rule in config["rules"]:
        for row in sensitivity_outcomes[rule]:
            if row.signal:
                tier = thresholds[bisect_right(thresholds, row.signal.sustained_ratio) - 1]
                tiers[rule, row.period, tier].append(row)
    lines = [
        "## Sustained growth tiers", "",
        "Each alert goes into one tier at its first trigger, using the lowest ratio in "
        "its qualifying streak. Each tier extends up to the next threshold. "
        "The 1.50× tier includes all higher ratios. A win makes money and beats SPY.", "",
        "| Period | Screen | Tier | Signals | Wins/scored | Mean excess return |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for period in periods:
        for rule in config["rules"]:
            for tier in thresholds:
                rows = tiers[rule, period, tier]
                scored = [row.excess_return for row in rows if row.status == "scored"]
                average = format_percent(mean(scored) if scored else None)
                lines.append(f"| {period} | {rule} | {tier:.2f}× | {win_summary(rows)} | {average} |")
    write_csv(
        output / "growth_tiers.csv",
        ("rule", "period", "tier", "ticker", "signal_date", "sustained_ratio",
         "earnings", "status", "stock_return", "excess_return"),
        (
            (rule, period, tier, row.ticker, row.anchor, row.signal.sustained_ratio,
             row.earnings, row.status, row.stock_return, row.excess_return)
            for (rule, period, tier), rows in tiers.items() for row in rows
        ),
    )

    two_month = first_signals_by_earnings(sensitivity_outcomes[two_month_rule])
    three_month = first_signals_by_earnings(sensitivity_outcomes[three_month_rule])
    lines += [
        "", "## Waiting for a third month", "",
        "Compare the first alert for each ticker and earnings filing at 1.25×. "
        "Shared events are grouped by the two-month signal date.", "",
        "| Period | Two-month events | Also flagged at three months | "
        "Median extra wait (days) | Three-month-only events |",
        "|---|---:|---:|---:|---:|",
    ]
    for period in periods:
        events = {key: row for key, row in two_month.items() if row.period == period}
        waits = [(three_month[key].anchor - row.anchor).days for key, row in events.items() if key in three_month]
        three_only = sum(row.period == period and key not in two_month for key, row in three_month.items())
        extra = f"{median(waits):.0f}" if waits else "—"
        lines.append(f"| {period} | {len(events)} | {len(waits)} | {extra} | {three_only} |")
    return [*lines, ""]


def research_signal_returns(rows, benchmark):
    lines = [
        "## Research-screen signal returns", "",
        f"| Signal date | Ticker | Earnings filing | Stock return | Return vs. {benchmark} | Status |",
        "|---|---|---|---:|---:|---|",
    ]
    for row in sorted((row for row in rows if row.signal), key=lambda row: (row.anchor, row.ticker)):
        stock = format_percent(row.stock_return)
        excess = format_percent(row.excess_return)
        lines.append(
            f"| {row.anchor} | {row.ticker} | {row.earnings or '—'} | "
            f"{stock} | {excess} | {row.status} |"
        )
    return [*lines, ""]


def write_report(output, settings, cases, outcomes, errors, sources, outcomes_by_ratio, sensitivity_outcomes):
    output.mkdir(parents=True, exist_ok=True)
    stage = "Partial run" if errors else "Completed run"
    periods = evaluation_periods(settings)
    period_dates = ", ".join(f"{label} from {day}" for label, day in periods.items())
    crossing_policy = (
        "Trades can exit after the signal period ends. "
        if "walk_forward" in settings else "Trades that exit in a later period are excluded from returns. "
    )
    lines = [
        "# SEC mention backtest", "",
        f"**{stage}.** Inputs: {sources}. Data cutoff: {settings['as_of']}.", "",
        f"Evaluation: {period_dates}, through {settings['evaluation_end']}. {crossing_policy}"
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
    if "walk_forward" in settings:
        lines += ["", *walk_forward_report(output, settings, outcomes_by_ratio)]
    if sensitivity_outcomes:
        label = (
            f"{settings['min_yoy_ratio']:.2f}× for {settings['persistence_months']} months"
            if "market_cap" in settings else "Original"
        )
        lines += ["", *sensitivity_report(output, periods, outcomes, sensitivity_outcomes, label)]
    if "growth_tiers" in settings:
        grid = settings["growth_tiers"]
        lines += ["", *growth_tier_report(output, periods, grid, sensitivity_outcomes)]
        lines += ["", *research_signal_returns(
            sensitivity_outcomes[grid["rules"][0]], settings["benchmark"],
        )]
    elif "market_cap" in settings:
        lines += ["", *research_signal_returns(outcomes, settings["benchmark"])]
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


def write_market_cap_report(output, settings, estimates):
    minimum, maximum = settings["minimum"], settings.get("maximum", float("inf"))
    bounds = (
        f"at least ${minimum:,.0f}" if maximum == float("inf")
        else f"between ${minimum:,.0f} and ${maximum:,.0f}"
    )
    exclusions = settings.get("excluded_issuers", {})
    lines = [
        "", "## Market-cap eligibility", "",
        f"Estimated caps on {settings['snapshot']} from last disclosed shares outstanding "
        f"and the closing price. Include companies worth {bounds}. "
        "The candidate list is retrospective and omits delisted companies.", "",
    ]
    if exclusions:
        lines += [f"Issuers excluded from the cohort: {', '.join(exclusions)}.", ""]
    lines += [
        "| Ticker | Estimated cap | Shares date | Filing date | Included |",
        "|---|---:|---|---|---|",
    ]
    for item in estimates:
        included = "Yes" if minimum <= item.market_cap <= maximum else "No"
        lines.append(
            f"| {item.ticker} | ${item.market_cap / 1_000_000:,.0f}M | {item.shares_date} | "
            f"{item.filing_date} | {included} |"
        )
    with (output / "report.md").open("a", encoding="utf-8") as report:
        report.write("\n".join([*lines, ""]))
    write_csv(
        output / "market_caps.csv",
        ("ticker", "snapshot", "shares", "shares_date", "filing_date", "close", "market_cap", "included"),
        (
            (row.ticker, row.snapshot, row.shares, row.shares_date, row.filing_date, row.close,
             row.market_cap, minimum <= row.market_cap <= maximum)
            for row in estimates
        ),
    )
