"""Mechanics of the explorer family, whose agents find their own speed, direction, coins, instrument and size.

Synthetic prices only: these tests check what it may search, costs, funding, hedging and causality. They say
nothing about returns (AGENTS.md).
"""
import datetime as dt
import tempfile
import unittest
from unittest import mock

import numpy as np

from tests import lab_fixtures as F
from trading_agents import config
from trading_agents.lab import forward, methods, work
from trading_agents.lab.agents import tidy
from trading_agents.lab.gate import floor_of
from trading_agents.lab.methods import explorer as X
from trading_agents.lab.methods.base import MarketData, parse_time
from trading_agents.lab.types import Bars, Costs, Funding, Window
from trading_agents.live import bars as B
from trading_agents.live import cadence
from trading_agents.live import engines as E

UNIVERSE = ('BTCUSDT', 'ETHUSDT', 'SOLUSDT')
DAYS = 200
T0 = F._day_ms('2024-01-01')
WIN = Window('train', dt.date(2024, 5, 20), dt.date(2024, 7, 10))
HALF = 60 * 24 + 140 * 24          # unused bars after the window's middle are changed in the causality test


def market(interval='4h', change=None, flat=False, rate=None, universe=UNIVERSE, days=DAYS):
    step = X.BAR_MS[interval]
    bars, funding = [], []
    for k, s in enumerate(universe):
        rng = np.random.default_rng(k)
        n = days * F.DAY_MS // step
        r = np.zeros(n) if flat else rng.normal(0, 0.01, n)
        if change is not None:
            r[change:] = np.random.default_rng(90 + k).normal(0, 0.03, n - change)
        c = 100.0 * np.exp(np.cumsum(r))
        v = rng.lognormal(3, 1, n)
        for m, tilt in (('perp', 1.0), ('spot', 0.999)):
            a = np.column_stack([T0 + np.arange(n) * step, np.r_[c[0], c[:-1]], c * 1.001, c * 0.999, c, v, v * rng.uniform(.3, .7, n)])
            a[:, 1:5] *= tilt
            bars.append(Bars(s, interval, m, a))
        prints = F.synthetic_funding(s, days, k, rate)
        funding.append(prints)
    return MarketData(bars, funding)


def params(**kw):
    p = dict(interval='4h', hold_hours=48.0, coins=['BTCUSDT', 'ETHUSDT'], hedged=False, direction='both', relative=False,
             signals=[['momentum', 240.0, 1.0]], threshold=0.5, max_open=2, daily_risk=0.01, max_lev=1.0, stop=0.0,
             leave_on_flip=False)
    p.update(kw)
    return p


def run(p, md=None, win=WIN, costs=Costs()):
    return methods.get('explorer', UNIVERSE).evaluate(p, md or market(p['interval']), win, costs)


class Search(unittest.TestCase):
    def setUp(self):
        self.m = methods.get('explorer', UNIVERSE)

    def draws(self, n=400):
        return [tidy(self.m.sample(np.random.default_rng(s))) for s in range(n)]

    def test_agents_start_from_every_speed_direction_and_instrument(self):
        ps = self.draws()
        self.assertEqual({p['interval'] for p in ps}, {'1m', '5m', '15m', '1h', '4h', '1d'})
        self.assertEqual({p['direction'] for p in ps if not p['hedged']}, {'both', 'long', 'short'})
        self.assertEqual({p['hedged'] for p in ps}, {True, False})
        self.assertEqual({s[0] for p in ps for s in p['signals']}, set(X.SIGNALS))
        holds = [p['hold_hours'] for p in ps]
        self.assertLess(min(holds), 0.1)
        self.assertGreater(max(holds), 30 * 24)

    def test_every_draw_and_change_is_allowed(self):
        for s, p in enumerate(self.draws(300)):
            self.m.check(p)
            q = tidy(self.m.mutate(p, np.random.default_rng(s), 2.0))
            self.m.check(q)
            self.assertLessEqual(max(x[1] for x in q['signals']) / 24 + X.VOL_DAYS, self.m.lead_days)

    def test_learning_can_change_the_speed_and_the_coins(self):
        rng, p = np.random.default_rng(1), params()
        seen = set()
        for _ in range(300):
            p = tidy(self.m.mutate(p, rng))
            seen.add((p['interval'], tuple(p['coins']), p['hedged']))
        self.assertGreater(len({s[0] for s in seen}), 3)
        self.assertGreater(len({s[1] for s in seen}), 3)
        self.assertEqual({s[2] for s in seen}, {True, False})

    def test_malformed_parameters_are_refused(self):
        for bad in (dict(coins=[]), dict(coins=['DOGEUSDT']), dict(interval='7m'), dict(signals=[]), dict(signals=[['tea', 5.0, 1.0]]),
                    dict(hold_hours=1e6), dict(max_lev=50.0), dict(direction='up'), dict(hedged=True, direction='short')):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.m.check(params(**bad))

    def test_it_reads_only_what_it_trades(self):
        n = self.m.needs(params())
        self.assertEqual(set(n.bars), {('BTCUSDT', '4h', 'perp'), ('ETHUSDT', '4h', 'perp')})
        n = self.m.needs(params(coins=['SOLUSDT'], hedged=True, direction='long', signals=[['bitcoin', 48.0, 1.0]]))
        self.assertEqual(set(n.bars), {('SOLUSDT', '4h', 'perp'), ('SOLUSDT', '4h', 'spot'), ('BTCUSDT', '4h', 'perp')})
        self.assertEqual(n.funding, ('SOLUSDT',))
        self.assertEqual(cadence.interval_of(params(), n), '4h')


class Trading(unittest.TestCase):
    def test_flat_prices_lose_exactly_the_costs(self):
        md = market(flat=True, rate=0.0)
        p = params(coins=['BTCUSDT'], max_open=1, signals=[['hour', 0.0, 1.0]], threshold=0.1, direction='long')
        for hedged, legs in ((False, 1), (True, 2)):
            with self.subTest(hedged=hedged):
                ev = run(dict(p, hedged=hedged), md)
                closed = [t for t in ev.trades if t['exit_time']]
                self.assertGreater(len(closed), 3)
                for t in closed:
                    self.assertAlmostEqual(t['pnl'], -2 * legs * 0.0012 * t['notional'], delta=1e-3 * t['notional'] * 0.01)
                self.assertAlmostEqual(ev.equity[-1][1], 10000 - sum(t['fee'] for t in ev.trades), places=5)

    def test_doubled_costs_cost_double(self):
        md = market(flat=True, rate=0.0)
        p = params(coins=['BTCUSDT'], max_open=1, signals=[['hour', 0.0, 1.0]], threshold=0.1, direction='long')
        a, b = run(p, md).trades[0], run(p, md, costs=Costs(scale=2.0)).trades[0]
        self.assertAlmostEqual(b['fee'] / b['notional'], 2 * a['fee'] / a['notional'])

    def test_a_short_receives_funding_and_a_long_pays_it(self):
        md = market(flat=True, rate=0.001)
        base = dict(coins=['BTCUSDT'], max_open=1, signals=[['hour', 0.0, 1.0]], threshold=0.1)
        long_ = run(params(direction='long', **base), md).trades[0]
        hedge = run(params(direction='long', hedged=True, **base), md).trades[0]
        self.assertGreater(long_['funding'], 0)
        self.assertLess(hedge['funding'], 0)
        # 48 hours hold six prints.
        self.assertAlmostEqual(long_['funding'] / long_['notional'], 0.006, places=6)
        none = run(params(direction='long', **base), md, costs=Costs(funding=False)).trades[0]
        self.assertEqual(none['funding'], 0)

    def test_a_hedge_ignores_the_price(self):
        p = params(coins=['BTCUSDT', 'ETHUSDT', 'SOLUSDT'], max_open=3, hedged=True, direction='long', threshold=0.1)
        ev = run(p, market(rate=0.0))
        self.assertTrue(ev.trades)
        self.assertEqual({t['side'] for t in ev.trades}, {'long spot / short perp'})
        gain = ev.equity[-1][1] - 10000 + sum(t['fee'] for t in ev.trades)
        self.assertLess(abs(gain), 0.1)

    def test_holding_time_direction_and_places_are_kept(self):
        for d in ('both', 'long', 'short'):
            ev = run(params(direction=d, hold_hours=24.0, max_open=1))
            self.assertTrue(ev.trades)
            sides = {t['side'] for t in ev.trades}
            self.assertEqual(sides, {'long', 'short'} if d == 'both' else {d})
            spans = [(parse_time(t['entry_time']), parse_time(t['exit_time'])) for t in ev.trades if t['exit_time']]
            self.assertTrue(all(b - a <= 24 * F.HOUR_MS for a, b in spans))
            self.assertTrue(all(b[0] >= a[1] for a, b in zip(spans, spans[1:])))

    def test_cash_and_trades_add_up(self):
        for s in range(40):
            m = methods.get('explorer', UNIVERSE)
            p = dict(tidy(m.sample(np.random.default_rng(s))), interval='4h')
            p = tidy(m.repair(dict(p, threshold=0.3)))
            ev = run(p, market(), costs=Costs())
            if ev.extra['wiped_out'] or any(t['exit_time'] is None for t in ev.trades):
                continue
            self.assertAlmostEqual(ev.equity[-1][1], 10000 + sum(t['pnl'] - t['funding'] for t in ev.trades), places=4)
            self.assertEqual(len(ev.equity), (WIN.end - WIN.start).days + 1)

    def test_a_coin_that_stops_trading_is_sold_a_day_later(self):
        md = market()
        b = md._bars['ETHUSDT', '4h', 'perp']
        cut = F._day_ms('2024-06-10')
        md._bars['ETHUSDT', '4h', 'perp'] = Bars(b.symbol, b.interval, b.market, b.data[b.data[:, 0] < cut])
        ev = run(params(coins=['ETHUSDT'], max_open=1, hold_hours=4000.0, threshold=0.1), md)
        self.assertTrue(ev.trades)
        self.assertIsNotNone(ev.trades[-1]['exit_time'])
        self.assertLessEqual(parse_time(ev.trades[-1]['exit_time']), cut + F.DAY_MS + 4 * F.HOUR_MS)

    def test_a_new_coin_waits_for_its_own_history(self):
        md = market()
        b = md._bars['ETHUSDT', '4h', 'perp']
        first = F._day_ms('2024-05-25')
        md._bars['ETHUSDT', '4h', 'perp'] = Bars(b.symbol, b.interval, b.market, b.data[b.data[:, 0] >= first])
        ev = run(params(threshold=0.1, max_open=2, hold_hours=4.0), md)
        eth = [parse_time(t['entry_time']) for t in ev.trades if t['symbol'] == 'ETHUSDT']
        self.assertTrue(eth)
        self.assertGreaterEqual(min(eth), first + X.VOL_DAYS * F.DAY_MS)

    def test_later_prices_never_change_earlier_trades(self):
        cut = 165 * 6
        a, b = market(), market(change=cut)
        when, seen = T0 + cut * 4 * F.HOUR_MS, 0
        m = methods.get('explorer', UNIVERSE)
        for s in range(60):
            p = tidy(m.repair(dict(m.sample(np.random.default_rng(s)), interval='4h', threshold=0.4)))
            x, y = ([(t['entry_time'], t['side'], t['symbol'], t['notional']) for t in run(p, md).trades
                     if parse_time(t['entry_time']) <= when] for md in (a, b))
            self.assertEqual(x, y)
            seen += len(x)
        self.assertGreater(seen, 100)

    def test_too_little_history_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'of history'):
            run(params(), win=Window('train', dt.date(2024, 1, 10), dt.date(2024, 3, 1)))


class InTheApp(unittest.TestCase):
    def test_known_to_the_settings(self):
        self.assertIn('explorer', config.FAMILIES)

    def test_a_hedged_find_goes_to_the_market_neutral_floor(self):
        self.assertEqual(floor_of('explorer', params(hedged=True, direction='long')), 'market_neutral')
        self.assertEqual(floor_of('explorer', params()), 'directional')
        self.assertEqual((floor_of('carry'), floor_of('trend')), ('market_neutral', 'directional'))

    def patched(self, md):
        def bars(root, market_, max_bytes, symbol, interval, mkt, start, end):
            if (symbol, interval, mkt) not in md._bars:
                return Bars(symbol, interval, mkt, np.zeros((0, 7)))
            a = md.bars(symbol, interval, mkt).data
            return Bars(symbol, interval, mkt, a[(a[:, 0] >= F._day_ms(start.isoformat())) & (a[:, 0] < F._day_ms(end.isoformat()))])
        return mock.patch.multiple(work, _bars=bars, _minute_bars=bars, _funding=lambda r, m, b, s, *a: md.funding(s))

    def test_the_desk_and_the_forward_replay_agree(self):
        md = market()
        start, end = '2024-05-20', '2024-07-10'
        daily = [Bars(s, '1d', 'spot', F.resample(md.bars(s, '4h', 'spot').data, 6)) for s in UNIVERSE]
        md = MarketData(list(md._bars.values()) + daily, list(md._funding.values()))
        for p in (params(threshold=0.1, max_open=2, hold_hours=4000.0), params(threshold=0.1, hedged=True, direction='long', hold_hours=4000.0)):
            with self.subTest(hedged=p['hedged']), self.patched(md):
                out = forward.replay('explorer', list(UNIVERSE), p, start, end, dict(root='x', history_start='2023-12-01', end=end))
                self.assertNotIn('error', out)
                d = E.decider(dict(id='x', name='x', floor='directional', family='explorer', source='lab', params=p,
                                   symbols=list(UNIVERSE), forward_start=dt.date.fromisoformat(start), history_start='2023-12-01'))
                book = B.BarBook()
                for key, b in md._bars.items():
                    book.seed(key, b.data)
                view = d.decide(book, {s: f.data for s, f in md._funding.items()}, F._day_ms(end))
                self.assertIsNone(view.waiting)
                self.assertEqual(view.equity, out['equity'][-1][1])
                legs = {(x['symbol'], x['market'], x['side']) for x in view.legs}
                self.assertTrue(legs)
                self.assertEqual(legs, {(x['symbol'], x['market'], x['side']) for x in out['positions']})
                if p['hedged']:
                    self.assertEqual({(m, s) for _, m, s in legs}, {('spot', 'long'), ('perp', 'short')})


if __name__ == '__main__':
    unittest.main()
