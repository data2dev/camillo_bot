import unittest
from datetime import date

from backtest.vgt_earnings_case import filing_excerpt, reports_on


class EarningsCaseTest(unittest.TestCase):
    def test_disclosure_excerpt_keeps_guidance_and_deduplicates(self):
        timeline = "Total revenue is expected to be between $1 and $2 billion."
        self.assertEqual(list(filing_excerpt(f"heading\n{timeline}\n{timeline}")), [timeline])

    def test_report_date_uses_only_earnings_item(self):
        recent = {
            "reportDate": ["2025-03-06", "2025-03-06"],
            "form": ["8-K", "8-K"], "items": ["5.02", "2.02,9.01"],
            "accessionNumber": ["a", "b"], "acceptanceDateTime": ["17:00", "22:00"],
            "primaryDocument": ["a.htm", "b.htm"],
        }
        self.assertEqual(reports_on({"filings": {"recent": recent, "files": []}}, None, date(2025, 3, 6)),
                         [("b", "22:00", "b.htm")])
