"""Work package 4: the price feed. Display only: it publishes `price` and sets the feed state, never marks.

No test touches the network: BinanceFeed runs against a fake socket, FakeFeed against fixtures/market.
"""
import asyncio
import datetime as dt
import json
import logging
import unittest

from trading_agents import config
from trading_agents import feed as F
from trading_agents.app import Context
from trading_agents.models import PriceData
from trading_agents.source import RunDirSource
from trading_agents.stream import Hub

from tests.helpers import GOLDEN

TS = dt.datetime(2026, 12, 16, 9, 30, tzinfo=dt.timezone.utc)


def setUpModule():
    logging.getLogger('trading_agents.feed').setLevel(logging.CRITICAL)  # reconnect warnings are expected


def tearDownModule():
    logging.getLogger('trading_agents.feed').setLevel(logging.NOTSET)


def kline(symbol, close, start_ms=1797379200000, event_ms=None):
    return json.dumps({'stream': f'{symbol.lower()}@kline_1m', 'data': {
        'e': 'kline', 'E': event_ms or start_ms + 1500, 's': symbol,
        'k': {'t': start_ms, 'T': start_ms + 59_999, 's': symbol, 'i': '1m', 'o': '1', 'c': str(close),
              'h': '1', 'l': '1', 'v': '1', 'x': False}}})


def context():
    return Context(settings=config.Settings(), source=RunDirSource(GOLDEN), hub=Hub(clock=lambda: TS))


def drain(q):
    out = []
    while not q.empty():
        out.append(json.loads(q.get_nowait()))
    return out


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class ParseKline(unittest.TestCase):
    def test_a_combined_stream_kline_is_a_price(self):
        p = F.parse_kline(kline('BTCUSDT', '48240.18', start_ms=1797379200000))
        self.assertEqual(p, PriceData(symbol='BTCUSDT', t=dt.datetime(2026, 12, 16, 0, 0, tzinfo=dt.timezone.utc),
                                      close=48240.18))

    def test_anything_else_is_ignored(self):
        for text in ('not json', '{}', json.dumps({'stream': 'x', 'data': {'e': 'trade'}}),
                     json.dumps({'result': None, 'id': 1}), kline('DOGEUSDT', '0.1'),
                     kline('BTCUSDT', 'NaN'), kline('BTCUSDT', '-1')):
            with self.subTest(text):
                self.assertIsNone(F.parse_kline(text))


class ThrottleTest(unittest.TestCase):
    def test_at_most_one_per_symbol_per_second(self):
        clock = Clock()
        t = F.Throttle(1.0, clock)
        self.assertTrue(t.allow('BTCUSDT'))
        self.assertTrue(t.allow('ETHUSDT'))
        clock.now = 0.999
        self.assertFalse(t.allow('BTCUSDT'))
        clock.now = 1.0
        self.assertTrue(t.allow('BTCUSDT'))
        self.assertFalse(t.allow('BTCUSDT'))


class FakeSocket:
    """Stands in for a websockets client connection: yields `texts`, then drops (or idles)."""

    def __init__(self, texts, then='drop'):
        self.texts, self.then = list(texts), then

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def recv(self):
        await asyncio.sleep(0)
        if self.texts:
            return self.texts.pop(0)
        if self.then == 'idle':
            await asyncio.sleep(3600)
        raise ConnectionError('closed by peer')


class Connector:
    def __init__(self, *sockets):
        self.sockets, self.urls = list(sockets), []

    def __call__(self, url):
        self.urls.append(url)
        if not self.sockets:
            raise OSError('unreachable')
        return self.sockets.pop(0)


async def run_until(coro_fn, done, limit=2.0):
    task = asyncio.create_task(coro_fn())
    loop = asyncio.get_running_loop()
    end = loop.time() + limit
    while not done() and loop.time() < end:
        await asyncio.sleep(0.001)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


class BinanceFeedTest(unittest.TestCase):
    def test_publishes_throttled_prices_and_reconnects_with_backoff(self):
        ctx = context()
        q = ctx.hub.subscribe()
        clock = Clock()
        sleeps = []

        async def sleep(s):  # the backoff wait moves the throttle's clock on
            sleeps.append(s)
            clock.now += s
            await asyncio.sleep(0)

        connector = Connector(
            FakeSocket([kline('BTCUSDT', '48000.5'), kline('BTCUSDT', '48001'), kline('ETHUSDT', '1431.96')]),
            FakeSocket([kline('BTCUSDT', '48100')], then='idle'))
        feed = F.BinanceFeed(connect=connector, sleep=sleep, monotonic=clock, lag_after=3600)
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: q.qsize() >= 5))
        got = drain(q)
        prices = [(m['data']['symbol'], m['data']['close']) for m in got if m['type'] == 'price']
        # The second BTC kline came within a second of the first: dropped.
        self.assertEqual(prices, [('BTCUSDT', 48000.5), ('ETHUSDT', 1431.96), ('BTCUSDT', 48100.0)])
        self.assertEqual(connector.urls, [F.BINANCE_URL] * 2)
        self.assertEqual(sleeps, [1])
        feeds = [m['data']['feed'] for m in got if m['type'] == 'status']
        self.assertEqual(feeds, ['down', 'ok'])  # dropped, then back after the reconnect
        self.assertEqual([m['seq'] for m in got], list(range(1, len(got) + 1)))

    def test_backoff_doubles_and_is_capped(self):
        self.assertEqual([F.backoff(n) for n in range(8)], [1, 2, 4, 8, 16, 32, 60, 60])

    def test_unreachable_is_down_and_keeps_retrying(self):
        ctx = context()
        sleeps = []

        async def sleep(s):
            sleeps.append(s)
            await asyncio.sleep(0)

        feed = F.BinanceFeed(connect=Connector(), sleep=sleep, monotonic=Clock())
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: len(sleeps) >= 4))
        self.assertEqual(ctx.feed, 'down')
        self.assertEqual(sleeps[:4], [1, 2, 4, 8])

    def test_silence_is_lagging_then_a_message_is_ok(self):
        ctx = context()
        q = ctx.hub.subscribe()

        class Slow(FakeSocket):
            delayed = False

            async def recv(self):
                if len(self.texts) == 1 and not self.delayed:
                    self.delayed = True
                    await asyncio.sleep(0.2)  # longer than lag_after
                return await super().recv()

        feed = F.BinanceFeed(connect=Connector(Slow([kline('BTCUSDT', '1'), kline('ETHUSDT', '2')], then='idle')),
                             monotonic=Clock(), lag_after=0.02, stale_after=3600)
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: q.qsize() >= 4))
        got = [(m['type'], m['data'].get('feed') or m['data'].get('symbol')) for m in drain(q)]
        self.assertEqual(got[:4], [('price', 'BTCUSDT'), ('status', 'lagging'), ('status', 'ok'), ('price', 'ETHUSDT')])

    def test_silent_too_long_reconnects(self):
        ctx = context()
        connector = Connector(FakeSocket([kline('BTCUSDT', '1')], then='idle'), FakeSocket([], then='idle'))

        async def sleep(s):
            await asyncio.sleep(0)

        feed = F.BinanceFeed(connect=connector, sleep=sleep, monotonic=Clock(), lag_after=0.01, stale_after=0.03)
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: len(connector.urls) >= 2))
        self.assertEqual(len(connector.urls), 2)

    def test_never_touches_marks(self):
        ctx = context()
        before = [t.model_dump() for t in ctx.trials()]
        feed = F.BinanceFeed(connect=Connector(FakeSocket([kline('BTCUSDT', '1')])), monotonic=Clock())
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: ctx.hub.seq >= 1))
        self.assertEqual([t.model_dump() for t in ctx.trials()], before)


class FakeFeedTest(unittest.TestCase):
    def test_publishes_the_given_prices_in_order_one_pair_per_interval(self):
        ctx = context()
        q = ctx.hub.subscribe()
        sleeps = []

        async def sleep(s):
            sleeps.append(s)
            await asyncio.sleep(0)

        prices = [PriceData(symbol='BTCUSDT', t=TS, close=1.0), PriceData(symbol='ETHUSDT', t=TS, close=2.0),
                  PriceData(symbol='BTCUSDT', t=TS, close=3.0)]
        feed = F.FakeFeed(prices, interval=1.0, sleep=sleep)
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: q.qsize() >= 4))
        got = [m['data']['close'] for m in drain(q) if m['type'] == 'price']
        self.assertEqual(got[:4], [1.0, 2.0, 3.0, 1.0])  # cycles
        self.assertTrue(sleeps and all(s == 1.0 for s in sleeps))
        self.assertEqual(ctx.feed, 'ok')

    def test_from_fixtures_replays_the_recorded_5m_closes(self):
        feed = F.FakeFeed.from_fixtures()
        last = feed.prices[-2:]
        self.assertEqual([p.symbol for p in last], ['BTCUSDT', 'ETHUSDT'])
        self.assertEqual([p.close for p in last], [44306.35, 1381.24])
        self.assertEqual(last[0].t, dt.datetime(2026, 12, 15, 23, 55, tzinfo=dt.timezone.utc))
        self.assertEqual(len(feed.prices), 2 * 288)  # the last recorded day
        self.assertEqual(feed.prices, F.FakeFeed.from_fixtures().prices)  # deterministic


class Selection(unittest.TestCase):
    def test_kind_picks_the_feed(self):
        self.assertIsNone(F.make_feed(config.Settings(feed='none')))
        self.assertIsInstance(F.make_feed(config.Settings(feed='fake')), F.FakeFeed)
        self.assertIsInstance(F.make_feed(config.Settings(feed='binance')), F.BinanceFeed)

    def test_main_runs_the_feed_in_the_background(self):
        from trading_agents import __main__ as entry
        app = entry.build(config.Settings(feed='fake'))
        self.assertIsInstance(app.state.feed, F.FakeFeed)
        self.assertIsNone(entry.build(config.Settings()).state.feed)


if __name__ == '__main__':
    unittest.main()
