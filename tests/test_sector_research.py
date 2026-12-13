import tempfile
import unittest
from datetime import date
from pathlib import Path

from backtest.sector_research import regime
from backtest.sp500 import write_records
from backtest.sp500_report import combine, read_csv
from backtest.sp500_scan import COVERAGE_FIELDS, TRADE_FIELDS

RESEARCH = {
    "transfer_start": date(2024, 1, 1),
    "recession_start": date(2020, 3, 1),
    "recession_end": date(2020, 4, 30),
    "slowdown_threshold": 0.30,
    "tech_adjacent": {1692819: {"ticker": "VST", "group": "Power"}},
}


def member(ticker, cik, sector, month, cap=10_000_000_000, eligibility="eligible"):
    return dict(ticker=ticker, cik=cik, sector=sector, month=month, market_cap=cap,
                eligibility=eligibility, signal_status="no_signal")


def trade(row, entry, exit_day, status="scored"):
    return {
        **{key: row[key] for key in ("ticker", "cik", "sector", "market_cap")},
        "signal_date": row["month"], "entry_date": entry, "exit_date": exit_day, "filing_date": exit_day,
        "status": status, "exit_rule": "first_session_after_report", "win": 1,
        "stock_return": 0.05, "excess_return": 0.04, "max_drawdown": -0.01,
    }


class SectorResearchTest(unittest.TestCase):
    def test_recession_precedence_and_two_month_release_lag(self):
        series = {date(2020, 3, 1): 0.30, date(2020, 4, 1): 0.29}
        self.assertEqual(regime("2020-04-30", series, RESEARCH), "Recession")
        self.assertEqual(regime("2020-05-01", series, RESEARCH), "Labor slowdown")
        self.assertEqual(regime("2020-06-01", series, RESEARCH), "Other months")
        self.assertEqual(regime("2020-07-01", series, RESEARCH), "Labor data unavailable")

    def test_combine_filters_early_top_ten_and_keeps_regime_and_supplier_panels(self):
        january = [
            member(f"TOP{index}", str(index), "Industrials", "2020-01-01", 100_000_000_000 + index)
            for index in range(1, 11)
        ]
        january.append(member("CAT", "18230", "Industrials", "2020-01-01"))
        excluded = member("TOP1", "1", "Industrials", "2020-04-01")
        cat = member("CAT", "18230", "Industrials", "2020-04-01")
        vst = member("VST", "1692819", "Utilities", "2024-06-01")
        unverified = member("UNK", "25", "Utilities", "2024-06-01", None, "cap_unverified")
        members = [*january, excluded, cat, vst, unverified]
        trades = [
            trade(excluded, "2020-04-29", "2020-05-01"),
            trade(cat, "2020-04-30", "2020-05-04"),
            trade(vst, "2024-07-31", "2024-08-02"),
            trade(unverified, "", "", "cap_unverified"),
        ]
        config = {
            "evaluation_start": "2020-01-01", "evaluation_end": "2024-06-30",
            "exit_after_report_date": True, "exclude_ciks": {2020: [], 2024: [1000]},
            "research": RESEARCH,
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "result"
            inputs = root / "input"
            inputs.mkdir()
            write_records(inputs / "coverage.csv", COVERAGE_FIELDS, members)
            write_records(inputs / "trades.csv", TRADE_FIELDS, trades)
            (inputs / "counts.csv").write_text("ticker,cik,term,month,count\n")
            macro = root / "sahm.csv"
            macro.write_text(
                "observation_date,SAHMREALTIME\n2019-11-01,0\n2020-03-01,0.30\n"
                "2024-04-01,0.30\n2024-05-01,0.10\n2024-06-01,.\n",
                encoding="utf-8",
            )
            combine(inputs, output, members, config, False, macro_series=macro)
            results = {
                (row["panel"], row["group"], row["value"], row["regime"]): row
                for row in read_csv(output / "sector_regime_results.csv")
            }
            named = results["Transfer", "Named issuer", "VST", ""]
            utility = results["Transfer", "Sector", "Utilities", ""]
            recession = results["Signal regime", "Overall", "All", "Recession"]
            entry = results["Entry regime", "Overall", "All", "Recession"]
            self.assertEqual((named["scored"], named["sample"]), ("1", "Sparse"))
            self.assertEqual((utility["signals"], utility["cap_unverified_months"]), ("1", "1"))
            self.assertEqual((recession["signals"], recession["wins"]), ("1", "1"))
            self.assertEqual((entry["eligible_months"], entry["scored"]), ("", "1"))
            self.assertEqual((entry["mean_stock_return"], entry["mean_excess_return"]), ("0.05", "0.04"))
            audit = {row["ticker"]: row for row in read_csv(output / "sector_regime_trades.csv")}
            self.assertNotIn("TOP1", audit)
            self.assertEqual((audit["CAT"]["entry_regime"], audit["CAT"]["exit_regime"]),
                             ("Recession", "Labor slowdown"))
            self.assertEqual((audit["VST"]["signal_regime"], audit["VST"]["entry_regime"]),
                             ("Labor slowdown", "Other months"))
            self.assertEqual(audit["VST"]["exit_regime"], "Labor data unavailable")
            self.assertEqual((output / "sahm_realtime.csv").read_bytes(), macro.read_bytes())
