import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from signals.trends import shift_month
from walkforward import edgar


def weekdays(start, end):
    day, out = start, []
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


class UniverseTests(unittest.TestCase):
    def test_eligibility_applies_top_ten_and_floor(self):
        self.assertEqual(edgar.eligibility(None, "1", set()), (False, "no cap estimate"))
        self.assertEqual(edgar.eligibility(50e9, "0000320193", {"320193"}), (False, "top ten"))
        self.assertEqual(edgar.eligibility(9.9e9, "5", set()), (False, "below $10B"))
        self.assertEqual(edgar.eligibility(10e9, "5", set()), (True, ""))

    def test_top_ten_ranks_by_cap(self):
        caps = {str(i): float(i) for i in range(1, 16)}
        self.assertEqual(edgar.top_ten(caps), {str(i) for i in range(6, 16)})

    def test_months_needed_cover_two_checks(self):
        needed = edgar.months_needed(date(2027, 1, 1))
        self.assertEqual(needed[0], date(2026, 12, 1))
        self.assertEqual(needed[-1], date(2025, 9, 1))


class SignalTests(unittest.TestCase):
    def test_alert_on_second_qualifying_month_once_per_streak(self):
        counts = {}
        month = date(2025, 1, 1)
        for k in range(24):
            m = shift_month(month, k)
            counts[m] = 10 if m < date(2026, 1, 1) else 20
        alerts = edgar.alerts_from_counts(counts)
        # 2026 months double the 2025 ones. The first check with three 2026 months uses March,
        # so it is available April 1; the second consecutive one fires on May 1.
        self.assertEqual([a[0] for a in alerts], [date(2026, 5, 1)])
        self.assertEqual(alerts[0][1:3], (60, 30))

    def test_minimum_counts_block_small_issuers(self):
        counts = {shift_month(date(2025, 1, 1), k): (1 if k < 12 else 3) for k in range(24)}
        self.assertEqual(edgar.alerts_from_counts(counts), [])


class TradeTests(unittest.TestCase):
    sessions = weekdays(date(2026, 12, 1), date(2027, 3, 31))

    def test_trade_is_first_report_after_alert(self):
        reports = {date(2027, 1, 27): date(2027, 1, 27), date(2027, 2, 24): date(2027, 2, 24)}
        plan = edgar.plan_trade(date(2027, 1, 1), reports, self.sessions)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["entry_date"], date(2027, 1, 26))
        self.assertEqual(plan["exit_date"], date(2027, 1, 28))

    def test_trade_states(self):
        self.assertEqual(edgar.plan_trade(date(2027, 1, 1), {}, self.sessions)["status"], "awaiting_report")
        late = {date(2027, 7, 15): date(2027, 7, 15)}
        self.assertEqual(edgar.plan_trade(date(2027, 1, 1), late, self.sessions)["status"], "no_item_2_02_in_window")
        future = {date(2027, 3, 31): date(2027, 3, 31)}
        self.assertEqual(edgar.plan_trade(date(2027, 1, 1), future, self.sessions)["status"], "awaiting_prices")
        early = {date(2027, 1, 1): date(2027, 1, 1), date(2026, 12, 31): None}
        self.assertEqual(edgar.plan_trade(date(2026, 12, 30), {date(2026, 12, 31): None}, self.sessions)["status"],
                         "no_usable_report_date")
        self.assertEqual(edgar.plan_trade(date(2026, 12, 31), early, self.sessions)["status"],
                         "signal_unavailable_at_entry")

    def test_score_trade_needs_both_prices_and_wins_only_above_benchmark(self):
        row = {"entry_date": date(2027, 1, 26), "exit_date": date(2027, 1, 28)}
        stock = {date(2027, 1, 26): 100.0, date(2027, 1, 28): 103.0}
        bench = {date(2027, 1, 26): 50.0, date(2027, 1, 28): 51.0}
        scored = edgar.score_trade(row, stock, bench)
        self.assertEqual(scored["win"], 1)
        self.assertAlmostEqual(scored["excess_return"], 0.01)
        self.assertEqual(edgar.score_trade(row, {}, bench)["status"], "missing_entry_or_exit_price")
        losing = edgar.score_trade(row, {date(2027, 1, 26): 100.0, date(2027, 1, 28): 101.0}, bench)
        self.assertEqual(losing["win"], 0)


class ReportTests(unittest.TestCase):
    def test_report_handles_empty_and_scored_ledgers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = datetime(2027, 2, 1, tzinfo=timezone.utc)
            self.assertIn("Inconclusive", edgar.write_report(root, now))
            edgar.write_rows(root / "alerts.csv", edgar.ALERT_FIELDS, [{
                "ticker": "ADBE", "cik": "796343", "term": "Adobe", "signal_date": "2027-01-01", "current": 30,
                "prior": 15, "sustained_ratio": 2.0, "stock_return": 0.03, "excess_return": 0.01, "win": 1,
                "status": "scored"}])
            edgar.write_rows(root / "baseline.csv", edgar.BASE_FIELDS, [
                {"ticker": "X", "cik": "1", "stock_return": 0.01, "excess_return": -0.01, "win": 0, "status": "scored"},
                {"ticker": "Y", "cik": "2", "stock_return": 0.02, "excess_return": 0.01, "win": 1, "status": "scored"}])
            text = edgar.write_report(root, now)
            self.assertIn("| Signal trades | 1 | 1 (100%)", text)
            self.assertIn("| ADBE | Adobe | 2027-01-01", text)


if __name__ == "__main__":
    unittest.main()
