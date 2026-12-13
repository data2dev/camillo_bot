import unittest
from datetime import date

from backtest.tech_sizing import Trade, load_marks, metrics, portfolio, select_trades, target_weight, window_return


def day(offset):
    return date(2023, 1, offset)


class TechSizingTest(unittest.TestCase):
    def test_walk_forward_distinguishes_prior_variance_and_same_day_clock(self):
        old = Trade("OLD", day(2), day(4), 10e9, 0.015)
        new = Trade("NEW", day(4), day(6), 10e9, 0.35)
        later = Trade("LATER", day(6), day(9), 10e9, 0.99)
        history = [old, new, later]
        self.assertEqual(target_weight(new, history, "Reference Python"), 0.75)
        self.assertEqual(target_weight(new, history, "Prior closes only"), 0.25)
        self.assertAlmostEqual(target_weight(new, history, "Stated prior"), 0.25)
        large = Trade("XL", day(4), day(6), 100e9, 0.4)
        self.assertAlmostEqual(target_weight(large, history, "Stated prior"), 0.5208333333)
        self.assertAlmostEqual(target_weight(large, history, "Prior closes only"), 0.46875)
        self.assertEqual(target_weight(large, history, "100% equal split"), 1.0)

    def test_portfolio_mark_to_market_then_rebalances_and_caps_overlap(self):
        first = Trade("A", day(2), day(5), 10e9, 0.3)
        second = Trade("B", day(4), day(6), 10e9, -0.1)
        sessions = [day(n) for n in range(2, 7)]
        marks = {
            first: {day(2): 1, day(3): 1.1, day(4): 1.2, day(5): 1.3},
            second: {day(4): 1, day(5): 0.8, day(6): 0.9},
        }
        daily = list(portfolio({first: 0.75, second: 0.75}, marks, sessions))
        self.assertAlmostEqual(daily[1][1], 1.075)
        self.assertEqual(daily[2][2:], (1.0, 2, True))
        self.assertEqual(daily[-1][2:], (0, 0, False))
        just_overlap = metrics(daily, marks, day(4), day(5))
        self.assertEqual((just_overlap[0], just_overlap[-1]), (1, 1))
        self.assertLess(just_overlap[2], 0)

    def test_daily_paths_must_match_the_saved_return(self):
        trade = Trade("A", day(2), day(4), 10e9, 0.2)
        sessions = [day(2), day(3), day(4)]
        marks, missing = load_marks([trade], sessions, lambda *args: {day(2): 100, day(3): 90, day(4): 120})
        self.assertEqual(marks[trade], {day(2): 1, day(3): 0.9, day(4): 1.2})
        self.assertFalse(missing)
        marks, missing = load_marks([trade], sessions, lambda *args: {day(2): 100, day(3): 90, day(4): 118})
        self.assertFalse(marks)
        self.assertIn("more than 5 bp", missing[trade])

    def test_select_only_trades_outside_the_discovery_window(self):
        row = {"status": "scored", "sector": "Information Technology", "ticker": "A",
               "market_cap": "10000000000", "sustained_growth_ratio": "1.50", "stock_return": "0.01",
               "entry_rule": "before_earnings", "exit_rule": "first_session_after_report"}
        groups = select_trades([
            {**row, "signal_date": "2024-03-01", "entry_date": "2024-03-26", "exit_date": "2024-03-28"},
            {**row, "signal_date": "2024-03-01", "entry_date": "2024-03-28", "exit_date": "2024-04-01"},
            {**row, "signal_date": "2026-07-01", "entry_date": "2026-08-10", "exit_date": "2026-08-12"},
            {**row, "signal_date": "2026-08-01", "entry_date": "2026-08-12", "exit_date": "2026-08-14"},
        ])
        self.assertEqual([len(rows) for rows in groups.values()], [1, 1])

    def test_discovery_starts_an_independent_comparison(self):
        row = {"status": "scored", "sector": "Information Technology", "ticker": "A",
               "market_cap": "10000000000", "sustained_growth_ratio": "1.50", "stock_return": "0.01",
               "entry_rule": "before_earnings", "exit_rule": "first_session_after_report",
               "signal_date": "2024-04-01", "entry_date": "2024-04-22", "exit_date": "2024-04-24"}
        groups = select_trades([row, {**row, "market_cap": ""}], include_discovery=True)
        self.assertEqual([len(group) for group in groups.values()], [0, 1, 0])

    def test_window_diagnostic_can_group_entry_at_another_trades_exit(self):
        trades = [Trade("A", day(2), day(4), 10e9, 0.2), Trade("B", day(4), day(6), 10e9, 0.1)]
        separate, count = window_return(trades, include_touching=False)
        self.assertEqual(count, 2)
        self.assertAlmostEqual(separate, 0.32)
        grouped, count = window_return(trades, include_touching=True)
        self.assertEqual(count, 1)
        self.assertAlmostEqual(grouped, 0.15)
