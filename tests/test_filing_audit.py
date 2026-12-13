import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock

from backtest.filing_audit import FilingText, audit, candidates, excerpts, review_windows
from backtest.sp500_report import read_csv


class FilingAuditTest(unittest.TestCase):
    def test_windows_cover_both_checks_and_end_before_the_alert(self):
        windows = review_windows(date(2025, 2, 1), 3, 2)
        self.assertEqual(windows["Current"], [
            date(2024, 10, 1), date(2024, 11, 1), date(2024, 12, 1), date(2025, 1, 1),
        ])
        self.assertEqual(windows["Prior year"][-1], date(2024, 1, 1))

    def test_candidates_deduplicate_exhibits_and_keep_only_dated_hits(self):
        source = {"file_date": "2025-01-10", "ciks": ["00001456"], "display_names": ["Buyer"],
                  "form": "8-K"}
        edgar = Mock()
        edgar.search.return_value = {"total": {"value": 10, "relation": "eq"}, "hits": [
            {"_id": "0000001456-25-000001:ex99.htm", "_source": source},
            {"_id": "0000001456-25-000001:contract.htm", "_source": source},
            {"_id": "0000001456-25-000002:future.htm", "_source": {**source, "file_date": "2025-02-01"}},
        ]}
        hits, total, truncated = candidates(edgar, "Acme", [date(2025, 1, 1)], ["8-K"])
        self.assertEqual((len(hits), total, truncated), (1, 10, 1))
        hit, = hits.values()
        self.assertTrue(hit["url"].endswith("/1456/000000145625000001/contract.htm"))

    def test_candidates_never_look_beyond_the_partial_month_cutoff(self):
        edgar = Mock()
        edgar.search.return_value = {"total": {"value": 1, "relation": "eq"}, "hits": [
            {"_id": "0000001456-25-000001:doc.htm",
             "_source": {"file_date": "2025-01-10", "ciks": ["00001456"]}},
        ]}
        month, cutoff = date(2025, 1, 1), date(2025, 1, 9)
        hits, _, _ = candidates(edgar, "Acme", [month], ["8-K"], through=cutoff)
        edgar.search.assert_called_once_with("Acme", month, cutoff, ["8-K"])
        self.assertFalse(hits)

    def test_extracts_visible_context_around_exact_terms(self):
        parser = FilingText()
        parser.feed(
            "<ix:hidden>Acme cancelled everything.</ix:hidden><p>AcmeCorp installed equipment.</p>"
            "<div>We purchased 40 units from <strong>Acme</strong>.</div>"
            "<div>Acme is a member of our peer group.</div>"
        )
        found = excerpts("".join(parser.parts), "Acme")
        self.assertEqual([cue for cue, _ in found], [
            "Commercial activity language", "Routine disclosure language",
        ])
        self.assertIn("purchased 40 units", found[0][1])

    def test_audit_keeps_review_context_and_trade_outcomes_separate(self):
        edgar = Mock()
        edgar.search.side_effect = lambda term, start, end, forms: {
            "total": {"value": 1, "relation": "eq"}, "hits": [{
                "_id": f"0000001456-25-{start:%Y%m}:report.htm",
                "_source": {"file_date": start.isoformat(), "ciks": ["00001456"], "form": "8-K"},
            }],
        }
        edgar.client.get.side_effect = ["We purchased 40 units from Acme.", "Unrelated filing text."]
        events = [{
            "ticker": "ACME", "cik": "10", "term": "Acme", "signal_date": "2025-02-01",
            "status": "scored", "sector": "Industrials", "win": "1", "stock_return": "0.02",
            "excess_return": "0.01",
        }]
        settings = {"rolling_months": 3, "persistence_months": 2, "forms": ["8-K"]}
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            self.assertEqual(audit(edgar, events, settings, output, 1, 1), 1)
            review = read_csv(output / "filing_review.csv")
            self.assertEqual({row["origin"] for row in review}, {"Other filer"})
            self.assertEqual({row["status"] for row in review}, {"excerpt", "exact_text_unavailable"})
            self.assertNotIn("win", review[0])
            self.assertEqual(read_csv(output / "trade_outcomes.csv")[0]["win"], "1")
            self.assertIn("purchased 40 units", (output / "report.md").read_text())
