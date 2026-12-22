"""Pure logic for the walk-forward test. No network access, so it is covered by offline tests."""

import csv
import io
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from statistics import mean
from urllib.parse import quote

# ---------------------------------------------------------------- calendar


def is_session(day: date, holidays: set[date]) -> bool:
    return day.weekday() < 5 and day not in holidays


def previous_session(day: date, holidays: set[date]) -> date:
    day -= timedelta(days=1)
    while not is_session(day, holidays):
        day -= timedelta(days=1)
    return day


def sessions_between(start: date, end: date, holidays: set[date]) -> int:
    """Number of sessions after start up to and including end."""
    count, day = 0, start
    while day < end:
        day += timedelta(days=1)
        count += is_session(day, holidays)
    return count


def parse_market_cap(text: str | None) -> float | None:
    digits = re.sub(r"[^0-9.]", "", text or "")
    return float(digits) if digits else None


def parse_alpha_vantage(text: str) -> dict[date, list[dict]]:
    """Alpha Vantage EARNINGS_CALENDAR CSV -> {report date: [Nasdaq-shaped rows]}."""
    if not text.lstrip().startswith("symbol"):
        raise ValueError(f"Alpha Vantage did not return a calendar: {text.strip()[:200]}")
    by_day: dict[date, list[dict]] = {}
    for row in csv.DictReader(io.StringIO(text)):
        try:
            day = date.fromisoformat(row["reportDate"])
        except (KeyError, ValueError):
            continue
        by_day.setdefault(day, []).append({"symbol": row.get("symbol", ""), "name": row.get("name", ""),
                                           "marketCap": "", "time": row.get("timeOfTheDay", "")})
    return by_day


def is_consumer(sic: str | int | None, ranges) -> bool:
    try:
        code = int(sic)
    except (TypeError, ValueError):
        return False
    return any(low <= code <= high for low, high in ranges)


# ---------------------------------------------------------------- products


LEGAL_SUFFIX = re.compile(r",?\s+(Inc\.?|Incorporated|Corporation|Corp\.?|Co\.|Company|Ltd\.?|plc|PLC|N\.V\.|S\.A\.)$")


def trends_term(title: str) -> str:
    """Wikipedia title to a plain search term: drop a trailing '(company)' and a legal suffix like ', Inc.'."""
    term = re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()
    return LEGAL_SUFFIX.sub("", term).strip() or term


def choose_articles(views_by_title: dict[str, int], max_articles: int, min_share: float) -> list[str]:
    """Top article by views, plus others with at least min_share of its views, up to max_articles."""
    ranked = sorted(((v, t) for t, v in views_by_title.items() if v > 0), key=lambda x: (-x[0], x[1]))
    if not ranked:
        return []
    top = ranked[0][0]
    return [title for views, title in ranked[:max_articles] if views >= min_share * top]


# ---------------------------------------------------------------- Wikipedia rule


def wiki_yoy(views: dict[date, int], last_day: date):
    """28-day mean ending last_day vs the same 28 days 365 days earlier (as in backtest/wikipedia.py)."""
    current = mean(views.get(last_day - timedelta(days=k), 0) for k in range(28))
    prior_end = last_day - timedelta(days=365)
    prior = mean(views.get(prior_end - timedelta(days=k), 0) for k in range(28))
    return current, prior, (current / prior if prior > 0 else None)


# ---------------------------------------------------------------- Google Trends rule


def trends_range(entry: date, days: int) -> tuple[date, date]:
    end = entry - timedelta(days=1)
    return end - timedelta(days=days - 1), end


def trends_url(terms: list[str], start: date, end: date) -> str:
    q = ",".join(quote(term) for term in terms)
    return f"https://trends.google.com/trends/explore?date={start}%20{end}&geo=US&q={q}"


def _parse_day(text: str) -> date | None:
    text = text.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y-%m"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_value(text: str) -> float:
    text = text.strip()
    if text.startswith("<"):
        return 0.0
    return float(text) if text else 0.0


def parse_trends_csv(text: str) -> dict[date, float]:
    """Weekly Google Trends Explore export -> {week start: summed value over all term columns}.

    Handles the classic export (a 'Category: All categories' line, a blank line, then 'Week,...')
    and newer exports whose first column is 'Time'. '<1' counts as 0.
    """
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    header = next((i for i, row in enumerate(rows)
                   if row and row[0].strip().lower() in {"week", "time", "day", "date"}), None)
    if header is None:
        raise ValueError("No Week/Time header row found in the Trends file")
    series = {}
    for row in rows[header + 1:]:
        if len(row) < 2:
            continue
        day = _parse_day(row[0])
        if day is None:
            continue
        series[day] = sum(_parse_value(cell) for cell in row[1:])
    if not series:
        raise ValueError("The Trends file has no data rows")
    return series


def trends_yoy(series: dict[date, float], range_end: date):
    """Mean of the last 4 complete weeks vs the 4 weeks starting exactly 52 weeks earlier."""
    complete = sorted(day for day in series if day + timedelta(days=6) <= range_end)
    if len(complete) < 4:
        raise ValueError("Fewer than 4 complete weeks in the Trends file")
    last4 = complete[-4:]
    if any(b - a != timedelta(days=7) for a, b in zip(last4, last4[1:])):
        raise ValueError("The Trends file is not weekly; use a range of about 400 days")
    prior_days = [day - timedelta(weeks=52) for day in last4]
    missing = [day for day in prior_days if day not in series]
    if missing:
        raise ValueError(f"The Trends file lacks the weeks starting {missing[0]} a year earlier")
    current = mean(series[d] for d in last4)
    prior = mean(series[d] for d in prior_days)
    return current, prior, (current / prior if prior > 0 else None), last4[-1]


# ---------------------------------------------------------------- Trending Now RSS

HT = "{https://trends.google.com/trending/rss}"


def parse_rss(text: str) -> list[dict]:
    root = ET.fromstring(text)
    items = []
    for item in root.iter("item"):
        news = [n.findtext(f"{HT}news_item_title", default="") for n in item.findall(f"{HT}news_item")]
        items.append({
            "title": item.findtext("title", default="").strip(),
            "approx_traffic": item.findtext(f"{HT}approx_traffic", default="").strip(),
            "pub_date": item.findtext("pubDate", default="").strip(),
            "news": " | ".join(n.strip() for n in news if n.strip()),
        })
    return items


def rss_matches(item: dict, terms: list[str]) -> list[str]:
    """Terms that appear as whole words in a trending search or its news headlines."""
    haystack = f"{item['title']} {item['news']}".lower()
    found = []
    for term in terms:
        pattern = r"(?<![\w])" + re.escape(term.lower()) + r"(?![\w])"
        if term and re.search(pattern, haystack):
            found.append(term)
    return found
