import random
import unittest
from datetime import date, timedelta

from backtest import edgar_tests as et
from signals.trends import detect, months


class FakeEdgar:
    def __init__(self, hits_by_day, page=100):
        self.hits_by_day = hits_by_day
        self.page = page
        self.calls = 0

    def search(self, term, start, end, forms, offset=0, cik=None):
        self.calls += 1
        rows = [hit for day, hits in sorted(self.hits_by_day.items()) if start <= day <= end for hit in hits]
        total = len(rows)
        relation = "eq" if total <= 10_000 else "gte"
        return {"total": {"value": min(total, 10_000), "relation": relation}, "hits": rows[offset:offset + self.page]}


def hit(number, day, ciks):
    return {"_id": f"acc-{number}:doc.htm", "_source": {
        "ciks": [f"{cik:010d}" for cik in ciks], "adsh": f"acc-{number}", "file_date": day.isoformat(), "form": "10-K"}}


class DetectTests(unittest.TestCase):
    def test_generic_detection_matches_original_rule(self):
        rng = random.Random(4)
        for _ in range(50):
            counts = {month: rng.randint(0, 30) for month in months(date(2021, 1, 1), date(2025, 12, 1))}
            settings = {**et.SETTINGS}
            original = [(s.available, s.current, s.prior, s.sustained_ratio) for s in detect(counts, settings)]
            generic = list(et.detect_generic(set(counts), et.sum_measure(counts)))
            self.assertEqual(original, generic)

    def test_distinct_filers_count_each_filer_once(self):
        filers = {month: {1, 2} for month in months(date(2022, 1, 1), date(2023, 12, 1))}
        current, prior, ratio = et.filer_measure(filers)(
            [date(2023, 3, 1), date(2023, 2, 1), date(2023, 1, 1)],
            [date(2022, 3, 1), date(2022, 2, 1), date(2022, 1, 1)])
        self.assertEqual((current, prior, ratio), (2, 2, 1.0))


class HitTests(unittest.TestCase):
    def test_pages_through_all_hits(self):
        day = date(2024, 1, 5)
        edgar = FakeEdgar({day: [hit(i, day, [i % 7]) for i in range(250)]})
        rows, total = et.fetch_hits(edgar, "x", date(2024, 1, 1), date(2024, 1, 31))
        self.assertEqual((len(rows), total), (250, 250))
        self.assertEqual(edgar.calls, 3)

    def test_splits_ranges_over_the_page_limit(self):
        hits = {}
        for offset in range(31):
            day = date(2024, 1, 1) + timedelta(days=offset)
            hits[day] = [hit(offset * 1000 + i, day, [5]) for i in range(400)]
        edgar = FakeEdgar(hits, page=1000)
        rows, total = et.fetch_hits(edgar, "x", date(2024, 1, 1), date(2024, 1, 31))
        self.assertEqual(len(rows), 31 * 400)
        self.assertEqual(total, 31 * 400)

    def test_measures_drop_target_filings(self):
        month = date(2024, 1, 1)
        hits = [
            {"ticker": "T", "cik": "5", "term": "x", "month": month.isoformat(), "filer_ciks": "5"},
            {"ticker": "T", "cik": "5", "term": "x", "month": month.isoformat(), "filer_ciks": "7"},
            {"ticker": "T", "cik": "5", "term": "x", "month": month.isoformat(), "filer_ciks": "7"},
            {"ticker": "T", "cik": "5", "term": "x", "month": month.isoformat(), "filer_ciks": "5;9"},
        ]
        pulls = [{"ticker": "T", "cik": "5", "term": "x", "month": month.isoformat(), "status": "complete"}]
        measures = et.hit_measures(hits, pulls, {month: 100})[("T", "5", "x")]
        self.assertEqual(measures["All hits (recount)"]([month], [month])[0], 4)
        self.assertEqual(measures["Other companies' filings only"]([month], [month])[0], 2)
        self.assertEqual(measures["Distinct other filers"]([month], [month])[0], 1)


class OwnTests(unittest.TestCase):
    def test_own_measures_split_forms(self):
        month = date(2024, 1, 1)
        base = {"ticker": "T", "cik": "5", "term": "x", "month": month.isoformat()}
        hits = [{**base, "filer_ciks": "5", "form": "8-K", "items": "2.02;9.01"},
                {**base, "filer_ciks": "5", "form": "8-K", "items": "5.02;9.01"},
                {**base, "filer_ciks": "5", "form": "10-Q", "items": ""},
                {**base, "filer_ciks": "5", "form": "6-K", "items": ""}]
        hits.append({**base, "filer_ciks": "7", "form": "8-K", "items": ""})
        own = et.own_measures(hits, [{**base, "status": "complete"}])[("T", "5", "x")]
        self.assertEqual(own["Own filings, all forms"]([month], [month])[0], 4)
        self.assertEqual(own["Own 8-K only"]([month], [month])[0], 2)
        self.assertEqual(own["Own 10-K and 10-Q only"]([month], [month])[0], 1)
        self.assertEqual(own["Own minus Item 2.02 8-Ks"]([month], [month])[0], 3)
        self.assertEqual(own["Own minus governance-only 8-Ks"]([month], [month])[0], 3)
        self.assertEqual(own["Own minus 8-Ks"]([month], [month])[0], 2)


class UniverseTests(unittest.TestCase):
    def row(self, cik, month, cap, sector="Information Technology", eligibility="eligible"):
        return {"ticker": f"T{cik}", "cik": str(cik), "term": "x", "month": month, "market_cap": str(cap),
                "sector": sector, "eligibility": eligibility}

    def test_top_ten_uses_january_caps(self):
        coverage = [self.row(cik, "2021-01-01", cik * 1e9) for cik in range(1, 13)]
        coverage.append(self.row(99, "2021-02-01", 1e15))
        self.assertEqual(et.derive_top_ten(coverage)[2021], set(range(3, 13)))

    def test_top_ten_uses_first_month_when_january_is_missing(self):
        coverage = [self.row(cik, "2020-03-01", cik * 1e9) for cik in range(1, 13)]
        self.assertEqual(et.derive_top_ten(coverage)[2020], set(range(3, 13)))

    def test_pool_uses_entry_month_and_window(self):
        coverage = [self.row(1, "2024-04-01", 2e10), self.row(1, "2024-05-01", 5e9)]
        groups = et.issuer_groups(coverage)
        base = {"ticker": "T1", "cik": "1", "status": "scored", "win": 1, "stock_return": .01, "excess_return": .01}
        events = [
            {**base, "filing_date": date(2024, 4, 20), "entry_date": date(2024, 4, 18), "exit_date": date(2024, 4, 22)},
            {**base, "filing_date": date(2024, 5, 20), "entry_date": date(2024, 5, 18), "exit_date": date(2024, 5, 22)},
        ]
        chosen = et.pool(events, groups, et.DISCOVERY_START, et.DISCOVERY_END, et.DISCOVERY_END)
        self.assertEqual([row["filing_date"] for row in chosen], [date(2024, 4, 20)])

    def test_signal_maps_to_next_filing(self):
        events = [
            {"filing_date": date(2024, 2, 1), "entry_date": date(2024, 1, 30), "status": "scored"},
            {"filing_date": date(2024, 5, 1), "entry_date": date(2024, 4, 29), "exit_date": date(2024, 5, 2),
             "status": "scored", "win": 1, "stock_return": .02, "excess_return": .01},
        ]
        qualifying = {date(2024, 2, 1): True}
        trades = list(et.signal_trades("t", ("T", "1", "x"), [(date(2024, 2, 1), 20, 10, 2.0)], events,
                                       qualifying, et.SIGNAL_START, et.SIGNAL_END))
        self.assertEqual(trades[0]["filing_date"], date(2024, 5, 1))
        self.assertEqual(trades[0]["status"], "scored")


class TradeStatsTests(unittest.TestCase):
    def test_overlapping_trades_share_a_window(self):
        rows = [
            {"entry_date": date(2024, 1, 1), "exit_date": date(2024, 1, 3), "stock_return": 0.10, "excess_return": 0.1},
            {"entry_date": date(2024, 1, 2), "exit_date": date(2024, 1, 4), "stock_return": -0.10, "excess_return": -0.1},
            {"entry_date": date(2024, 2, 1), "exit_date": date(2024, 2, 3), "stock_return": -0.20, "excess_return": -0.2},
        ]
        line = et.trade_stats("x", rows)
        self.assertIn("-20.00% (2 windows)", line)
        self.assertIn("| -20.00% |", line)


class VolumeTests(unittest.TestCase):
    def test_parse_master_counts_matching_forms(self):
        text = "\n".join([
            "CIK|Company Name|Form Type|Date Filed|Filename", "-----",
            "1|A|10-K|2024-01-03|x", "2|B|8-K/A|2024-02-03|x", "3|C|S-1|2024-01-03|x",
        ])
        self.assertEqual(et.parse_master(text), {"2024-01-01": 1, "2024-02-01": 1})


class StatisticsTests(unittest.TestCase):
    def test_permutation_detects_a_strong_subset(self):
        population = [{"win": i % 2, "excess_return": (i % 2) * 0.02 - 0.01} for i in range(200)]
        winners = [row for row in population if row["win"]][:30]
        p_wins, p_excess = et.permutation(winners, population, draws=2000)
        self.assertLess(p_wins, 0.01)
        self.assertLess(p_excess, 0.01)


if __name__ == "__main__":
    unittest.main()
