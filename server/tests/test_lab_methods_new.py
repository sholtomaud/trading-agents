"""Mechanics of the new method families (mean reversion, breakout) and their shared perp simulator.

Everything here runs on synthetic or hand-made prices: these tests check signals, sizing, costs,
funding and causality, and say nothing about returns (AGENTS.md).
"""
import datetime as dt
import unittest

import numpy as np

from tests import lab_fixtures as F
from trading_agents.lab import methods
from trading_agents.lab.methods import simulator as S
from trading_agents.lab.methods.base import MarketData
from trading_agents.lab.types import Bars, Costs, Funding, Window

H = F.HOUR_MS
T0 = F._day_ms('2024-01-01')
COSTS = Costs(fee=0.001, slippage=0.0002)


def flat(n=72, price=100.0):
    t = T0 + np.arange(n) * H
    c = np.full(n, price)
    return np.column_stack([t, c, c, c, c, np.ones(n), np.ones(n) / 2])


def script(plan):
    """decide() that follows {bar index: (side, size)}."""
    return lambda i, side, held: plan.get(i)


WIN = Window('train', dt.date(2024, 1, 1), dt.date(2024, 1, 4))


class Simulator(unittest.TestCase):
    def test_round_trip_at_a_flat_price_loses_exactly_two_sides_of_costs(self):
        for costs in (COSTS, Costs(fee=0.0005, slippage=0.001), Costs(fee=0.001, slippage=0.0002, scale=2.0)):
            res = S.run(flat(), H, WIN, costs, None, script({2: (1, 0.5), 9: (0, 0)}))
            n = 10000.0 * 0.5
            lost = 2 * n * (costs.fee + costs.slippage) * costs.scale
            self.assertAlmostEqual(res.equity[-1][1], 10000.0 - lost, places=9)
            (t,) = res.trades
            self.assertAlmostEqual(t['fee'], lost, places=9)
            self.assertAlmostEqual(t['pnl'], -lost, places=9)
            self.assertEqual((t['side'], t['notional']), ('long', n))

    def test_short_round_trip_costs_the_same(self):
        res = S.run(flat(), H, WIN, COSTS, None, script({2: (-1, 1.0), 9: (0, 0)}))
        self.assertAlmostEqual(res.equity[-1][1], 10000.0 - 2 * 10000.0 * 0.0012, places=9)
        self.assertEqual(res.trades[0]['side'], 'short')

    def test_long_pays_positive_funding_and_short_receives_it(self):
        prints = np.array([[T0 + k * 8 * H, 0.0001] for k in range(1, 9)])
        held = [p for p in prints[:, 0] if T0 + 3 * H < p <= T0 + 60 * H]   # filled at the close of bar 2
        for side in (1, -1):
            res = S.run(flat(), H, WIN, Costs(fee=0.0, slippage=0.0), prints, script({2: (side, 1.0), 59: (0, 0)}))
            self.assertAlmostEqual(res.trades[0]['funding'], side * 10000.0 * 0.0001 * len(held), places=9)
            self.assertAlmostEqual(res.equity[-1][1], 10000.0 - side * 10000.0 * 0.0001 * len(held), places=9)
        off = S.run(flat(), H, WIN, Costs(fee=0.0, slippage=0.0, funding=False), prints, script({2: (1, 1.0)}))
        self.assertEqual(off.equity[-1][1], 10000.0)

    def test_funding_is_valued_at_the_position_value(self):
        a = flat()
        a[10:, 1:5] = 110.0                       # price up 10% before the 16:00 print
        prints = np.array([[T0 + 16 * H, 0.001]])
        res = S.run(a, H, WIN, Costs(fee=0.0, slippage=0.0), prints, script({2: (1, 1.0)}))
        self.assertAlmostEqual(res.trades[0]['funding'], 10000.0 * 1.1 * 0.001, places=9)

    def test_daily_marks(self):
        res = S.run(flat(), H, WIN, COSTS, None, script({}))
        self.assertEqual([d for d, _ in res.equity], ['2023-12-31', '2024-01-01', '2024-01-02', '2024-01-03'])
        self.assertTrue(all(v == 10000.0 for _, v in res.equity))

    def test_open_position_is_marked_to_market_and_left_open(self):
        a = flat()
        a[30:, 1:5] = 101.0
        res = S.run(a, H, WIN, Costs(fee=0.0, slippage=0.0), None, script({2: (1, 2.0)}))
        self.assertAlmostEqual(res.equity[-1][1], 10000.0 + 20000.0 * 0.01, places=9)
        self.assertIsNone(res.trades[0]['exit_time'])

    def test_wiped_out_account_stops_trading(self):
        a = flat()
        a[20:, 1:5] = 40.0
        res = S.run(a, H, WIN, Costs(fee=0.0, slippage=0.0), None, script({2: (1, 3.0), 30: (1, 1.0)}))
        self.assertEqual(res.equity[-1][1], 0.0)
        self.assertEqual(len(res.trades), 1)

    def test_no_bars_in_window(self):
        with self.assertRaises(ValueError):
            S.run(flat(), H, Window('train', dt.date(2025, 1, 1), dt.date(2025, 1, 2)), COSTS, None, script({}))

    def test_resample_to_four_hours(self):
        a = F.synthetic_bars(days=2).data
        r = S.resample(a, H, 4 * H)
        self.assertEqual(len(r), 12)
        self.assertTrue(np.array_equal(r[:, 0], a[::4, 0]))
        self.assertTrue(np.array_equal(r[:, 4], a[3::4, 4]))
        self.assertTrue(np.array_equal(r[:, 2], a[:, 2].reshape(-1, 4).max(1)))


def market(c, symbol='BTCUSDT', rate=0.0001):
    n = len(c)
    t = T0 + np.arange(n) * H
    o = np.r_[c[0], c[:-1]]
    bars = Bars(symbol, '1h', 'perp', np.column_stack([t, o, np.maximum(o, c) * 1.001, np.minimum(o, c) * 0.999, c,
                                                      np.ones(n), np.ones(n) / 2]))
    prints = Funding(symbol, np.array([[T0 + k * 8 * H, rate] for k in range(1, n // 8)]))
    return MarketData([bars], [prints])


def noise(n, seed=0, vol=0.001):
    """A random walk."""
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, vol, n)))


def calm(n, seed=0, vol=0.0005):
    """Independent noise around 100: channel breaks and large z-scores are rare, so the planted ones stand out."""
    return 100 * (1 + np.random.default_rng(seed).normal(0, vol, n))


MR = dict(symbol='BTCUSDT', interval='1h', lookback=48, entry_z=3.0, exit_z=0.2, max_hold=48, vol_lookback=48,
          vol_target=0.5, max_lev=2.0, regime='none', regime_lookback=48, regime_threshold=0.1, direction='both')
BO = dict(symbol='BTCUSDT', interval='1h', entry_n=48, exit_n=24, atr_n=14, atr_stop=3.0, vol_lookback=48,
          vol_target=0.5, max_lev=2.0, direction='both')
DAYS = Window('train', dt.date(2024, 1, 5), dt.date(2024, 1, 20))


def bar(window_day, hour):
    return (window_day - 1) * 24 + hour


class MeanReversion(unittest.TestCase):
    m = methods.get('mean_reversion')

    def test_params_are_in_bounds(self):
        self.m.check(MR)

    def test_buys_a_dip_and_exits_when_price_reverts(self):
        c = calm(20 * 24)
        k = bar(7, 10)
        c[k:k + 3] *= 0.95                           # three-hour dip, then back
        ev = self.m.evaluate(MR, market(c), DAYS, COSTS)
        first = ev.trades[0]
        self.assertEqual(first['side'], 'long')
        self.assertEqual(first['entry_time'], S.iso_time(T0 + (k + 1) * H))
        self.assertEqual(first['exit_time'], S.iso_time(T0 + (k + 4) * H))

    def test_sells_a_spike_unless_long_only(self):
        c = calm(20 * 24)
        k = bar(7, 10)
        c[k:k + 3] *= 1.05
        self.assertEqual(self.m.evaluate(MR, market(c), DAYS, COSTS).trades[0]['side'], 'short')
        longs = self.m.evaluate(dict(MR, direction='long'), market(c), DAYS, COSTS).trades
        self.assertTrue(all(t['side'] == 'long' for t in longs))

    def test_size_targets_volatility(self):
        c = calm(20 * 24)
        k = bar(7, 10)
        c[k:k + 3] *= 0.95
        ev = self.m.evaluate(MR, market(c), DAYS, Costs(fee=0.0, slippage=0.0))
        r = np.diff(np.log(c))[k - MR['vol_lookback']:k]
        vol = r.std() * np.sqrt(24 * 365)
        self.assertAlmostEqual(ev.trades[0]['notional'], 10000.0 * min(MR['max_lev'], MR['vol_target'] / vol), places=6)

    def test_flat_regime_filter_blocks_entries_in_a_trend(self):
        c = calm(20 * 24) * np.exp(np.linspace(0, 1.0, 20 * 24))    # strong drift
        k = bar(7, 10)
        c[k:k + 3] *= 0.95
        p = dict(MR, regime='flat', regime_lookback=48, regime_threshold=0.02)
        self.assertEqual(self.m.evaluate(p, market(c), DAYS, COSTS).trades, [])

    def test_funding_and_costs_are_charged(self):
        c = noise(20 * 24, seed=3, vol=0.004)
        p = dict(MR, entry_z=1.5, max_hold=12)
        on = self.m.evaluate(p, market(c, rate=0.0005), DAYS, COSTS)
        self.assertGreater(len(on.trades), 3)
        self.assertNotEqual(sum(t['funding'] for t in on.trades), 0.0)
        self.assertGreater(on.metrics['fees'], 0.0)
        for t in on.trades:
            self.assertAlmostEqual(t['fee'], (t['notional'] + t['notional'] * t['exit_price'] / t['entry_price']) * 0.0012
                                   if t['exit_time'] else t['notional'] * 0.0012, places=6)

    def test_four_hour_bars(self):
        c = noise(20 * 24, seed=4, vol=0.004)
        ev = self.m.evaluate(dict(MR, interval='4h', lookback=20, vol_lookback=20, entry_z=1.5), market(c), DAYS, COSTS)
        self.assertGreater(len(ev.trades), 0)
        for t in ev.trades:
            self.assertEqual(S.parse_time(t['entry_time']) % (4 * H), 0)


class Breakout(unittest.TestCase):
    m = methods.get('breakout')

    def test_params_are_in_bounds(self):
        self.m.check(BO)
        with self.assertRaises(ValueError):
            self.m.check(dict(BO, exit_n=BO['entry_n'] + 1))

    def test_enters_on_a_new_high_and_leaves_on_the_atr_stop(self):
        c = calm(20 * 24, seed=5)
        k = bar(7, 10)
        c[k:] *= 1.05                                 # breaks the 48-hour high
        c[k + 10:] *= 0.9                             # then falls through the trailing stop
        ev = self.m.evaluate(BO, market(c), DAYS, COSTS)
        t = ev.trades[0]
        self.assertEqual((t['side'], t['entry_time']), ('long', S.iso_time(T0 + (k + 1) * H)))
        self.assertEqual(t['exit_time'], S.iso_time(T0 + (k + 11) * H))

    def test_short_on_a_new_low_unless_long_only(self):
        c = calm(20 * 24, seed=6)
        c[bar(7, 10):] *= 0.95
        self.assertEqual(self.m.evaluate(BO, market(c), DAYS, COSTS).trades[0]['side'], 'short')
        self.assertEqual(self.m.evaluate(dict(BO, direction='long'), market(c), DAYS, COSTS).trades[:1], [])

    def test_daily_bars(self):
        c = noise(120 * 24, seed=7, vol=0.004)
        w = Window('train', dt.date(2024, 3, 1), dt.date(2024, 4, 29))
        ev = self.m.evaluate(dict(BO, interval='1d', entry_n=20, exit_n=10, vol_lookback=20), market(c), w, COSTS)
        for t in ev.trades:
            self.assertEqual(S.parse_time(t['entry_time']) % F.DAY_MS, 0)


class Causality(unittest.TestCase):
    """Changing future bars never changes past decisions."""

    def check(self, family, params, seed):
        m = methods.get(family)
        c = noise(30 * 24, seed=seed, vol=0.006)
        w = Window('train', dt.date(2024, 1, 5), dt.date(2024, 1, 30))
        k = bar(15, 7)
        c2 = c.copy()
        c2[k:] = c[k - 1] * np.exp(np.cumsum(np.random.default_rng(seed + 99).normal(0, 0.02, len(c) - k)))
        a = m.evaluate(params, market(c), w, COSTS)
        b = m.evaluate(params, market(c2), w, COSTS)
        cut = T0 + k * H
        done = lambda ev: [t for t in ev.trades if t['exit_time'] and S.parse_time(t['exit_time']) < cut]
        self.assertGreater(len(done(a)), 0)
        self.assertEqual(done(a), done(b))
        entered = lambda ev: [(t['entry_time'], t['side'], t['notional']) for t in ev.trades if S.parse_time(t['entry_time']) < cut]
        self.assertEqual(entered(a), entered(b))
        before = lambda ev: [p for p in ev.equity if S.parse_time(p[0]) + F.DAY_MS <= cut]
        self.assertEqual(before(a), before(b))
        self.assertNotEqual(a.equity[-1], b.equity[-1])

    def test_mean_reversion(self):
        self.check('mean_reversion', dict(MR, entry_z=1.5, max_hold=12), 11)
        self.check('mean_reversion', dict(MR, interval='4h', lookback=20, vol_lookback=20, entry_z=1.2), 12)

    def test_breakout(self):
        self.check('breakout', dict(BO, entry_n=24, exit_n=12), 13)
        self.check('breakout', dict(BO, interval='4h', entry_n=12, exit_n=6, vol_lookback=20), 14)


class Determinism(unittest.TestCase):
    def test_same_seed_same_trials(self):
        data = F.synthetic_market(('BTCUSDT',), days=330)
        w = Window('train', dt.date(2024, 10, 27), dt.date(2024, 11, 25))
        for fam in ('mean_reversion', 'breakout'):
            m = methods.get(fam)
            runs = []
            for _ in range(2):
                rng = np.random.default_rng(42)
                p = m.mutate(m.sample(rng), rng)
                runs.append((p, m.evaluate(p, data, w, COSTS)))
            self.assertEqual(runs[0][0], runs[1][0])
            self.assertEqual(runs[0][1].equity, runs[1][1].equity)
            self.assertEqual(runs[0][1].trades, runs[1][1].trades)


if __name__ == '__main__':
    unittest.main()
