"""When a strategy decides: its own bar's closes, from sub-minute to monthly (live/cadence.py)."""
import datetime as dt
import unittest

from trading_agents.lab.methods.base import Needs
from trading_agents.live import cadence as C


def ms(text):
    return int(dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)


class Boundaries(unittest.TestCase):
    def test_each_interval_has_its_own_closes(self):
        now = ms('2026-12-22T11:17:43')
        for interval, last, nxt in (
                ('1s', '2026-12-22T11:17:43', '2026-12-22T11:17:44'),
                ('5m', '2026-12-22T11:15:00', '2026-12-22T11:20:00'),
                ('1h', '2026-12-22T11:00:00', '2026-12-22T12:00:00'),
                ('4h', '2026-12-22T08:00:00', '2026-12-22T12:00:00'),
                ('1d', '2026-12-22T00:00:00', '2026-12-23T00:00:00'),
                ('1w', '2026-12-21T00:00:00', '2026-12-28T00:00:00'),    # Binance weeks open on Monday
                ('1M', '2026-12-01T00:00:00', '2027-01-01T00:00:00')):
            with self.subTest(interval):
                self.assertEqual(C.last_close(now, interval), ms(last))
                self.assertEqual(C.next_close(now, interval), ms(nxt))

    def test_a_boundary_belongs_to_the_bar_that_just_closed(self):
        t = ms('2026-12-22T12:00:00')
        self.assertEqual(C.last_close(t, '4h'), t)
        self.assertEqual(C.next_close(t, '4h'), ms('2026-12-22T16:00:00'))

    def test_an_unknown_interval_is_refused(self):
        with self.assertRaises(ValueError):
            C.last_close(0, '7h')


class OfAStrategy(unittest.TestCase):
    def test_its_own_interval_wins_over_the_bars_it_reads(self):
        needs = Needs(bars=(('BTCUSDT', '1h', 'perp'),))
        self.assertEqual(C.interval_of({'interval': '4h'}, needs), '4h')

    def test_otherwise_the_smallest_bar_it_reads(self):
        needs = Needs(bars=(('BTCUSDT', '1d', 'spot'), ('ETHUSDT', '1h', 'spot')))
        self.assertEqual(C.interval_of({}, needs), '1h')

    def test_in_words(self):
        self.assertEqual(C.words('1h'), 'every hour')
        self.assertEqual(C.words('4h'), 'every 4 hours')
        self.assertEqual(C.words('1M'), 'every month')


if __name__ == '__main__':
    unittest.main()
