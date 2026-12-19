"""Work package 4, end to end: a running store-mode server pushes a refresh to a connected client.

The server runs under uvicorn on a free port, on the fixture market cut off at 2026-12-12. A
WebSocket client connects, then the market advances to 2026-12-13 (through the dev control) and
a refresh runs. 2026-12-13 is a day with a trade (hourly_5x opens and closes one), so the client
receives that refresh's events, marks, trades and trials, in that order and with consecutive
seqs, then a status for the new day: exactly the changes the same refresh reports offline.
"""
import asyncio
import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.request

import uvicorn
import websockets

import datetime as dt
import os

from trading_agents import __main__ as entry
from trading_agents import config
from trading_agents.market import FixtureMarket
from trading_agents.refresh import Refresher
from trading_agents.store import Store

from tests.helpers import NOW, Counter

D12 = dt.date(2026, 12, 12)
D13 = dt.date(2026, 12, 13)


def offline_refresh(directory):
    """What the refresh to 2026-12-13 reports, run without a server."""
    store = Store(os.path.join(directory, 'offline.sqlite3'))
    market = FixtureMarket(cutoff=D12)
    r = Refresher(store, market, next_seq=Counter(), clock=lambda: NOW)
    r.refresh()
    market.cutoff = D13
    result = r.refresh()
    store.close()
    return result


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def get_json(url, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, json.loads(r.read())


class LiveServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.expected = offline_refresh(cls.tmp.name)
        settings = config.Settings(data_dir=cls.tmp.name, data_mode='store', market='fixtures', market_cutoff=D12,
                                   dev_market=True, heartbeat_seconds=3600, refresh_seconds=3600)
        cls.app = entry.build(settings)
        cls.app.state.refresher.clock = lambda: NOW  # the event times a refresh stamps, as in helpers
        cls.port = free_port()
        cls.base = f'http://127.0.0.1:{cls.port}'
        cls.server = uvicorn.Server(uvicorn.Config(cls.app, host='127.0.0.1', port=cls.port, log_level='warning'))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:  # wait for the first refresh (2026-12-12) to land
            try:
                if get_json(f'{cls.base}/api/health')[1]['data_as_of'] == '2026-12-12':
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            raise AssertionError('the first refresh did not finish')

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(30)
        cls.app.state.ctx.source.close()
        cls.tmp.cleanup()

    def test_a_connected_client_receives_the_next_day(self):
        async def session():
            async with websockets.connect(f'ws://127.0.0.1:{self.port}/ws') as ws:
                snap = json.loads(await asyncio.wait_for(ws.recv(), 10))
                status, body = await asyncio.to_thread(get_json, f'{self.base}/api/dev/market', {'cutoff': '2026-12-13'})
                self.assertEqual((status, body), (202, {'cutoff': '2026-12-13'}))
                got = []
                while not got or got[-1]['type'] != 'status':
                    got.append(json.loads(await asyncio.wait_for(ws.recv(), 120)))
                return snap, got

        snap, got = asyncio.run(session())
        self.assertEqual(snap['type'], 'snapshot')
        self.assertEqual(snap['data']['status']['data_as_of'], '2026-12-12')
        self.assertEqual([m['seq'] for m in got], list(range(snap['seq'] + 1, snap['seq'] + 1 + len(got))))

        expected = self.expected
        self.assertEqual([m['type'] for m in got], [t for t, _ in expected.messages()] + ['status'])
        self.assertIn('event', {m['type'] for m in got})
        self.assertIn('trade', {m['type'] for m in got})
        self.assertEqual([m['type'] for m in got].count('mark'), 3)

        events = [m for m in got if m['type'] == 'event']
        self.assertEqual([e['data']['seq'] for e in events], [e['seq'] for e in events])
        self.assertEqual([(e['data']['kind'], e['data']['trial_id'], e['data']['message']) for e in events],
                         [(e.kind, e.trial_id, e.message) for e in expected.events])
        marks = [m['data'] for m in got if m['type'] == 'mark']
        self.assertEqual(marks, [json.loads(m.model_dump_json()) for m in expected.marks])
        trades = [m['data'] for m in got if m['type'] == 'trade']
        self.assertEqual(trades, [{'trial_id': t.trial_id, 'trade': json.loads(t.model_dump_json())}
                                  for t in expected.trades])
        self.assertEqual(got[-1]['data']['data_as_of'], '2026-12-13')

        # A client connecting now starts from a snapshot at the last seq sent.
        async def late():
            async with websockets.connect(f'ws://127.0.0.1:{self.port}/ws') as ws:
                return json.loads(await asyncio.wait_for(ws.recv(), 10))

        self.assertEqual(asyncio.run(late())['seq'], got[-1]['seq'])


if __name__ == '__main__':
    unittest.main()
