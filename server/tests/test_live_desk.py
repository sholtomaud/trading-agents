"""The desk: strategies decided at their own closes, trades recorded and announced once (live/desk.py)."""
import asyncio
import datetime as dt
import logging
import shutil
import tempfile
import unittest

import numpy as np

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.lab.methods.base import HOUR_MS as HOUR
from trading_agents.live import cadence
from trading_agents.live.bars import BarError
from trading_agents.live.desk import Desk

from tests import lab_fixtures as F
from tests.test_live_engines import BREAKOUT, ms

CUT = ms('2024-02-10')          # the archive ends here; REST has the rest
FAST = dict(BREAKOUT, interval='1h')
MARKET = F.synthetic_market(days=60)


class Exchange:
    """The synthetic market as Binance would serve it at `now`: closed bars and funding only."""

    def __init__(self, md=MARKET):
        self.md, self.down, self.asked = md, False, []

    def klines(self, key, start, now=None):
        self.asked.append(key)
        if self.down:
            raise BarError('down')
        a = self.md.bars(*key).data
        n = np.array([cadence.next_close(t, key[1]) for t in a[:, 0]])
        return a[(a[:, 0] >= start) & (n <= now)]

    def funding(self, symbol, start, now=None):
        if self.down:
            raise BarError('down')
        f = self.md.funding(symbol).data
        return f[(f[:, 0] >= start) & (f[:, 0] <= now)]


def history(key, start, end):
    a = MARKET.bars(*key).data
    return a[(a[:, 0] >= F._day_ms(start.isoformat())) & (a[:, 0] < CUT)]


def row(sid, params, start='2024-02-01'):
    return dict(id=sid, name=sid, floor='directional', family='breakout', source='lab', params=params,
                symbols=['BTCUSDT'], forward_start=dt.date.fromisoformat(start), history_start='2024-01-01',
                trial_id=None)


class FakeFund:
    def __init__(self, rows):
        self.rows = rows

    def store_strategies(self):
        return self.rows

    def sync(self):
        return []


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        logging.getLogger('trading_agents.live.desk').setLevel(logging.CRITICAL)
        self.dir = tempfile.mkdtemp(prefix='ta-desk-')
        self.now = ms('2024-02-10T00:30:00')
        self.exchange = Exchange()
        self.desk = None

    def tearDown(self):
        logging.getLogger('trading_agents.live.desk').setLevel(logging.NOTSET)
        if self.desk:
            self.desk.close()
        shutil.rmtree(self.dir, True)

    def make(self, rows):
        if self.desk:
            self.desk.close()
        app = create_app(config.Settings(data_dir=self.dir), EventSource())
        self.ctx = app.state.ctx
        self.ctx.fund = FakeFund(rows)
        self.desk = Desk(self.ctx, rest=self.exchange, history=history, clock=lambda: self.now, sockets=False)
        self.ctx.desk = self.desk
        return self.desk

    @property
    def events(self):
        return [e for e in self.ctx.source.events() if e.kind.startswith('position_')]

    async def to(self, text, step=HOUR):
        end = ms(text)
        while self.now < end:
            self.now = min(end, self.now + step)
            await self.desk.tick()


class EventSource:
    """A source with no trials: only the desk's events."""

    def __init__(self):
        self._events = []

    def trial_ids(self): return []
    def trial(self, tid): return None
    def run_bytes(self, tid): return None
    def trades(self, tid): return []
    def events(self): return self._events
    def candidates(self): return []
    def data_as_of(self): return None
    def add_event(self, e): self._events.append(e)


class Cadence(Base):
    async def test_each_strategy_decides_at_its_own_closes(self):
        d = self.make([row('fast', FAST), row('slow', BREAKOUT), row('daily', dict(BREAKOUT, interval='1d', entry_n=10,
                                                                                  vol_lookback=10, exit_n=5))])
        await d.tick()
        seen = {'fast': set(), 'slow': set(), 'daily': set()}
        for _ in range(30):
            self.now += HOUR
            await d.tick()
            for sid in seen:
                seen[sid].add(d.state(sid)['last_decision_at'])
        self.assertEqual({k: len(v) for k, v in seen.items()}, {'fast': 30, 'slow': 8, 'daily': 2})
        s = d.state('slow')
        self.assertEqual((s['interval'], s['cadence']), ('4h', 'every 4 hours'))
        self.assertEqual(s['next_decision_at'] - s['last_decision_at'], dt.timedelta(hours=4))

    async def test_nothing_is_recomputed_between_closes(self):
        d = self.make([row('slow', BREAKOUT)])
        await d.tick()
        before = d.decisions
        for _ in range(5):
            self.now += 60_000
            await d.tick()
        self.assertEqual(d.decisions, before)


class Recording(Base):
    async def test_trades_are_announced_as_they_happen_and_history_is_not(self):
        d = self.make([row('fast', FAST)])
        await d.tick()
        self.assertTrue(d.trades('fast'))                       # the days before the desk started are recorded
        self.assertEqual(self.events, [])                       # ... quietly
        await self.to('2024-02-20')
        self.assertTrue(self.events)
        self.assertTrue(all(e.ts.timestamp() * 1000 > ms('2024-02-10') for e in self.events))
        self.assertEqual([e.seq for e in self.events], sorted(e.seq for e in self.events))
        opened = [e for e in self.events if e.kind == 'position_opened']
        self.assertEqual(len({(e.ts, e.message) for e in opened}), len(opened))
        self.assertIn('BTCUSDT', opened[0].message)

    async def test_a_restart_repeats_nothing_and_reports_what_it_missed(self):
        rows = [row('fast', FAST)]
        self.make(rows)
        await self.desk.tick()
        await self.to('2024-02-14')
        first = [(e.ts, e.kind) for e in self.events]
        self.make(rows)
        await self.desk.tick()
        self.assertEqual(self.events, [])
        self.now = ms('2024-02-20')                              # off for six days
        self.make(rows)
        await self.desk.tick()
        late = [(e.ts, e.kind) for e in self.events]
        self.assertTrue(late)
        self.assertFalse(set(first) & set(late))

    async def test_recorded_entries_do_not_change(self):
        d = self.make([row('fast', FAST)])
        await d.tick()
        await self.to('2024-02-14')
        was = {t['entry_time']: t for t in d.trades('fast')}
        await self.to('2024-02-18')
        now = {t['entry_time']: t for t in d.trades('fast')}
        for k, t in was.items():
            self.assertEqual({x: now[k][x] for x in ('side', 'entry_price', 'notional')},
                             {x: t[x] for x in ('side', 'entry_price', 'notional')})


class Filling(Base):
    async def test_a_dropped_socket_is_filled_before_anything_is_decided(self):
        d = self.make([row('fast', FAST)])
        await d.tick()
        key = ('BTCUSDT', '1h', 'perp')
        a = MARKET.bars(*key).data
        t = ms('2024-02-10T05:00:00')
        self.now = t + HOUR
        self.exchange.down = True
        d.on_bar(key, a[a[:, 0] == t][0].tolist())              # the bars between never arrived
        before = d.state('fast')['last_decision_at']
        await d.tick()
        self.assertEqual(d.state('fast')['last_decision_at'], before)
        self.exchange.down = False
        self.now += 60_000
        await d.tick()
        self.assertEqual(d.state('fast')['last_decision_at'].timestamp() * 1000, t + HOUR)

    async def test_a_socket_bar_is_enough_without_asking_rest(self):
        d = self.make([row('fast', FAST)])
        await d.tick()
        key = ('BTCUSDT', '1h', 'perp')
        a = MARKET.bars(*key).data
        self.exchange.asked.clear()
        self.now = ms('2024-02-10T01:00:01')
        d.on_bar(key, a[a[:, 0] == ms('2024-02-10')][0].tolist())
        await d.tick()
        self.assertEqual(self.exchange.asked, [])
        self.assertEqual(d.state('fast')['last_decision_at'].timestamp() * 1000, ms('2024-02-10T01:00:00'))

    async def test_a_silent_socket_is_noticed_and_rest_is_not_hammered(self):
        d = self.make([row('fast', FAST)])
        await d.tick()
        self.exchange.asked.clear()
        self.exchange.down = True
        self.now = ms('2024-02-10T01:00:10')
        for _ in range(60):
            await d.tick()
            self.now += 1000
        self.assertTrue(0 < len(self.exchange.asked) < 10)
        self.now += 3_600_000
        self.assertTrue(d.state('fast')['late'])

    async def test_with_rest_down_at_the_start_it_uses_the_archive_and_catches_up(self):
        spot = dict(id='trend', name='trend', floor='directional', family='trend', source='lab', symbols=['BTCUSDT'],
                    params=dict(symbol='BTCUSDT', genome=F.candidate('trend_1d')['genome']), trial_id=None,
                    forward_start=dt.date(2024, 2, 1), history_start='2024-01-01')
        self.exchange.down = True
        self.now = ms('2024-02-12T06:00:00')
        d = self.make([spot])
        await d.tick()
        self.assertEqual(d.state('trend')['last_decision_at'].timestamp() * 1000, CUT)
        self.assertTrue(d.state('trend')['late'])
        self.exchange.down = False
        self.now += 60_000
        await d.tick()
        self.assertEqual(d.state('trend')['last_decision_at'].timestamp() * 1000, ms('2024-02-12'))
        self.assertFalse(d.state('trend')['late'])

    async def test_a_strategy_waiting_for_funding_rates_says_so(self):
        d = self.make([row('fast', FAST)])

        def down(*a, **k):
            raise BarError('down')
        self.exchange.funding = down
        await d.tick()
        self.assertEqual(d.state('fast')['reason'], 'no BTCUSDT funding rates yet')

    async def test_a_hole_in_the_archives_last_days_is_filled(self):
        d = self.make([row('fast', FAST)])

        def holed(key, start, end):
            a = history(key, start, end)
            return a[(a[:, 0] < ms('2024-02-07')) | (a[:, 0] >= ms('2024-02-08'))]
        d.history = holed
        await d.tick()
        self.assertTrue(np.all(np.diff(d.book.array(('BTCUSDT', '1h', 'perp'))[:, 0]) == HOUR))


class Positions(Base):
    async def test_none_before_a_view_and_a_list_after(self):
        d = self.make([row('fast', FAST), row('slow', BREAKOUT)])
        self.assertIsNone(d.positions('fast'))
        self.assertIsNone(d.equity('fast'))
        self.assertEqual(d.positions(), [])
        await d.tick()
        for _ in range(200):
            self.now += HOUR
            await d.tick()
            if d.positions('fast') and d.positions('slow'):
                break
        self.assertEqual(len(d.positions()), 2)
        self.assertEqual(d.positions('fast')[0]['strategy_id'], 'fast')
        self.assertGreater(d.equity('fast'), 0)

    async def test_one_broken_strategy_does_not_stop_the_others(self):
        d = self.make([row('bad', dict(FAST, entry_n=190), start='2024-01-03'), row('fast', FAST),
                       dict(row('gone', FAST), family='no_such_family')])
        await d.tick()
        self.assertTrue(d.state('gone')['reason'])
        self.assertEqual(d.state('gone')['status'], 'waiting')
        self.assertIsNotNone(d.positions('fast'))


class Running(Base):
    async def test_a_bar_from_the_socket_is_decided_on_at_once(self):
        d = self.make([row('fast', FAST)])
        opened = []

        class Socket:
            def __init__(self, market, keys, on_bar, on_connect):
                opened.append((market, set(keys)))
                self.on_bar, self.on_connect = on_bar, on_connect
                if market == 'perp':
                    Socket.perp = self

            async def run(self):
                self.on_connect()
                await asyncio.Event().wait()
        d.live, d.socket = True, Socket
        task = asyncio.create_task(d.run())
        try:
            await self.until(lambda: len(opened) == 2 and d.state('fast') and d.state('fast')['last_decision_at'])
            key = ('BTCUSDT', '1h', 'perp')
            self.assertEqual(sorted(opened), [('perp', {key}), ('spot', {('BTCUSDT', '1h', 'spot')})])
            self.now = ms('2024-02-10T01:00:00')
            a = MARKET.bars(*key).data
            Socket.perp.on_bar(key, a[a[:, 0] == ms('2024-02-10')][0].tolist())
            await self.until(lambda: d.state('fast')['last_decision_at'].timestamp() * 1000 == self.now)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def until(self, done):
        async with asyncio.timeout(20):
            while not done():
                await asyncio.sleep(0.01)


if __name__ == '__main__':
    unittest.main()
