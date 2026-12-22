"""The desk in the server: [desk] enabled, GET /api/desk/strategies, and no trade said twice in the event log."""
import datetime as dt
import os
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import __main__ as entry
from trading_agents import config
from trading_agents.app import create_app
from trading_agents.lab import work
from trading_agents.live.desk import Desk, Recorded, make_desk
from trading_agents.market import FixtureMarket
from trading_agents.models import Desk as DeskModel, DeskDetail
from trading_agents.refresh import Refresher
from trading_agents.store import Store

from tests.helpers import GOLDEN, NOW, Counter


class Configured(unittest.TestCase):
    def test_auto_is_on_with_live_prices_and_a_store_only(self):
        live = dict(feed='binance', market='archive', data_mode='store')
        self.assertTrue(config.Settings(**live).desk_on)
        for change in (dict(feed='none'), dict(feed='fake'), dict(market='fixtures'), dict(data_mode='stub'),
                       dict(desk='false')):
            self.assertFalse(config.Settings(**dict(live, **change)).desk_on, change)
        self.assertTrue(config.Settings(desk='true').desk_on)

    def test_a_bad_value_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'c.ini')
            with open(p, 'w', encoding='utf-8') as f:
                f.write('[desk]\nenabled = maybe\n')
            with self.assertRaisesRegex(ValueError, 'desk'):
                config.load(p)

    def test_the_macs_config_has_the_desk_on(self):
        s = config.load(os.path.join(config.REPO_ROOT, 'deploy', 'config.mac.ini'))
        self.assertTrue(s.desk_on)


class Server(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-desk-api-')
        work.clear_cache()

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def settings(self, **kw):
        return config.Settings(**dict(dict(data_dir=self.dir, runs_dir=GOLDEN, market='fixtures', desk='true'), **kw))

    def test_off_says_so(self):
        c = TestClient(entry.build(self.settings(desk='false')))
        self.assertEqual(c.get('/api/desk/strategies').json(), dict(enabled=False, live=False, strategies=[]))
        self.assertEqual(c.get('/api/desk/strategies/hourly_5x').status_code, 404)

    def test_the_seeds_on_the_recorded_market(self):
        import asyncio
        app = entry.build(self.settings())
        desk = app.state.ctx.desk
        self.assertIsInstance(desk.rest, Recorded)
        self.addCleanup(desk.close)
        asyncio.run(desk.tick())
        c = TestClient(app)
        got = DeskModel.model_validate(c.get('/api/desk/strategies').json())
        self.assertFalse(got.live)                                         # a recording, and it says so
        by = {s.id: s for s in got.strategies}
        self.assertEqual({k: v.cadence for k, v in by.items()},
                         {'carry_btc_eth': 'every day', 'hourly_5x': 'every hour', 'trend_1d': 'every day'})
        self.assertEqual(by['hourly_5x'].last_decision_at, dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc))
        self.assertEqual(by['hourly_5x'].next_decision_at, dt.datetime(2026, 12, 16, 1, tzinfo=dt.timezone.utc))
        self.assertEqual(by['carry_btc_eth'].status, 'waiting')            # the recording has no hedge prices
        self.assertEqual(by['carry_btc_eth'].reason, 'no BTCUSDT perp or ETHUSDT perp prices yet')
        d = DeskDetail.model_validate(c.get('/api/desk/strategies/hourly_5x').json())
        self.assertEqual(len(d.trades), d.trade_count)
        self.assertGreater(d.trade_count, 0)
        self.assertEqual(c.get('/api/desk/strategies/nope').status_code, 404)


class OneEventPerTrade(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-desk-dedupe-')
        work.clear_cache()

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def test_what_the_desk_said_the_daily_replay_does_not_repeat(self):
        import asyncio
        store = Store(os.path.join(self.dir, 's.sqlite3'))
        self.addCleanup(store.close)
        app = create_app(config.Settings(data_dir=self.dir, market='fixtures', desk='true'), store)
        ctx = app.state.ctx
        # The desk starts on 2 December, then trades through the fixtures, before any replay has run.
        clock = [dt.datetime(2026, 12, 2, tzinfo=dt.timezone.utc).timestamp() * 1000]
        desk = ctx.desk = Desk(ctx, rest=Recorded(ctx.settings), clock=lambda: clock[0], sockets=False)
        self.addCleanup(desk.close)
        desk.history = lambda key, start, end, h=desk.history: h(key, start, dt.date(2026, 12, 16))

        async def trade():
            await desk.tick()
            clock[0] = NOW.timestamp() * 1000
            await desk.tick()
        asyncio.run(trade())

        def said():
            return sorted((e.trial_id, e.kind) for e in store.events()
                          if e.kind.startswith('position_') and e.trial_id == 'hourly_5x')
        first = said()
        self.assertTrue(first)
        r = Refresher(store, FixtureMarket(), next_seq=Counter(ctx.hub.seq), clock=lambda: NOW)
        r.already_logged = desk.announced
        res = r.refresh()
        self.assertEqual(said(), first)
        self.assertTrue(any(t.trial_id == 'hourly_5x' for t in res.opened))    # the replay still stores them
        self.assertTrue(any(e.trial_id == 'carry_btc_eth' and e.kind == 'position_opened' for e in store.events()))

    def test_what_the_replay_said_the_desk_does_not_repeat(self):
        import asyncio
        store = Store(os.path.join(self.dir, 's.sqlite3'))
        self.addCleanup(store.close)
        app = create_app(config.Settings(data_dir=self.dir, market='fixtures', desk='true'), store)
        ctx = app.state.ctx
        Refresher(store, FixtureMarket(), next_seq=ctx.hub.next_seq, clock=lambda: NOW).refresh()
        before = len(store.events())
        ctx.hub.sent = ctx.hub.seq
        desk = ctx.desk = make_desk(ctx)
        self.addCleanup(desk.close)
        desk.store.first_seen('hourly_5x', 0)                              # as if the desk had always run
        asyncio.run(desk.tick())
        self.assertTrue(desk.trades('hourly_5x'))
        self.assertEqual([e for e in store.events()[before:] if e.trial_id == 'hourly_5x'], [])


if __name__ == '__main__':
    unittest.main()
