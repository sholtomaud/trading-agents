"""Work packages 11 and 12: GET /api/lab/rooms, /api/lab/agents, /api/lab/agents/{id}, /api/lab/graduates."""
import datetime as dt
import tempfile
import unittest

from fastapi.testclient import TestClient

from tests.helpers import stub_app
from tests.lab_stub import registered
from tests.test_lab_rooms import Clock
from trading_agents import __main__ as entry
from trading_agents import config
from trading_agents.lab.rooms import Lab


def lab_settings(d, compute=False, **kw):
    lab = dict(enabled=True, rooms=2, agents_per_room=6, seed=2, room_families=(('stub',),), symbols=('BTCUSDT',),
               train_start=dt.date(2026, 4, 1), validation_start=dt.date(2026, 8, 1), test_start=dt.date(2026, 10, 1),
               test_end=dt.date(2026, 12, 1), children=2, generation_seconds=0, min_validation_sharpe=1.0,
               min_validation_trades=0)
    lab.update(kw)
    return config.Settings(data_dir=d, market='fixtures', lab=config.LabSettings(**lab),
                           compute=config.ComputeSettings(enabled=compute, max_workers=1))


class Disabled(unittest.TestCase):
    def test_lab_off_by_default(self):
        app = entry.build(config.Settings())
        self.assertIsNone(app.state.ctx.lab)
        c = TestClient(app)
        self.assertEqual(c.get('/api/lab/rooms').json()['enabled'], False)
        self.assertEqual(c.get('/api/lab/rooms').json()['rooms'], [])
        page = c.get('/api/lab/agents').json()
        self.assertEqual((page['total'], page['agents']), (0, []))
        self.assertEqual(c.get('/api/lab/agents/r1-0001').status_code, 404)
        self.assertEqual(c.get('/api/lab/graduates').json(), [])

    def test_openapi_lists_the_endpoints(self):
        spec = TestClient(stub_app()).get('/openapi.json').json()
        for path in ('/api/lab/rooms', '/api/lab/agents', '/api/lab/agents/{agent_id}', '/api/lab/graduates'):
            self.assertIn(path, spec['paths'])
        for name in ('LabRooms', 'LabAgentPage', 'LabAgentDetail', 'LabGraduate'):
            self.assertIn(name, spec['components']['schemas'])


class Enabled(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = registered()
        cls.reg.__enter__()
        cls.tmp = tempfile.TemporaryDirectory()
        lab = Lab(lab_settings(cls.tmp.name), clock=Clock())
        lab.setup()
        lab.run_inline(3)
        lab.close()
        cls.app = entry.build(lab_settings(cls.tmp.name))
        cls.client = TestClient(cls.app)

    @classmethod
    def tearDownClass(cls):
        cls.app.state.ctx.lab.close()
        cls.reg.__exit__(None, None, None)
        cls.tmp.cleanup()

    def test_without_compute_the_lab_is_shown_but_not_run(self):
        self.assertIsNotNone(self.app.state.ctx.lab)
        self.assertNotIn(self.app.state.ctx.lab.run, self.app.state.background)
        body = self.client.get('/api/lab/rooms').json()
        self.assertEqual((body['enabled'], body['running']), (True, False))
        self.assertEqual([r['id'] for r in body['rooms']], ['room-1', 'room-2'])
        r = body['rooms'][0]
        self.assertEqual(r['floor'], 'directional')
        self.assertEqual(r['agents'], 6)
        self.assertGreater(r['trials'], 0)
        self.assertEqual(r['archive']['cells'], 256)
        self.assertEqual(body['windows']['test'], {'start': '2026-10-01', 'end': '2026-12-01'})
        self.assertEqual(body['gate']['min_trades'], 30)

    def test_agents_filter_sort_and_page(self):
        page = self.client.get('/api/lab/agents', params=dict(room='room-2', limit=3, offset=0)).json()
        self.assertEqual(page['limit'], 3)
        self.assertEqual(len(page['agents']), 3)
        self.assertTrue(all(a['room_id'] == 'room-2' for a in page['agents']))
        total = page['total']
        rest = self.client.get('/api/lab/agents', params=dict(room='room-2', limit=100, offset=3)).json()
        self.assertEqual(len(rest['agents']), total - 3)
        vals = [a['best_validation'] for a in page['agents'] + rest['agents'] if a['best_validation'] is not None]
        self.assertEqual(vals, sorted(vals, reverse=True))
        by_trials = self.client.get('/api/lab/agents', params=dict(sort='trials')).json()['agents']
        self.assertEqual([a['trials'] for a in by_trials], sorted((a['trials'] for a in by_trials), reverse=True))
        self.assertEqual(self.client.get('/api/lab/agents', params=dict(sort='luck')).status_code, 422)
        self.assertEqual(self.client.get('/api/lab/agents', params=dict(limit=5000)).status_code, 422)
        grads = self.client.get('/api/lab/agents', params=dict(state='graduated')).json()
        self.assertTrue(all(a['state'] == 'graduated' for a in grads['agents']))
        self.assertEqual(grads['total'], len(self.client.get('/api/lab/graduates').json()))

    def test_agent_detail(self):
        aid = self.client.get('/api/lab/agents', params=dict(limit=1)).json()['agents'][0]['id']
        d = self.client.get(f'/api/lab/agents/{aid}')
        self.assertEqual(d.status_code, 200, d.text)
        d = d.json()
        self.assertEqual(d['id'], aid)
        self.assertGreaterEqual(len(d['curve']), 1)
        self.assertTrue(d['candidates'])
        self.assertEqual(d['candidates'][0]['window'], 'validation')
        self.assertIsNotNone(d['candidates'][0]['train'])
        self.assertTrue(d['recent'])
        self.assertEqual(d['room']['id'], d['room_id'])
        self.assertEqual(self.client.get('/api/lab/agents/nobody').status_code, 404)


class WithCompute(unittest.TestCase):
    def test_enabled_lab_and_pool_run_in_the_background(self):
        with tempfile.TemporaryDirectory() as d:
            app = entry.build(lab_settings(d, compute=True))
            ctx = app.state.ctx
            self.assertIs(ctx.lab.queue, ctx.pool.queue)
            self.assertIn(ctx.lab.run, app.state.background)
            ctx.lab.close()
            ctx.pool.queue.close()


if __name__ == '__main__':
    unittest.main()
