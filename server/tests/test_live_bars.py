"""Closed bars for the live desk: the book of bars, the REST backfill and the kline socket (live/bars.py)."""
import asyncio
import json
import unittest

import numpy as np

from trading_agents.live import bars as B

HOUR = 3_600_000
KEY = ('BTCUSDT', '1h', 'perp')


def row(i, close=100.0):
    return [i * HOUR, close, close + 1, close - 1, close, 5.0, 2.0]


def kline(symbol='BTCUSDT', interval='1h', i=0, closed=True, **over):
    k = dict(t=i * HOUR, s=symbol, i=interval, o='100', h='101', l='99', c='100.5', v='7', V='3', x=closed)
    return json.dumps({'stream': 'x', 'data': {'e': 'kline', 'k': dict(k, **over)}})


class Book(unittest.TestCase):
    def setUp(self):
        self.book = B.BarBook()
        self.book.seed(KEY, np.array([row(0), row(1)]))

    def test_the_next_bar_is_added_and_an_old_one_ignored(self):
        self.assertEqual(self.book.through(KEY), 2 * HOUR)
        self.assertEqual(self.book.add(KEY, row(2)), 'added')
        self.assertEqual(self.book.add(KEY, row(2)), 'old')
        self.assertEqual(self.book.add(KEY, row(0)), 'old')
        self.assertEqual(self.book.through(KEY), 3 * HOUR)

    def test_a_bar_after_a_hole_is_refused_until_the_hole_is_filled(self):
        self.assertEqual(self.book.add(KEY, row(4)), 'gap')
        self.assertEqual(self.book.through(KEY), 2 * HOUR)
        self.assertEqual(len(self.book.array(KEY)), 2)

    def test_a_backfill_may_skip_bars_the_exchange_never_had(self):
        # The exchange's own answer is final: hours it did not trade have no bar.
        self.assertEqual(self.book.extend(KEY, np.array([row(1), row(2), row(5)])), 2)
        self.assertEqual(self.book.through(KEY), 6 * HOUR)

    def test_bars_up_to_a_time_only(self):
        self.book.extend(KEY, np.array([row(2), row(3)]))
        self.assertEqual(self.book.array(KEY, upto=3 * HOUR)[-1, 0], 2 * HOUR)


class Rest(unittest.TestCase):
    def test_pages_until_now_and_drops_the_bar_still_open(self):
        asked = []

        def get(url):
            asked.append(url)
            start = int(url.split('startTime=')[1].split('&')[0]) // HOUR
            return [[i * HOUR, '1', '2', '0.5', '1.5', '9', 0, '0', 1, '4', '0', '0'] for i in range(start, min(start + 3, 8))]
        rest = B.BinanceRest(get=get, page=3)
        a = rest.klines(KEY, 2 * HOUR, now=7 * HOUR + 5)
        self.assertEqual(a[:, 0].tolist(), [i * HOUR for i in range(2, 7)])   # bar 7 is still open
        self.assertEqual(a[0].tolist(), [2 * HOUR, 1.0, 2.0, 0.5, 1.5, 9.0, 4.0])
        self.assertTrue(asked[0].startswith('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1h'))

    def test_spot_bars_come_from_the_spot_host(self):
        asked = []
        rest = B.BinanceRest(get=lambda url: asked.append(url) or [])
        self.assertEqual(rest.klines(('ETHUSDT', '1d', 'spot'), 0, now=HOUR).shape, (0, 7))
        self.assertIn('/api/v3/klines?symbol=ETHUSDT&interval=1d', asked[0])

    def test_funding_prints(self):
        rest = B.BinanceRest(get=lambda url: [{'fundingTime': 8 * HOUR + 3, 'fundingRate': '0.0001', 'symbol': 'BTCUSDT'}])
        self.assertEqual(rest.funding('BTCUSDT', 0, now=9 * HOUR).tolist(), [[8 * HOUR + 3, 0.0001]])

    def test_a_bad_price_is_an_error_not_a_bar(self):
        rest = B.BinanceRest(get=lambda url: [[0, '1', '2', '0.5', 'nan', '9', 0, '0', 1, '4', '0', '0']])
        with self.assertRaises(B.BarError):
            rest.klines(KEY, 0, now=2 * HOUR)


class Messages(unittest.TestCase):
    def test_only_closed_bars(self):
        self.assertIsNone(B.parse_closed(kline(closed=False), 'perp'))
        key, bar = B.parse_closed(kline(i=3), 'perp')
        self.assertEqual(key, KEY)
        self.assertEqual(bar, [3 * HOUR, 100.0, 101.0, 99.0, 100.5, 7.0, 3.0])

    def test_junk_is_ignored(self):
        for text in ('', '{}', 'null', '[]', kline(c='nan'), kline(c='-1'), json.dumps({'data': {'k': 3}})):
            self.assertIsNone(B.parse_closed(text, 'spot'), text)

    def test_the_url_names_each_series_once_on_the_right_host(self):
        spot = B.stream_url('spot', [('BTCUSDT', '1h', 'spot'), ('BTCUSDT', '1h', 'spot'), ('ETHUSDT', '1s', 'spot')])
        self.assertEqual(spot, 'wss://stream.binance.com:9443/stream?streams=btcusdt@kline_1h/ethusdt@kline_1s')
        self.assertTrue(B.stream_url('perp', [KEY]).startswith('wss://fstream.binance.com/market/stream?streams='))


class FakeSocket:
    def __init__(self, texts):
        self.texts = list(texts)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def recv(self):
        if not self.texts:
            raise ConnectionError('closed')
        return self.texts.pop(0)


class Socket(unittest.TestCase):
    def test_reconnects_and_says_so_every_time(self):
        connects, got, slept = [], [], []

        async def sleep(s):
            slept.append(s)
            if len(slept) == 3:
                raise asyncio.CancelledError
        feeds = [[kline(i=1)], [], [kline(i=2)]]
        sock = B.KlineSocket('perp', [KEY], on_bar=lambda key, bar: got.append(bar[0] // HOUR),
                             on_connect=lambda: connects.append(1),
                             connect=lambda url: FakeSocket(feeds.pop(0)), sleep=sleep)
        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(sock.run())
        self.assertEqual(got, [1, 2])
        self.assertEqual(len(connects), 3)
        self.assertEqual(slept, [1.0, 2.0, 1.0])   # a connection that delivered starts the backoff again


if __name__ == '__main__':
    unittest.main()
