"""Mechanics of the minute-bar families (reversal, breakout, lead-lag) and their event simulator.

Everything here runs on synthetic prices: these tests check signals, costs, funding, causality and that the
event simulator gives what the bar-by-bar one gives. They say nothing about returns (AGENTS.md).
"""
import datetime as dt
import unittest

import numpy as np

from tests import lab_fixtures as F
from trading_agents.lab import methods
from trading_agents.lab.agents import tidy
from trading_agents.lab.methods import intraday as X
from trading_agents.lab.methods import simulator as S
from trading_agents.lab.methods.base import MarketData, parse_time
from trading_agents.lab.types import Bars, Costs, Funding, Window
from trading_agents.live import cadence

T0 = F._day_ms('2024-01-01')
DAY = F.DAY_MS
UNIVERSE = ('ETHUSDT', 'BTCUSDT')
NAMES = ('minute_reversal', 'minute_breakout', 'lead_lag')
DAYS = 32
WIN = Window('train', dt.date(2024, 1, 26), dt.date(2024, 2, 1))


def prices(seed, n, shared=None):
    rng = np.random.default_rng(seed)
    r = rng.standard_t(3, n) * 0.0012
    if shared is not None:
        r = 0.3 * r + np.r_[0.0, shared[:-1]]
    return r


def bars(symbol, interval, r, seed=0):
    ms = X.BAR_MS[interval]
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]]
    rng = np.random.default_rng(seed + 50)
    v = rng.lognormal(0, 1, len(c))
    data = np.column_stack([T0 + np.arange(len(c)) * ms, o, np.maximum(o, c) * 1.0005, np.minimum(o, c) * 0.9995, c, v,
                            v * rng.uniform(0.2, 0.8, len(c))])
    return Bars(symbol, interval, 'perp', data)


def market(interval, change=None):
    """BTC, and an ETH that follows it a bar later. `change` = (bar, factor): later prices are scaled."""
    n = DAYS * DAY // X.BAR_MS[interval]
    b = prices(1, n)
    e = prices(2, n, b)
    if change is not None:
        k, jump = change
        for r in (b, e):
            r[k:] = np.random.default_rng(9).normal(0, 0.004, n - k)
            r[k] += jump
    prints = np.array([[T0 + k * 8 * F.HOUR_MS, 0.0004 * (-1) ** (k // 5)] for k in range(1, DAYS * 3)])
    return MarketData([bars('BTCUSDT', interval, b, 1), bars('ETHUSDT', interval, e, 2)],
                      [Funding('BTCUSDT', prints), Funding('ETHUSDT', prints)])


def draws(name, interval, k=6):
    m = methods.get(name, UNIVERSE)
    out = []
    for seed in range(k):
        p = dict(tidy(m.sample(np.random.default_rng(seed))), interval=interval)
        # Loose triggers, so that synthetic prices trade often enough to test something.
        for key, v in dict(entry_z=2.0, volume_mult=0.5, min_move=0.003, min_range=0.003, flow=0.0, gap=0.002,
                           lead_move=0.002).items():
            if key in p:
                p[key] = v
        out.append(p)
    return m, out


def bar_by_bar(sig):
    """The same signals as a decide() for simulator.run."""
    state = {'until': None, 'rule': None}

    def decide(i, side, held):
        if side == 0:
            if sig.entry[i] and sig.size[i] > 0:
                state['i'] = i
                return int(sig.entry[i]), float(sig.size[i])
            return None
        if held >= sig.hold or sig.exit_at(state['i'], side, i) is not None:
            return 0, 0.0
        return None
    return decide


class EventSimulator(unittest.TestCase):
    def compare(self, name, interval, costs, prints_on=True, size=1.0):
        m, params = draws(name, interval)
        md = market(interval)
        traded = 0
        for p in params:
            sig = m.signals(p, md)
            sig.size = sig.size * size
            b = md.bars(p['symbol'], interval, 'perp').data
            prints = md.funding(p['symbol']).data if prints_on else None
            fast = X.run(b, X.BAR_MS[interval], WIN, costs, prints, sig)
            slow = S.run(b, X.BAR_MS[interval], WIN, costs, prints, bar_by_bar(sig))
            self.assertEqual(fast.trades, slow.trades)
            self.assertEqual(fast.equity, slow.equity)
            self.assertEqual(fast.day_closes, slow.day_closes)
            self.assertEqual(fast.extra, slow.extra)
            traded += len(fast.trades)
        return traded

    def test_equals_the_bar_by_bar_simulator(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertGreater(self.compare(name, '15m', Costs()), 0)
                self.assertGreater(self.compare(name, '5m', Costs(scale=2.0)), 0)
                self.assertGreater(self.compare(name, '5m', Costs(), prints_on=False), 0)

    def test_equals_it_when_the_account_is_wiped_out(self):
        self.assertGreater(self.compare('minute_breakout', '15m', Costs(), size=60.0), 0)


class Families(unittest.TestCase):
    def test_registered_with_bounded_history(self):
        for name in NAMES:
            m = methods.get(name, UNIVERSE)
            for seed in range(30):
                p = tidy(m.sample(np.random.default_rng(seed)))
                m.check(p)
                q = tidy(m.mutate(p, np.random.default_rng(seed + 1)))
                m.check(q)
                self.assertLessEqual(m.warmup(q) * X.BAR_MS[q['interval']], m.lead_days * DAY)
                self.assertEqual(cadence.interval_of(q, m.needs(q)), q['interval'])
                self.assertTrue(all(b[1] == q['interval'] and b[2] == 'perp' for b in m.needs(q).bars))
                self.assertEqual(m.needs(q).funding, (q['symbol'],))

    def test_searches_intervals_inside_the_hour(self):
        self.assertEqual(X.INTERVALS, ('1m', '3m', '5m', '15m', '30m'))
        for name in NAMES:
            m = methods.get(name, UNIVERSE)
            seen = {m.sample(np.random.default_rng(s))['interval'] for s in range(80)}
            self.assertEqual(seen, set(X.INTERVALS))

    def test_evaluate_is_deterministic_and_charges_costs(self):
        for name in NAMES:
            m, params = draws(name, '15m')
            md = market('15m')
            for p in params:
                a, b = m.evaluate(p, md, WIN, Costs()), m.evaluate(p, md, WIN, Costs())
                self.assertEqual((a.equity, a.trades), (b.equity, b.trades))
                self.assertEqual(len(a.equity), 7)
                self.assertEqual(a.metrics['trades'], len(a.trades))
                closed = [t for t in a.trades if t['exit_time']]
                for t in closed:
                    self.assertGreater(t['fee'], 2 * 0.0012 * t['notional'] * 0.8)
                self.assertIsNotNone(a.metrics['buy_and_hold_return'])
                self.assertEqual(len(m.behaviour(a)), 4)

    def test_later_prices_never_change_earlier_trades(self):
        def before(ev, cut):
            out = []
            for t in ev.trades:
                if parse_time(t['entry_time']) <= cut:
                    out.append((t['entry_time'], t['side'], round(t['notional'], 6)))
                if t['exit_time'] and parse_time(t['exit_time']) <= cut:
                    out.append(t['exit_time'])
            return out
        ms = X.BAR_MS['15m']
        for name in NAMES:
            m, params = draws(name, '15m')
            seen = 0
            for k in range(26 * 96 + 5, 31 * 96, 61):
                for jump in (0.05, -0.05):
                    for p in params[:3]:
                        a = before(m.evaluate(p, market('15m'), WIN, Costs()), T0 + k * ms)
                        b = before(m.evaluate(p, market('15m', (k, jump)), WIN, Costs()), T0 + k * ms)
                        self.assertEqual(a, b)
                        seen += len(a)
            self.assertGreater(seen, 0)

    def test_too_little_history_is_refused(self):
        m, (p, *_) = draws('minute_breakout', '30m')
        with self.assertRaisesRegex(ValueError, 'of history'):
            m.evaluate(p, market('30m'), Window('train', dt.date(2024, 1, 1), dt.date(2024, 1, 20)), Costs())

    def test_a_reversal_fades_a_spike(self):
        n = DAYS * 288
        r = np.random.default_rng(3).normal(0, 0.0002, n)
        k = 27 * 288
        r[k:k + 3] = -0.01
        r[k + 3:k + 6] = 0.006
        md = MarketData([bars('BTCUSDT', '5m', r)], [Funding('BTCUSDT', np.zeros((0, 2)))])
        p = dict(symbol='BTCUSDT', interval='5m', lookback=3, entry_z=6.0, min_move=0.02, volume_mult=0.0, take=0.5,
                 stop=1.0, max_hold=48, vol_lookback=240, vol_target=0.3, max_lev=1.0, direction='both')
        (t,) = methods.get('minute_reversal', UNIVERSE).evaluate(p, md, WIN, Costs()).trades
        self.assertEqual(t['side'], 'long')
        self.assertEqual(parse_time(t['entry_time']), T0 + (k + 3) * 300_000)
        self.assertEqual(parse_time(t['exit_time']), T0 + (k + 6) * 300_000)

    def test_lead_lag_follows_the_leader(self):
        n = DAYS * 288
        rng = np.random.default_rng(4)
        b = rng.normal(0, 0.0005, n)
        e = b + rng.normal(0, 0.0001, n)
        k = 27 * 288
        b[k], e[k], e[k + 1] = 0.02, 0.0, 0.02
        md = MarketData([bars('BTCUSDT', '5m', b), bars('ETHUSDT', '5m', e)], [Funding('ETHUSDT', np.zeros((0, 2)))])
        m = methods.get('lead_lag', UNIVERSE)
        p = dict(symbol='ETHUSDT', interval='5m', lookback=1, beta_lookback=240, gap=0.01, lead_move=0.01, close_gap=0.5,
                 stop=0.03, max_hold=24, vol_lookback=240, vol_target=0.3, max_lev=1.0, direction='both')
        (t,) = m.evaluate(p, md, WIN, Costs()).trades
        self.assertEqual((t['side'], parse_time(t['entry_time'])), ('long', T0 + (k + 1) * 300_000))
        self.assertEqual(parse_time(t['exit_time']), T0 + (k + 2) * 300_000)
        self.assertEqual(m.needs(p).symbols, ('BTCUSDT', 'ETHUSDT'))
        self.assertEqual(m.leader('BTCUSDT'), 'ETHUSDT')

    def test_rolling_extremes_match_a_plain_loop(self):
        x = np.random.default_rng(5).normal(size=300)
        for n in (1, 2, 7, 64, 100):
            want = [np.nan if i < n else x[i - n:i].max() for i in range(300)]
            np.testing.assert_array_equal(X.prior_max(x, n), want)
            np.testing.assert_array_equal(X.prior_min(x, n), [-v for v in X.prior_max(-x, n)])


if __name__ == '__main__':
    unittest.main()
