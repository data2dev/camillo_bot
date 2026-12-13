import unittest
from datetime import date

from backtest.tech_sizing import Trade
from backtest.vgt_runup import buckets, correlations, lookback_window, prior_returns


class VgtRunupTest(unittest.TestCase):
    def test_three_month_lookback_stops_before_entry_and_clamps_calendar_day(self):
        first, end, entry = date(2024, 2, 29), date(2024, 5, 31), date(2024, 6, 3)
        self.assertEqual(lookback_window(entry, [first, end, entry]), (first, end))
        trade = Trade("ABC", entry, date(2024, 6, 5), 20e9, -0.20)
        prior = prior_returns(trade, [first, end, entry],
                              {first: 100, end: 130, entry: 1}, {first: 100, end: 110, entry: 1})
        self.assertAlmostEqual(prior[2] - prior[3], 0.20)

    def test_bucket_threshold_and_correlation(self):
        rows = [
            {"prior_excess": 0, "earnings_excess": 0.2, "earnings_stock": 0.21},
            {"prior_excess": 0.20, "earnings_excess": 0, "earnings_stock": 0.01},
            {"prior_excess": 0.40, "earnings_excess": -0.2, "earnings_stock": -0.19},
        ]
        self.assertEqual([row[1] for row in buckets(rows)], [1, 0, 1, 1])
        self.assertEqual(correlations(rows), (-1, -1))
