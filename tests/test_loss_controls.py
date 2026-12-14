import unittest
from datetime import date

from backtest import loss_controls as lc


def bar(open_, low, close, raw=None):
    return {"open": open_, "low": low, "close": close, "raw_close": raw or close}


class StopTests(unittest.TestCase):
    def setUp(self):
        self.entry, self.mid, self.exit = date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)

    def test_gap_fills_at_open(self):
        bars = {self.entry: bar(100, 99, 100), self.mid: bar(80, 75, 78), self.exit: bar(78, 77, 79)}
        value, status = lc.stopped_return(bars, self.entry, self.exit, 0.10)
        self.assertAlmostEqual(value, -0.20)
        self.assertEqual(status, "gap_stop")

    def test_intraday_touch_fills_at_stop(self):
        bars = {self.entry: bar(100, 99, 100), self.mid: bar(98, 89, 95), self.exit: bar(95, 94, 96)}
        value, status = lc.stopped_return(bars, self.entry, self.exit, 0.10)
        self.assertAlmostEqual(value, -0.10)
        self.assertEqual(status, "intraday_stop")

    def test_holds_to_exit(self):
        bars = {self.entry: bar(100, 99, 100), self.mid: bar(98, 95, 97), self.exit: bar(97, 96, 104)}
        value, status = lc.stopped_return(bars, self.entry, self.exit, 0.10)
        self.assertAlmostEqual(value, 0.04)
        self.assertEqual(status, "held")


class FactTests(unittest.TestCase):
    def test_latest_annual_fact_filed_before_cutoff(self):
        facts = {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
            {"form": "10-K", "fp": "FY", "start": "2022-01-01", "end": "2022-12-31", "filed": "2023-02-20", "val": -5},
            {"form": "10-K", "fp": "FY", "start": "2023-01-01", "end": "2023-12-31", "filed": "2024-02-20", "val": 7},
            {"form": "10-K", "fp": "FY", "start": "2023-10-01", "end": "2023-12-31", "filed": "2024-02-20", "val": 1},
        ]}}}}
        self.assertEqual(lc.latest_fact(facts, "NetIncomeLoss", date(2024, 1, 1), {"10-K"}, annual=True), -5)
        self.assertEqual(lc.latest_fact(facts, "NetIncomeLoss", date(2024, 3, 1), {"10-K"}, annual=True), 7)

    def test_flags(self):
        trade = {"entry_date": date(2024, 5, 1)}
        flags = lc.trade_flags(trade, {date(2024, 5, 1): bar(4, 4, 4)}, {date(2023, 1, 1): 0.1}, -1, 10)
        self.assertTrue(flags["net_loss"] and flags["reverse_split"] and flags["under_5"])
        self.assertFalse(flags["accumulated_deficit"])


if __name__ == "__main__":
    unittest.main()
