"""/ws/live: every ticker symbol's price about once a second, and the fund marked to them (livefeed.py)."""
import asyncio
import datetime as dt
import json
import logging
import unittest

from fastapi.testclient import TestClient

from trading_agents import config, feed as F, livefeed as L
from trading_agents.app import create_app
from trading_agents.models import LiveMessage
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN, stub_app
from tests.test_feed import Clock, Connector, FakeSocket, run_until
from tests.test_ticker import context, kline, mini

TS = dt.datetime(2026, 12, 16, 9, 30, tzinfo=dt.timezone.utc)
MARK = dt.date(2026, 12, 15)


def held(sid='s1', floor='directional', dollars=5000.0, equity=10000.0, positions=(), **kw):
    return L.Held(id=sid, name=sid, floor=floor, mark_equity=equity, dollars=dollars,
                  positions=list(positions), **kw)


def basis(*strategies, floors=(('directional', 'Directional', 10000.0), ('market_neutral', 'Market-neutral', 10000.0)),
          unknown=0):
    return L.Basis(mark_date=MARK, floors=list(floors), strategies=list(strategies), unknown=unknown)


class Marking(unittest.TestCase):
    def test_a_long_and_a_short_move_the_fund_by_their_share_of_it(self):
        b = basis(held('long', positions=[L.Pos('BTCUSDT', 'long', 0.1, 50000.0)]),
                  held('short', dollars=2500.0, positions=[L.Pos('ETHUSDT', 'short', 2.0, 1500.0)]))
        f = L.mark(b, {'BTCUSDT': 51000.0, 'ETHUSDT': 1510.0})
        by = {s['id']: s for s in f['strategies']}
        self.assertAlmostEqual(by['long']['pnl'], 100.0)
        self.assertAlmostEqual(by['long']['return_pct'], 1.0)
        self.assertAlmostEqual(by['short']['pnl'], -20.0)
        # Half the fund's $10,000 floor earns 1%, a quarter loses 0.2%.
        self.assertAlmostEqual(f['pnl'], 5000 * 0.01 - 2500 * 0.002)
        self.assertAlmostEqual(f['equity'], 20000 + f['pnl'])
        self.assertAlmostEqual(f['floors'][0]['equity'], 10000 + f['pnl'])
        self.assertAlmostEqual(f['floors'][1]['pnl'], 0.0)
        self.assertEqual(f['mark_date'], MARK)

    def test_a_position_nobody_holds_moves_itself_and_not_the_fund(self):
        f = L.mark(basis(held(dollars=0.0, positions=[L.Pos('BTCUSDT', 'long', 0.1, 50000.0)])), {'BTCUSDT': 49000.0})
        self.assertAlmostEqual(f['strategies'][0]['pnl'], -100.0)
        self.assertAlmostEqual(f['pnl'], 0.0)

    def test_a_missing_price_leaves_the_number_out_rather_than_guessing(self):
        f = L.mark(basis(held(positions=[L.Pos('SOLUSDT', 'long', 1.0, 100.0)])), {'BTCUSDT': 1.0})
        self.assertIsNone(f['strategies'][0]['pnl'])
        self.assertIsNone(f['pnl'])
        self.assertIsNone(f['floors'][0]['equity'])
        self.assertAlmostEqual(f['floors'][1]['pnl'], 0.0)   # the other floor holds nothing unpriced
        g = L.mark(basis(held(dollars=0.0, positions=[L.Pos('SOLUSDT', 'long', 1.0, 100.0)])), {})
        self.assertAlmostEqual(g['pnl'], 0.0)                 # no money in it: the fund is still known

    def test_the_offset_is_what_the_mark_already_includes(self):
        # Entered at 100, last marked at 110 (+10 in the mark), now 112: +2 since the mark.
        h = held(positions=[L.Pos('BTCUSDT', 'long', 1.0, 100.0)], offset=-10.0)
        self.assertAlmostEqual(L.mark(basis(h), {'BTCUSDT': 112.0})['strategies'][0]['pnl'], 2.0)

    def test_the_list_is_capped_with_the_funds_money_first_and_still_counted(self):
        many = [held(f's{i:02}', dollars=float(i), positions=[L.Pos('BTCUSDT', 'long', 0.01, 100.0)]) for i in range(30)]
        f = L.mark(basis(*many, held('flat', positions=[])), {'BTCUSDT': 101.0})
        self.assertEqual(len(f['strategies']), L.STRATEGIES_SHOWN)
        self.assertEqual(f['strategies'][0]['id'], 's29')
        self.assertEqual((f['open'], f['flat']), (30, 1))


class FromTheBook(unittest.TestCase):
    def test_the_golden_seeds(self):
        app = create_app(config.Settings(runs_dir=GOLDEN, data_dir=self.dir()), RunDirSource(GOLDEN))
        b = L.build_basis(app.state.ctx)
        by = {s.id: s for s in b.strategies}
        self.assertEqual(b.mark_date, MARK)
        self.assertEqual(set(by), {'hourly_5x', 'trend_1d', 'carry_btc_eth'})
        self.assertEqual((by['hourly_5x'].positions, by['trend_1d'].positions), ([], []))
        self.assertTrue(by['carry_btc_eth'].hedged)
        self.assertEqual(sum(v for _, _, v in b.floors), app.state.ctx.fund.fund()['equity_now'])
        f = L.mark(b, {'BTCUSDT': 60000.0, 'ETHUSDT': 2000.0})
        carry = f['strategies'][0]
        self.assertEqual(carry['id'], 'carry_btc_eth')
        self.assertAlmostEqual(carry['pnl'], 0.0, places=6)      # both legs at one price: hedged

    def dir(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp(prefix='ta-live-')
        self.addCleanup(shutil.rmtree, d, True)
        return d


class Service(unittest.TestCase):
    def service(self, **kw):
        ctx = context()
        self.now = TS
        ctx.live = L.LiveService(ctx, feed_kind='binance', clock=lambda: self.now, **kw)
        ctx.ticker.listeners.append(ctx.live.on_tick)
        return ctx, ctx.live

    def test_message_carries_every_ticker_symbol_and_the_marked_fund(self):
        ctx, live = self.service()
        live.basis = basis(held(positions=[L.Pos('SOLUSDT', 'long', 10.0, 100.0)]))
        ctx.ticker.update('SOLUSDT', 101.0, 90.0, TS)
        m = live.message()
        self.assertIsInstance(m, LiveMessage)
        self.assertTrue(m.live)
        items = {i.symbol: i for i in m.prices}
        self.assertEqual((items['SOLUSDT'].price, items['SOLUSDT'].open_24h), (101.0, 90.0))
        self.assertIsNone(items['BTCUSDT'].price)
        self.assertAlmostEqual(m.fund.strategies[0].pnl, 10.0)
        self.assertFalse(m.simulated)

    def test_old_prices_and_a_dead_feed_are_not_live(self):
        ctx, live = self.service()
        live.basis = basis(held(positions=[L.Pos('SOLUSDT', 'long', 10.0, 100.0)]))
        ctx.ticker.update('SOLUSDT', 101.0, 90.0, TS)
        self.now = TS + dt.timedelta(seconds=L.LIVE_FOR_SECONDS + 1)
        m = live.message()
        self.assertFalse(m.live)
        self.assertIsNone(m.fund.pnl)
        self.now = TS
        ctx.feed = 'down'
        m = live.message()
        self.assertFalse(m.live)
        self.assertIsNone(m.fund.strategies[0].pnl)

    def test_a_held_symbol_outside_the_header_is_priced_and_wanted_from_the_feed(self):
        ctx, live = self.service()
        live.basis = basis(held(positions=[L.Pos('PEPEUSDT', 'long', 10.0, 1.0)]))
        self.assertEqual(live.wanted(), ['PEPEUSDT'])
        ctx.ticker.update('PEPEUSDT', 2.0, None, TS)
        self.assertAlmostEqual(live.message().fund.strategies[0].pnl, 10.0)
        self.assertNotIn('PEPEUSDT', [i['symbol'] for i in ctx.ticker.snapshot('ok')['items']])

    def test_sends_on_change_and_a_slow_reader_gets_only_the_latest(self):
        ctx, live = self.service(interval=0.01, keepalive=3600)

        async def go():
            q = live.subscribe()
            task = asyncio.create_task(live.run())
            for i in range(5):
                ctx.ticker.update('SOLUSDT', 100.0 + i, None, TS)
                await asyncio.sleep(0.03)
            size, last = q.qsize(), json.loads(q.get_nowait())
            await asyncio.sleep(0.05)
            quiet = q.empty()                          # nothing changed: nothing sent
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            return size, last, quiet

        size, last, quiet = asyncio.run(go())
        self.assertEqual(size, 1)
        self.assertEqual({i['symbol']: i['price'] for i in last['prices']}['SOLUSDT'], 104.0)
        self.assertTrue(quiet)

    def test_keeps_alive_when_nothing_changes(self):
        _, live = self.service(interval=0.005, keepalive=0.02)

        async def go():
            q = live.subscribe()
            task = asyncio.create_task(live.run())
            for _ in range(2):
                await asyncio.wait_for(q.get(), 2)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        asyncio.run(go())

    def test_the_marks_do_not_move(self):
        ctx, live = self.service()
        before = [t.model_dump() for t in ctx.trials()]
        live.basis = L.build_basis(ctx) if ctx.fund else basis()
        ctx.ticker.update('BTCUSDT', 1.0, None, TS)
        live.message()
        self.assertEqual([t.model_dump() for t in ctx.trials()], before)


class Socket(unittest.TestCase):
    def test_a_client_gets_the_prices_at_once_then_each_change(self):
        app = stub_app(ticker_symbols=('SOLUSDT',))
        ctx = app.state.ctx
        with TestClient(app) as client:
            ctx.ticker.update('SOLUSDT', 140.0, 150.0, TS)
            with client.websocket_connect('/ws/live') as ws:
                m = LiveMessage.model_validate(ws.receive_json())
                self.assertEqual({i.symbol: i.price for i in m.prices}['SOLUSDT'], 140.0)
                ctx.ticker.update('SOLUSDT', 141.0, 150.0, TS)
                client.portal.call(ctx.live.broadcast)
                m = LiveMessage.model_validate(ws.receive_json())
                self.assertEqual({i.symbol: i.price for i in m.prices}['SOLUSDT'], 141.0)
                self.assertEqual(ctx.live.subscriber_count, 1)
        self.assertEqual(ctx.live.subscriber_count, 0)


class SendingSocket(FakeSocket):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.sent = []

    async def send(self, text):
        self.sent.append(json.loads(text))


class Subscriptions(unittest.TestCase):
    def setUp(self):
        logging.getLogger('trading_agents.feed').setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger('trading_agents.feed').setLevel, logging.NOTSET)

    def test_the_feed_subscribes_once_to_symbols_the_pool_holds(self):
        ctx = context()
        ctx.live = L.LiveService(ctx, feed_kind='binance')
        ctx.live.basis = basis(held(positions=[L.Pos('PEPEUSDT', 'long', 1.0, 1.0), L.Pos('BTCUSDT', 'long', 1.0, 1.0)]))
        sock = SendingSocket([kline('BTCUSDT', '1'), mini('BTCUSDT', '2', '1'), mini('BTCUSDT', '3', '1')], then='idle')
        feed = F.BinanceFeed(connect=Connector(sock), monotonic=Clock(), lag_after=3600)
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: not sock.texts and sock.sent))
        self.assertEqual(sock.sent, [{'method': 'SUBSCRIBE', 'params': ['pepeusdt@miniTicker'], 'id': 1}])

    def test_an_endpoint_that_does_not_answer_is_swapped_for_the_next(self):
        ctx = context()
        ctx.live = None
        urls = []

        def connect(url):
            urls.append(url)
            if url != 'c':
                raise OSError('blocked')
            return FakeSocket([kline('BTCUSDT', '1')])     # answers, then drops

        async def sleep(s):
            await asyncio.sleep(0)

        feed = F.BinanceFeed(url='a', fallbacks=('b', 'c'), connect=connect, sleep=sleep, monotonic=Clock())
        asyncio.run(run_until(lambda: feed.run(ctx), lambda: len(urls) >= 5))
        self.assertEqual(urls[:5], ['a', 'b', 'c', 'c', 'c'])   # one that worked is kept

    def test_the_configured_feed_has_binances_other_public_endpoints(self):
        feed = F.make_feed(config.Settings(feed='binance'))
        self.assertEqual([u.split('/stream?')[0] for u in feed.fallbacks],
                         ['wss://stream.binance.com:443', 'wss://data-stream.binance.vision'])
        self.assertTrue(all(u.split('?')[1] == feed.url.split('?')[1] for u in feed.fallbacks))


if __name__ == '__main__':
    unittest.main()
