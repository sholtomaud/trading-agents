"""Phase 1, the trading floor: what each agent is doing, intraday exposure from live prices, the cash
ledger and the advisory floor risk manager. Everything is derived from the run documents and the
`price` messages; nothing is invented.
"""
import datetime as dt
import json
import os
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents import floor as F
from trading_agents.app import create_app
from trading_agents.models import Trade, Trial
from trading_agents.source import RunDirSource
from trading_agents.stream import Hub

from tests.helpers import GOLDEN

NOW = dt.datetime(2026, 12, 16, 9, 30, tzinfo=dt.timezone.utc)
BTC_ENTRY, ETH_ENTRY = 46428.74, 1431.96
CARRY = 'funding carry BTC+ETH'
HOURLY = 'velez-agent hourly 5x'


def app_on(runs_dir, clock=lambda: NOW, **settings):
    s = config.Settings(runs_dir=runs_dir, **settings)
    return create_app(s, RunDirSource(runs_dir), hub=Hub(clock=clock))


def price(app, symbol, close):
    app.state.ctx.hub.publish('price', {'symbol': symbol, 't': '2026-12-16T09:29:00Z', 'close': close})


def agent(snap, trial_id):
    return next(a for a in snap['agents'] if a['trial_id'] == trial_id)


def ledger(snap, trial_id):
    return next(r for r in snap['ledger'] if r['trial_id'] == trial_id)


class GoldenFloorWithoutPrices(unittest.TestCase):
    """The golden runs (data through 2026-12-15) and no live price yet."""

    def setUp(self):
        self.app = app_on(GOLDEN)
        self.client = TestClient(self.app)
        self.snap = self.client.get('/api/floor').json()

    def test_each_agent_is_flat_or_in_position_from_the_run_files(self):
        s = self.snap
        self.assertEqual([a['trial_id'] for a in s['agents']], ['carry_btc_eth', 'hourly_5x', 'trend_1d'])
        self.assertEqual(agent(s, 'hourly_5x')['state'], 'flat')
        self.assertEqual(agent(s, 'trend_1d')['state'], 'flat')
        carry = agent(s, 'carry_btc_eth')
        self.assertEqual(carry['state'], 'in_position')
        self.assertTrue(carry['hedged'])
        legs = [(p['symbol'], p['leg'], p['side']) for p in carry['positions']]
        self.assertEqual(legs, [('BTCUSDT', 'long spot', 'long'), ('BTCUSDT', 'short perp', 'short'),
                                ('ETHUSDT', 'long spot', 'long'), ('ETHUSDT', 'short perp', 'short')])
        btc = carry['positions'][0]
        self.assertAlmostEqual(btc['units'], 5000 / BTC_ENTRY, places=12)
        self.assertEqual((btc['entry_price'], btc['entry_notional']), (BTC_ENTRY, 5000.0))

    def test_no_live_price_means_no_intraday_numbers(self):
        s = self.snap
        self.assertFalse(s['live'])
        self.assertIsNone(s['price_age_seconds'])
        self.assertEqual(s['feed_kind'], 'none')
        carry = agent(s, 'carry_btc_eth')
        for key in ('intraday_equity', 'unrealised_pnl', 'gross_exposure', 'net_exposure', 'leverage'):
            self.assertIsNone(carry[key], key)
        self.assertTrue(all(p['price'] is None and p['unrealised_pnl'] is None for p in carry['positions']))
        self.assertIsNone(s['totals']['gross_exposure'])
        # Without a price the reference exposure is still known: at the positions' own prices.
        self.assertAlmostEqual(carry['gross_exposure_ref'], 20000.0, places=6)
        self.assertAlmostEqual(carry['net_exposure_ref'], 0.0, places=6)

    def test_marks_drawdown_and_peak_come_from_the_daily_marks(self):
        hourly = agent(self.snap, 'hourly_5x')
        self.assertEqual((hourly['mark_date'], hourly['mark_equity'], hourly['peak_equity']),
                         ('2026-12-15', 8957.68, 10245.72))
        self.assertAlmostEqual(hourly['drawdown'], 1 - 8957.68 / 10245.72, places=9)
        t = self.snap['totals']
        self.assertAlmostEqual(t['mark_equity'], 8957.68 + 10000.0 + 9975.23, places=6)
        self.assertEqual(t['worst_trial_id'], 'hourly_5x')

    def test_next_decision_follows_each_engines_clock(self):
        s = self.snap
        self.assertEqual(agent(s, 'hourly_5x')['decision_every_seconds'], 3600)
        self.assertEqual(agent(s, 'hourly_5x')['next_decision_at'], '2026-12-16T10:00:00Z')
        self.assertEqual(agent(s, 'trend_1d')['next_decision_at'], '2026-12-17T00:00:00Z')
        self.assertEqual(agent(s, 'carry_btc_eth')['next_decision_at'], '2026-12-17T00:00:00Z')
        self.assertEqual(agent(s, 'hourly_5x')['inputs_through'], '2026-12-16T00:00:00Z')
        self.assertIn('1h bar', agent(s, 'hourly_5x')['waiting_for'])

    def test_cash_ledger_from_the_run_files(self):
        hourly = ledger(self.snap, 'hourly_5x')
        self.assertEqual(hourly['cash_in'], 10000.0)
        self.assertEqual(hourly['fees_paid'], 126.74)
        self.assertAlmostEqual(hourly['realised_pnl'], 35.45 - 753.62 + 20.44 - 344.58, places=6)
        self.assertEqual(hourly['deployed'], 0.0)
        self.assertEqual(hourly['cash'], 8957.68)
        carry = ledger(self.snap, 'carry_btc_eth')
        self.assertIsNone(carry['funding'])  # folded into the marks with the basis: not exactly derivable
        self.assertIn('funding', carry['funding_note'])
        self.assertEqual(carry['deployed'], 10000.0)
        self.assertAlmostEqual(carry['cash'], 9975.23 - 10000.0, places=6)
        self.assertEqual(ledger(self.snap, 'trend_1d')['realised_pnl'], 0.0)
        total = ledger(self.snap, None)
        self.assertEqual(total['name'], 'Floor')
        self.assertEqual(total['cash_in'], 30000.0)
        self.assertAlmostEqual(total['fees_paid'], 164.74, places=6)
        self.assertIn('carry', total['funding_note'])  # the floor's funding leaves out what is not derivable
        self.assertIn('No rebalance yet', ledger(self.snap, 'trend_1d')['basis'])

    def test_limits_are_reported_and_the_manager_is_advisory(self):
        s = self.snap
        self.assertEqual(s['limits'], {'max_gross_leverage': 3.0, 'max_trial_drawdown': 0.2,
                                       'max_floor_drawdown': 0.1})
        self.assertEqual(s['breaches'], [])
        self.assertIn('never trades', s['advisory'])

    def test_the_snapshot_on_ws_carries_the_floor(self):
        with self.client.websocket_connect('/ws') as ws:
            snap = ws.receive_json()
        self.assertEqual(snap['data']['floor']['agents'], self.snap['agents'])


class GoldenFloorWithPrices(unittest.TestCase):
    def setUp(self):
        self.app = app_on(GOLDEN)
        self.client = TestClient(self.app)

    def test_a_price_marks_the_open_legs_to_market(self):
        price(self.app, 'BTCUSDT', 50000.0)
        price(self.app, 'ETHUSDT', 1500.0)
        s = self.client.get('/api/floor').json()
        self.assertTrue(s['live'])
        self.assertEqual(s['price_age_seconds'], 0)
        carry = agent(s, 'carry_btc_eth')
        long_btc, short_btc = carry['positions'][:2]
        units = 5000 / BTC_ENTRY
        self.assertAlmostEqual(long_btc['unrealised_pnl'], units * (50000 - BTC_ENTRY), places=6)
        self.assertAlmostEqual(short_btc['unrealised_pnl'], -units * (50000 - BTC_ENTRY), places=6)
        self.assertAlmostEqual(long_btc['exposure'], units * 50000, places=6)
        # Both legs are priced at spot, so the hedge nets to zero.
        self.assertAlmostEqual(carry['unrealised_pnl'], 0.0, places=6)
        self.assertAlmostEqual(carry['net_exposure'], 0.0, places=6)
        gross = 2 * units * 50000 + 2 * (5000 / ETH_ENTRY) * 1500
        self.assertAlmostEqual(carry['gross_exposure'], gross, places=6)
        self.assertAlmostEqual(carry['intraday_equity'], 9975.23, places=6)
        self.assertAlmostEqual(carry['leverage'], gross / 9975.23, places=9)
        self.assertAlmostEqual(s['totals']['gross_exposure'], gross, places=6)
        self.assertAlmostEqual(s['totals']['equity'], 8957.68 + 10000.0 + 9975.23, places=6)

    def test_one_symbol_without_a_price_leaves_that_agent_without_intraday_numbers(self):
        price(self.app, 'BTCUSDT', 50000.0)
        carry = agent(self.client.get('/api/floor').json(), 'carry_btc_eth')
        self.assertIsNone(carry['gross_exposure'])
        self.assertIsNotNone(carry['positions'][0]['unrealised_pnl'])
        self.assertIsNone(carry['positions'][2]['unrealised_pnl'])

    def test_a_stale_price_is_not_live(self):
        clock = [NOW]
        app = app_on(GOLDEN, clock=lambda: clock[0])
        price(app, 'BTCUSDT', 50000.0)
        price(app, 'ETHUSDT', 1500.0)
        clock[0] = NOW + dt.timedelta(seconds=F.LIVE_FOR_SECONDS + 1)
        s = TestClient(app).get('/api/floor').json()
        self.assertFalse(s['live'])
        self.assertEqual(s['price_age_seconds'], F.LIVE_FOR_SECONDS + 1)
        self.assertIsNone(agent(s, 'carry_btc_eth')['gross_exposure'])

    def test_a_feed_that_is_down_is_not_live(self):
        price(self.app, 'BTCUSDT', 50000.0)
        price(self.app, 'ETHUSDT', 1500.0)
        self.app.state.ctx.set_feed('down')
        self.assertFalse(self.client.get('/api/floor').json()['live'])

    def test_fake_feed_prices_are_labelled_simulated(self):
        app = app_on(GOLDEN, feed='fake')
        s = TestClient(app).get('/api/floor').json()
        self.assertEqual(s['feed_kind'], 'fake')
        self.assertTrue(s['simulated_prices'])


class WaitingFloor(unittest.TestCase):
    def test_every_agent_waits_for_its_first_day(self):
        with tempfile.TemporaryDirectory() as empty:
            s = TestClient(app_on(empty)).get('/api/floor').json()
        self.assertEqual({a['state'] for a in s['agents']}, {'waiting'})
        for a in s['agents']:
            self.assertIn('first complete day', a['waiting_for'])
            self.assertIsNone(a['mark_equity'])
            self.assertEqual(a['positions'], [])
        self.assertEqual(s['totals']['mark_equity'], 30000.0)  # starting capital, not yet traded
        self.assertEqual(ledger(s, None)['cash_in'], 30000.0)


def _trial(tid, engine, equity, bench, trades, bar='1h'):
    trial = Trial(id=tid, name=tid, engine=engine, bar=bar, frozen_on='2026-12-02', trial_start='2026-12-02',
                  planned_days=90, why='', caveat=None, status='running', start_capital=10000.0,
                  open_positions=[t for t in trades if t.exit_time is None], trade_count=len(trades),
                  fees_paid=round(sum(t.fee for t in trades), 2), data_as_of=dt.date.fromisoformat(equity[-1][0]),
                  estimated=False, equity=equity, benchmark={'name': 'BTC buy-and-hold', 'equity': bench})
    return trial, trades


def _trade(tid, i, **kw):
    base = dict(trial_id=tid, index=i, symbol='BTCUSDT', exit_time=None, exit_price=None, pnl=None)
    return Trade(**{**base, **kw})


class Engines(unittest.TestCase):
    """Plumbing checks on hand-made run data (not market evidence): the per-engine formulas."""

    def test_an_open_velez_trade_is_cash_plus_unrealised_since_entry(self):
        trades = [_trade('v', 0, entry_time='2026-12-03T01:00:00Z', exit_time='2026-12-03T05:00:00Z', side='long',
                         entry_price=100.0, exit_price=110.0, notional=1000.0, fee=2.0, pnl=98.0),
                  _trade('v', 1, entry_time='2026-12-04T01:00:00Z', side='short', entry_price=200.0,
                         notional=3000.0, fee=3.0)]
        t = _trial('v', 'velez_gate', [['2026-12-02', 10000.0], ['2026-12-04', 10200.0]],
                   [['2026-12-02', 10000.0], ['2026-12-04', 10100.0]], trades)
        snap = F.build_floor([t], {'BTCUSDT': 190.0}, F.RiskLimits(), NOW, live=True)
        a = snap.agents[0]
        self.assertEqual(a.state, 'in_position')
        p = a.positions[0]
        self.assertEqual((p.side, p.units, p.ref_price, p.pnl_since), ('short', 15.0, 200.0, 'entry'))
        self.assertAlmostEqual(p.unrealised_pnl, 150.0)
        self.assertAlmostEqual(a.base_equity, 10000.0 + 98.0 - 3.0)
        self.assertAlmostEqual(a.intraday_equity, 10095.0 + 150.0)
        self.assertAlmostEqual(a.net_exposure, -15 * 190.0)
        self.assertAlmostEqual(a.gross_exposure, 15 * 190.0)
        row = F.ledger_row(t[0], t[1], a)
        self.assertEqual((row.realised_pnl, row.deployed, row.cash), (98.0, 3000.0, 10095.0))

    def test_a_trend_position_is_its_exposure_of_the_last_mark_since_the_last_close(self):
        # Rebalanced to 60 % BTC at the 2026-12-03 close of 50,000; the benchmark puts the
        # 2026-12-05 close at 50,000 x 11,000 / 10,000 = 55,000.
        trades = [_trade('t', 0, entry_time='2026-12-03T23:59:59Z', side='long', entry_price=50000.0,
                         notional=6000.0, fee=9.0, exposure_after=0.6)]
        t = _trial('t', 'trend', [['2026-12-02', 10000.0], ['2026-12-03', 10000.0], ['2026-12-05', 10500.0]],
                   [['2026-12-02', 9000.0], ['2026-12-03', 10000.0], ['2026-12-05', 11000.0]], trades, bar='1d')
        snap = F.build_floor([t], {'BTCUSDT': 56100.0}, F.RiskLimits(), NOW, live=True)
        a = snap.agents[0]
        p = a.positions[0]
        self.assertEqual(a.state, 'in_position')
        self.assertAlmostEqual(p.ref_price, 55000.0)
        self.assertEqual(p.pnl_since, 'last_close')
        self.assertAlmostEqual(p.units, 0.6 * 10500.0 / 55000.0)
        self.assertAlmostEqual(a.intraday_equity, 10500.0 * (1 + 0.6 * (56100 / 55000 - 1)))
        row = F.ledger_row(t[0], t[1], a)
        self.assertIsNone(row.realised_pnl)  # a rebalance is not a closed trade
        self.assertAlmostEqual(row.deployed, 0.6 * 10500.0)

    def test_a_trend_at_zero_exposure_is_flat(self):
        trades = [_trade('t', 0, entry_time='2026-12-03T23:59:59Z', side='long', entry_price=50000.0,
                         notional=6000.0, fee=9.0, exposure_after=0.6),
                  _trade('t', 1, entry_time='2026-12-04T23:59:59Z', side='long', entry_price=50000.0,
                         notional=-6000.0, fee=9.0, exposure_after=0.0)]
        t = _trial('t', 'trend', [['2026-12-02', 10000.0], ['2026-12-04', 10000.0]],
                   [['2026-12-02', 10000.0], ['2026-12-04', 10000.0]], trades, bar='1d')
        self.assertEqual(F.build_floor([t], {}, F.RiskLimits(), NOW, live=False).agents[0].state, 'flat')


class Breaches(unittest.TestCase):
    def test_limits_are_checked_per_trial_and_for_the_floor(self):
        t = _trial('v', 'velez_gate', [['2026-12-02', 10000.0], ['2026-12-03', 12000.0], ['2026-12-04', 9000.0]],
                   [['2026-12-02', 10000.0], ['2026-12-04', 10000.0]], [])
        snap = F.build_floor([t], {}, F.RiskLimits(max_trial_drawdown=0.2, max_floor_drawdown=0.3), NOW, live=False)
        self.assertEqual([b.key for b in snap.breaches], ['v:drawdown'])
        b = snap.breaches[0]
        self.assertEqual((b.scope, b.metric, b.limit), ('trial', 'drawdown', 0.2))
        self.assertAlmostEqual(b.value, 0.25)

    def test_the_monitor_raises_once_and_clears_on_recovery(self):
        m = F.RiskMonitor()
        b = F.Breach(key='v:drawdown', scope='trial', trial_id='v', metric='drawdown', value=0.25, limit=0.2,
                     since=NOW, message='x')
        raised, cleared = m.update([b], NOW)
        self.assertEqual(([r.key for r in raised], cleared), (['v:drawdown'], []))
        self.assertEqual(m.update([b], NOW), ([], []))
        raised, cleared = m.update([], NOW)
        self.assertEqual((raised, [c.key for c in cleared]), ([], ['v:drawdown']))
        self.assertEqual(m.update([], NOW), ([], []))

    def test_a_breach_is_held_until_the_value_is_back_under_the_clear_ratio(self):
        limits = F.RiskLimits(max_trial_drawdown=0.2)
        active = {'v:drawdown': NOW}
        self.assertTrue(F.over(0.195, 0.2, 'v:drawdown', active))
        self.assertFalse(F.over(0.2 * F.CLEAR_RATIO - 1e-9, 0.2, 'v:drawdown', active))
        self.assertFalse(F.over(0.195, limits.max_trial_drawdown, 'v:drawdown', {}))

    def test_tick_publishes_one_event_per_breach_and_one_when_it_clears(self):
        with tempfile.TemporaryDirectory() as d:
            runs = os.path.join(d, 'runs')
            shutil.copytree(GOLDEN, runs)
            app = app_on(runs, max_trial_drawdown=0.1)
            hub, floor = app.state.ctx.hub, app.state.ctx.floor
            q = hub.subscribe()
            floor.tick()
            floor.tick()
            msgs = [json.loads(q.get_nowait()) for _ in range(q.qsize())]
            self.assertEqual([m['type'] for m in msgs], ['event'])
            e = msgs[0]['data']
            self.assertEqual((e['kind'], e['trial_id'], e['seq']), ('risk_breach', 'hourly_5x', msgs[0]['seq']))
            self.assertIn('Advisory', e['message'])
            self.assertIn('nothing was halted', e['message'])
            self.assertIn(e['seq'], [x.seq for x in app.state.ctx.source.events()])
            snap = TestClient(app).get('/api/floor').json()
            self.assertEqual([b['key'] for b in snap['breaches']], ['hourly_5x:drawdown'])

            # The trial recovers: its run file now ends back at its peak.
            path = os.path.join(runs, 'forward_hourly_5x.json')
            with open(path) as f:
                run = json.load(f)
            run['equity'].append(['2026-12-16', 10300.0])
            with open(path, 'w') as f:
                json.dump(run, f)
            floor.tick()
            msgs = [json.loads(q.get_nowait()) for _ in range(q.qsize())]
            self.assertEqual([(m['type'], m['data']['kind']) for m in msgs], [('event', 'risk_cleared')])
            self.assertEqual(TestClient(app).get('/api/floor').json()['breaches'], [])


class StoreFloor(unittest.TestCase):
    def test_the_store_serves_the_same_floor_and_keeps_breach_events(self):
        from trading_agents.store import Store
        from tests.helpers import copy_store
        with tempfile.TemporaryDirectory() as d:
            store = Store(copy_store(d))
            try:
                app = create_app(config.Settings(max_trial_drawdown=0.1), store,
                                 hub=Hub(start_seq=store.max_seq(), clock=lambda: NOW))
                s = TestClient(app).get('/api/floor').json()
                self.assertEqual(agent(s, 'carry_btc_eth')['state'], 'in_position')
                self.assertEqual(agent(s, 'hourly_5x')['mark_equity'], 8957.68)
                events = app.state.ctx.floor.tick()
                self.assertEqual([e.kind for e in events], ['risk_breach'])
                self.assertEqual(store.events()[-1], events[0])
            finally:
                store.close()


class RiskConfig(unittest.TestCase):
    def write(self, d, text):
        path = os.path.join(d, 'c.ini')
        with open(path, 'w') as f:
            f.write(text)
        return path

    def test_defaults_and_values(self):
        s = config.load(os.path.join(tempfile.gettempdir(), 'does-not-exist.ini'))
        self.assertEqual((s.max_gross_leverage, s.max_trial_drawdown, s.max_floor_drawdown), (3.0, 0.2, 0.1))
        with tempfile.TemporaryDirectory() as d:
            s = config.load(self.write(d, '[risk]\nmax_gross_leverage = 2.5\nmax_trial_drawdown = 0.15\n'
                                          'max_floor_drawdown = 0.05\n'))
        self.assertEqual((s.max_gross_leverage, s.max_trial_drawdown, s.max_floor_drawdown), (2.5, 0.15, 0.05))
        self.assertNotIn('risk', s.extra)

    def test_out_of_range_limits_are_refused(self):
        for text in ('[risk]\nmax_gross_leverage = 0\n', '[risk]\nmax_trial_drawdown = 1.5\n',
                     '[risk]\nmax_floor_drawdown = -0.1\n'):
            with self.subTest(text), tempfile.TemporaryDirectory() as d:
                with self.assertRaises(ValueError):
                    config.load(self.write(d, text))


class MainWiring(unittest.TestCase):
    def test_the_server_runs_the_floor_manager_in_the_background(self):
        from trading_agents import __main__ as entry
        app = entry.build(config.Settings())
        self.assertIsNotNone(app.state.ctx.floor)
        self.assertIn(F.run_floor, app.state.background)


if __name__ == '__main__':
    unittest.main()
