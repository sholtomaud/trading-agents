"""Forward replay of a frozen lab strategy (lab/forward.py) on recorded archive data (fixtures/market)."""
import datetime as dt
import shutil
import tempfile
import unittest

from trading_agents.lab import forward, work

from tests.lab_fixtures import candidate


def data(root, end='2026-12-16'):
    return dict(root=root, market='fixtures', history_start='2026-03-01', end=end)


class Replay(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='ta-forward-')
        work.clear_cache()

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.root, True)

    def trend(self):
        return dict(symbol='BTCUSDT', genome=candidate('trend_1d')['genome'])

    def test_replays_from_the_cutoff_to_the_latest_complete_day_with_a_benchmark(self):
        out = forward.replay('trend', ['BTCUSDT'], self.trend(), '2026-12-02', '2026-12-16', data(self.root))
        self.assertNotIn('error', out)
        eq = out['equity']
        self.assertEqual(eq[0][0], '2026-12-02')
        self.assertEqual(eq[-1][0], '2026-12-15')
        self.assertEqual(eq[0][1], 10000.0)
        self.assertEqual(out['benchmark']['equity'][0][0], '2026-12-02')
        self.assertIsInstance(out['trades'], int)
        self.assertTrue(out['code_hash'])
        work.clear_cache()
        self.assertEqual(forward.replay('trend', ['BTCUSDT'], self.trend(), '2026-12-02', '2026-12-16',
                                        data(self.root)), out)   # deterministic

    def test_a_shorter_archive_gives_a_prefix(self):
        full = forward.replay('trend', ['BTCUSDT'], self.trend(), '2026-12-02', '2026-12-16', data(self.root))
        short = forward.replay('trend', ['BTCUSDT'], self.trend(), '2026-12-02', '2026-12-10', data(self.root, '2026-12-10'))
        self.assertEqual(short['equity'], full['equity'][:len(short['equity'])])
        self.assertEqual(short['equity'][-1][0], '2026-12-09')

    def test_no_forward_day_yet_is_reported_not_made_up(self):
        out = forward.replay('trend', ['BTCUSDT'], self.trend(), '2026-12-15', '2026-12-16', data(self.root))
        self.assertEqual(out.get('equity', []), [])
        self.assertIn('warming', out)

    def test_missing_data_is_reported(self):
        p = dict(symbol='SOLUSDT', genome=candidate('trend_1d')['genome'])
        out = forward.replay('trend', ['SOLUSDT'], p, '2026-12-02', '2026-12-16', data(self.root))
        self.assertEqual(out['missing'], ['spot 1d bars for SOLUSDT'])

    def test_velez_gate_starts_from_the_capital_the_day_before(self):
        c = candidate('hourly_5x')
        p = dict(symbol='BTCUSDT', cross='BTCUSDT', features=c['features'], lev=c['lev'], genome=c['genome'])
        out = forward.replay('velez_gate', ['BTCUSDT'], p, '2026-12-02', '2026-12-16', data(self.root))
        self.assertNotIn('error', out)
        self.assertEqual(out['equity'][0], ['2026-12-01', 10000.0])
        self.assertEqual(out['equity'][1][0], '2026-12-02')


if __name__ == '__main__':
    unittest.main()
