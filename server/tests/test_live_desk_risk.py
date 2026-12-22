"""The floor risk view shows what strategies hold now when the desk is on (fund.py, exposure.py, live/desk.py)."""
import datetime as dt
import unittest

from trading_agents import exposure as X
from trading_agents import fund as B
from trading_agents.models import FloorRisk

from tests.test_exposure import LIMITS, leg
from tests.test_fund_book import FS, rec, wobble
from tests.test_live_desk_fund import leg as desk_leg


class Risk(unittest.TestCase):
    def setUp(self):
        r = rec('a', wobble(20, 0.002))
        r.positions = [leg(side='long', value=5000.0)]
        self.book = B.build_book([r], FS, 0.2)
        self.equity = float(r.equity[-1][1])
        self.end = dt.datetime.combine(B._date(r.equity[-1][0]) + dt.timedelta(days=1), dt.time(), dt.timezone.utc)

    def risk(self, view):
        out = self.book.floor_risk('directional', LIMITS, lambda sid: view)
        FloorRisk.model_validate(out)
        return out

    def test_the_desks_legs_replace_the_marks_and_keep_their_share(self):
        at = self.end + dt.timedelta(hours=3)
        # Half of the strategy's equity on the desk, which has lost a fifth since the mark.
        now = 0.8 * self.equity
        r = self.risk((at, now, [dict(desk_leg('short', notional=now / 2), entry_time='2026-01-20T00:00:00Z',
                                      entry_price=1.0, mark_price=2.0)]))
        invested = r['in_market']
        self.assertGreater(invested, 0)
        self.assertEqual([p['side'] for p in r['positions']], ['short'])
        self.assertAlmostEqual(r['gross'], invested / 2)
        self.assertEqual(r['decided_at'], at)

    def test_a_desk_that_went_flat_shows_no_position(self):
        r = self.risk((self.end, self.equity, []))
        self.assertEqual((r['positions'], r['stance']), ([], 'flat'))

    def test_the_mark_stands_without_a_view_or_with_an_old_one(self):
        for view in (None, (self.end - dt.timedelta(hours=1), self.equity, [])):
            r = self.risk(view)
            self.assertEqual([p['side'] for p in r['positions']], ['long'])
            self.assertIsNone(r['decided_at'])

    def test_no_legs_is_flat_not_unknown(self):
        self.assertEqual(X.desk_positions([], 1.0), [])


if __name__ == '__main__':
    unittest.main()
