"""What each trader made or lost in dollars since its floor started, and that the floor's traders add up to the floor.

`capital` cannot answer this: the supervisor moves money between traders, so equity less capital is only the
result since its last split. Synthetic curves, mechanics only (AGENTS.md)."""
import unittest

from trading_agents import fund as B
from trading_agents.models import FloorDetail, Trader

from .test_fund_book import FS, rec, wobble


class TraderPnl(unittest.TestCase):
    def setUp(self):
        recs = [rec('a', wobble(20, 0.01)), rec('b', wobble(20, 0.004, phase=1)), rec('c', wobble(20, -0.003, phase=2))]
        self.book = B.build_book(recs, FS, max_drawdown=0.5)

    def test_traders_add_up_to_the_floor(self):
        f = FloorDetail.model_validate(self.book.floor('directional'))
        self.assertNotAlmostEqual(f.equity_now, f.capital)
        self.assertAlmostEqual(sum(t.pnl for t in f.traders_list), f.equity_now - f.capital)

    def test_money_moved_by_the_supervisor_is_not_profit(self):
        ts = [Trader.model_validate(self.book.trader(t['id'])) for t in self.book.floor('directional')['traders_list']]
        self.assertTrue(any(abs(t.pnl - (t.equity_now - t.capital)) > 1 for t in ts))
        for t in ts:  # a trader that only ever gained made money, whatever was moved away from it
            if t.forward.max_drawdown == 0 and t.forward.return_pct > 0:
                self.assertGreater(t.pnl, 0)

    def test_after_starting_again_only_the_new_money_counts(self):
        recs = [rec('a', wobble(20, 0.01)), rec('b', wobble(20, 0.004, phase=1)), rec('c', wobble(20, -0.003, phase=2))]
        days = [d for d, _ in self.book.floor('directional')['equity']]
        again = B.build_book(recs, FS, max_drawdown=0.5, start=days[8]).floor('directional')
        self.assertNotAlmostEqual(again['equity_now'], again['capital'])
        self.assertAlmostEqual(sum(t['pnl'] for t in again['traders_list']), again['equity_now'] - again['capital'])
        today = B.build_book(recs, FS, max_drawdown=0.5, start=days[-1]).floor('directional')
        self.assertEqual([t['pnl'] for t in today['traders_list']], [0.0] * len(today['traders_list']))

    def test_before_the_first_day_nothing_is_made(self):
        f = B.build_book([], FS, max_drawdown=0.5).floor('directional')
        self.assertEqual([t['pnl'] for t in f['traders_list']], [0.0] * len(f['traders_list']))


if __name__ == '__main__':
    unittest.main()
