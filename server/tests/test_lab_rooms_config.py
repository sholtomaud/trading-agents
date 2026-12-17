"""Work packages 11 and 12: the [lab] section (rooms, windows, search and gate settings)."""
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


class LabConfig(unittest.TestCase):
    def test_defaults(self):
        s = config.load(os.path.join(tempfile.gettempdir(), 'does-not-exist.ini'))
        lab = s.lab
        self.assertFalse(lab.enabled)
        self.assertEqual((lab.rooms, lab.agents_per_room, lab.seed), (3, 120, 0))
        self.assertEqual(lab.room_families, (('velez_gate', 'trend'), ('mean_reversion', 'breakout'), ('carry',)))
        self.assertEqual(lab.symbols, ())
        self.assertEqual(lab.symbols_per_room, 10)
        # The windows end before the frozen candidates' forward trials start (2026-12-02).
        self.assertEqual((lab.train_start, lab.validation_start, lab.test_start, lab.test_end),
                         (dt.date(2023, 1, 1), dt.date(2025, 1, 1), dt.date(2025, 10, 1), dt.date(2026, 12, 1)))
        self.assertLess(lab.test_end, dt.date(2026, 12, 2))
        self.assertEqual(lab.history_start, lab.train_start - dt.timedelta(days=lab.history_days))
        self.assertEqual((lab.children, lab.cull_after, lab.archive_bins), (4, 25, 4))
        self.assertEqual((lab.gate_min_sharpe, lab.gate_min_trades), (1.0, 30))
        self.assertEqual((lab.min_validation_sharpe, lab.min_validation_trades), (1.0, 10))
        self.assertNotIn('lab', s.extra)

    def test_windows_in_order(self):
        lab = config.LabSettings()
        w = lab.windows()
        self.assertEqual([x.kind for x in w], ['train', 'validation', 'test'])
        self.assertEqual(w[0].end, w[1].start)
        self.assertEqual(w[1].end, w[2].start)

    def test_room_families_for_more_rooms_cycle(self):
        lab = config.LabSettings(rooms=4, room_families=(('velez_gate',), ('carry',)))
        self.assertEqual([lab.families_of(i) for i in range(4)],
                         [('velez_gate',), ('carry',), ('velez_gate',), ('carry',)])

    def test_values(self):
        s = load('[lab]\nenabled = yes\nrooms = 2\nagents_per_room = 30\nseed = 7\n'
                 'room_families = velez_gate; velez_gate, trend\nsymbols = BTCUSDT, ETHUSDT\nsymbols_per_room = 1\n'
                 'train_start = 2026-04-01\nvalidation_start = 2026-08-01\ntest_start = 2026-10-01\n'
                 'test_end = 2026-12-01\nhistory_days = 31\nchildren = 3\ngeneration_seconds = 0\n'
                 'cull_after = 5\nnovelty_weight = 0.5\narchive_bins = 3\n')
        lab = s.lab
        self.assertTrue(lab.enabled)
        self.assertEqual((lab.rooms, lab.agents_per_room, lab.seed), (2, 30, 7))
        self.assertEqual(lab.room_families, (('velez_gate',), ('velez_gate', 'trend')))
        self.assertEqual((lab.symbols, lab.symbols_per_room), (('BTCUSDT', 'ETHUSDT'), 1))
        self.assertEqual(lab.history_start, dt.date(2026, 3, 1))
        self.assertEqual((lab.children, lab.generation_seconds, lab.cull_after), (3, 0.0, 5))
        self.assertEqual((lab.novelty_weight, lab.archive_bins), (0.5, 3))

    def test_rejects_bad_values(self):
        bad = ['rooms = 0', 'agents_per_room = 0', 'room_families = nonsense', 'room_families =',
               'train_start = 2026-01-01\nvalidation_start = 2025-01-01', 'test_end = 2025-05-01',
               'children = 0', 'archive_bins = 1', 'symbols = btc-usdt', 'cull_after = 0', 'novelty_weight = -1',
               'gate_min_trades = -1']
        for line in bad:
            with self.subTest(line=line), self.assertRaises(ValueError):
                load(f'[lab]\n{line}\n')


if __name__ == '__main__':
    unittest.main()
