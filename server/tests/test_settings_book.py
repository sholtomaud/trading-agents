"""Saved risk limits and costs in the book (fund.py): they count from the day they were saved and never
change an earlier close (issue #40). Synthetic curves exercise the mechanics only (AGENTS.md)."""
import datetime as dt
import unittest

from trading_agents import fund as B
from trading_agents import risk_calls as RC
from trading_agents.ceo import directives as D

from tests.test_directives_book import at, directive, everything, records, upto
from tests.test_fund_book import FS, day, rec

BASE = dict(fixed_daily=0.0, monthly_costs=0.0, max_trial_drawdown=0.2, max_floor_drawdown=0.1, max_gross_leverage=3.0)


def steps(i, **changed):
    return [(dt.date.min, BASE), (day(i), {**BASE, **changed})]


class Book(unittest.TestCase):
    def test_a_strategy_drawdown_limit_counts_from_its_day(self):
        recs = [rec('d', [0.01] * 10 + [-0.03] + [0.01] * 19)]        # one dip at day 11, healed by day 14
        plain = B.build_book(recs, FS, 0.2).status_history('d')
        # The book is handed the limit in force now (0.02); the steps say when it began.
        tight = B.build_book(recs, FS, 0.02, policy=D.Policy([], steps=steps(5, max_trial_drawdown=0.02)))
        self.assertEqual(tight.status_history('d')[11], 'probation')
        self.assertEqual(tight.status_history('d')[:11], plain[:11])
        late = B.build_book(recs, FS, 0.02, policy=D.Policy([], steps=steps(20, max_trial_drawdown=0.02)))
        self.assertEqual(late.status_history('d'), plain)

    def test_the_traders_floor_and_leverage_limits_count_from_their_day(self):
        risk = RC.RiskCalls(day(0), 0.04, 1.5)
        book = B.build_book(records(), FS, 0.2, policy=D.Policy([], steps=steps(15, max_floor_drawdown=0.04,
                                                                                max_gross_leverage=1.5)), risk=risk)
        seen = {}
        fl = book.floors['directional']
        orig, calls = RC.decide, []
        self.addCleanup(setattr, RC, 'decide', orig)
        RC.decide = lambda r: calls.append((r.drawdown_limit, r.leverage_limit)) or orig(r)
        B.build_book(records(), FS, 0.2, policy=book.policy, risk=risk)
        self.assertTrue(fl.dates)
        for c in calls:
            seen[c] = seen.get(c, 0) + 1
        self.assertEqual(set(seen), {(0.1, 3.0), (0.04, 1.5)})

    def test_costs_under_a_solvency_directive_leave_earlier_closes_alone(self):
        rule = directive(1, 'solvency', {'reserve_months': 1}, at(0, 0) - dt.timedelta(hours=1))
        free = everything(B.build_book(records(), FS, 0.2, policy=D.Policy([rule])))
        paid = everything(B.build_book(records(), FS, 0.2, policy=D.Policy(
            [rule], steps=steps(15, fixed_daily=600.0, monthly_costs=600.0 * 30.4375))))
        self.assertEqual(upto(paid, day(14)), upto(free, day(14)))
        self.assertNotEqual(paid, free)


if __name__ == '__main__':
    unittest.main()
