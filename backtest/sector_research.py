import csv
from collections import defaultdict
from datetime import date
from math import isfinite
from statistics import mean, median

from backtest.report import format_percent, write_csv
from signals.trends import shift_month

REGIMES = ("Recession", "Labor slowdown", "Other months", "Labor data unavailable")
DIRECT_TECH = "Information Technology"
OTHER = "Other industries"
SUMMARY_FIELDS = (
    "panel", "group", "value", "regime", "issuer_months", "eligible_months", "scanned_months",
    "cap_unverified_months", "signals", "scored", "wins", "scored_issuers", "scored_signal_months",
    "mean_excess_return", "median_excess_return", "worst_drawdown", "sample", "mean_stock_return",
)


def historical_exclusions(coverage, trades, config):
    """Rank January S&P members in years without pinned top-ten exclusions."""
    january = defaultdict(list)
    missing_years = {year for year, excluded in config["exclude_ciks"].items() if not excluded}
    for row in coverage:
        month = date.fromisoformat(row["month"])
        if month.month == 1 and month.year in missing_years:
            january[month.year].append(row)

    audit, exclusions = [], {}
    for year in sorted(missing_years):
        members = january[year]
        caps = {
            row["cik"]: float(row["market_cap"]) for row in members
            if row["cik"] and row.get("market_cap")
        }
        ranked = sorted(caps, key=lambda cik: (-caps[cik], int(cik)))
        exclusions[year] = set(ranked[:10]) if len(ranked) >= 10 else None
        audit.append((year, len(members), len(caps), " ".join(ranked[:10]) if len(ranked) >= 10 else ""))

    suppressed = set()
    for row in coverage:
        year = int(row["month"][:4])
        if year not in exclusions:
            continue
        excluded = exclusions[year]
        if excluded is None and row["eligibility"] == "eligible":
            row.update(eligibility="top_ten_unverified", signal_status="out_of_scope",
                       detail="Fewer than ten January issuers have prior-year-end cap estimates")
        elif excluded is not None and row["cik"] in excluded:
            row.update(eligibility="top_ten_excluded", signal_status="out_of_scope")
        else:
            continue
        suppressed.add((row["ticker"], row["cik"], row["month"]))
    return [
        row for row in trades if (row["ticker"], row["cik"], row["signal_date"]) not in suppressed
    ], audit


def load_sahm_series(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not {"observation_date", "SAHMREALTIME"}.issubset(reader.fieldnames or ()):
            raise ValueError("Expected a FRED CSV with observation_date and SAHMREALTIME columns")
        result = {}
        for row in reader:
            month = date.fromisoformat(row["observation_date"])
            if month.day != 1 or month in result:
                raise ValueError(f"Invalid or duplicate SAHMREALTIME month: {month}")
            raw = row["SAHMREALTIME"]
            value = float(raw) if raw not in {".", ""} else None
            if value is not None and not isfinite(value):
                raise ValueError(f"Non-finite SAHMREALTIME value: {month}")
            result[month] = value
    if not any(value is not None for value in result.values()):
        raise ValueError("The FRED snapshot contains no usable SAHMREALTIME observations")
    return result


def regime(day, series, config):
    day = date.fromisoformat(day)
    if config["recession_start"] <= day <= config["recession_end"]:
        return REGIMES[0]
    reference = shift_month(day.replace(day=1), -2)
    value = series.get(reference)
    if value is None:
        return REGIMES[3]
    return REGIMES[1] if value >= config["slowdown_threshold"] else REGIMES[2]


def summarize(members, signals, *, entry_only=False):
    scored = [row for row in signals if row["status"] == "scored"]
    issuers = len({row["cik"] for row in scored})
    signal_months = len({row["signal_date"] for row in scored})
    stock_returns = [float(row["stock_return"]) for row in scored]
    excess = [float(row["excess_return"]) for row in scored]
    drawdowns = [float(row["max_drawdown"]) for row in scored if row["max_drawdown"]]
    sample = "Descriptive" if len(scored) >= 20 and issuers >= 5 and signal_months >= 4 else "Sparse"
    coverage = (None,) * 4 if entry_only else (
        len(members),
        sum(row["eligibility"] == "eligible" for row in members),
        sum(row["eligibility"] == "eligible" and row["signal_status"] != "unscanned" for row in members),
        sum(row["eligibility"] == "cap_unverified" for row in members),
    )
    return (
        *coverage, None if entry_only else len(signals), len(scored), sum(int(row["win"]) for row in scored),
        issuers, signal_months, mean(excess) if excess else None, median(excess) if excess else None,
        min(drawdowns) if drawdowns else None, sample, mean(stock_returns) if stock_returns else None,
    )


def research_report(output, coverage, trades, series, config, exclusion_audit):
    tags = {str(cik): tag for cik, tag in config["tech_adjacent"].items()}
    transfer_start = config["transfer_start"].isoformat()
    results = defaultdict(lambda: ([], []))
    trade_audit = []

    def assign(row, day, side, entry=None):
        sector = row["sector"] or "Unknown"
        tag = tags.get(row["cik"])
        adjacency = tag["group"] if tag else DIRECT_TECH if sector == DIRECT_TECH else OTHER
        signal_regime = regime(day, series, config)
        comparison = "Tagged supplier" if tag else "Untagged"
        if day >= transfer_start:
            year = day[:4]
            keys = [
                ("Transfer", "Overall", "All", ""),
                ("Transfer", "Sector", sector, ""),
                ("Transfer", "Industry group", adjacency, ""),
                ("Transfer", "Sector and supplier", f"{sector} / {comparison}", ""),
                ("Transfer", "Signal year", year, ""),
                ("Transfer", "Sector by year", f"{sector} / {year}", ""),
                ("Transfer", "Industry group by year", f"{adjacency} / {year}", ""),
            ]
            if tag:
                keys.append(("Transfer", "Named issuer", tag["ticker"], ""))
            for key in keys:
                results[key][side].append(row)
        for group, value in (("Overall", "All"), ("Sector", sector), ("Industry group", adjacency)):
            results["Signal regime", group, value, signal_regime][side].append(row)
            if entry:
                results["Entry regime", group, value, entry][side].append(row)

    for row in coverage:
        assign(row, row["month"], 0)
    for row in trades:
        entry = regime(row["entry_date"], series, config) if row.get("entry_date") else ""
        exit_regime = regime(row["exit_date"], series, config) if row.get("exit_date") else ""
        if row["status"] != "cap_unverified":
            assign(row, row["signal_date"], 1, entry if row["status"] == "scored" else None)
        tag = tags.get(row["cik"], {})
        trade_audit.append((
            *(row.get(field) for field in ("ticker", "cik", "sector", "signal_date", "entry_date", "exit_date", "status")),
            tag.get("group"), regime(row["signal_date"], series, config), entry, exit_regime,
            *(row.get(field) for field in ("win", "stock_return", "excess_return", "max_drawdown")),
        ))

    # Keep zero-trade panels visible, including named suppliers absent from the index.
    for tag in tags.values():
        results["Transfer", "Named issuer", tag["ticker"], ""]
    for panel in ("Signal regime", "Entry regime"):
        groups = {(group, value) for current, group, value, _ in results if current == "Signal regime"}
        for group, value in groups | {("Overall", "All")}:
            for label in REGIMES:
                results[panel, group, value, label]

    records = [
        (*key, *summarize(members, signals, entry_only=key[0] == "Entry regime"))
        for key, (members, signals) in sorted(results.items())
    ]
    write_csv(output / "sector_regime_results.csv", SUMMARY_FIELDS, records)
    write_csv(output / "sector_regime_trades.csv", (
        "ticker", "cik", "sector", "signal_date", "entry_date", "exit_date", "status",
        "supplier_group", "signal_regime", "entry_regime", "exit_regime",
        "win", "stock_return", "excess_return", "max_drawdown",
    ), trade_audit)
    write_csv(output / "early_top_ten.csv", (
        "signal_year", "january_issuer_months", "ranked_issuers", "excluded_ciks_in_rank_order",
    ), exclusion_audit)

    lines = [
        "## Sector transfer and economic regimes", "",
        f"Transfer uses signals dated {transfer_start} onward. Regime panels use the full sample.",
        "All panels use the fixed 1.50× two-month rule, $10B+ verified prior-year-end cap, "
        "the short earnings hold and RSP.",
        "The fixed supplier list uses issuer CIK and retrospective business roles. It overlaps GICS sectors. "
        "Coverage requires historical S&P 500 membership. Other issuers in the same sectors "
        "are available in the sector-and-supplier rows of the CSV.", "",
        "The recession label covers March–April 2020 under the NBER peak-to-trough month convention. "
        f"Outside those dates, a real-time Sahm indicator of at least {config['slowdown_threshold']:.2f} "
        "percentage points flags labor deterioration. Each date uses the observation two months earlier "
        "to allow for publication. The slowdown cutoff is a research definition. "
        "Months with missing observations retain a separate labor-data-unavailable label.",
        "Signal-regime rows measure signal production and subsequent trade results. Entry-regime rows "
        "measure scored trades entered during each regime. Entry and exit can fall in different regimes.", "",
        "Sparse rows have fewer than 20 scored trades, five scored issuers, or four scored signal months. "
        "Even larger rows are descriptive. Shared earnings dates and the single observed recession limit inference.",
        "The 2020–23 top-ten screen ranks available January members by estimated prior-year-end cap. "
        "Missing valuations and share-class estimates can change the rank. Later years use the pinned exclusions.",
        "",
        "| Panel | Group | Regime | Eligible months | Signals | Wins / scored | Issuers | "
        "Mean stock return | Mean vs. RSP | Sample |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for record in records:
        panel, group, value, label = record[:4]
        if panel == "Transfer" and group not in {"Sector", "Industry group", "Named issuer", "Overall"}:
            continue
        if panel != "Transfer" and group != "Overall" and (group, value) != ("Sector", DIRECT_TECH):
            continue
        row = dict(zip(SUMMARY_FIELDS, record, strict=True))
        eligible, signals = row["eligible_months"], row["signals"]
        eligible_text = "—" if eligible is None else str(eligible)
        signal_text = "—" if signals is None else str(signals)
        lines.append(
            f"| {panel} | {value} | {label or '—'} | {eligible_text} | {signal_text} | "
            f"{row['wins']}/{row['scored']} | {row['scored_issuers']} | "
            f"{format_percent(row['mean_stock_return'])} | {format_percent(row['mean_excess_return'])} | "
            f"{row['sample']} |"
        )
    return [*lines, ""]
