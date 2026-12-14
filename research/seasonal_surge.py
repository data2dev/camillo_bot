"""Score the seasonal-surge Google Trends test registered on Dec 14, 2026.

Rule: research/seasonal-surge-2026-12-14.md. Inputs: monthly Trends CSVs in
research/data/seasonal_surge. Revenue and earnings dates come from SEC EDGAR,
prices from Yahoo Finance (via yfinance), so run it where both are reachable.
"""
import csv
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from utils.http import JsonClient  # noqa: E402

DATA = ROOT / "data" / "seasonal_surge"
OUT = ROOT / "data" / "seasonal_surge_results"
SURGE, SLUMP = 1.25, 0.80

CIKS = {
    "OC": 1370946, "CSL": 790051, "BECN": 1124941, "QXO": 1236275, "GNRC": 1474735,
    "WSO": 105016, "LII": 1069202, "CARR": 1783180, "POOL": 945841, "TTC": 737758,
}
# (theme, files, windows as (first month, last month), tickers)
THEMES = [
    ("Roofing", ["ROOF_hail-damage", "ROOF_roof-replacement", "ROOF_roof-leak"],
     [(4, 6), (7, 9)], ["OC", "CSL", "BECN/QXO"]),
    ("Generators", ["GNRC_power-outage", "GNRC_whole-house-generator"], [(7, 9)], ["GNRC"]),
    ("HVAC", ["HVAC_ac-repair", "HVAC_ac-not-cooling"], [(4, 6), (7, 9)], ["WSO", "LII", "CARR"]),
    ("Pool", ["POOL_pool-chemicals"], [(4, 6)], ["POOL"]),
    ("Snow", ["TTC_snow-blower"], [(11, 1)], ["TTC"]),
]
REVENUE_TAGS = [
    "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet", "SalesRevenueGoodsNet", "RevenueFromContractWithCustomerIncludingAssessedTax",
]


def load_trends(name):
    with open(DATA / f"{name}.csv", newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle))
    start = next(i for i, row in enumerate(rows) if row and row[0] == "Month")
    series = {}
    for row in rows[start + 1:]:
        if not row or not row[0]:
            continue
        year, month = map(int, row[0].split("-"))
        series[(year, month)] = sum(0.0 if v.strip() == "<1" else float(v) for v in row[1:])
    return series


def window_months(season_year, window):
    first, last = window
    if first <= last:
        return [(season_year, m) for m in range(first, last + 1)]
    # Wraps the year end: Nov-Jan of season Y means Nov/Dec of Y-1 and Jan of Y.
    return [(season_year - 1, m) for m in range(first, 13)] + [(season_year, m) for m in range(1, last + 1)]


def window_end(season_year, window):
    year, month = window_months(season_year, window)[-1]
    return date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)


def season_yoy(series, season_year, window):
    now = [series.get(k) for k in window_months(season_year, window)]
    before = [series.get(k) for k in window_months(season_year - 1, window)]
    if None in now or None in before:
        return None
    prior = sum(before) / len(before)
    return (sum(now) / len(now)) / prior if prior else None


def spearman(xs, ys):
    def ranks(values):
        order = sorted(range(len(values)), key=values.__getitem__)
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return result
    if len(xs) < 3:
        return None
    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx) ** 0.5
    vy = sum((b - my) ** 2 for b in ry) ** 0.5
    return cov / (vx * vy) if vx and vy else None


class Sec:
    def __init__(self):
        contact = os.environ["SEC_CONTACT_EMAIL"].strip()
        self.client = JsonClient(Path(".cache/sec"), f"Camillo Bot Research {contact}")

    def quarters(self, cik):
        """{quarter end date: revenue} for 3-month periods, with Q4 derived from the fiscal year."""
        facts = self.client.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
        gaap = facts["facts"].get("us-gaap", {})
        periods = {}
        for tag in REVENUE_TAGS:  # earlier tags win; within a tag, the latest filing wins
            found = {}
            for item in gaap.get(tag, {}).get("units", {}).get("USD", []):
                if "start" not in item:
                    continue
                key = (date.fromisoformat(item["start"]), date.fromisoformat(item["end"]))
                if key not in found or item["filed"] >= found[key][1]:
                    found[key] = (item["val"], item["filed"])
            for key, value in found.items():
                periods.setdefault(key, value)
        quarters = {}
        for (start, end), (value, _) in periods.items():
            if 80 <= (end - start).days <= 100:
                quarters[end] = value
        for (start, end), (value, _) in periods.items():
            if 350 <= (end - start).days <= 380 and end not in quarters:
                inside = [v for e, v in quarters.items()
                          if start + timedelta(days=70) <= e <= end - timedelta(days=60)]
                if len(inside) == 3:
                    quarters[end] = value - sum(inside)
        return facts.get("entityName", "?"), quarters

    def report_dates(self, cik):
        sub = self.client.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        tables = [sub["filings"]["recent"]]
        tables += [self.client.get(f"https://data.sec.gov/submissions/{f['name']}") for f in sub["filings"]["files"]]
        dates = set()
        for t in tables:
            for form, items, filed in zip(t["form"], t["items"], t["filingDate"]):
                if form == "8-K" and "2.02" in items.replace(";", ",").split(","):
                    dates.add(date.fromisoformat(filed))
        return sorted(dates)


def closes(ticker):
    import yfinance as yf
    frame = yf.Ticker(ticker).history(start="2016-06-01", end="2026-12-14", auto_adjust=True)
    return {i.date(): float(v) for i, v in frame["Close"].items() if v == v and v > 0}


def trading_day_on_or_after(days, target, offset=0):
    after = [d for d in days if d >= target]
    return after[offset] if len(after) > offset else None


def ticker_for(label, season_year, window):
    if label != "BECN/QXO":
        return label
    return "BECN" if season_year <= 2024 else "QXO"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sec = Sec()
    tickers = sorted(CIKS)
    revenue, reports, names, prices = {}, {}, {}, {}
    for t in tickers:
        names[t], revenue[t] = sec.quarters(CIKS[t])
        reports[t] = sec.report_dates(CIKS[t])
    for t in tickers + ["SPY"]:
        try:
            prices[t] = closes(t)
        except Exception as error:  # BECN was delisted in 2025; record and carry on
            print(f"no prices for {t}: {error}")
            prices[t] = {}
    spy_days = sorted(prices["SPY"])

    rows = []
    for theme, files, windows, labels in THEMES:
        for name in files:
            series = load_trends(name)
            for window in windows:
                for year in range(2017, 2027):
                    yoy = season_yoy(series, year, window)
                    if yoy is None:
                        continue
                    end = window_end(year, window)
                    for label in labels:
                        t = ticker_for(label, year, window)
                        if t == "CARR" and end < date(2020, 6, 30):
                            continue
                        q_end = next((e for e in sorted(revenue[t]) if abs((e - end).days) <= 10), None)
                        growth = None
                        if q_end:
                            prior = next((e for e in revenue[t] if abs((q_end - e).days - 364) <= 10), None)
                            if prior and revenue[t][prior]:
                                growth = revenue[t][q_end] / revenue[t][prior] - 1
                        if t == "QXO" and end < date(2026, 7, 1):
                            growth = None  # Beacon joined QXO on Apr 29, 2025: growth not comparable yet
                        report = next((d for d in reports[t] if end < d <= end + timedelta(days=120)), None)
                        entry = trading_day_on_or_after(spy_days, end + timedelta(days=1), 2)
                        exit_ = trading_day_on_or_after(spy_days, report + timedelta(days=1)) if report else None
                        excess = None
                        p = prices[t]
                        if entry and exit_ and entry < exit_ and entry in p and exit_ in p:
                            stock = p[exit_] / p[entry] - 1
                            spy = prices["SPY"][exit_] / prices["SPY"][entry] - 1
                            excess = stock - spy
                        rows.append({
                            "theme": theme, "file": name, "window": f"{window[0]}-{window[1]}",
                            "season": year, "ticker": t, "search_yoy": round(yoy, 3),
                            "call": "surge" if yoy >= SURGE else "slump" if yoy <= SLUMP else "neutral",
                            "quarter_end": q_end and q_end.isoformat(),
                            "revenue_growth": None if growth is None else round(growth, 4),
                            "report": report and report.isoformat(),
                            "entry": entry and entry.isoformat(), "exit": exit_ and exit_.isoformat(),
                            "excess_vs_spy": None if excess is None else round(excess, 4),
                        })

    with open(OUT / "rows.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    def summary(subset):
        rev = [(r["search_yoy"], r["revenue_growth"]) for r in subset if r["revenue_growth"] is not None]
        rho = spearman([a for a, _ in rev], [b for _, b in rev])
        out = {"n_revenue": len(rev), "spearman_revenue": None if rho is None else round(rho, 3)}
        for call in ("surge", "neutral", "slump"):
            ex = [r["excess_vs_spy"] for r in subset if r["call"] == call and r["excess_vs_spy"] is not None]
            out[call] = {"n": len(ex), "mean_excess": round(sum(ex) / len(ex), 4) if ex else None,
                         "beat_spy": sum(e > 0 for e in ex)}
        out["pass"] = bool(
            rho is not None and rho >= 0.30 and out["surge"]["n"] and out["slump"]["n"]
            and out["surge"]["mean_excess"] > 0
            and out["surge"]["mean_excess"] > out["slump"]["mean_excess"]
            and out["surge"]["beat_spy"] / out["surge"]["n"] > out["slump"]["beat_spy"] / out["slump"]["n"]
        )
        return out

    result = {"entities": names, "themes": {}, "by_file": {}, "by_ticker": {}, "themes_excl_2022": {}}
    for theme, files, _, _ in THEMES:
        subset = [r for r in rows if r["theme"] == theme]
        result["themes"][theme] = summary(subset)
        result["themes_excl_2022"][theme] = summary([r for r in subset if r["season"] != 2022])
        for name in files:
            result["by_file"][name] = summary([r for r in subset if r["file"] == name])
        for t in sorted({r["ticker"] for r in subset}):
            result["by_ticker"][f"{theme}:{t}"] = summary([r for r in subset if r["ticker"] == t])
    (OUT / "summary.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
