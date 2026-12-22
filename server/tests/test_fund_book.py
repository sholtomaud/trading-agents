"""The fund's book (fund.py): forward stats, leaderboard, probation, traders, supervisors, floors and the fund.

Synthetic equity curves exercise the mechanics only; nothing computed on them is a return (AGENTS.md).
"""
import datetime as dt
import math
import unittest

from trading_agents import fund as B
from trading_agents.config import FundSettings
from trading_agents.models import FloorDetail, Fund, Leaderboard, Strategy, Trader

D0 = dt.date(2026, 1, 1)


def day(i):
    return D0 + dt.timedelta(days=i)


def curve(returns, start=0, capital=10000.0):
    out, v = [(day(start), capital)], capital
    for i, r in enumerate(returns):
        v *= 1 + r
        out.append((day(start + i + 1), v))
    return out


def rec(sid, returns, floor='directional', start=0, bench=None, **kw):
    eq = curve(returns, start)
    b = None if bench is None else {'name': 'buy-and-hold', 'equity': curve(bench, start)}
    base = dict(id=sid, name=sid, floor=floor, family='trend', source='lab', discovered_by='r1-0001',
                symbols=['BTCUSDT'], params={}, params_summary='', code_hash='x', frozen_on=day(start),
                forward_start=day(start), trial_id=None, backtest={}, equity=eq, benchmark=b, trades=3,
                created_at=day(start))
    base.update(kw)
    return B.Record(**base)


def wobble(n, mean, amp=0.004, phase=0):
    """A deterministic return series with the given mean and some spread."""
    return [mean + amp * math.sin(0.9 * i + phase) for i in range(n)]


FS = FundSettings(min_days=5, trail_days=5, supervisor_every_days=3)


class Stats(unittest.TestCase):
    def test_forward_stats(self):
        r = rec('a', [0.01, -0.02, 0.03, 0.0, 0.01, 0.02], bench=[0.0] * 6)
        s = B.forward_stats(r.equity, r.benchmark, r.trades, min_days=5)
        self.assertEqual(s['days'], 6)
        v = [p[1] for p in r.equity]
        self.assertAlmostEqual(s['return_pct'], (v[-1] / v[0] - 1) * 100)
        self.assertAlmostEqual(s['vs_benchmark_pct'], s['return_pct'])
        self.assertAlmostEqual(s['max_drawdown'], 0.02)
        self.assertIsNotNone(s['sharpe'])
        self.assertEqual(s['trades'], 3)
        short = B.forward_stats(r.equity[:4], None, 0, min_days=5)
        self.assertIsNone(short['sharpe'])
        self.assertIsNone(short['vs_benchmark_pct'])
        empty = B.forward_stats([], None, 0, min_days=5)
        self.assertEqual((empty['days'], empty['return_pct'], empty['max_drawdown']), (0, None, None))

    def test_spark_is_the_last_60_points_over_the_start(self):
        eq = curve([0.001] * 100)
        sp = B.spark(eq)
        self.assertEqual(len(sp), 60)
        self.assertAlmostEqual(sp[-1], eq[-1][1] / eq[0][1])
        self.assertEqual(B.spark([]), [])


class Leaderboards(unittest.TestCase):
    def test_ranked_on_forward_sharpe_warming_up_after(self):
        recs = [rec('good', wobble(10, 0.01)), rec('ok', wobble(10, 0.002)), rec('new', wobble(3, 0.05), start=7),
                rec('neutral', wobble(10, 0.001), floor='market_neutral')]
        book = B.build_book(recs, FS, max_drawdown=0.2)
        lb = Leaderboard.model_validate(book.leaderboard('directional'))
        self.assertEqual([(s.id, s.rank, s.status) for s in lb.strategies],
                         [('good', 1, 'active'), ('ok', 2, 'active'), ('new', None, 'warming_up')])
        self.assertEqual(lb.min_days, 5)
        self.assertIn('Sharpe', lb.ranked_on)
        self.assertEqual([s.id for s in Leaderboard.model_validate(book.leaderboard(None)).strategies][:1], ['good'])
        self.assertEqual(Leaderboard.model_validate(book.leaderboard('market_neutral')).strategies[0].rank, 1)
        self.assertEqual([s.id for s in Leaderboard.model_validate(book.leaderboard(None, 'warming_up')).strategies],
                         ['new'])

    def test_drawdown_probation_then_retirement(self):
        # Three falls past the 20% limit, with recoveries between: probation, active, ... retired.
        rs = [0.01] * 6 + [-0.25, 0.4] + [0.01] * 3 + [-0.25, 0.4] + [0.01] * 3 + [-0.25, 0.4] + [0.01] * 3
        book = B.build_book([rec('wild', rs), rec('calm', wobble(len(rs), 0.001))], FS, max_drawdown=0.2)
        s = Strategy.model_validate(book.strategy('wild'))
        self.assertEqual(s.status, 'retired')
        self.assertIsNone(s.rank)
        self.assertEqual(Leaderboard.model_validate(book.leaderboard('directional')).strategies[-1].id, 'wild')
        hist = book.status_history('wild')
        self.assertEqual(hist[7], 'probation')   # the first fall, on day 7
        self.assertEqual(hist[8], 'active')

    def test_trailing_buy_and_hold_puts_it_on_probation(self):
        book = B.build_book([rec('lag', [0.001] * 12, bench=[0.01] * 12)], FS, max_drawdown=0.2)
        self.assertEqual(Strategy.model_validate(book.strategy('lag')).status, 'probation')


class Traders(unittest.TestCase):
    def test_cash_before_anything_is_ranked(self):
        book = B.build_book([rec('a', wobble(4, 0.01))], FS, max_drawdown=0.2)
        t = Trader.model_validate(book.trader('directional-top1'))
        self.assertEqual(t.holdings, [])
        self.assertTrue(all(v == t.equity[0][1] for _, v in t.equity))
        self.assertIn('cash', t.rebalances[0].reason.lower())

    def test_top1_holds_the_leader_from_the_next_day(self):
        # 'b' leads until day 8, then 'a' takes over; top1 switches at a close and earns the new
        # leader's return only from the day after.
        a = [0.001] * 8 + [0.05] * 6
        b = [0.004 + 0.01 * math.sin(i) for i in range(14)]
        book = B.build_book([rec('a', a), rec('b', b)], FS, max_drawdown=0.5)
        t = Trader.model_validate(book.trader('directional-top1'))
        held = {r.date: [h.strategy_id for h in r.holdings] for r in t.rebalances if r.holdings}
        first = min(held)
        self.assertEqual(first, day(5))           # the first close with min_days (5) forward days
        self.assertEqual(held[first], ['b'])
        switch = min(d for d, h in held.items() if h == ['a'])
        u = book.trader_units('directional-top1')
        i = (switch - D0).days
        # On the switch day itself the trader still earned b's return; a's only from the next day.
        self.assertAlmostEqual(u[i] / u[i - 1] - 1, b[i - 1])
        self.assertAlmostEqual(u[i + 1] / u[i] - 1, a[i])

    def test_no_lookahead_a_longer_history_never_changes_the_past(self):
        a, b, c = wobble(30, 0.003, phase=0), wobble(30, 0.002, amp=0.01, phase=1), wobble(30, 0.001, phase=2)
        full = B.build_book([rec('a', a), rec('b', b), rec('c', c)], FS, max_drawdown=0.5)
        short = B.build_book([rec('a', a[:18]), rec('b', b[:18]), rec('c', c[:18])], FS, max_drawdown=0.5)
        for tid in full.trader_ids('directional'):
            with self.subTest(tid):
                self.assertEqual(short.trader(tid)['equity'], full.trader(tid)['equity'][:19])
        self.assertEqual(short.floor('directional')['equity'], full.floor('directional')['equity'][:19])

    def test_every_style_gives_weights_that_add_up_to_at_most_one(self):
        recs = [rec(f's{i}', wobble(30, 0.001 * i, amp=0.002 * (i + 1), phase=i)) for i in range(6)]
        book = B.build_book(recs, FS, max_drawdown=0.5)
        styles = set()
        for tid in book.trader_ids('directional'):
            t = Trader.model_validate(book.trader(tid))
            styles.add(t.style)
            for r in t.rebalances:
                self.assertLessEqual(sum(h.weight for h in r.holdings), 1 + 1e-9)
                self.assertTrue(all(h.weight > 0 for h in r.holdings))
                self.assertTrue(r.reason)
        self.assertEqual(styles, {'top1', 'top3', 'inverse_vol', 'momentum', 'diversifier'})
        top3 = Trader.model_validate(book.trader('directional-top3'))
        self.assertEqual(len(top3.holdings), 3)
        s = Strategy.model_validate(book.strategy(top3.holdings[0].strategy_id))
        self.assertIn('directional-top3', [h.id for h in s.held_by])
        self.assertEqual(s.traders, len(s.held_by))


class FloorsAndFund(unittest.TestCase):
    def setUp(self):
        recs = [rec(f's{i}', wobble(25, 0.001 * (i + 1), amp=0.003, phase=i)) for i in range(4)]
        recs.append(rec('n1', wobble(20, 0.0005), floor='market_neutral', start=5))
        self.book = B.build_book(recs, FS, max_drawdown=0.5)

    def test_floor_equity_is_the_sum_of_its_traders(self):
        f = FloorDetail.model_validate(self.book.floor('directional'))
        traders = [Trader.model_validate(self.book.trader(t.id)) for t in f.traders_list]
        for i, (d, v) in enumerate(f.equity):
            self.assertAlmostEqual(v, sum(t.equity[i][1] for t in traders), places=6)
            self.assertEqual(d, traders[0].equity[i][0])
        self.assertAlmostEqual(sum(t.capital_share for t in f.traders_list), 1.0)
        self.assertTrue(all(t.capital_share >= FS.min_trader_share - 1e-12 for t in f.traders_list))
        self.assertEqual(f.equity[0][1], 10000.0)
        self.assertIn('Sharpe', f.supervisor.rule)
        self.assertIsNotNone(f.supervisor.last_rebalance)
        self.assertEqual(f.supervisor.next_rebalance - f.supervisor.last_rebalance, dt.timedelta(days=3))
        self.assertEqual(len(f.traders_list), 5)
        self.assertEqual(f.strategies, 4)
        self.assertEqual(f.best_strategy.id, f.leaderboard[0].id)

    def test_equal_shares_until_the_floor_has_min_days(self):
        f = self.book.floor('directional')
        first = self.book.supervisor_history('directional')
        self.assertTrue(all(abs(x - 0.2) < 1e-12 for x in first[0][1]))

    def test_fund_is_the_sum_of_its_floors_and_curves_start_at_one(self):
        fund = self.book.fund()
        Fund.model_validate(dict(fund, lab={'enabled': False}, tuning=[]))
        self.assertEqual(fund['capital'], 20000.0)
        d = FloorDetail.model_validate(self.book.floor('directional'))
        n = FloorDetail.model_validate(self.book.floor('market_neutral'))
        self.assertAlmostEqual(fund['equity_now'], d.equity_now + n.equity_now)
        self.assertEqual(fund['as_of'], max(d.equity[-1][0], n.equity[-1][0]))
        for c in fund['curves']:
            self.assertEqual(c['equity'][0][1], 1.0)
        self.assertEqual(sorted(f['rank'] for f in fund['floors']), [1, 2])
        self.assertLessEqual(len(fund['top_strategies']), 5)

    def test_empty_pool(self):
        book = B.build_book([], FS, max_drawdown=0.2)
        fund = book.fund()
        self.assertIsNone(fund['as_of'])
        self.assertEqual(fund['equity_now'], 20000.0)
        self.assertEqual([f['rank'] for f in fund['floors']], [None, None])
        f = FloorDetail.model_validate(book.floor('directional'))
        self.assertEqual((f.equity, f.forward.days, f.supervisor.last_rebalance), ([], 0, None))
        self.assertEqual(len(f.traders_list), 5)
        self.assertIsNone(book.floor('nowhere'))
        self.assertIsNone(book.trader('nobody'))
        self.assertIsNone(book.strategy('nothing'))


if __name__ == '__main__':
    unittest.main()
