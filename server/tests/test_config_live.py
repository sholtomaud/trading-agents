"""Work package 4: settings for the live stream (price feed, refresh schedule, fixture cutoff, dev controls)."""
import datetime as dt
import os
import tempfile
import unittest

from trading_agents import config


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'c.ini')
        with open(path, 'w') as f:
            f.write(text)
        return config.load(path)


class LiveConfig(unittest.TestCase):
    def test_defaults(self):
        s = load('')
        self.assertEqual(s.feed, 'none')
        self.assertEqual(s.refresh_seconds, 3600.0)
        self.assertIsNone(s.market_cutoff)
        self.assertFalse(s.dev_market)

    def test_feed_kinds(self):
        for kind in ('binance', 'fake', 'none'):
            with self.subTest(kind):
                self.assertEqual(load(f'[feed]\nkind = {kind.upper()}\n').feed, kind)

    def test_unknown_feed_is_refused(self):
        with self.assertRaises(ValueError):
            load('[feed]\nkind = coinbase\n')

    def test_refresh_schedule_cutoff_and_dev_controls(self):
        s = load('[data]\nmode = store\nmarket = fixtures\nrefresh_seconds = 5\ncutoff = 2026-12-14\n'
                 '[dev]\nmarket_controls = true\n')
        self.assertEqual((s.refresh_seconds, s.market_cutoff, s.dev_market), (5.0, dt.date(2026, 12, 14), True))
        self.assertNotIn('dev', s.extra)

    def test_cutoff_and_dev_controls_need_the_fixture_market(self):
        for text in ('[data]\nmarket = archive\ncutoff = 2026-12-14\n',
                     '[data]\nmarket = archive\n[dev]\nmarket_controls = true\n'):
            with self.subTest(text), self.assertRaises(ValueError):
                load(text)


if __name__ == '__main__':
    unittest.main()
