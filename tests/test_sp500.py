import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from backtest.report import write_csv
from backtest.nasdaq_universe import membership_snapshots
from backtest.sp500_report import cap_results, combine, deduplicate_trades, read_csv, threshold_report
from backtest.sp500_scan import (
    COVERAGE_FIELDS, TRADE_FIELDS, bucket_complete_page, late_trade, mention_history, scan_member,
    trade_drawdown,
)
from signals.trends import Signal


class Sp500Test(unittest.TestCase):
    def test_scan_scores_lower_threshold_even_when_flat_rule_has_no_signal(self):
        month, entry, report, exit_day = (date(2025, 5, day) for day in (1, 5, 6, 7))
        snapshot = date(2024, 12, 31)
        config = {"exclude_ciks": {2025: []}, "share_snapshots": {2025: snapshot}, "cap_floor": None}
        settings = {
            "rolling_months": 3, "persistence_months": 2, "min_prior_count": 5, "min_current_count": 10,
            "min_yoy_ratio": 1.5, "market_cap": {"minimum": 0}, "forms": [], "max_days_to_earnings": 183,
            "evaluation_start": month, "as_of": exit_day, "post_earnings_sessions": 1,
            "exit_after_report_date": True,
        }
        history = {date(year, m, 1): count for year, count in ((2024, 10), (2025, 13)) for m in range(1, 5)}
        edgar = Mock()
        edgar.earnings_reports.return_value = {report: report}
        edgar.shares_as_of.return_value = (600_000_000, snapshot, snapshot)
        members = [{"ticker": "A", "cik": "1", "term": "A", "company": "A", "sector": "Tech", "month": month}]
        grid = []
        with (
            patch("backtest.sp500_scan.mention_history", return_value=history) as counts,
            patch("backtest.sp500_scan.price_inputs", return_value=(
                {snapshot: 100}, {entry: 100, report: 102, exit_day: 105}, {},
            )),
        ):
            coverage, trades, _ = scan_member(
                members, config, settings, edgar, None, dict.fromkeys((entry, report, exit_day), 100), grid=grid,
            )
        self.assertEqual((coverage[0]["signal_status"], trades), ("no_signal", []))
        self.assertEqual([(row["threshold"], row["status"], row["win"]) for row in grid], [(1.25, "scored", 1)])
        counts.assert_called_once()
        edgar.earnings_reports.assert_called_once()

    def test_size_based_thresholds_select_at_band_edges_and_deduplicate_across_arms(self):
        trade = {
            "ticker": "A", "cik": "1", "status": "scored", "stock_return": "0.05",
            "excess_return": "0.01", "win": "1", "max_drawdown": "0",
            "entry_date": "2025-01-30", "filing_date": "2025-01-31",
        }
        rows = [
            {**trade, "signal_date": "2024-12-01", "market_cap": "1999999999", "threshold": "2.00"},
            {**trade, "signal_date": "2025-01-01", "market_cap": "2000000000", "threshold": "1.75"},
            {**trade, "signal_date": "2025-01-01", "market_cap": "2000000000", "threshold": "1.50"},
            {**trade, "signal_date": "2025-01-01", "market_cap": "50000000000", "threshold": "1.25",
             "ticker": "B", "cik": "2"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            threshold_report(output, rows, ("2024", "2025"))
            adaptive = read_csv(output / "size_policy_trades.csv")
            self.assertEqual([row["status"] for row in adaptive], ["scored", "duplicate_earnings_trade", "scored"])
            results = {
                (row["period"], row["market_cap_band"], row["rule"]): row
                for row in read_csv(output / "threshold_results.csv")
            }
            self.assertEqual(results["All", "All verified caps", "Size-based"]["scored_trades"], "2")
            self.assertEqual(results["All", "All verified caps", "Flat 1.50×"]["scored_trades"], "1")
            self.assertEqual(results["All", "$2B to under $10B", "1.75×"]["scored_trades"], "1")

    def test_cap_breakdown_keeps_unknown_caps_separate_and_uses_inclusive_floors(self):
        base = {
            "signal_date": "2025-01-01", "status": "scored", "stock_return": "0.05",
            "excess_return": "0.01", "win": "1", "max_drawdown": "-0.02",
        }
        trades = [
            {**base, "market_cap": "9999999999", "win": "0", "excess_return": "-0.02"},
            {**base, "market_cap": "10000000000"},
            {**base, "market_cap": "50000000000"},
            {**base, "market_cap": ""},
        ]
        rows = {(row["period"], row["market_cap_band"]): row for row in cap_results(trades)}
        self.assertEqual(rows["All", "$10B and up"]["wins"], 2)
        self.assertEqual(rows["All", "$10B to under $50B"]["scored_trades"], 1)
        self.assertEqual(rows["All", "$50B and up"]["scored_trades"], 1)
        self.assertEqual(rows["All", "Cap unavailable"]["scored_trades"], 1)
        self.assertEqual(rows["2025", "Under $10B"]["positive_trades"], 1)
        self.assertEqual(rows["2025", "Under $10B"]["wins"], 0)

    def test_one_day_exit_is_anchored_to_report_date_even_if_the_filing_is_later(self):
        signal = Signal(date(2025, 1, 1), 18, 10, 1.5)
        entry, report, exit_day, filing = (date(2025, 1, day) for day in (3, 6, 7, 8))
        sessions = [entry, report, exit_day, filing, date(2025, 1, 9)]
        prices = {entry: 100, report: 101, exit_day: 102}
        member = {"ticker": "A", "cik": "1", "company": "A", "sector": "Tech", "term": "A", "market_cap": None}
        trade = late_trade(
            member, signal, [filing], {filing: report}, prices, dict.fromkeys(sessions, 100), sessions,
            {"max_days_to_earnings": 183, "post_earnings_sessions": 1, "exit_after_report_date": True},
        )
        self.assertEqual((trade["entry_date"], trade["exit_date"]), (entry, exit_day))
        self.assertEqual(trade["exit_rule"], "first_session_after_report")
        self.assertAlmostEqual(trade["stock_return"], 0.02)

    def test_reused_counts_require_only_the_missing_month(self):
        january, february = date(2025, 1, 1), date(2025, 2, 1)

        class Edgar:
            def mention_count(self, term, start, end, forms):
                if start != february or end != date(2025, 2, 28):
                    raise AssertionError((start, end))
                return 7

        self.assertEqual(
            mention_history(Edgar(), "Term", january, february, ["8-K"], {january: 4}),
            {january: 4, february: 7},
        )

    def test_nasdaq_reconstruction_keeps_former_members_until_the_effective_removal(self):
        tickers = [f"T{index}" for index in range(99)] + ["OLD"]
        archive = {2025: {
            "tickers_on_Jan_1": tickers,
            "changes": {"2025-02-01": {"difference": ["OLD"], "union": ["NEW"]}},
        }}
        crosscheck = [
            {"opt_in": "2025-01-01", "opt_out": "2025-02-01" if ticker == "OLD" else "", "symbol": ticker}
            for ticker in tickers
        ] + [{"opt_in": "2025-02-01", "opt_out": "", "symbol": "NEW"}]
        config = {"evaluation_start": date(2025, 1, 1), "evaluation_end": date(2025, 2, 1)}
        january, february = membership_snapshots(config, archive, crosscheck)
        self.assertIn("OLD", january[2])
        self.assertNotIn("OLD", february[2])
        self.assertIn("NEW", february[2])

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

    def test_combiner_reads_a_single_shard_extracted_into_the_download_root(self):
        member = {"ticker": "A", "cik": "1", "month": "2025-01-01", "eligibility": "eligible",
                  "signal_status": "no_signal", "sector": "Tech"}
        with tempfile.TemporaryDirectory() as directory:
            inputs = Path(directory)
            output = inputs / "final"
            write_csv(inputs / "coverage.csv", COVERAGE_FIELDS, [[member.get(key) for key in COVERAGE_FIELDS]])
            write_csv(inputs / "trades.csv", TRADE_FIELDS, [])
            write_csv(inputs / "counts.csv", ("ticker", "cik", "term", "month", "count"), [])
            combine(inputs, output, [member], {"evaluation_start": "2025-01-01",
                                              "evaluation_end": "2025-01-31"}, True)
            report = (output / "report.md").read_text()
        self.assertIn("Missing shard results: 0", report)
        self.assertIn("Known eligible issuer-months: 1. SEC coverage: 1/1.", report)


if __name__ == "__main__":
    unittest.main()
