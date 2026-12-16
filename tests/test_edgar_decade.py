import unittest
from datetime import date

from backtest import edgar_decade as ed


class DecadeTests(unittest.TestCase):
    def test_tech_rows_keep_it_and_augment(self):
        universe = [
            {"ticker": "ADBE", "cik": "796343", "sector": "Information Technology", "month": "2012-01-01"},
            {"ticker": "GOOGL", "cik": "1652044", "sector": "Communication Services", "month": "2012-01-01"},
            {"ticker": "XOM", "cik": "34088", "sector": "Energy", "month": "2012-01-01"},
            {"ticker": "OLD", "cik": "", "sector": "", "month": "2012-01-01"},
        ]
        kept, missing = ed.tech_rows(universe)
        self.assertEqual([row["ticker"] for row in kept], ["ADBE", "GOOGL"])
        self.assertTrue(all(row["sector"] == "Information Technology" for row in kept))
        self.assertEqual(missing["2012"], 1)

    def test_vgt_comparison(self):
        rows = [{"entry_date": date(2015, 1, 2), "exit_date": date(2015, 1, 5), "stock_return": 0.05}]
        vgt = {date(2015, 1, 2): 100.0, date(2015, 1, 5): 102.0}
        line = ed.vgt_comparison("x", rows, vgt)
        self.assertIn("1/1 (100%)", line)
        self.assertIn("+3.00 pp", line)


if __name__ == "__main__":
    unittest.main()
