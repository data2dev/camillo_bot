import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backtest.tech_sizing import Trade, portfolio
from backtest.vgt_next_earnings import (
    Event, drawdown_attribution, drawdown_episodes, fresh_signal, next_report, next_trade,
    pre_entry_relative_return,
)

ORIGINAL = date(2025, 3, 3)
SIGNAL = date(2025, 2, 1)
EVENT = Event(Trade("ABC", date(2025, 2, 28), date(2025, 3, 4), 20e9, -0.1),
              "123", "ABC Inc", SIGNAL, ORIGINAL, -0.13)


class NextEarningsTest(unittest.TestCase):
    def test_next_report_ignores_repeated_and_out_of_range_dates(self):
        days = [None, ORIGINAL, ORIGINAL + timedelta(days=25), ORIGINAL + timedelta(days=92),
                ORIGINAL + timedelta(days=92), ORIGINAL + timedelta(days=188)]
        filings = dict(enumerate(days))
        self.assertEqual(next_report(ORIGINAL, filings), ORIGINAL + timedelta(days=92))

    def test_next_trade_uses_closes_strictly_before_and_after_the_report(self):
        report = date(2025, 6, 2)
        entry, exit_day = date(2025, 5, 30), date(2025, 6, 3)
        sessions = [entry, report, exit_day]
        trade, status = next_trade(EVENT, report, sessions, {entry: 100, report: 50, exit_day: 108})
        self.assertEqual(status, "Scored")
        self.assertEqual((trade.entry, trade.exit), (entry, exit_day))
        self.assertAlmostEqual(trade.stock_return, 0.08)

    def test_signal_refresh_uses_completed_months_and_reproduces_original(self):
        entry = date(2025, 6, 20)
        fresh = date(2025, 5, 1)
        settings = {"rolling_months": 3, "persistence_months": 2, "forms": ["8-K"]}
        with patch("backtest.vgt_next_earnings.mention_history") as history:
            with patch("backtest.vgt_next_earnings.detect", return_value=[SimpleNamespace(available=SIGNAL),
                                                                       SimpleNamespace(available=fresh)]):
                self.assertEqual(fresh_signal(Mock(), EVENT, entry, settings, {}), ("Fresh EDGAR alert", fresh))
            self.assertEqual(history.call_args.args[3], date(2025, 5, 1))
            with patch("backtest.vgt_next_earnings.detect", return_value=[]):
                self.assertEqual(fresh_signal(Mock(), EVENT, entry, settings, {}),
                                 ("Original alert did not replay", None))

    def test_momentum_excludes_entry_session_close(self):
        sessions = [date(2025, 1, 1) + timedelta(days=n) for n in range(22)]
        benchmark = dict.fromkeys(sessions, 100)
        stock = {**benchmark, sessions[-2]: 110, sessions[-1]: 25}
        self.assertAlmostEqual(pre_entry_relative_return(sessions[-1], sessions, stock, benchmark), 0.10)

    def test_drawdowns_end_on_recovery_and_keep_open_episodes(self):
        dates = [ORIGINAL + timedelta(days=n) for n in range(7)]
        daily = list(zip(dates, [1, 0.9, 0.8, 0.9, 1, 1.1, 1]))
        first, second = drawdown_episodes(daily)
        self.assertEqual((first.peak, first.trough, first.recovery), (dates[0], dates[2], dates[4]))
        self.assertAlmostEqual(first.depth, -0.20)
        self.assertEqual((second.peak, second.trough, second.recovery), (dates[5], dates[6], None))

    def test_attribution_sums_to_decline_and_includes_positive_offsets(self):
        enter, trough, exit_day = [ORIGINAL + timedelta(days=n) for n in range(3)]
        loser = Trade("ABC", enter, exit_day, 20e9, -0.1)
        gainer = Trade("XYZ", enter, exit_day, 20e9, 0.1)
        marks = {loser: {enter: 1, trough: 0.8, exit_day: 0.9},
                 gainer: {enter: 1, trough: 1.1, exit_day: 1.1}}
        contributions = {}
        daily = list(portfolio({loser: 1, gainer: 1}, marks, [enter, trough, exit_day],
                               contributions=contributions))
        followups = [{"ticker": trade.ticker, "original_entry": enter, "next_report": None}
                     for trade in marks]
        episodes, attribution = drawdown_attribution(daily, contributions, followups)
        self.assertEqual([row[1] for row in attribution], ["ABC", "XYZ"])
        self.assertAlmostEqual(episodes[0][-1], -0.05)
        self.assertAlmostEqual(sum(row[3] for row in attribution), episodes[0][-1])
