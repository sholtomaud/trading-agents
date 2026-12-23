"""The lab searches minute bars: which history it reads, the minute rooms, the forward replay and the desk."""
import dataclasses
import datetime as dt
import os
import tempfile
import unittest
from unittest import mock

import numpy as np

from tests import lab_fixtures as F
from tests.test_lab_methods_intraday import DAYS, T0, draws, market
from tests.test_lab_rooms import Clock, fixture_settings
from trading_agents import config
from trading_agents.lab import forward, work
from trading_agents.lab.rooms import Lab
from trading_agents.live import bars as B
from trading_agents.live import desk as D
from trading_agents.live import engines as E

DATA = dict(root='unused', history_start='2022-03-07', end='2024-02-01')


class Archive:
    """Stands in for work's readers: the synthetic market, and what was asked of it."""

    def __init__(self, interval):
        self.md, self.asked = market(interval), []

    def bars(self, root, market_, max_bytes, symbol, interval, mkt, start, end):
        self.asked.append((symbol, interval, start, end))
        b = self.md.bars(symbol, interval, mkt)
        t = b.data[:, 0]
        return type(b)(symbol, interval, mkt, b.data[(t >= F._day_ms(start.isoformat())) & (t < F._day_ms(end.isoformat()))])

    def funding(self, root, market_, max_bytes, symbol, start, end):
        return self.md.funding(symbol)

    def patched(self):
        return mock.patch.multiple(work, _bars=self.bars, _minute_bars=self.bars, _funding=self.funding)


class History(unittest.TestCase):
    def test_a_minute_family_reads_only_its_windows_and_their_warm_up(self):
        a = Archive('15m')
        m, params = draws('lead_lag', '15m', 1)
        with a.patched():
            out = work.evaluate('lead_lag', list(m.universe), params,
                                [['train', '2024-01-26', '2024-01-29'], ['validation', '2024-01-29', '2024-01-31']], DATA)
        self.assertIn('evals', out['results'][0])
        self.assertEqual({x[2:] for x in a.asked}, {(dt.date(2024, 1, 5), dt.date(2024, 1, 31))})

    def test_the_other_families_read_what_they_did(self):
        from trading_agents.lab import methods
        w = [work.Window('train', dt.date(2024, 1, 26), dt.date(2024, 1, 29))]
        self.assertIs(work.span(methods.get('breakout'), DATA, w), DATA)

    def test_never_before_the_labs_history(self):
        m, _ = draws('lead_lag', '15m', 1)
        got = work.span(m, dict(DATA, history_start='2024-01-20'), [work.Window('train', dt.date(2024, 1, 26), dt.date(2024, 1, 29))])
        self.assertEqual((got['history_start'], got['end']), ('2024-01-20', '2024-01-29'))

    def test_minute_bars_are_kept_in_a_small_cache(self):
        self.assertLessEqual(work._minute_bars.cache_info().maxsize, 6)


class Forward(unittest.TestCase):
    def test_the_desk_and_the_forward_replay_agree(self):
        start, traded = dt.date(2024, 1, 26), 0
        for name in ('minute_reversal', 'minute_breakout', 'lead_lag'):
            m, params = draws(name, '15m', 4)
            for p in params:
                a = Archive('15m')
                symbols = list(m.needs(p).symbols)
                with a.patched():
                    out = forward.replay(name, symbols, p, '2024-01-26', '2024-02-01', DATA)
                self.assertNotIn('error', out)
                self.assertEqual({x[2] for x in a.asked if x[1] == '15m'}, {dt.date(2024, 1, 5)})
                d = E.decider(dict(id='x', name='x', floor='directional', family=name, source='lab', params=p,
                                   symbols=symbols, forward_start=start, history_start='2022-03-07'))
                self.assertEqual((d.interval, d.history_start()), ('15m', dt.date(2024, 1, 5)))
                book = B.BarBook()
                for key, b in a.md._bars.items():
                    book.seed(key, b.data)
                view = d.decide(book, {s: f.data for s, f in a.md._funding.items()}, T0 + DAYS * F.DAY_MS)
                cut = d.decide(book, {s: f.data for s, f in a.md._funding.items()}, F._day_ms('2024-02-01'))
                self.assertIsNone(view.waiting)
                self.assertEqual(cut.equity, out['equity'][-1][1])
                self.assertEqual(len(cut.trades), out['trades'])
                traded += out['trades']
        self.assertGreater(traded, 0)

    def test_the_desk_reads_every_minute_interval_from_the_archive(self):
        with tempfile.TemporaryDirectory() as d:
            seen = []
            with mock.patch.object(work, 'load', lambda needs, data: (seen.append(needs.bars[0]), (None, ['x']))[1]):
                h = D.archive_history(config.Settings(data_dir=d))
                for i in ('1m', '3m', '5m', '15m', '30m'):
                    h(('BTCUSDT', i, 'perp'), dt.date(2024, 1, 1), dt.date(2024, 1, 2))
                self.assertEqual(len(h(('BTCUSDT', '1M', 'perp'), dt.date(2024, 1, 1), dt.date(2024, 1, 2))), 0)
            self.assertEqual([k[1] for k in seen], ['1m', '3m', '5m', '15m', '30m'])


class MinuteRooms(unittest.TestCase):
    SYMBOLS = ('BTCUSDT', 'ETHUSDT', 'SOLUSDT')

    def settings(self, d, market='archive', **lab):
        s = fixture_settings(d, rooms=2, room_families=(('velez_gate',), ('breakout',)), symbols=self.SYMBOLS,
                                symbols_per_room=2, agents_per_room=3, **lab)
        return dataclasses.replace(s, market=market)

    def rooms(self, d, **lab):
        x = Lab(self.settings(d, **lab), clock=Clock())
        try:
            x.setup()
            x.setup()
            return x.rooms(), [(a.id, a.room_id, a.family) for a in x.store.agents()]
        finally:
            x.close()

    def test_on_by_default_in_the_ini_and_checked(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'c.ini')
            for text, want in (('', 1), ('[lab]\nminute_rooms = 0\n', 0)):
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(text)
                self.assertEqual(config.load(p).lab.minute_rooms, want)
            with open(p, 'w', encoding='utf-8') as f:
                f.write('[lab]\nminute_rooms = -1\n')
            with self.assertRaisesRegex(ValueError, 'minute_rooms'):
                config.load(p)

    def test_a_minute_room_searches_the_most_traded_symbols(self):
        with tempfile.TemporaryDirectory() as d:
            rooms, agents = self.rooms(d, minute_rooms=1)
        self.assertEqual([r['id'] for r in rooms], ['room-1', 'room-2', 'room-3'])
        r = rooms[2]
        self.assertEqual((r['families'], r['universe'], r['floor']),
                         (config.MINUTE_FAMILIES, self.SYMBOLS[:2], 'directional'))
        self.assertEqual({f for _, room, f in agents if room == 'room-3'}, set(config.MINUTE_FAMILIES))

    def test_the_recorded_market_has_no_minute_room(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(self.rooms(d, market='fixtures', minute_rooms=1)[0]), 2)

    def test_a_running_lab_gains_the_room_and_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as d:
            rooms, agents = self.rooms(d)
            self.assertEqual(len(rooms), 2)
            after, more = self.rooms(d, minute_rooms=1)
        self.assertEqual(after[:2], rooms)
        self.assertEqual([a for a in more if a[1] != 'room-3'], agents)
        self.assertEqual(len(more), len(agents) + 3)


if __name__ == '__main__':
    unittest.main()
