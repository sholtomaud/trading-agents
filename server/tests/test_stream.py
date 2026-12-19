"""Work package 1: /ws sends a snapshot first, then a gap-free sequence of broadcasts and heartbeats."""
import time
import unittest

from fastapi.testclient import TestClient

from tests.helpers import TRIAL_IDS, stub_app


class Stream(unittest.TestCase):
    def test_first_message_is_a_snapshot(self):
        app = stub_app()
        with TestClient(app) as client, client.websocket_connect('/ws') as ws:
            m = ws.receive_json()
            self.assertEqual((m['v'], m['type']), (0, 'snapshot'))
            d = m['data']
            self.assertEqual(d['server_id'], app.state.ctx.hub.server_id)
            self.assertEqual(sorted(t['id'] for t in d['trials']), TRIAL_IDS)
            self.assertLessEqual(len(d['events']), 50)
            self.assertEqual(m['seq'], max(e['seq'] for e in d['events']))
            self.assertTrue(m['ts'].endswith('Z'))

    def test_broadcasts_follow_the_snapshot_seq(self):
        app = stub_app()
        hub = app.state.ctx.hub
        with TestClient(app) as client, client.websocket_connect('/ws') as ws:
            snap = ws.receive_json()
            client.portal.call(lambda: hub.publish('price', {'symbol': 'BTCUSDT', 't': '2026-12-16T00:00:00Z',
                                                              'close': 50000.0}))
            client.portal.call(lambda: hub.publish('heartbeat', {}))
            a, b = ws.receive_json(), ws.receive_json()
            self.assertEqual([a['seq'], b['seq']], [snap['seq'] + 1, snap['seq'] + 2])
            self.assertEqual((a['type'], a['data']['close']), ('price', 50000.0))
            self.assertEqual(b['type'], 'heartbeat')

    def test_heartbeat_when_idle(self):
        with TestClient(stub_app(heartbeat_seconds=0.05)) as client, client.websocket_connect('/ws') as ws:
            snap = ws.receive_json()
            start = time.monotonic()
            hb = ws.receive_json()
            self.assertEqual((hb['type'], hb['seq'], hb['data']), ('heartbeat', snap['seq'] + 1, {}))
            self.assertLess(time.monotonic() - start, 5)

    def test_two_clients_see_the_same_sequence(self):
        app = stub_app()
        hub = app.state.ctx.hub
        with TestClient(app) as client, client.websocket_connect('/ws') as a:
            a.receive_json()
            with client.websocket_connect('/ws') as b:
                b.receive_json()
                client.portal.call(lambda: hub.publish('heartbeat', {}))
                self.assertEqual(a.receive_json()['seq'], b.receive_json()['seq'])


if __name__ == '__main__':
    unittest.main()
