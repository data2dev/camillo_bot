import unittest
from datetime import date

from backtest.tech_sizing import Trade
from backtest.vgt_loss_review import adverse_passages, matched_events
from backtest.vgt_next_earnings import Event


class LossReviewTest(unittest.TestCase):
    def test_flags_a_customer_switch_near_an_exact_company_term(self):
        self.assertEqual(len(list(adverse_passages(
            "We stopped using Procore after our construction project ended.\n"
            "ProcoreTech terminated a program.\nProcore made a presentation.", "Procore",
        ))), 1)

    def test_pairs_each_loss_with_a_distinct_nearby_winner(self):
        def event(symbol, entry, ret):
            when = date(2025, 7, entry)
            return Event(Trade(symbol, when, when, 20e9, ret), symbol, symbol, when, when, None)

        losses = [event("A", 10, -0.1), event("B", 11, -0.2)]
        gains = [event("X", 12, 0.15), event("Y", 15, 0.03), event("Z", 30, 0.01)]
        matched = matched_events([*losses, *gains])
        self.assertEqual([(group, row.trade.ticker) for group, row in matched],
                         [("Loss", "A"), ("Loss", "B"), ("Gain control", "X"), ("Gain control", "Y")])
