import unittest
from datetime import date

from backtest.sp500_report import deduplicate_trades
from backtest.sp500_scan import bucket_complete_page, late_trade, trade_drawdown
from signals.trends import Signal


class Sp500Test(unittest.TestCase):
    def test_batch_counts_require_a_complete_page_with_usable_dates(self):
        start, end = date(2025, 1, 1), date(2025, 2, 1)
        hits = [{"_source": {"file_date": "2025-01-25"}}, {"_source": {"file_date": "2025-02-03"}}]
        page = {"total": {"value": 2, "relation": "eq"}, "hits": hits}
        self.assertEqual(bucket_complete_page(page, start, end), {start: 1, end: 1})
        page["total"]["value"] = 3
        self.assertIsNone(bucket_complete_page(page, start, end))

    def test_late_trade_scores_without_the_old_entry_price_and_records_drawdown(self):
        signal = Signal(date(2025, 1, 1), 20, 10, 1.5)
        entry, report, filing, exit_day = (date(2025, 1, day) for day in (3, 6, 7, 8))
        sessions = [date(2025, 1, 2), entry, report, filing, exit_day]
        prices = {entry: 100, report: 120, filing: 90, exit_day: 110}
        benchmark = dict.fromkeys(sessions, 100)
        member = {"ticker": "A", "cik": "1", "company": "A", "sector": "Tech", "term": "A", "market_cap": 1e10}
        row = late_trade(member, signal, [filing], {filing: report}, prices, benchmark, sessions,
                         {"max_days_to_earnings": 183, "post_earnings_sessions": 1})
        self.assertEqual((row["entry_date"], row["exit_date"], row["win"]), (entry, exit_day, 1))
        self.assertAlmostEqual(row["stock_return"], 0.10)
        self.assertEqual((row["max_drawdown"], row["drawdown_peak_date"], row["drawdown_trough_date"]),
                         (-0.25, report, filing))

    def test_drawdown_with_a_missing_daily_close_is_unscored(self):
        first, missing = date(2025, 1, 2), date(2025, 1, 3)
        self.assertEqual(trade_drawdown({first: 100}, [first, missing]), (None, None, None))

    def test_multiple_signals_keep_one_scored_trade_for_the_same_entry(self):
        base = {"ticker": "A", "cik": "1", "filing_date": "2025-04-10", "entry_date": "2025-04-09",
                "status": "scored", "stock_return": "0.05", "max_drawdown": "-0.07"}
        later = {**base, "signal_date": "2025-04-01"}
        earlier = {**base, "signal_date": "2025-03-01"}
        first, duplicate = deduplicate_trades([later, earlier])
        self.assertEqual(first["status"], "scored")
        self.assertEqual(duplicate["status"], "duplicate_earnings_trade")
        self.assertEqual(duplicate["max_drawdown"], "")


if __name__ == "__main__":
    unittest.main()
