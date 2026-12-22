"""The desk's engines: one strategy decided bar by bar gives what the batch replay gives (live/engines.py)."""
import datetime as dt
import unittest

import numpy as np

from trading_agents import pool
from trading_agents.lab import methods
from trading_agents.lab.types import Costs, Window
from trading_agents.live import bars as B
from trading_agents.live import engines as E
from trading_agents.source import RunDirSource

from tests import lab_fixtures as F
from tests.helpers import GOLDEN

HOUR, DAY = F.HOUR_MS, F.DAY_MS
START = dt.date(2026, 12, 2)


def ms(text):
    return int(dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)


def book_of(md):
    book = B.BarBook()
    for key, b in md._bars.items():
        book.seed(key, b.data)
    return book, {s: f.data for s, f in md._funding.items()}


def seed_row(sid):
    return next(r for r in pool.seed_rows(RunDirSource(GOLDEN)) if r['id'] == sid)


def lab_row(family, params, symbols=('BTCUSDT',), start=START):
    return dict(id=f'{family}-r1-0001', name=family, floor='directional', family=family, source='lab', params=params,
                symbols=list(symbols), forward_start=start, history_start='2026-03-01' if start == START else '2024-01-01')


BREAKOUT = dict(symbol='BTCUSDT', interval='4h', entry_n=12, exit_n=6, atr_n=6, atr_stop=2.0, vol_lookback=20,
                vol_target=0.5, max_lev=2.0, direction='both')


class Seeds(unittest.TestCase):
    """The recorded market, to the golden forward runs."""

    def check(self, sid, md):
        golden = F.golden(sid)
        d = E.decider(seed_row(sid))
        book, funding = book_of(md)
        end = ms('2026-12-16')
        view = d.decide(book, funding, end)
        self.assertIsNone(view.waiting)
        self.assertEqual(view.as_of, end)
        return golden, d, view

    def test_velez_gate(self):
        golden, d, view = self.check('hourly_5x', F.recorded())
        self.assertEqual(d.interval, '1h')
        got = [{k: t[k] for k in golden['trades'][0]} for t in view.trades]
        self.assertEqual(got, golden['trades'])
        self.assertAlmostEqual(view.equity, golden['equity'][-1][1], places=2)

    def test_trend(self):
        golden, d, view = self.check('trend_1d', F.recorded())
        self.assertEqual(d.interval, '1d')
        self.assertAlmostEqual(view.equity, golden['equity'][-1][1], places=2)
        self.assertEqual(len([t for t in view.trades if t['entry_time'] < '2026-12-15']), len(golden['trades']))

    def test_carry_is_two_hedged_legs_per_coin(self):
        golden, d, view = self.check('carry_btc_eth', F.recorded_carry())
        self.assertAlmostEqual(view.equity, golden['equity'][-1][1], places=1)
        self.assertEqual([(x['symbol'], x['market'], x['side']) for x in view.legs],
                         [('BTCUSDT', 'spot', 'long'), ('BTCUSDT', 'perp', 'short'),
                          ('ETHUSDT', 'spot', 'long'), ('ETHUSDT', 'perp', 'short')])
        self.assertAlmostEqual(sum(x['notional'] * (1 if x['side'] == 'long' else -1) for x in view.legs), 0)
        perp = view.legs[1]
        self.assertEqual(perp['spot_ref_price'], view.legs[0]['ref_price'])


class BarByBar(unittest.TestCase):
    def test_velez_gate_hour_by_hour_is_the_same_as_all_at_once(self):
        md = F.recorded()
        book, funding = book_of(md)
        steps, whole = E.decider(seed_row('hourly_5x')), E.decider(seed_row('hourly_5x'))
        seen = []
        for t in range(ms('2026-12-10'), ms('2026-12-14') + 1, HOUR):
            view = steps.decide(book, funding, t)
            self.assertEqual(view.as_of, t)
            for x in view.legs:
                self.assertLessEqual(ms(x['entry_time'][:-1]), t)
            seen.append(len(view.trades))
        self.assertEqual(seen, sorted(seen))                        # a trade once made stays made
        end = whole.decide(book, funding, ms('2026-12-14'))
        self.assertEqual((view.trades, view.equity, view.legs), (end.trades, end.equity, end.legs))

    def test_a_lab_velez_gate_pays_funding_as_its_forward_replay_does(self):
        md = F.recorded()
        c = F.candidate('hourly_5x')
        p = dict(symbol='BTCUSDT', cross='ETHUSDT', features=c['features'], lev=c['lev'], genome=c['genome'])
        row = lab_row('velez_gate', p, ('BTCUSDT', 'ETHUSDT'))
        # A print every 8 hours to the end of the bars: the recorded file stops in November.
        t = np.arange(ms('2026-12-01T00:00:00'), ms('2026-12-16'), 8 * HOUR) + 3
        funding = np.concatenate([md.funding('BTCUSDT').data, np.column_stack([t, np.full(len(t), 5e-4)])])
        book, _ = book_of(md)
        view = E.decider(row).decide(book, {'BTCUSDT': funding}, ms('2026-12-16'))
        data = methods.base.MarketData(md._bars.values(), [F.Funding('BTCUSDT', funding)])
        ev = methods.get('velez_gate', row['symbols']).evaluate(p, data, Window('forward', START, dt.date(2026, 12, 16)), Costs())
        self.assertTrue(any(x['funding'] for x in ev.trades))
        self.assertAlmostEqual(view.equity, ev.equity[-1][1], places=1)
        self.assertEqual([x['pnl'] for x in view.trades], [x['pnl'] for x in ev.trades])

    def test_a_late_funding_print_rebuilds_instead_of_stopping(self):
        book, funding = book_of(F.recorded())
        late = {'BTCUSDT': funding['BTCUSDT'][:-3]}
        a, b = E.decider(seed_row('hourly_5x')), E.decider(seed_row('hourly_5x'))
        a.decide(book, late, ms('2026-12-10'))
        self.assertEqual(a.decide(book, funding, ms('2026-12-12')).equity,
                         b.decide(book, funding, ms('2026-12-12')).equity)

    def test_a_four_hour_strategy_never_sees_a_part_bar(self):
        md = F.synthetic_market(days=60)
        book, funding = book_of(md)
        start = dt.date(2024, 2, 1)
        d = E.decider(lab_row('breakout', BREAKOUT, start=start))
        self.assertEqual(d.interval, '4h')
        t0 = ms('2024-02-20T08:00:00')
        at = d.decide(book, funding, t0)
        for h in (1, 2, 3):
            self.assertEqual(d.due(t0 + h * HOUR), t0)              # nothing new to decide on
        self.assertEqual(d.due(t0 + 4 * HOUR), t0 + 4 * HOUR)
        self.assertEqual(d.decide(book, funding, t0 + 3 * HOUR), at)

    def test_a_lab_family_decided_step_by_step_makes_the_batch_trades(self):
        md = F.synthetic_market(days=60)
        book, funding = book_of(md)
        start = dt.date(2024, 2, 1)
        d = E.decider(lab_row('breakout', BREAKOUT, start=start))
        opened = []
        for t in range(ms('2024-02-01T04:00:00'), ms('2024-02-12') + 1, 4 * HOUR):
            for tr in d.decide(book, funding, t).trades:
                if tr['entry_time'] not in opened:
                    opened.append(tr['entry_time'])
                    self.assertEqual(ms(tr['entry_time'][:-1]), t)   # traded at the close it was decided on
        ev = methods.get('breakout').evaluate(BREAKOUT, md, Window('forward', start, dt.date(2024, 2, 12)), Costs())
        self.assertTrue(opened)
        self.assertEqual(opened, [x['entry_time'] for x in ev.trades])


class Views(unittest.TestCase):
    def test_a_leg_says_everything_the_risk_view_needs(self):
        md = F.synthetic_market(days=60)
        book, funding = book_of(md)
        d = E.decider(lab_row('breakout', BREAKOUT, start=dt.date(2024, 2, 1)))
        view = next(v for t in range(ms('2024-02-02'), ms('2024-02-20'), 4 * HOUR)
                    if (v := d.decide(book, funding, t)).legs)
        leg = view.legs[0]
        self.assertEqual(set(leg), {'strategy_id', 'floor', 'symbol', 'market', 'side', 'units', 'notional', 'share',
                                    'entry_time', 'entry_price', 'mark_price', 'ref_price', 'spot_ref_price', 'as_of'})
        self.assertEqual((leg['market'], leg['strategy_id']), ('perp', 'breakout-r1-0001'))
        self.assertAlmostEqual(leg['notional'], leg['units'] * leg['mark_price'])
        self.assertAlmostEqual(leg['share'], leg['notional'] / view.equity)

    def test_before_the_first_bar_after_its_start_it_waits(self):
        book, funding = book_of(F.recorded())
        view = E.decider(seed_row('hourly_5x')).decide(book, funding, ms('2026-12-01'))
        self.assertTrue(view.waiting)
        self.assertEqual((view.trades, view.legs, view.equity), ([], [], None))

    def test_a_strategy_whose_code_fails_waits_with_the_reason(self):
        md = F.synthetic_market(days=60)
        book, funding = book_of(md)
        view = E.decider(lab_row('breakout', dict(BREAKOUT, entry_n=200), start=dt.date(2024, 1, 5))).decide(
            book, funding, ms('2024-01-08'))
        self.assertIn('history', view.waiting)


if __name__ == '__main__':
    unittest.main()
