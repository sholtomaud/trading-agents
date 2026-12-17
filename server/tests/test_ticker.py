"""The header ticker (GET /api/ticker): latest prices for [feed] ticker_symbols and the trials' symbols.

Display only. No test touches the network: the Binance feed runs against a fake socket.
"""
import asyncio
import datetime as dt
import json
import logging
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents import feed as F
from trading_agents.app import Context
from trading_agents.models import PriceData, Ticker as TickerModel
from trading_agents.source import RunDirSource
from trading_agents.stream import Hub
from trading_agents.ticker import Ticker, trial_symbols

from tests.helpers import GOLDEN, stub_app
from tests.test_feed import Clock, Connector, FakeSocket, drain, kline, run_until

TS = dt.datetime(2026, 12, 16, 9, 30, tzinfo=dt.timezone.utc)


def mini(symbol, close, open_, event_ms=1797413400000):
    return json.dumps({'stream': f'{symbol.lower()}@miniTicker', 'data': {
        'e': '24hrMiniTicker', 'E': event_ms, 's': symbol, 'c': str(close), 'o': str(open_), 'h': '1', 'l': '1',
        'v': '1', 'q': '1'}})


def context(symbols=('BTCUSDT', 'ETHUSDT', 'SOLUSDT')):
    ctx = Context(settings=config.Settings(), source=RunDirSource(GOLDEN), hub=Hub(clock=lambda: TS))
    ctx.ticker = Ticker(symbols)
    ctx.hub.listeners.append(ctx.ticker.on_publish)
    return ctx


class TickerState(unittest.TestCase):
    def test_lists_every_symbol_in_order_empty_until_a_price(self):
        t = Ticker(['ETHUSDT', 'BTCUSDT'])
        snap = TickerModel.model_validate(t.snapshot('down'))
        self.assertEqual(snap.feed, 'down')
        self.assertEqual([(i.symbol, i.price, i.open_24h, i.t) for i in snap.items],
                         [('ETHUSDT', None, None, None), ('BTCUSDT', None, None, None)])

    def test_prices_from_the_hub_and_from_the_feed(self):
        t = Ticker(['BTCUSDT', 'ETHUSDT'])
        t.on_publish('price', PriceData(symbol='BTCUSDT', t=TS, close=100.0))
        t.on_publish('status', None)
        t.update('ETHUSDT', 2.0, 1.5, TS)
        t.update('DOGEUSDT', 0.1, 0.1, TS)   # not on the ticker: ignored
        items = {i['symbol']: i for i in t.snapshot('ok')['items']}
        self.assertEqual(set(items), {'BTCUSDT', 'ETHUSDT'})
        self.assertEqual((items['BTCUSDT']['price'], items['BTCUSDT']['open_24h']), (100.0, None))
        self.assertEqual((items['ETHUSDT']['price'], items['ETHUSDT']['open_24h'], items['ETHUSDT']['t']), (2.0, 1.5, TS))
        # A later kline price keeps the 24 h open the mini ticker gave.
        t.on_publish('price', PriceData(symbol='ETHUSDT', t=TS, close=2.5))
        self.assertEqual(t.snapshot('ok')['items'][1]['open_24h'], 1.5)

    def test_trial_symbols(self):
        self.assertEqual(trial_symbols(RunDirSource(GOLDEN)), ['BTCUSDT', 'ETHUSDT'])


class MiniTicker(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(F.parse_mini_ticker(mini('SOLUSDT', '140.5', '150')),
                         ('SOLUSDT', 140.5, 150.0, dt.datetime(2026, 12, 16, 9, 30, tzinfo=dt.timezone.utc)))
        for text in ('x', kline('BTCUSDT', '1'), mini('SOLUSDT', 'NaN', '1'), mini('SOLUSDT', '1', '-1'),
                     mini('bad/sym', '1', '1')):
            with self.subTest(text):
                self.assertIsNone(F.parse_mini_ticker(text))

    def test_url_streams_klines_for_the_trials_and_mini_tickers_for_the_ticker(self):
        url = F.binance_url(['BTCUSDT', 'SOLUSDT'])
        self.assertTrue(url.startswith('wss://stream.binance.com:9443/stream?streams=btcusdt@kline_1m/ethusdt@kline_1m'))
        self.assertIn('/btcusdt@miniTicker', url)
        self.assertIn('/solusdt@miniTicker', url)
        feed = F.make_feed(config.Settings(feed='binance', ticker_symbols=('SOLUSDT',)))
        self.assertIn('solusdt@miniTicker', feed.url)
        self.assertEqual(F.BINANCE_URL, F.binance_url(config.Settings().ticker_symbols))

    def test_binance_feed_fills_the_ticker_without_extra_price_messages(self):
        logging.getLogger('trading_agents.feed').setLevel(logging.CRITICAL)
        ctx = context()
        q = ctx.hub.subscribe()
        sock = FakeSocket([mini('SOLUSDT', '140.5', '150'), kline('BTCUSDT', '48000.5'), mini('BTCUSDT', '48001', '47000')],
                          then='idle')
        feed = F.BinanceFeed(connect=Connector(sock), monotonic=Clock(), lag_after=3600)
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: not sock.texts))
        got = [m for m in drain(q) if m['type'] == 'price']
        self.assertEqual([(m['data']['symbol'], m['data']['close']) for m in got], [('BTCUSDT', 48000.5)])
        items = {i['symbol']: i for i in ctx.ticker.snapshot('ok')['items']}
        self.assertEqual((items['SOLUSDT']['price'], items['SOLUSDT']['open_24h']), (140.5, 150.0))
        self.assertEqual((items['BTCUSDT']['price'], items['BTCUSDT']['open_24h']), (48001.0, 47000.0))
        self.assertIsNone(items['ETHUSDT']['price'])


class FakeFeedTicker(unittest.TestCase):
    def test_fake_feed_fills_the_ticker_from_fixtures_with_the_price_a_day_before(self):
        feed = F.FakeFeed.from_fixtures()
        ctx = context()

        async def sleep(s):
            await asyncio.sleep(0)

        feed.sleep = sleep
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: ctx.hub.seq >= 6))
        items = {i['symbol']: i for i in ctx.ticker.snapshot('ok')['items']}
        first_btc = feed.prices[0]
        self.assertEqual(items['BTCUSDT']['price'] is not None, True)
        self.assertIsNotNone(items['BTCUSDT']['open_24h'])
        self.assertEqual(feed.open_24h[('BTCUSDT', first_btc.t)], F.FakeFeed.from_fixtures().open_24h[('BTCUSDT', first_btc.t)])
        self.assertIsNone(items['SOLUSDT']['price'])   # fixtures have BTC and ETH only: nothing is made up
        self.assertEqual(len(feed.open_24h), len(feed.prices))


class TickerApi(unittest.TestCase):
    def test_api_lists_the_configured_symbols_and_the_trials(self):
        app = stub_app(ticker_symbols=('SOLUSDT', 'BTCUSDT'))
        r = TestClient(app).get('/api/ticker')
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual([i['symbol'] for i in body['items']], ['SOLUSDT', 'BTCUSDT', 'ETHUSDT'])
        self.assertTrue(all(i['price'] is None for i in body['items']))
        self.assertEqual(body['feed'], 'ok')
        app.state.ctx.hub.publish('price', PriceData(symbol='BTCUSDT', t=TS, close=5.0))
        body = TestClient(app).get('/api/ticker').json()
        self.assertEqual(body['items'][1]['price'], 5.0)


if __name__ == '__main__':
    unittest.main()
