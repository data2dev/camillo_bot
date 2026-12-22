import json
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from backtest.wikipedia import window_features
from walkforward import rules, run

HOLIDAYS = {date(2026, 12, 25)}


def weekly_csv(start: date, values: list[float], header="Week") -> str:
    lines = ["Category: All categories", "", f"{header},Hoka: (United States),UGG: (United States)"]
    for i, value in enumerate(values):
        lines.append(f"{start + timedelta(weeks=i)},{value},{'<1' if i % 2 else 1}")
    return "\n".join(lines) + "\n"


class CalendarTests(unittest.TestCase):
    def test_previous_session_skips_weekends_and_holidays(self):
        self.assertEqual(rules.previous_session(date(2026, 12, 28), HOLIDAYS), date(2026, 12, 24))
        self.assertEqual(rules.previous_session(date(2026, 12, 17), HOLIDAYS), date(2026, 12, 16))

    def test_sessions_between_counts_sessions_after_start(self):
        self.assertEqual(rules.sessions_between(date(2026, 12, 11), date(2026, 12, 15), HOLIDAYS), 2)
        self.assertEqual(rules.sessions_between(date(2026, 12, 15), date(2026, 12, 15), HOLIDAYS), 0)

    def test_market_cap_and_sic(self):
        self.assertEqual(rules.parse_market_cap("$1,234,567"), 1234567.0)
        self.assertIsNone(rules.parse_market_cap("N/A"))
        ranges = [[5200, 5999], [2300, 2399]]
        self.assertTrue(rules.is_consumer("5812", ranges))
        self.assertFalse(rules.is_consumer("7372", ranges))
        self.assertFalse(rules.is_consumer("", ranges))

    def test_frozen_config_loads_with_core_terms(self):
        config = run.load_config()
        self.assertEqual(config["core"]["DECK"]["terms"], ["Hoka", "UGG"])
        self.assertEqual(config["rule"]["wiki_min_yoy"], 1.5)
        self.assertIn(date(2027, 11, 25), config["holidays"])


class ProductTests(unittest.TestCase):
    def test_terms_drop_disambiguators(self):
        self.assertEqual(rules.trends_term("Hoka (company)"), "Hoka")
        self.assertEqual(rules.trends_term("Olive Garden"), "Olive Garden")
        self.assertEqual(rules.trends_term("Nike, Inc."), "Nike")
        self.assertEqual(rules.trends_term("Walt Disney Company"), "Walt Disney")
        self.assertEqual(rules.trends_term("Company"), "Company")

    def test_choose_articles_keeps_top_and_close_runners_up(self):
        views = {"Darden Restaurants": 100, "Olive Garden": 1000, "LongHorn Steakhouse": 300,
                 "The Capital Grille": 200, "Bahama Breeze": 0}
        self.assertEqual(rules.choose_articles(views, 3, 0.25), ["Olive Garden", "LongHorn Steakhouse"])
        self.assertEqual(rules.choose_articles(views, 1, 0.25), ["Olive Garden"])
        self.assertEqual(rules.choose_articles({"A": 0}, 3, 0.25), [])


class RuleTests(unittest.TestCase):
    def test_wiki_yoy_matches_backtest_variant_4(self):
        last = date(2026, 12, 15)
        views = {last - timedelta(days=k): 100 + k for k in range(500)}
        current, prior, ratio = rules.wiki_yoy(views, last)
        features = window_features(views, last)
        self.assertAlmostEqual(current, features["yoy_mean28"])
        self.assertAlmostEqual(prior, features["yoy_prior28"])
        self.assertAlmostEqual(ratio, features["yoy_ratio"])

    def test_trends_range_matches_manual_check(self):
        # DECK_2023-05-25: entry 2023-05-24, range 2022-04-19 to 2023-05-23 in the registered table.
        self.assertEqual(rules.trends_range(date(2023, 5, 24), 400), (date(2022, 4, 19), date(2023, 5, 23)))
        url = rules.trends_url(["Hoka", "UGG"], date(2022, 4, 19), date(2023, 5, 23))
        self.assertEqual(url, "https://trends.google.com/trends/explore?date=2022-04-19%202023-05-23&geo=US&q=Hoka,UGG")

    def test_trends_yoy_sums_terms_and_skips_partial_week(self):
        start = date(2025, 11, 9)  # a Sunday
        values = [10.0] * 52 + [30.0] * 5  # weeks 52..56 are the recent ones
        text = weekly_csv(start, values)
        series = rules.parse_trends_csv(text)
        last_full = start + timedelta(weeks=55)
        range_end = last_full + timedelta(days=6)  # week 56 is partial at this range end
        current, prior, ratio, last_week = rules.trends_yoy(series, range_end)
        self.assertEqual(last_week, last_full)
        # Recent weeks 52..55 hold 30 plus the second column (1 or 0), prior weeks 0..3 hold 10 plus 1 or 0.
        self.assertAlmostEqual(current, 30.5)
        self.assertAlmostEqual(prior, 10.5)
        self.assertAlmostEqual(ratio, 30.5 / 10.5)

    def test_trends_parser_accepts_time_header_and_rejects_daily(self):
        start = date(2025, 11, 9)
        series = rules.parse_trends_csv(weekly_csv(start, [5.0] * 57, header="Time"))
        self.assertEqual(len(series), 57)
        daily = {start + timedelta(days=k): 1.0 for k in range(400)}
        with self.assertRaises(ValueError):
            rules.trends_yoy(daily, start + timedelta(days=399))
        with self.assertRaises(ValueError):
            rules.parse_trends_csv("nothing,here\n")


RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel>
<item><title>olive garden menu</title><ht:approx_traffic>20000+</ht:approx_traffic>
<pubDate>Mon, 14 Dec 2026 10:00:00 -0800</pubDate>
<ht:news_item><ht:news_item_title>Olive Garden adds a new pasta</ht:news_item_title></ht:news_item></item>
<item><title>gardening tips</title><ht:approx_traffic>5000+</ht:approx_traffic></item>
</channel></rss>"""


class RssTests(unittest.TestCase):
    def test_parse_and_match_whole_words(self):
        items = rules.parse_rss(RSS)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["approx_traffic"], "20000+")
        self.assertEqual(rules.rss_matches(items[0], ["Olive Garden", "Garden"]), ["Olive Garden", "Garden"])
        self.assertEqual(rules.rss_matches(items[1], ["Garden"]), [])


class FakeSources:
    def __init__(self, views):
        self._views = views

    def views(self, titles, start, end):
        return {d: v for d, v in self._views.items() if start <= d <= end}


class FakeIssues:
    repo = "owner/repo"

    def __init__(self):
        self.opened, self.comments = [], []

    def open(self, title, body):
        self.opened.append((title, body))
        return str(len(self.opened))

    def comment(self, number, body, close=False):
        self.comments.append((number, body, close))


class DecideTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        for key, value in (("user.email", "t@example.com"), ("user.name", "t")):
            subprocess.run(["git", "-C", str(self.root), "config", key, value], check=True)
        self.config = run.load_config()
        self.ledger = run.Ledger(self.root)
        row = dict.fromkeys(run.FIELDS, "")
        row.update(id="DECK_2026-12-17", ticker="DECK", company="Deckers", cohort="core",
                   earnings_date="2026-12-17", entry="2026-12-16", status="registered",
                   registered_at="2026-12-10T12:00:00+00:00", terms="Hoka|UGG", product_source="core list",
                   articles=json.dumps([{"title": "Hoka (company)", "redirects": []}]))
        self.ledger.rows[row["id"]] = row
        self.row = row

    def tearDown(self):
        self.tmp.cleanup()

    def views(self, recent, prior):
        last = date(2026, 12, 15)
        data = {}
        for k in range(500):
            day = last - timedelta(days=k)
            data[day] = recent if k < 28 else prior
        return data

    def commit_trends(self, values, when):
        folder = self.root / "trends" / self.row["id"]
        folder.mkdir(parents=True, exist_ok=True)
        start, end = rules.trends_range(date(2026, 12, 16), 400)
        first_sunday = start + timedelta(days=(6 - start.weekday()) % 7)
        (folder / "multiTimeline.csv").write_text(weekly_csv(first_sunday, values), encoding="utf-8")
        env = {"GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when, "PATH": "/usr/bin:/bin"}
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "trends"], check=True, env=env)

    def at(self, text):
        return datetime.fromisoformat(text).astimezone(timezone.utc)

    def test_wikipedia_below_rule_needs_no_trends(self):
        issues = FakeIssues()
        run.decide(self.ledger, FakeSources(self.views(120, 100)), issues, self.config,
                   self.at("2026-12-16T09:00:00-05:00"))
        self.assertEqual(self.row["decision"], "no_trade_wiki")
        self.assertEqual(issues.opened, [])

    def test_signal_opens_issue_then_trades_on_timely_trends_file(self):
        issues = FakeIssues()
        sources = FakeSources(self.views(200, 100))
        run.decide(self.ledger, sources, issues, self.config, self.at("2026-12-16T09:00:00-05:00"))
        self.assertEqual(self.row["status"], "registered")
        self.assertEqual(len(issues.opened), 1)
        self.assertIn("q=Hoka,UGG", issues.opened[0][1])
        self.commit_trends([10.0] * 53 + [30.0] * 4 + [5.0], "2026-12-16T12:00:00-05:00")
        run.decide(self.ledger, sources, issues, self.config, self.at("2026-12-16T13:00:00-05:00"))
        self.assertEqual(self.row["decision"], "trade", self.row["note"])
        self.assertTrue(issues.comments[-1][2])

    def test_late_trends_file_counts_as_missing(self):
        issues = FakeIssues()
        sources = FakeSources(self.views(200, 100))
        self.commit_trends([10.0] * 53 + [30.0] * 4 + [5.0], "2026-12-16T16:30:00-05:00")
        run.decide(self.ledger, sources, issues, self.config, self.at("2026-12-16T17:00:00-05:00"))
        self.assertEqual(self.row["decision"], "trends_missing")

    def test_report_runs_on_empty_and_decided_ledgers(self):
        now = self.at("2026-12-20T12:00:00-05:00")
        self.assertIn("Inconclusive", run.report(self.ledger, self.config, now))


if __name__ == "__main__":
    unittest.main()


class FakeWikidata:
    def __init__(self):
        self.urls = []

    def get(self, url, max_age=None):
        from urllib.parse import parse_qs, urlsplit
        self.urls.append(url)
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        if q["action"] == "query":
            hits = {"haswbstatement:P5531=0000940944": ["Q1"],
                    "haswbstatement:P749=Q1 -haswbstatement:P31=Q5": ["Q3", "Q4"]}.get(q["srsearch"], [])
            return {"query": {"search": [{"title": h} for h in hits]}}
        if q["props"] == "claims":
            link = lambda target, **extra: {"mainsnak": {"datavalue": {"value": {"id": target}}}, **extra}  # noqa: E731
            entities = {"Q1": {"claims": {"P1716": [link("Q2")]}},
                        "Q3": {"claims": {"P749": [link("Q1")]}},
                        "Q4": {"claims": {"P749": [link("Q1", qualifiers={"P582": [{}]})]}}}
            return {"entities": {i: entities[i] for i in q["ids"].split("|")}}
        links = {"Q1": "Darden Restaurants", "Q2": "Olive Garden", "Q3": "LongHorn Steakhouse", "Q4": "Red Lobster"}
        return {"entities": {i: {"sitelinks": {"enwiki": {"title": links[i]}}} for i in q["ids"].split("|")}}


class WikidataLookupTests(unittest.TestCase):
    def test_candidates_from_cik_brands_and_reverse_links(self):
        from walkforward.sources import Sources
        sources = Sources.__new__(Sources)
        sources.wikidata = FakeWikidata()
        found = sources.product_candidates("940944", "DRI", 25)
        self.assertEqual(found, [("company", "Darden Restaurants"), ("brand", "Olive Garden"),
                                 ("subsidiary", "LongHorn Steakhouse")])


class FakePageviews:
    def get(self, url, max_age=None):
        title = url.split("/user/")[1].split("/")[0]
        return {"items": [{"timestamp": "2026121400", "views": 5 if title == "A" else 7}]}


class SourcesViewsTests(unittest.TestCase):
    def test_views_sums_titles_through_the_pageviews_client(self):
        from walkforward.sources import Sources
        sources = Sources.__new__(Sources)
        sources.pageviews = FakePageviews()
        views = sources.views(["A", "B"], date(2026, 12, 1), date(2026, 12, 14))
        self.assertEqual(views, {date(2026, 12, 14): 12})
        self.assertEqual(sources.total_views("A", date(2026, 12, 1), date(2026, 12, 14)), 5)


class CalendarOutageTests(unittest.TestCase):
    def test_register_skips_failed_days_and_keeps_going(self):
        class Flaky:
            calls = []

            def earnings_calendar(self, day):
                self.calls.append(day)
                if day == date(2026, 12, 18):
                    raise TimeoutError("The read operation timed out")
                return []

        with tempfile.TemporaryDirectory() as tmp:
            ledger, config = run.Ledger(Path(tmp)), run.load_config()
            flaky = Flaky()
            run.register(ledger, flaky, config, datetime(2026, 12, 17, 15, tzinfo=timezone.utc))
            self.assertIn(date(2026, 12, 21), flaky.calls)

    def test_register_stops_early_and_reports_a_full_outage(self):
        class Down:
            calls = 0

            def earnings_calendar(self, day):
                Down.calls += 1
                raise TimeoutError("The read operation timed out")

        with tempfile.TemporaryDirectory() as tmp:
            ledger, config = run.Ledger(Path(tmp)), run.load_config()
            (Path(tmp) / "calendar_last_ok.txt").write_text("2026-12-16T12:00:00+00:00\n")
            run.register(ledger, Down(), config, datetime(2026, 12, 17, 15, tzinfo=timezone.utc))
            self.assertEqual(Down.calls, 2)  # stops after the first two days fail
            with self.assertRaises(RuntimeError):  # down for more than 3 days
                run.register(ledger, Down(), config, datetime(2026, 12, 20, 15, tzinfo=timezone.utc))


AV_CSV = """symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay
NKE,Nike Inc,2027-03-19,2027-02-28,0.3,USD,post-market
CCL,Carnival Corp,2027-03-20,2027-02-28,,USD,pre-market
BAD,Broken,not-a-date,,,USD,
"""


class AlphaVantageTests(unittest.TestCase):
    def test_parse_groups_rows_by_report_date(self):
        rows = rules.parse_alpha_vantage(AV_CSV)
        self.assertEqual(rows[date(2027, 3, 19)][0]["symbol"], "NKE")
        self.assertEqual(rows[date(2027, 3, 20)][0]["time"], "pre-market")
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            rules.parse_alpha_vantage('{"Information": "rate limit"}')

    def test_calendar_falls_back_after_a_nasdaq_timeout(self):
        import os
        from unittest import mock
        from walkforward.sources import Sources

        class DeadNasdaq:
            calls = 0

            def get(self, url, max_age=None):
                DeadNasdaq.calls += 1
                raise TimeoutError("The read operation timed out")

        sources = Sources.__new__(Sources)
        sources.nasdaq, sources._nasdaq_down, sources._av = DeadNasdaq(), False, None
        with mock.patch.dict(os.environ, {"ALPHAVANTAGE_API_KEY": ""}):
            with self.assertRaises(TimeoutError):
                sources.earnings_calendar(date(2027, 3, 19))
        sources._av = rules.parse_alpha_vantage(AV_CSV)
        with mock.patch.dict(os.environ, {"ALPHAVANTAGE_API_KEY": "key"}):
            self.assertEqual(sources.earnings_calendar(date(2027, 3, 19))[0]["symbol"], "NKE")
            self.assertEqual(sources.earnings_calendar(date(2027, 3, 20))[0]["symbol"], "CCL")
        self.assertEqual(DeadNasdaq.calls, 2)  # Nasdaq is not retried once it has timed out with a key set

    def test_screen_looks_up_cap_only_for_consumer_names(self):
        class Fake:
            looked_up = []

            def cik(self, ticker):
                return "1"

            def submissions(self, cik):
                return {"sic": "5812", "filings": {"recent": {"form": ["10-Q", "8-K"]}}}

            def market_cap(self, ticker):
                self.looked_up.append(ticker)
                return 5e9

        config = run.load_config()
        row = run.screen({"symbol": "EAT", "name": "Brinker", "marketCap": ""}, "EAT", date(2027, 1, 27),
                         Fake(), config["universe"], config["core"])
        self.assertEqual(row["market_cap"], "5000000000")
        self.assertEqual(Fake.looked_up, ["EAT"])
