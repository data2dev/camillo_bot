import random
import unittest
from datetime import date

from backtest import filing_controls as controls


class ControlsTest(unittest.TestCase):
    def test_shares_sum_classes_on_latest_date(self):
        facts = {"facts": {"dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
            {"accn": "a", "end": "2024-04-30", "val": 100}, {"accn": "a", "end": "2024-04-30", "val": 20},
            {"accn": "a", "end": "2024-04-30", "val": 100}, {"accn": "b", "end": "2023-01-01", "val": 5},
            {"accn": "b", "end": "2023-02-01", "val": 7}]}}}}}
        self.assertEqual(controls.shares_by_filing(facts), {"a": 120.0, "b": 7.0})

    def test_income_prefers_latest_then_longest_period(self):
        facts = {"facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
            {"accn": "a", "form": "10-Q", "start": "2024-01-01", "end": "2024-03-31", "val": -5},
            {"accn": "a", "form": "10-Q", "start": "2024-04-01", "end": "2024-06-30", "val": 3},
            {"accn": "a", "form": "10-Q", "start": "2024-01-01", "end": "2024-06-30", "val": -2},
            {"accn": "a", "form": "10-Q", "start": "2023-01-01", "end": "2023-06-30", "val": 9}]}}}}}
        self.assertEqual(controls.income_by_filing(facts), {"a": -2.0})

    def test_unsplit_closes_undo_reverse_split(self):
        import pandas as pd

        index = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
        frame = pd.DataFrame({"Close": [10.0, 11.0, 12.0], "Stock Splits": [0.0, 0.0, 0.1]}, index=index)
        raw = controls.unsplit_closes(frame)
        self.assertAlmostEqual(raw[date(2024, 1, 2)], 1.0)
        self.assertAlmostEqual(raw[date(2024, 1, 4)], 12.0)
        self.assertEqual(controls.price_on_or_before(raw, date(2024, 1, 6)), 12.0)
        self.assertIsNone(controls.price_on_or_before(raw, date(2024, 1, 1)))

    def test_controls_absorb_a_size_effect(self):
        rng = random.Random(3)
        rows = []
        for quarter in range(8):
            for _ in range(80):
                size = rng.random()
                # Word score is a noisy copy of size; only size drives the move.
                rows.append({"quarter": quarter, "word_score": size + rng.gauss(0, 0.1), "log_market_cap": size,
                             "unprofitable": 0, "log_price": rng.random(),
                             "outcome": 0.2 * size + rng.gauss(0, 0.02)})
        alone, _ = controls.fama_macbeth(rows, ["word_score"])
        controlled, _ = controls.fama_macbeth(rows, ["word_score", "log_market_cap"])
        self.assertGreater(alone["word_score"][1], 5)
        self.assertLess(abs(controlled["word_score"][0]), abs(alone["word_score"][0]) / 3)


if __name__ == "__main__":
    unittest.main()
