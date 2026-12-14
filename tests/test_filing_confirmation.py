import unittest

from backtest.filing_audit import sample_events
from backtest.filing_confirmation import compare


class FilingConfirmationTest(unittest.TestCase):
    def test_holdout_and_pilot_select_disjoint_periods(self):
        base = {"sector": "Industrials", "status": "scored", "cik": "1"}
        rows = [{**base, "signal_date": day} for day in ("2023-12-01", "2024-01-01")]
        self.assertEqual(sample_events(rows, 16, holdout=True), ([rows[0]], 1))
        self.assertEqual(sample_events(rows, 16), ([rows[1]], 1))

    def test_compare_preserves_empty_and_unresolved_groups(self):
        key = {"ticker": "ABC", "signal_date": "2023-12-01"}
        outcomes = [{**key, "win": "1", "stock_return": "0.10", "excess_return": "0.08"}]
        labels = [{**key, "label": "unresolved", "reason": "Unreadable filing", "source_url": ""}]
        report = compare(labels, outcomes, [])
        self.assertIn("| Unresolved | 1 | 1 | +10.00% | +8.00% |", report)
        self.assertIn("| Confirmed | 0 | — | — | — |", report)
        labels[0].update(label="confirmed", source_url="https://www.sec.gov/a.htm")
        with self.assertRaisesRegex(ValueError, "reviewed external filing"):
            compare(labels, outcomes, [])
        self.assertIn("| Confirmed | 1 | 1 | +10.00% | +8.00% |", compare(labels, outcomes, [
            {**key, "window": "Current", "origin": "Other filer", "status": "excerpt",
             "url": labels[0]["source_url"]},
        ]))
        with self.assertRaisesRegex(ValueError, "exactly one"):
            compare(labels * 2, outcomes, [])
