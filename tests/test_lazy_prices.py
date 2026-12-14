import unittest
from collections import Counter
from datetime import date

from backtest import lazy_prices


TEN_K = """Table of Contents
Item 1A. Risk Factors 12
Item 1B. Unresolved Staff Comments 30
Item 7. Management’s Discussion and Analysis 40
Item 7A. Quantitative and Qualitative Disclosures 60
PART I
Item 1A. Risk Factors
Our suppliers may fail. Competition could hurt margins. Tariffs raise costs.
Item 1B. Unresolved Staff Comments
None.
Item 7 — Management's Discussion and Analysis of Financial Condition
Revenue grew because demand for widgets rose sharply in every region we serve.
Item 7A. Quantitative and Qualitative Disclosures About Market Risk
"""

TEN_Q = """Item 2. Management's Discussion and Analysis
Sales declined as customers delayed orders.
Item 3. Quantitative and Qualitative Disclosures
PART II
Item 1A. Risk Factors
There have been no material changes to our risk factors.
Item 6. Exhibits
"""


class LazyPricesTest(unittest.TestCase):
    def test_extracts_body_not_table_of_contents(self):
        risk = lazy_prices.extract_section(TEN_K, "10-K", "risk")
        mdna = lazy_prices.extract_section(TEN_K, "10-K", "mdna")
        self.assertIn("suppliers may fail", risk)
        self.assertNotIn("Unresolved", risk)
        self.assertIn("demand for widgets", mdna)
        self.assertNotIn("Market Risk", mdna)

    def test_extracts_10q_sections(self):
        self.assertIn("customers delayed", lazy_prices.extract_section(TEN_Q, "10-Q", "mdna"))
        self.assertIn("no material changes", lazy_prices.extract_section(TEN_Q, "10-Q", "risk"))

    def test_missing_end_heading_gives_nothing(self):
        self.assertEqual(lazy_prices.extract_section("Item 1A. Risk Factors\nlots of text", "10-K", "risk"), "")

    def test_compare_and_prior_match(self):
        same = {"risk": Counter(a=2, b=1), "mdna": Counter(c=5, d=1)}
        changed = {"risk": Counter(x=3), "mdna": Counter(c=1, y=6)}
        self.assertAlmostEqual(lazy_prices.compare(same, same)["combined_similarity"], 1.0)
        result = lazy_prices.compare(changed, same)
        self.assertLess(result["combined_similarity"], 0.3)
        self.assertEqual(result["risk_similarity"], 0.0)
        history = [(date(2023, 5, 1), "10-Q", same), (date(2023, 8, 1), "10-Q", changed)]
        self.assertIs(lazy_prices.prior_match(history, date(2024, 5, 3), "10-Q"), same)
        self.assertIsNone(lazy_prices.prior_match(history, date(2024, 5, 3), "10-K"))

    def test_loser_cut_and_gap(self):
        rows = []
        for quarter in range(4):
            for index in range(50):
                rows.append({"quarter": quarter, "doc": f"{quarter}-{index}", "combined_similarity": index / 50,
                             "outcome": (index - 25) / 100})
        gap, t, quarters = lazy_prices.quintile_gap(rows, "combined_similarity")
        self.assertLess(gap, 0)
        cut = lazy_prices.loser_cut(rows, "combined_similarity")
        self.assertEqual(cut["losers_flagged"], 1.0)
        self.assertEqual(cut["winners_flagged"], 0.0)
        self.assertGreater(cut["kept_mean"], cut["all_mean"])


if __name__ == "__main__":
    unittest.main()
