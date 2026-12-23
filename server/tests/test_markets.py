"""Market leaderboards: gainers and losers, sectors, regions, blue chips and ETFs (issue: pop-out market panels).

Display only. No test touches the network: CoinGecko is a function the test supplies and Binance a fake socket.
"""
import asyncio
import datetime as dt
import json
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents import feed as F
from trading_agents.app import Context
from trading_agents.markets import coingecko as CG
from trading_agents.markets import directory as D
from trading_agents.markets.boards import Boards, fund_row
from trading_agents.markets.service import MarketService, run_markets
from trading_agents.models import MarketsMessage
from trading_agents.source import RunDirSource
from trading_agents.stream import Hub

from tests.helpers import GOLDEN, stub_app
from tests.test_feed import Connector, FakeSocket, kline, run_until

NOW = dt.datetime(2026, 12, 23, 4, 0, tzinfo=dt.timezone.utc)
ISO = '2026-12-23T03:59:30.000Z'


def coin(id_, symbol, price=100.0, volume=1e6, day=1.0, week=2.0, month=3.0, year=4.0, at=ISO, name=None):
    """One row of CoinGecko's /coins/markets."""
    return dict(id=id_, symbol=symbol, name=name or id_, current_price=price, total_volume=volume, last_updated=at,
                price_change_percentage_24h_in_currency=day, price_change_percentage_7d_in_currency=week,
                price_change_percentage_30d_in_currency=month, price_change_percentage_1y_in_currency=year)


def minis(*rows, at=NOW):
    """An all-market mini ticker message: (symbol, close, open, quote volume)."""
    return json.dumps({'stream': '!miniTicker@arr', 'data': [
        {'e': '24hrMiniTicker', 'E': int(at.timestamp() * 1000), 's': s, 'c': str(c), 'o': str(o), 'h': '1', 'l': '1',
         'v': '1', 'q': str(q)} for s, c, o, q in rows]})


def names(rows):
    return [r['symbol'] for r in rows]


class Directory(unittest.TestCase):
    def test_every_tokenised_share_names_its_stock(self):
        for id_, symbol, want in (('nvidia-xstock', 'nvdax', 'NVDA'), ('nvidia-bstocks', 'nvdab', 'NVDA'),
                                  ('nvidia-ondo-tokenized-stock', 'nvdaon', 'NVDA'), ('nvidia-rstock-2', 'rnvda', 'NVDA'),
                                  ('nvidia-robinhood-tokenized-stock', 'nvda', 'NVDA'),
                                  ('nvidia-coinbase-tokenized-stock', 'nvdac', 'NVDA')):
            self.assertEqual(D.underlying(id_, symbol), want, id_)

    def test_a_token_that_names_no_listed_share_is_left_out(self):
        self.assertIsNone(D.underlying('wrapped-sp500-xstock', 'wspyx'))
        self.assertIsNone(D.underlying('securitize-corp', 'secz'))

    def test_binance_pairs_are_told_apart(self):
        self.assertEqual(D.binance_key('NVDABUSDT'), ('stock', 'NVDA'))
        self.assertEqual(D.binance_key('SPYBUSDT'), ('stock', 'SPY'))
        self.assertEqual(D.binance_key('BNBUSDT'), ('crypto', 'BNB'))
        self.assertEqual(D.binance_key('SHIBUSDT'), ('crypto', 'SHIB'))
        for skip in ('USDCUSDT', 'EURUSDT', 'ETHBTC', 'WBTCUSDT', 'PAXGUSDT'):
            self.assertIsNone(D.binance_key(skip), skip)

    def test_every_listing_has_a_known_sector_or_kind(self):
        for t, x in D.LISTINGS.items():
            self.assertIn(x.kind, ('stock', 'etf', 'leveraged'), t)
            if x.kind == 'stock':
                self.assertIn(x.sector, D.SECTORS, t)


class BoardsTest(unittest.TestCase):
    def setUp(self):
        self.b = Boards()

    def test_gainers_and_losers_rank_the_day_and_name_the_sector(self):
        self.b.stocks([coin('nvidia-xstock', 'nvdax', day=-5), coin('apple-xstock', 'aaplx', day=2),
                       coin('jpm-bstocks', 'jpmb', day=4), coin('sp500-xstock', 'spyx', day=1)], NOW)
        m = self.b.movers(NOW)['stocks']
        self.assertEqual(names(m['gainers']), ['JPM', 'AAPL', 'SPY'])
        self.assertEqual(names(m['losers']), ['NVDA'])
        self.assertEqual(m['gainers'][0]['sector'], 'Financials')
        self.assertAlmostEqual(m['gainers'][0]['change_24h'], 0.04)

    def test_a_leveraged_fund_is_not_a_gainer(self):
        self.b.stocks([coin('soxl-bstocks', 'soxlb', day=30), coin('apple-xstock', 'aaplx', day=2)], NOW)
        self.assertEqual(names(self.b.movers(NOW)['stocks']['gainers']), ['AAPL'])

    def test_thinly_traded_and_old_prices_are_left_out(self):
        self.b.stocks([coin('apple-xstock', 'aaplx', day=9, volume=100), coin('nvidia-xstock', 'nvdax', day=8, at='2026-12-20T00:00:00Z'),
                       coin('microsoft-xstock', 'msftx', day=1)], NOW)
        self.assertEqual(names(self.b.movers(NOW)['stocks']['gainers']), ['MSFT'])

    def test_the_most_traded_token_speaks_for_a_share(self):
        self.b.stocks([coin('nvidia-xstock', 'nvdax', price=133, day=1, volume=1e6),
                       coin('nvidia-bstocks', 'nvdab', price=134, day=2, volume=9e6)], NOW)
        g = self.b.movers(NOW)['stocks']['gainers']
        self.assertEqual([(r['symbol'], r['price']) for r in g], [('NVDA', 134)])

    def test_a_live_binance_price_wins_and_moves_the_longer_changes(self):
        self.b.stocks([coin('nvidia-bstocks', 'nvdab', price=100, day=1, month=25)], NOW)
        self.b.live(F.parse_all_mini_tickers(minis(('NVDABUSDT', 110, 100, 5e6), ('BTCUSDT', 99, 100, 9e8))))
        row = self.b.movers(NOW)['stocks']['gainers'][0]
        self.assertEqual((row['price'], row['live']), (110, True))
        self.assertAlmostEqual(row['change_24h'], 0.10)
        self.assertAlmostEqual(self.b.quote('stock', 'NVDA', NOW)['change_30d'], 110 / 80 - 1)
        self.assertEqual(names(self.b.movers(NOW)['crypto']['losers']), ['BTC'])

    def test_a_live_price_that_stopped_falls_back_to_the_polled_one(self):
        self.b.stocks([coin('nvidia-bstocks', 'nvdab', price=100, day=1)], NOW)
        self.b.live(F.parse_all_mini_tickers(minis(('NVDABUSDT', 110, 100, 5e6), at=NOW - dt.timedelta(hours=1))))
        row = self.b.quote('stock', 'NVDA', NOW)
        self.assertEqual((row['price'], row['live']), (100, False))

    def test_sectors_average_their_shares_equally(self):
        self.b.stocks([coin('jpm-bstocks', 'jpmb', day=4, month=10), coin('v-xstock', 'vx', day=-1, month=2),
                       coin('nvidia-xstock', 'nvdax', day=-5), coin('spy-xstock', 'spyx', day=50)], NOW)
        by = {s['name']: s for s in self.b.sectors(NOW)['stocks']}
        fin = by['Financials']
        self.assertAlmostEqual(fin['change_24h'], 0.015)
        self.assertAlmostEqual(fin['change_30d'], 0.06)
        self.assertEqual((fin['up'], fin['count'], fin['best'], fin['worst']), (1, 2, 'JPM', 'V'))
        self.assertNotIn('Energy', by)                        # nothing priced: no number is made up
        self.assertEqual([s['name'] for s in self.b.sectors(NOW)['stocks']], ['Financials', 'Technology'])

    def test_crypto_sectors_come_from_the_categories(self):
        self.b.categories([dict(id='meme-token', name='Meme', market_cap=17e9, market_cap_change_24h=0.57, updated_at=ISO),
                           dict(id='made-in-usa', name='Made in USA', market_cap=1e9, market_cap_change_24h=9, updated_at=ISO),
                           dict(id='depin', name='DePIN', market_cap=6e9, market_cap_change_24h=None, updated_at=ISO)], NOW)
        self.assertEqual([(s['name'], round(s['change_24h'], 4)) for s in self.b.sectors(NOW)['crypto']], [('Meme coins', 0.0057)])

    def test_regions_read_one_fund_each(self):
        self.b.stocks([coin('spy-xstock', 'spyx', day=-1), coin('ewj-bstocks', 'ewjb', day=2), coin('fxi-ondo', 'fxion', day=1)], NOW)
        self.assertEqual([(r['name'], r['fund']) for r in self.b.regions(NOW)],
                         [('Japan', 'EWJ'), ('China', 'FXI'), ('United States', 'SPY')])

    def test_blue_chips_and_etfs_are_measured_against_the_s_and_p(self):
        self.b.stocks([coin('spy-xstock', 'spyx', month=3), coin('ko-xstock', 'kox', month=5), coin('soxl-bstocks', 'soxlb', month=40)], NOW)
        rows = {r['symbol']: r for r in self.b.funds(NOW, fund_row([(dt.date(2026, 12, 1) + dt.timedelta(days=i), 100.0 + i) for i in range(9)]))}
        self.assertAlmostEqual(rows['KO']['vs_sp500_30d'], 0.02)
        self.assertEqual(rows['KO']['group'], 'Blue chips')
        self.assertEqual(rows['SPY']['group'], 'Index funds')
        self.assertNotIn('SOXL', rows)
        ours = rows['FUND']
        self.assertTrue(ours['paper'])
        self.assertAlmostEqual(ours['change_7d'], 108 / 101 - 1)
        self.assertIsNone(ours['change_30d'])                 # nine days of results: no 30-day number
        self.assertIsNone(ours['vs_sp500_30d'])

    def test_the_pulse_counts_what_is_up(self):
        self.b.stocks([coin('spy-xstock', 'spyx', day=-1), coin('jpm-bstocks', 'jpmb', day=4), coin('nvidia-xstock', 'nvdax', day=-5)], NOW)
        self.b.coins([coin('bitcoin', 'btc', day=3, volume=3e10)], NOW)
        p = {x['key']: x for x in self.b.pulse(NOW)}
        self.assertEqual((p['stocks_up']['up'], p['stocks_up']['count']), (1, 2))     # shares, not funds
        self.assertAlmostEqual(p['BTC']['change_24h'], 0.03)
        self.assertNotIn('GLD', p)

    def test_bad_rows_are_ignored(self):
        self.b.stocks([None, {}, coin('apple-xstock', 'aaplx', price=None), coin('nvidia-xstock', 'nvdax', day=float('nan')), 'x'], NOW)
        self.b.coins({'status': {'error_code': 429}}, NOW)
        self.b.categories([{'id': 'meme-token'}], NOW)
        self.assertEqual(self.b.movers(NOW)['stocks'], {'gainers': [], 'losers': []})


class ParseAll(unittest.TestCase):
    def test_reads_the_array_and_nothing_else(self):
        rows = F.parse_all_mini_tickers(minis(('BTCUSDT', 99, 100, 9e8), ('bad symbol', 1, 1, 1), ('ZEROUSDT', 0, 1, 1)))
        self.assertEqual([(r[0], r[1], r[2], r[3]) for r in rows], [('BTCUSDT', 99.0, 100.0, 9e8)])
        for other in (kline('BTCUSDT', '1'), '{"result":null,"id":1}', '[]', 'x', '{"data":[1]}'):
            self.assertFalse(F.parse_all_mini_tickers(other), other)


def context(**settings):
    ctx = Context(settings=config.Settings(**settings), source=RunDirSource(GOLDEN), hub=Hub(clock=lambda: NOW))
    ctx.markets = MarketService(ctx, clock=lambda: NOW)
    return ctx


class Live(unittest.TestCase):
    def test_the_whole_market_is_streamed_only_while_someone_watches(self):
        class Socket(FakeSocket):
            sent = []

            async def send(self, text):
                self.sent.append(json.loads(text))

        async def go():
            ctx = context(feed='binance')
            q = ctx.markets.subscribe()
            s = Socket([minis(('BTCUSDT', 99, 100, 9e8))] + [kline('BTCUSDT', '1')] * 3, then='idle')
            feed = F.BinanceFeed(connect=Connector(s))
            await run_until(lambda: feed.run(ctx), lambda: ctx.markets.boards.quote('crypto', 'BTC', NOW) is not None or not s.texts)
            self.assertEqual([(m['method'], m['params']) for m in s.sent], [('SUBSCRIBE', ['!miniTicker@arr'])])
            return ctx, q, s, feed

        asyncio.run(go())

    def test_it_is_dropped_when_nobody_does(self):
        class Socket(FakeSocket):
            async def send(self, text):
                sent.append(json.loads(text)['method'])
                if len(sent) == 1:
                    ctx.markets.unsubscribe(q)

        sent = []
        ctx = context(feed='binance')
        ctx.markets.linger = 0
        q = ctx.markets.subscribe()

        async def go():
            s = Socket([kline('BTCUSDT', '1')] * 5, then='idle')
            await run_until(lambda: F.BinanceFeed(connect=Connector(s)).run(ctx), lambda: not s.texts)

        asyncio.run(go())
        self.assertEqual(sent, ['SUBSCRIBE', 'UNSUBSCRIBE'])

    def test_off_never_subscribes(self):
        ctx = context(feed='none')
        ctx.markets.subscribe()
        self.assertFalse(ctx.markets.wants_live())


class Poll(unittest.TestCase):
    def fetch(self, path):
        self.paths.append(path)
        if 'categories' in path:
            return [dict(id='meme-token', name='Meme', market_cap=17e9, market_cap_change_24h=0.5, updated_at=ISO)]
        return [coin('apple-xstock', 'aaplx', day=2)] if 'tokenized-stock' in path else []

    def test_reads_each_list_in_turn_and_then_rests(self):
        self.paths, waits = [], []

        async def sleep(s):
            waits.append(s)
            if len(waits) == 8:
                raise asyncio.CancelledError
            await asyncio.sleep(0)

        async def go():
            ctx = context(feed='binance')
            ctx.markets.fetch, ctx.markets.sleep = self.fetch, sleep
            with self.assertRaises(asyncio.CancelledError):
                await ctx.markets.run_poll()
            return ctx.markets.message()

        m = asyncio.run(go())
        self.assertEqual(len(self.paths), 8)
        self.assertEqual(len(set(self.paths)), 4)
        self.assertGreaterEqual(min(waits), 10)               # inside CoinGecko's keyless limit
        self.assertEqual([r.symbol for r in m.movers.stocks.gainers], ['AAPL'])
        self.assertEqual({s.name: s.state for s in m.sources}['CoinGecko'], 'ok')

    def test_a_refusal_backs_off_and_is_shown(self):
        waits = []

        def fetch(path):
            raise CG.Refused('429')

        async def sleep(s):
            waits.append(s)
            if len(waits) == 3:
                raise asyncio.CancelledError

        async def go():
            ctx = context(feed='binance')
            ctx.markets.fetch, ctx.markets.sleep = fetch, sleep
            with self.assertRaises(asyncio.CancelledError):
                await ctx.markets.run_poll()
            return ctx.markets.message()

        with self.assertLogs('trading_agents.markets.service', 'WARNING'):
            m = asyncio.run(go())
        self.assertEqual(waits, [60, 120, 240])
        self.assertEqual({s.name: s.state for s in m.sources}['CoinGecko'], 'down')


    def test_one_refusal_is_not_an_outage(self):
        now = [NOW]
        s = MarketService(context(feed='binance'), clock=lambda: now[0])
        s._polled_at, s._refused = NOW, True
        state = lambda: {x.name: x.state for x in s.message().sources}['CoinGecko']  # noqa: E731
        self.assertEqual(state(), 'ok')
        now[0] = NOW + dt.timedelta(minutes=11)
        self.assertEqual(state(), 'down')


class Serve(unittest.TestCase):
    def hang_up(self, client, ws):
        """Leave, and let the server finish: the test client cancels a handler that is still closing."""
        ws.close()
        client.portal.call(asyncio.sleep, 0.05)
        self.assertEqual(client.app.state.ctx.markets.subscriber_count, 0)

    def test_off_without_a_live_feed(self):
        app = stub_app()
        with TestClient(app) as c:
            m = MarketsMessage.model_validate(c.get('/api/markets').json())
            self.assertFalse(m.enabled)
            self.assertEqual(m.movers.stocks.gainers, [])
            with c.websocket_connect('/ws/markets') as ws:
                self.assertFalse(ws.receive_json()['enabled'])
                self.hang_up(c, ws)

    def test_the_socket_sends_the_newest_boards(self):
        app = stub_app(feed='binance')
        s = app.state.ctx.markets
        s.clock = lambda: NOW
        s.boards.stocks([coin('apple-xstock', 'aaplx', day=2)], NOW)
        with TestClient(app) as c, c.websocket_connect('/ws/markets') as ws:
            m = MarketsMessage.model_validate(ws.receive_json())
            self.assertTrue(m.enabled)
            self.assertEqual([r.symbol for r in m.movers.stocks.gainers], ['AAPL'])
            self.assertEqual(s.subscriber_count, 1)
            self.hang_up(c, ws)

    def test_a_slow_reader_gets_the_newest(self):
        s = context(feed='binance').markets
        q = s.subscribe()
        s.boards.stocks([coin('apple-xstock', 'aaplx', day=2)], NOW)
        s.broadcast()
        s.boards.stocks([coin('apple-xstock', 'aaplx', day=3)], NOW)
        s.broadcast()
        self.assertEqual(q.qsize(), 1)
        self.assertEqual(json.loads(q.get_nowait())['movers']['stocks']['gainers'][0]['change_24h'], 0.03)

    def test_run_does_nothing_when_off(self):
        asyncio.run(asyncio.wait_for(run_markets(context(feed='none')), 1))


class Setting(unittest.TestCase):
    def test_auto_follows_the_live_feed(self):
        self.assertTrue(config.Settings(feed='binance').markets_on)
        self.assertFalse(config.Settings(feed='none').markets_on)
        self.assertTrue(config.Settings(feed='none', markets='true').markets_on)
        self.assertFalse(config.Settings(feed='binance', markets='false').markets_on)


if __name__ == '__main__':
    unittest.main()
