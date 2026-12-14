import csv
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from backtest import wikipedia as wp


class WikipediaBacktestTest(unittest.TestCase):
    def test_timing_from_acceptance_time(self):
        day = date(2026, 10, 29)
        self.assertEqual(wp.reaction_timing(day, "2026-10-29", "2026-10-29T11:00:00.000Z"), "same")  # 7:00 ET
        self.assertEqual(wp.reaction_timing(day, "2026-10-29", "2026-10-29T20:05:00.000Z"), "next")  # 16:05 ET
        self.assertIsNone(wp.reaction_timing(day, "2026-10-29", "2026-10-29T15:00:00.000Z"))  # market hours
        self.assertIsNone(wp.reaction_timing(day, "2026-10-28", "2026-10-29T11:00:00.000Z"))
        self.assertEqual(wp.reaction_timing(day, "2026-10-28", "2026-10-29T11:00:00.000Z", strict=False), "same")

    def test_report_date_mismatch_is_kept_separately(self):
        sessions = [date(2025, 1, d) for d in (2, 3, 6, 7, 8, 9, 10, 13, 14, 15)]
        prices = {d: 100.0 for d in sessions}
        row = wp.build_event("WING", date(2025, 1, 6), "2025-01-05", "2025-01-06T12:00:00.000Z", "b",
                             sessions, prices, prices, {})
        self.assertEqual((row["status"], row["timing"], row["exit"]), ("report_date_mismatch", "same",
                                                                       date(2025, 1, 6)))

    def test_window_uses_only_days_up_to_last_day(self):
        last = date(2025, 3, 31)
        views = {last - timedelta(days=i): (200 if i < 7 else 100) for i in range(35)}
        views[last + timedelta(days=1)] = 10**9  # after the window: must be ignored
        views.update({last - timedelta(days=365 + i): 50 for i in range(28)})
        features = wp.window_features(views, last)
        self.assertEqual((features["mean7"], features["mean28"], features["ratio"]), (200, 100, 2.0))
        self.assertEqual(features["median_ratio"], 2.0)
        self.assertAlmostEqual(features["yoy_ratio"], (7 * 200 + 21 * 100) / 28 / 50)

    def test_zero_baseline_has_no_ratio(self):
        self.assertIsNone(wp.window_features({}, date(2025, 1, 1))["ratio"])

    def test_event_entry_exit_and_returns(self):
        sessions = [date(2025, 1, d) for d in (2, 3, 6, 7, 8, 9, 10, 13, 14, 15)]
        spy = {d: 100 + i for i, d in enumerate(sessions)}
        stock = {d: 50 + 5 * i for i, d in enumerate(sessions)}
        row = wp.build_event("X", date(2025, 1, 6), "2025-01-06", "2025-01-06T21:10:00.000Z", "a",
                             sessions, spy, stock, {})
        self.assertEqual((row["entry"], row["exit"], row["exit5"]), (date(2025, 1, 3), date(2025, 1, 7),
                                                                     date(2025, 1, 14)))
        self.assertAlmostEqual(float(row["stock_ret"]), 65 / 55 - 1, places=5)
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["ratio"], "")

    def test_statistics(self):
        self.assertAlmostEqual(wp.binomial_tail(3, 3), 0.125)
        self.assertEqual(wp.binomial_tail(0, 0), 1.0)
        self.assertAlmostEqual(wp.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertLess(wp.permutation_p([1.0] * 5, [0.0] * 50, rounds=500), 0.01)

    def test_score_writes_report(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            fields = wp.EVENT_FIELDS + wp.FEATURE_FIELDS
            with (path / "events.csv").open("w", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writeheader()
                for i, ratio in enumerate([2.5, 0.9, 1.1, ""]):
                    row = dict.fromkeys(fields, "")
                    row.update(ticker="CROX", filing=f"2024-0{i + 1}-10", entry="x", exit="y", status="ok",
                               stock_ret="0.05", spy_ret="0.01", ratio=ratio, mean7="10", mean28="4")
                    writer.writerow(row)
            report = wp.score(path)
            self.assertIn("| primary: 7d mean >= 2x prior 28d (inconclusive, under 20 signals) | 3 | 1 |", report)


if __name__ == "__main__":
    unittest.main()
