import csv
import io
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from backtest.report import sensitivity_report, signal_quality, write_csv
from backtest.sec import Outcome, evaluate
from backtest.walk_forward import annual_decisions
from collectors.prices import snapshot_close
from collectors.sec import COMPANY_FACTS, Edgar, SEARCH, SUBMISSIONS
from signals.trends import detect, months
from utils.config import load_section
from utils.http import JsonClient

ROOT = Path(__file__).resolve().parents[1]


class SecBacktestTest(unittest.TestCase):
    def setUp(self):
        self.settings = load_section(ROOT / "config/settings.yaml", "sec")
        self.settings.update(
            evaluation_start=date(2025, 1, 1),
            evaluation_end=date(2025, 2, 28),
            as_of=date(2025, 3, 31),
            post_earnings_sessions=2,
        )
        self.counts = {
            month: 10 if date(2024, 11, 1) <= month else 3
            for month in months(self.settings["history_start"], date(2025, 1, 31))
        }

    def test_uses_only_completed_months_and_emits_once_per_streak(self):
        signals = list(detect(self.counts, self.settings))
        self.assertEqual([signal.available for signal in signals], [date(2025, 1, 1)])
        self.assertEqual((signals[0].current, signals[0].prior), (23, 9))
        self.assertAlmostEqual(signals[0].sustained_ratio, 16 / 9)

    def test_third_month_delays_first_trigger_and_keeps_the_weakest_ratio(self):
        signals = list(detect(self.counts, {**self.settings, "persistence_months": 3}))
        self.assertEqual([signal.available for signal in signals], [date(2025, 2, 1)])
        self.assertAlmostEqual(signals[0].sustained_ratio, 16 / 9)
        self.assertAlmostEqual(signals[0].ratio, 30 / 9)

    def test_evaluates_with_matching_benchmark_dates_and_no_same_day_entry(self):
        earnings = date(2025, 1, 6)
        dates = [
            date(2025, 1, 1), date(2025, 1, 2), earnings,
            date(2025, 1, 7), date(2025, 1, 8),
        ]
        prices = dict(zip(dates, [50, 100, 110, 119, 120]))
        benchmark = dict(zip(dates, [90, 100, 101, 102, 105]))
        signal, baseline = evaluate("MDB", self.counts, {earnings}, prices, benchmark, self.settings)
        self.assertEqual((signal.entry, signal.exit), (dates[1], dates[4]))
        self.assertAlmostEqual(signal.excess_return, 0.15)
        self.assertIsNone(baseline.signal)
        self.assertEqual(baseline.status, "no_item_2_02_in_window")

    def test_late_entry_uses_session_strictly_before_report_date_and_unchanged_exit(self):
        signal = next(detect(self.counts, self.settings))
        original_entry, late_entry, report, filing, exit_day = (
            date(2025, 1, day) for day in (2, 3, 6, 7, 10)
        )
        row = Outcome("MDB", "holdout", signal.available, signal, "scored",
                      filing, original_entry, exit_day, 0.08, 0.03)
        prices = {"MDB": {original_entry: 100, late_entry: 90, report: 120, exit_day: 108}}
        benchmark = {original_entry: 100, late_entry: 100, report: 108, exit_day: 105}
        comparison, = compare_entries([row], {"MDB": {filing: report}}, prices, benchmark)
        self.assertEqual((comparison.status, comparison.late_entry), ("scored", late_entry))
        self.assertAlmostEqual(comparison.stock_return, 0.20)
        self.assertAlmostEqual(comparison.excess_return, 0.15)

    def test_late_entry_does_not_trade_before_signal_availability(self):
        signal = next(detect(self.counts, self.settings))
        previous, original_entry, filing, exit_day = (date(2025, 1, day) for day in (1, 2, 3, 10))
        row = Outcome("MDB", "holdout", signal.available, signal, "scored",
                      filing, original_entry, exit_day, 0.08, 0.03)
        comparison, = compare_entries(
            [row], {"MDB": {filing: original_entry}}, {}, {previous: 100, original_entry: 101},
        )
        self.assertEqual(comparison.status, "signal_unavailable_at_entry")

    def test_replication_separates_returns_at_the_holdout_boundary(self):
        self.settings.update(
            evaluation_start=date(2024, 12, 1),
            replication_start=date(2025, 1, 1),
            holdout_start=date(2025, 2, 1),
        )
        earnings = date(2025, 1, 31)
        sessions = {date(2024, 12, 2): 100, date(2025, 1, 2): 100,
                    date(2025, 2, 3): 110, date(2025, 2, 4): 110}
        rows = list(evaluate("MDB", self.counts, {earnings}, sessions, sessions, self.settings))
        self.assertEqual([row.period for row in rows], ["calibration", "replication", "holdout"])
        self.assertEqual(rows[0].status, "crosses_replication_boundary")
        self.assertEqual(rows[1].status, "crosses_holdout_boundary")

    def test_signal_quality_matches_baselines_by_ticker(self):
        signal = next(detect(self.counts, self.settings))
        period = ("holdout", date(2025, 1, 1))
        rows = [
            Outcome("MDB", *period, signal, "scored", stock_return=-0.01, excess_return=0.10),
            Outcome("MDB", *period, None, "scored", stock_return=0.01, excess_return=0.02),
            Outcome("OTHER", *period, None, "scored", stock_return=0.10, excess_return=0.25),
            Outcome("UNMATCHED", *period, signal, "scored", stock_return=0.05, excess_return=-0.01),
            Outcome("MISSING", *period, signal, "missing_prices"),
        ]
        self.assertEqual(signal_quality(rows), (2, "1/2", "1/2", 1, "+8.00%"))

    def test_sensitivity_counts_earlier_and_new_earnings_events(self):
        signal = next(detect(self.counts, self.settings))
        earnings = date(2025, 4, 20)

        def scored(ticker, month, stock_return):
            return Outcome(ticker, "holdout", date(2025, month, 1), signal, "scored",
                           earnings=earnings, stock_return=stock_return, excess_return=0.05)

        original = [scored("MDB", 2, 0.10)]
        looser = [scored("MDB", 1, 0.10), scored("MDB", 3, 0.10), scored("NEW", 1, -0.01)]
        with tempfile.TemporaryDirectory() as directory:
            report = sensitivity_report(Path(directory), ["holdout"], original, {"Looser": looser})
        self.assertIn("| holdout | Looser | 3 | 2/3 | +5.00% |", report)
        self.assertIn("| holdout | Looser | 1 | 0/1 | 1 | 1 | +31.0 |", report)

    def test_annual_recalibration_waits_for_exit_before_using_a_result(self):
        signal = next(detect(self.counts, self.settings))
        prior = date(2023, 12, 1)
        closed = date(2023, 12, 29)
        year_boundary = date(2024, 1, 1)
        rows = {
            1.5: [
                Outcome("MDB", "calibration", prior, signal, "scored",
                        exit=closed, stock_return=-0.10, excess_return=-0.10),
                Outcome("PD", "calibration", prior, signal, "scored",
                        exit=closed, stock_return=0.10, excess_return=-0.10),
            ],
            2.0: [
                Outcome("MDB", "calibration", prior, signal, "scored",
                        exit=closed, stock_return=0.10, excess_return=0.05),
                Outcome("PD", "calibration", prior, signal, "scored",
                        exit=year_boundary, stock_return=0.20, excess_return=0.15),
            ],
        }
        first, second = annual_decisions(rows, first_year=2024, last_year=2025,
                                         fixed_ratio=1.5, min_scored=2)
        self.assertEqual((first.ratio, first.training_wins, first.training_scored), (1.5, 0, 2))
        self.assertEqual((second.ratio, second.training_wins, second.training_scored), (2.0, 2, 2))

    def test_cli_replays_all_inputs_and_writes_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config"
            config.mkdir()
            (config / "settings.yaml").write_text(
                "sec:\n" + "".join(f"  {key}: {value}\n" for key, value in self.settings.items()),
                encoding="utf-8",
            )
            (config / "backtest_cases.yaml").write_text(
                "sec: [{ticker: MDB, cik: '0001441816', term: MongoDB}]\n",
                encoding="utf-8",
            )
            write_csv(root / "counts.csv", ("ticker", "month", "count"),
                      (("MDB", month, count) for month, count in self.counts.items()))
            write_csv(root / "earnings.csv", ("ticker", "date"), [("MDB", "2025-01-06")])
            write_csv(
                root / "prices.csv", ("ticker", "date", "adjusted_close"),
                [(ticker, day, price) for ticker, close in (("MDB", 120), ("SPY", 105))
                 for day, price in (("2025-01-02", 100), ("2025-01-07", 101), ("2025-01-08", close))],
            )
            output = root / "output"
            result = subprocess.run(
                [sys.executable, "-m", "backtest.run_backtest", "sec", "--config", str(config),
                 "--counts", str(root / "counts.csv"), "--earnings", str(root / "earnings.csv"),
                 "--prices", str(root / "prices.csv"), "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            with (output / "events.csv").open(encoding="utf-8") as source:
                event, baseline = csv.DictReader(source)
            self.assertEqual((event["group"], event["status"]), ("signal", "scored"))
            self.assertAlmostEqual(float(event["excess_return"]), 0.15)
            self.assertEqual(baseline["group"], "baseline")
            report = (output / "report.md").read_text(encoding="utf-8")
            self.assertIn("| holdout | SEC signals | 1 | 1 | 1 | +15.00% |", report)


class MarketCapTest(unittest.TestCase):
    def test_snapshot_restores_the_quote_before_a_later_stock_split(self):
        import pandas as pd

        frame = pd.DataFrame(
            {"Close": [50.0, 51.0], "Stock Splits": [0.0, 2.0]},
            index=pd.to_datetime(["2024-12-31", "2025-01-02"]),
        )
        with patch("collectors.prices.price_history", return_value=frame):
            value = snapshot_close("EXAMPLE", date(2024, 10, 1), date(2024, 12, 31), Path("."))
        self.assertEqual(value, 100.0)


class EdgarTest(unittest.TestCase):
    def test_count_retries_unusable_month_as_two_disjoint_intervals(self):
        ranges = []

        class Client:
            @staticmethod
            def get(url, **kwargs):
                query = parse_qs(urlsplit(url).query)
                dates = (query["startdt"][0], query["enddt"][0])
                ranges.append(dates)
                if dates == ("2026-04-01", "2026-04-30"):
                    raise ValueError("EDGAR response has no usable hit count")
                return {"hits": {"total": {"value": 4, "relation": "eq"}}}

        self.assertEqual(Edgar(Client()).mention_count(
            "Yext", date(2026, 4, 1), date(2026, 4, 30), ["8-K"],
        ), 8)
        self.assertEqual(ranges, [
            ("2026-04-01", "2026-04-30"),
            ("2026-04-01", "2026-04-15"),
            ("2026-04-16", "2026-04-30"),
        ])

    def test_market_cap_uses_only_share_count_already_filed_at_cutoff(self):
        class Client:
            @staticmethod
            def get(url, **kwargs):
                if url != f"{COMPANY_FACTS}CIK0001441816.json":
                    raise AssertionError(url)
                return {"facts": {"dei": {"EntityCommonStockSharesOutstanding": {
                    "units": {"shares": [
                        {"end": "2024-10-01", "filed": "2024-11-01", "val": 100, "form": "10-Q"},
                        {"end": "2024-12-01", "filed": "2025-01-05", "val": 200, "form": "10-K"},
                        {"end": "2024-11-01", "filed": "2024-12-01", "val": 300, "form": "S-3"},
                    ]},
                }}}}

        shares = Edgar(Client()).shares_as_of("1441816", date(2024, 12, 31))
        self.assertEqual(shares, (100, date(2024, 10, 1), date(2024, 11, 1)))

    def test_invalid_edgar_body_is_retried_and_never_cached(self):
        with tempfile.TemporaryDirectory() as directory:
            edgar = Edgar(JsonClient(Path(directory), "test"))
            bad = b'{"error":"temporary"}'
            good = b'{"hits":{"total":{"value":17,"relation":"eq"}}}'
            start, end = date(2025, 2, 1), date(2025, 2, 28)
            with patch("utils.http.urlopen", side_effect=[io.BytesIO(bad), io.BytesIO(good)]) as get:
                with patch("utils.http.time.sleep"):
                    self.assertEqual(edgar.mention_count("Intel", start, end, ["8-K"]), 17)
                    self.assertEqual(edgar.mention_count("Intel", start, end, ["8-K"]), 17)
            self.assertEqual(get.call_count, 2)

    def test_query_and_earnings_archive(self):
        class Client:
            @staticmethod
            def get(url, **kwargs):
                if url.startswith(SEARCH):
                    query = parse_qs(urlsplit(url).query)
                    if query != {
                        "q": ['"MongoDB"'], "dateRange": ["custom"], "startdt": ["2025-02-01"],
                        "enddt": ["2025-02-28"], "forms": ["10-K,8-K"],
                    }:
                        raise AssertionError(query)
                    return {"hits": {"total": {"value": 17, "relation": "eq"}}}
                if url == f"{SUBMISSIONS}CIK0001441816.json":
                    return {"tickers": ["MDB"], "filings": {
                        "recent": {"form": ["8-K", "10-Q"], "items": ["2.02,9.01", ""],
                                   "filingDate": ["2025-03-05", "2025-03-06"],
                                   "reportDate": ["2025-03-04", "2025-03-06"]},
                        "files": [{"filingFrom": "2024-01-01", "filingTo": "2025-02-28", "name": "archive.json"}],
                    }}
                if url == f"{SUBMISSIONS}archive.json":
                    return {"form": ["8-K", "8-K"], "items": ["2.02 9.01", "2.01"],
                            "filingDate": ["2025-02-03", "2025-02-08"]}
                raise AssertionError(url)

        edgar = Edgar(Client())
        start, end = date(2025, 2, 1), date(2025, 2, 28)
        self.assertEqual(edgar.mention_count("MongoDB", start, end, ["10-K", "8-K"]), 17)
        self.assertEqual(edgar.earnings_reports("1441816", "MDB", start, date(2025, 3, 31)),
                         {date(2025, 2, 3): None, date(2025, 3, 5): date(2025, 3, 4)})
        with self.assertRaisesRegex(ValueError, "do not list ticker"):
            edgar.earnings_dates("1441816", "ESTC", start, date(2025, 3, 31))


if __name__ == "__main__":
    unittest.main()
from backtest.entry_timing import compare_entries
