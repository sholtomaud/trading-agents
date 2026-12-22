"""Work package 2: the API serves the same trials and run documents from the store as the stub does."""
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import __main__ as entry
from trading_agents import config
from trading_agents.app import create_app
from trading_agents.market import ArchiveMarket, FixtureMarket
from trading_agents.store import Store

from tests.helpers import TRIAL_IDS, copy_store, refreshed_store, stub_app


class StoreApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = Store(refreshed_store()[0])
        cls.client = TestClient(create_app(config.Settings(), cls.store))
        cls.stub = TestClient(stub_app())

    @classmethod
    def tearDownClass(cls):
        cls.store.close()

    def both(self, path):
        a, b = self.client.get(path), self.stub.get(path)
        self.assertEqual((a.status_code, b.status_code), (200, 200), path)
        return a, b

    def test_trials_are_the_same_as_the_stub(self):
        a, b = self.both('/api/trials')
        self.assertEqual(a.json(), b.json())
        for tid in TRIAL_IDS:
            with self.subTest(tid):
                a, b = self.both(f'/api/trials/{tid}')
                self.assertEqual(a.json(), b.json())
                a, b = self.both(f'/api/trials/{tid}/trades')
                self.assertEqual(a.json(), b.json())

    def test_run_is_the_same_bytes_as_the_stub(self):
        for tid in TRIAL_IDS:
            with self.subTest(tid):
                a, b = self.both(f'/api/trials/{tid}/run')
                self.assertEqual(a.content, b.content)
                self.assertEqual(a.headers['content-type'], 'application/json')

    def test_events_and_health_come_from_the_store(self):
        evs = self.client.get('/api/events?limit=1000').json()
        self.assertEqual([e['seq'] for e in evs], [e.seq for e in reversed(self.store.events())])
        self.assertEqual(self.client.get('/api/health').json()['data_as_of'], '2026-12-15')


class StoreMode(unittest.TestCase):
    def test_main_builds_a_store_app_with_the_refresher(self):
        with tempfile.TemporaryDirectory() as d:
            copy_store(d)
            os.rename(os.path.join(d, 'store.sqlite3'), os.path.join(d, entry.STORE_FILE))
            s = config.Settings(data_dir=d, data_mode='store', market='fixtures')
            app = entry.build(s)
            ctx = app.state.ctx
            self.assertIsInstance(ctx.source, Store)
            self.assertIsInstance(app.state.refresher.market, FixtureMarket)
            self.assertIs(app.state.refresher.store, ctx.source)
            self.assertEqual(ctx.hub.seq, ctx.source.max_seq())
            with TestClient(app) as client:
                trials = client.get('/api/trials').json()
                self.assertEqual(sorted(t['id'] for t in trials), TRIAL_IDS)
            ctx.source.close()

    def test_archive_market_downloads_under_the_data_dir(self):
        with tempfile.TemporaryDirectory() as d:
            app = entry.build(config.Settings(data_dir=d, data_mode='store', market='archive'))
            m = app.state.refresher.market
            self.assertIsInstance(m, ArchiveMarket)
            self.assertTrue(m.workdir.startswith(d + os.sep))
            self.assertTrue(os.path.exists(os.path.join(d, entry.STORE_FILE)))
            app.state.ctx.source.close()

    def test_stub_mode_is_unchanged(self):
        app = entry.build(config.Settings())
        self.assertEqual(type(app.state.ctx.source).__name__, 'RunDirSource')


if __name__ == '__main__':
    unittest.main()
