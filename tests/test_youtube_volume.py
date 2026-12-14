import unittest
from datetime import date

from backtest import youtube_volume as yv


class YouTubeVolumeTests(unittest.TestCase):
    def test_weeks_end_the_day_before_entry(self):
        weeks = yv.week_bounds(date(2024, 10, 30))
        self.assertEqual(len(weeks), 5)
        self.assertEqual(weeks[-1][1].date(), date(2024, 10, 30))
        self.assertEqual(weeks[-1][0].date(), date(2024, 10, 23))
        self.assertEqual(weeks[0][0].date(), date(2024, 9, 25))

    def test_lift_rule(self):
        self.assertEqual(yv.lift([10, 10, 10, 10, 20])[2], "signal")
        self.assertEqual(yv.lift([10, 10, 10, 10, 19])[2], "no_signal")
        self.assertEqual(yv.lift([1, 2, 1, 2, 40], 5)[2], "insufficient_baseline")

    def test_product_names(self):
        self.assertTrue(yv.names("New GTA VI trailer!", ["gta 6", "gta vi"]))
        self.assertFalse(yv.names("iPhone 15 review", ["iphone 16"]))

    def test_score_calls_agreement(self):
        weekly = []
        for case in yv.CASES:
            signal = case["trends_signal"]
            for week in range(1, 6):
                last = week == 5
                weekly.append({"case_id": case["id"], "week": week, "status": "complete",
                               "start": "x", "end_exclusive": "y",
                               "total_results": 300 if (last and signal) else 100,
                               "returned": 50, "returned_naming_product": 40, "panel_videos": 10,
                               "panel_complete": 10, "panel_page_cap": 0,
                               "naming_commenters": 30 if (last and signal) else 10})
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            text = yv.score(weekly, Path(folder))
        self.assertIn("Agrees with Trends on all four cases: videos, commenters", text)


if __name__ == "__main__":
    unittest.main()
