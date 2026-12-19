"""Work package 4: each refresh's changes are pushed on /ws, events under the seq they were stored with."""
import asyncio
import datetime as dt
import json
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import __main__ as entry
from trading_agents import config
from trading_agents import market as M
from trading_agents import store as S
from trading_agents.app import Context
from trading_agents.models import Event, MarkData, Trade
from trading_agents.refresh import Refresher, RefreshResult
from trading_agents.source import RunDirSource
from trading_agents.stream import Hub

from tests.helpers import D14, D15, GOLDEN, NOW

TS = dt.datetime(2026, 12, 16, 0, 5, tzinfo=dt.timezone.utc)


def drain(q):
    out = []
    while not q.empty():
        out.append(json.loads(q.get_nowait()))
    return out


def context(start_seq=40):
    hub = Hub(start_seq=start_seq, clock=lambda: TS)
    return Context(settings=config.Settings(), source=RunDirSource(GOLDEN), hub=hub)


def trade():
    return Trade(trial_id='hourly_5x', index=7, symbol='BTCUSDT', side='long', entry_time='2026-12-15T10:00:00Z',
                 entry_price=48000.0, notional=15000.0, exit_time=None, exit_price=None, pnl=None, fee=1.0)


class PublishRefresh(unittest.TestCase):
    def test_messages_go_out_in_order_with_consecutive_seqs_then_a_status(self):
        ctx = context()
        q = ctx.hub.subscribe()
        # What Refresher.apply does: number the stored events from the Hub.
        events = [Event(seq=ctx.hub.next_seq(), ts=TS, kind='day_closed', trial_id=t, message=f'{t} marked')
                  for t in ('hourly_5x', 'trend_1d')]
        res = RefreshResult(data_as_of=D15, refreshed=True, events=events,
                            marks=[MarkData(trial_id='hourly_5x', date=D15, equity=8957.68, benchmark=10100.0)],
                            trades=[trade()])
        ctx.publish_refresh(res)
        got = drain(q)
        types = [m['type'] for m in got]
        self.assertEqual(types, ['event', 'event', 'mark', 'trade', 'status'])
        self.assertEqual([m['seq'] for m in got], list(range(41, 41 + len(got))))
        self.assertEqual([m['data']['seq'] for m in got[:2]], [41, 42])
        self.assertEqual(got[2]['data'], {'trial_id': 'hourly_5x', 'date': '2026-12-15', 'equity': 8957.68,
                                          'benchmark': 10100.0})
        self.assertEqual((got[3]['data']['trial_id'], got[3]['data']['trade']['index']), ('hourly_5x', 7))
        self.assertEqual(ctx.hub.snapshot(ctx.status(), [], []).seq, got[-1]['seq'])

    def test_a_refresh_that_changed_nothing_sends_nothing(self):
        ctx = context()
        q = ctx.hub.subscribe()
        ctx.publish_refresh(RefreshResult(data_as_of=D15))
        ctx.publish_refresh(RefreshResult(data_as_of=D15, refreshed=True))
        self.assertEqual(drain(q), [])


class ScheduleAndWake(unittest.TestCase):
    def test_wake_runs_a_check_at_once_and_next_refresh_at_is_set_before_on_result(self):
        class CountingMarket(M.FixtureMarket):
            checks = 0

            def latest_day(self):
                CountingMarket.checks += 1
                return None

        ctx = context(0)
        seen = []
        with tempfile.TemporaryDirectory() as d:
            store = S.Store(os.path.join(d, 's.sqlite3'))
            r = Refresher(store, CountingMarket(), clock=lambda: NOW, interval=3600,
                          on_result=lambda res: seen.append(ctx.next_refresh_at))

            async def main():
                task = asyncio.create_task(r.run_forever(ctx))
                for _ in range(100):
                    await asyncio.sleep(0.01)
                    if CountingMarket.checks == 1 and seen:
                        break
                r.wake()
                for _ in range(100):
                    await asyncio.sleep(0.01)
                    if CountingMarket.checks == 2 and len(seen) == 2:
                        break
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

            asyncio.run(main())
            store.close()
        self.assertEqual(CountingMarket.checks, 2)
        self.assertEqual(seen, [NOW + dt.timedelta(seconds=3600)] * 2)


class StoreModeWiring(unittest.TestCase):
    def build(self, d, **kw):
        s = config.Settings(data_dir=d, data_mode='store', market='fixtures', **kw)
        return entry.build(s)

    def test_refresh_results_are_published_through_the_hub(self):
        with tempfile.TemporaryDirectory() as d:
            app = self.build(d, refresh_seconds=60, market_cutoff=D14)
            r, ctx = app.state.refresher, app.state.ctx
            self.assertEqual(r.on_result, ctx.publish_refresh)
            self.assertEqual(r.interval, 60)
            self.assertEqual(r.market.cutoff, D14)
            ctx.source.close()

    def test_dev_market_endpoint_is_off_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            app = self.build(d)
            r = TestClient(app).post('/api/dev/market', json={'cutoff': '2026-12-15'})
            self.assertIn(r.status_code, (404, 405))
            app.state.ctx.source.close()

    def test_dev_market_endpoint_moves_the_cutoff_and_wakes_the_refresher(self):
        with tempfile.TemporaryDirectory() as d:
            app = self.build(d, market_cutoff=D14, dev_market=True)
            refresher = app.state.refresher
            woken = []
            refresher.wake = lambda: woken.append(True)
            client = TestClient(app)
            r = client.post('/api/dev/market', json={'cutoff': '2026-12-15'})
            self.assertEqual(r.status_code, 202)
            self.assertEqual(r.json(), {'cutoff': '2026-12-15'})
            self.assertEqual(refresher.market.cutoff, D15)
            self.assertEqual(woken, [True])
            self.assertEqual(client.post('/api/dev/market', json={'cutoff': 'soon'}).status_code, 422)
            self.assertNotIn('/api/dev/market', client.get('/openapi.json').json()['paths'])
            app.state.ctx.source.close()


if __name__ == '__main__':
    unittest.main()
