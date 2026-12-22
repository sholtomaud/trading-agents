"""What each floor holds, what that puts at risk and what is hedged (exposure.py, issue #26).

Synthetic equity curves and positions exercise the arithmetic only; none of it is a result (AGENTS.md).
"""
import datetime as dt
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents import exposure as X
from trading_agents import fund as B
from trading_agents.app import create_app
from trading_agents.assistant import tools
from trading_agents.models import FloorRisk
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN
from tests.test_fund_book import FS, rec, wobble

NOW = dt.datetime(2026, 12, 16, 12, tzinfo=dt.timezone.utc)
LIMITS = dict(leverage=3.0, floor_drawdown=0.1, strategy_drawdown=0.2)


def leg(symbol='BTCUSDT', side='long', value=5000.0, market='perp', **kw):
    return dict(dict(symbol=symbol, market=market, side=side, value=value, entry_time='2026-01-10T00:00:00Z',
                     entry_price=100.0, mark_price=110.0), **kw)


def held(sid='s1', dollars=1000.0, equity=10000.0, positions=(), traders=1):
    return X.Held(id=sid, name=sid.upper(), dollars=dollars, equity=equity,
                  positions=None if positions is None else list(positions), traders=traders)


def risk(*strategies, equity=10000.0, peak=10000.0, name='Directional'):
    out = X.floor_risk(name, equity, peak, list(strategies), LIMITS, dt.date(2026, 1, 11))
    FloorRisk.model_validate(out)
    return out


class Positions(unittest.TestCase):
    def test_a_position_is_the_floors_share_of_the_strategys(self):
        # The strategy is long $5,000 on $10,000; the floor has $2,000 in it, so $1,000 of that long.
        r = risk(held(dollars=2000.0, positions=[leg()], traders=3))
        p = r['positions'][0]
        self.assertAlmostEqual(p['value'], 1000.0)
        self.assertAlmostEqual(p['share'], 0.1)
        self.assertEqual((p['strategy_id'], p['traders'], p['side'], p['entry_price'], p['mark_price']),
                         ('s1', 3, 'long', 100.0, 110.0))
        self.assertAlmostEqual(r['gross'], 1000.0)
        self.assertAlmostEqual(r['net'], 1000.0)
        self.assertAlmostEqual(r['leverage'], 0.1)

    def test_every_dollar_of_the_floor_is_somewhere(self):
        r = risk(held('a', 2000.0, positions=[leg()]), held('b', 3000.0, positions=[]), held('c', 500.0, positions=None))
        self.assertEqual((r['in_market'], r['waiting'], r['unknown'], r['cash']), (2000.0, 3000.0, 500.0, 4500.0))

    def test_a_strategy_nobody_holds_is_not_the_floors_position(self):
        r = risk(held(dollars=0.0, positions=[leg()]))
        self.assertEqual((r['positions'], r['gross'], r['stance']), ([], 0.0, 'flat'))

    def test_largest_first(self):
        r = risk(held('a', 1000.0, positions=[leg()]), held('b', 4000.0, positions=[leg('ETHUSDT')]))
        self.assertEqual([p['strategy_id'] for p in r['positions']], ['b', 'a'])


class Hedges(unittest.TestCase):
    PAIR = [leg(value=4000.0, market='spot'), leg(side='short', value=4000.0)]

    def test_long_spot_and_short_perp_of_one_strategy_is_a_hedge(self):
        r = risk(held(positions=self.PAIR), name='Market-neutral')
        self.assertEqual(r['stance'], 'hedged')
        self.assertAlmostEqual(r['hedged_share'], 1.0)
        c = r['coins'][0]
        self.assertAlmostEqual(c['long'], 400.0)
        self.assertAlmostEqual(c['short'], 400.0)
        self.assertAlmostEqual(c['hedged'], 400.0)
        self.assertAlmostEqual(c['net'], 0.0)
        self.assertAlmostEqual(r['net'], 0.0)
        self.assertTrue(all(p['hedged'] for p in r['positions']))
        fall = next(s for s in r['scenarios'] if s['key'] == 'fall')
        self.assertAlmostEqual(fall['pnl'], 0.0)
        gap = next(s for s in r['scenarios'] if s['key'] == 'gap')
        self.assertAlmostEqual(gap['pnl'], -4.0)
        self.assertIn('hedged', r['summary'])
        self.assertTrue(any('unding' in x for x in r['remaining']))

    def test_a_directional_long_is_not_hedged_and_says_so(self):
        r = risk(held(positions=[leg()]))
        self.assertEqual((r['stance'], r['hedged_share']), ('unhedged', 0.0))
        self.assertFalse(r['positions'][0]['hedged'])
        self.assertAlmostEqual(next(s for s in r['scenarios'] if s['key'] == 'fall')['pnl'], -50.0)
        self.assertAlmostEqual(next(s for s in r['scenarios'] if s['key'] == 'rise')['pnl'], 50.0)
        self.assertNotIn('gap', [s['key'] for s in r['scenarios']])
        self.assertIn('none of it is hedged', r['summary'])
        self.assertIn('would lose about $50', r['summary'])

    def test_a_short_loses_when_prices_rise(self):
        r = risk(held(positions=[leg(side='short')]))
        self.assertIn('rose 10%', r['summary'])
        self.assertAlmostEqual(next(s for s in r['scenarios'] if s['key'] == 'rise')['pnl'], -50.0)

    def test_two_strategies_on_opposite_sides_offset_but_are_not_a_hedge(self):
        r = risk(held('a', positions=[leg()]), held('b', positions=[leg(side='short', value=3000.0)]))
        c = r['coins'][0]
        self.assertAlmostEqual(c['hedged'], 0.0)
        self.assertAlmostEqual(c['offset'], 300.0)
        self.assertEqual(r['stance'], 'unhedged')
        self.assertIn('different strategies', r['hedging'])

    def test_a_long_in_one_coin_does_not_hedge_a_short_in_another(self):
        r = risk(held(positions=[leg(), leg('ETHUSDT', 'short')]))
        self.assertEqual(r['hedged_share'], 0.0)
        self.assertAlmostEqual(r['net'], 0.0)
        self.assertNotIn('would lose about $0', r['summary'])
        self.assertIn('none of it is hedged', r['summary'])

    def test_a_partial_hedge(self):
        r = risk(held(positions=[leg(value=6000.0, market='spot'), leg(side='short', value=2000.0)]))
        self.assertEqual(r['stance'], 'partly_hedged')
        self.assertAlmostEqual(r['hedged_share'], 0.5)


class Words(unittest.TestCase):
    def test_flat_floor(self):
        r = risk(held(positions=[]))
        self.assertEqual(r['stance'], 'flat')
        self.assertIsNone(r['hedged_share'])
        self.assertEqual(r['scenarios'], [])
        self.assertIn('holds no positions', r['summary'])

    def test_a_flat_floor_still_says_whether_it_would_hedge(self):
        flat = [held(positions=[])]
        no = X.floor_risk('Directional', 1e4, 1e4, flat, LIMITS, None, hedges=False)['hedging']
        self.assertIn('None of its strategies hedges', no)
        yes = X.floor_risk('Market-neutral', 1e4, 1e4, flat, LIMITS, None, hedges=True)['hedging']
        self.assertIn('funding carry', yes)

    def test_unknown_positions_are_never_called_flat(self):
        r = risk(held(positions=None))
        self.assertEqual(r['stance'], 'unknown')
        self.assertNotIn('holds no positions', r['summary'])
        self.assertIn('$1,000', r['summary'])
        r = risk(held('a', positions=None), held('b', positions=[leg()]))
        self.assertIn('leaves out $1,000', r['summary'])

    def test_limits_say_what_is_enforced(self):
        r = risk(held(positions=[leg()]), equity=9500.0)
        by = {x['key']: x for x in r['limits']}
        self.assertAlmostEqual(by['drawdown']['value'], 0.05)
        self.assertEqual((by['drawdown']['limit'], by['drawdown']['enforced']), (0.1, False))
        self.assertAlmostEqual(by['leverage']['value'], 500 / 9500)
        self.assertEqual((by['leverage']['limit'], by['leverage']['enforced']), (3.0, False))
        self.assertTrue(any('20%' in c for c in r['controls']))


class FromTheBook(unittest.TestCase):
    def test_dollars_follow_the_traders_sleeves_and_weights(self):
        recs = [rec('a', wobble(20, 0.01), positions=[leg()]), rec('b', wobble(20, 0.002, phase=1), positions=[])]
        book = B.build_book(recs, FS, 0.2)
        r = book.floor_risk('directional', LIMITS)
        fl = book.floors['directional']
        want = sum(tr['sleeve'][-1] * tr['weights'].get(0, 0.0) for tr in fl.traders)
        self.assertGreater(want, 0)
        self.assertAlmostEqual(r['in_market'], want)
        self.assertAlmostEqual(r['positions'][0]['value'], want * 5000.0 / recs[0].equity[-1][1])
        self.assertAlmostEqual(r['in_market'] + r['waiting'] + r['unknown'] + r['cash'], fl.equity[-1][1])
        self.assertEqual(r['as_of'], fl.dates[-1])
        self.assertEqual(book.floor_risk('market_neutral', LIMITS)['stance'], 'flat')
        self.assertIsNone(book.floor_risk('nope', LIMITS))


class Seeds(unittest.TestCase):
    """The paper trials' positions, from their golden run files."""

    @classmethod
    def setUpClass(cls):
        cls.src = RunDirSource(GOLDEN)

    def positions(self, tid):
        return X.seed_positions(self.src.trial(tid), self.src.trades(tid))

    def test_carry_is_long_spot_and_short_perp_of_each_coin(self):
        ps = self.positions('carry_btc_eth')
        self.assertEqual([(p['symbol'], p['market'], p['side']) for p in ps],
                         [('BTCUSDT', 'spot', 'long'), ('BTCUSDT', 'perp', 'short'),
                          ('ETHUSDT', 'spot', 'long'), ('ETHUSDT', 'perp', 'short')])
        self.assertAlmostEqual(ps[0]['value'], ps[1]['value'])
        self.assertIsNone(ps[1]['entry_price'])       # the run file has the spot entry only

    def test_flat_seeds(self):
        self.assertEqual(self.positions('hourly_5x'), [])
        self.assertEqual(self.positions('trend_1d'), [])

    def test_an_open_velez_trade_is_worth_what_the_mark_says(self):
        t = self.src.trial('hourly_5x')
        first = self.src.trades('hourly_5x')[0]
        op = first.model_copy(update=dict(exit_time=None, exit_price=None, pnl=None, notional=20000.0, fee=20.0))
        t = t.model_copy(update=dict(equity=t.equity[:-1] + [(t.equity[-1][0], 10480.0)]))
        p, = X.seed_positions(t, [op])
        gain = 500.0 if op.side == 'long' else -500.0       # cash is 10,000 - 20 of fees
        self.assertAlmostEqual(p['value'], 20000.0 + gain)
        self.assertAlmostEqual(p['mark_price'], op.entry_price * (1 + gain / 20000.0))
        self.assertEqual(p['market'], 'perp')


class Api(unittest.TestCase):
    def test_a_floor_carries_its_risk(self):
        d = tempfile.mkdtemp(prefix='ta-exposure-')
        self.addCleanup(shutil.rmtree, d, True)
        app = create_app(config.Settings(runs_dir=GOLDEN, data_dir=d, max_floor_drawdown=0.07), RunDirSource(GOLDEN))
        client = TestClient(app)
        f = FloorRisk.model_validate(client.get('/api/floors/directional/risk').json())
        self.assertEqual(f.stance, 'flat')           # nothing is ranked yet, so no trader holds anything
        self.assertAlmostEqual(f.cash, f.equity)
        self.assertEqual({x.key: x.limit for x in f.limits}['drawdown'], 0.07)
        self.assertEqual(client.get('/api/floors/nope/risk').status_code, 404)
        tool = tools.call(app.state.ctx, 'get_floor', {'floor_id': 'directional'}, NOW)
        self.assertIn('holds no positions', tool.text)
        recs = {r.id: r for r in app.state.ctx.fund._records()}
        self.assertEqual(len(recs['carry_btc_eth'].positions), 4)
        self.assertEqual(recs['hourly_5x'].positions, [])


if __name__ == '__main__':
    unittest.main()
