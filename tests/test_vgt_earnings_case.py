import unittest
from datetime import date
from unittest.mock import Mock

from backtest.vgt_earnings_case import filing_excerpt, release_document, reports_on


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

    def test_exhibit_99_1_can_have_an_arbitrary_filename(self):
        client = Mock()
        client.get.return_value = '<a href="missing.htm">99.1</a><a href="example.htm"><b>99.1</b></a>'
        self.assertEqual(release_document(client, "https://example.com", "main.htm", {"example.htm"}),
                         "example.htm")
