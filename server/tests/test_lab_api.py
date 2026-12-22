"""Work package 8: the pool runs as a background task when [compute] enabled = true, and
GET /api/lab/pool reports it."""
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from tests.helpers import stub_app
from trading_agents import __main__ as entry
from trading_agents import config
from trading_agents.lab.jobs import AdaptivePool


class PoolEndpoint(unittest.TestCase):
    def test_disabled_by_default(self):
        app = entry.build(config.Settings())
        self.assertIsNone(app.state.ctx.pool)
        with TestClient(app) as client:
            r = client.get('/api/lab/pool')
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual((body['enabled'], body['workers'], body['running'], body['rooms']), (False, 0, 0, []))
        self.assertIsNone(body['load'])

    def test_stub_app_without_main_reports_disabled(self):
        r = TestClient(stub_app()).get('/api/lab/pool')
        self.assertEqual(r.json()['enabled'], False)

    def test_enabled_pool_runs_in_the_background(self):
        with tempfile.TemporaryDirectory() as d:
            s = config.Settings(data_dir=d, compute=config.ComputeSettings(enabled=True, max_workers=2))
            app = entry.build(s)
            pool = app.state.ctx.pool
            self.assertIsInstance(pool, AdaptivePool)
            self.assertEqual(pool.queue.path, os.path.join(d, 'lab.sqlite3'))
            self.assertIn(pool.run, app.state.background)
            pool.queue.submit('room-1', 'agent-1', 'evaluate', {'fn': 'trading_agents.lab.jobs:check_payload',
                                                                 'kwargs': {'payload': {'fn': 'a:b'}}})
            with TestClient(app) as client:
                for _ in range(400):
                    body = client.get('/api/lab/pool').json()
                    if body['done']:
                        break
                    import time
                    time.sleep(0.05)
            self.assertEqual((body['enabled'], body['hard_max'], body['done']), (True, 2, 1))
            self.assertEqual(body['rooms'][0]['room_id'], 'room-1')
            self.assertIn('cpu_headroom', body['load'])
            self.assertEqual(pool.workers, [])   # stopped with the app
            pool.queue.close()

    def test_openapi_lists_the_endpoint(self):
        spec = TestClient(stub_app()).get('/openapi.json').json()
        self.assertIn('/api/lab/pool', spec['paths'])
        self.assertIn('PoolStats', spec['components']['schemas'])


if __name__ == '__main__':
    unittest.main()
