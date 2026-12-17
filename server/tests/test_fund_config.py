"""[fund], [strategies], [tuning] and [feed] ticker_symbols: the strategy pool's settings (docs/rooms-plan.md, Amendment 2)."""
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


class FundConfig(unittest.TestCase):
    def test_defaults(self):
        s = load('')
        f = s.fund
        self.assertEqual((f.directional_capital, f.market_neutral_capital), (10000.0, 10000.0))
        self.assertEqual((f.traders_per_floor, f.supervisor_every_days, f.min_trader_share), (5, 7, 0.05))
        self.assertEqual((f.min_days, f.trail_days, f.probations_to_retire), (14, 30, 3))
        self.assertEqual(f.db, '')
        self.assertEqual(s.fund_db, os.path.join(s.data_dir, 'fund.sqlite3'))
        self.assertEqual((f.min_validation_sharpe_lo, f.min_validation_sharpe_hi), (0.5, 2.0))
        self.assertEqual((f.gate_min_sharpe_lo, f.gate_min_sharpe_hi), (1.0, 2.0))
        self.assertEqual((f.tests_per_room_per_day, f.drought_days, f.tuning_step), (5, 14, 0.1))
        self.assertEqual(s.fund, config.FundSettings())
        self.assertEqual(s.ticker_symbols[:3], ('BTCUSDT', 'ETHUSDT', 'SOLUSDT'))
        self.assertEqual(len(s.ticker_symbols), 12)
        self.assertEqual(config.Settings().ticker_symbols, s.ticker_symbols)

    def test_values(self):
        s = load('[fund]\ndirectional_capital = 5000\ntraders_per_floor = 3\ndb = f.sqlite3\n'
                 '[strategies]\nmin_days = 7\n[tuning]\ngate_min_sharpe_lo = 0.8\n'
                 '[feed]\nticker_symbols = btcusdt, SOLUSDT\n')
        self.assertEqual((s.fund.directional_capital, s.fund.traders_per_floor, s.fund.min_days), (5000.0, 3, 7))
        self.assertEqual(s.fund.gate_min_sharpe_lo, 0.8)
        self.assertTrue(s.fund_db.endswith('f.sqlite3') and os.path.isabs(s.fund_db))
        self.assertEqual(s.ticker_symbols, ('BTCUSDT', 'SOLUSDT'))
        for name in ('fund', 'strategies', 'tuning'):
            self.assertNotIn(name, s.extra)

    def test_bad_values_are_refused(self):
        for text in ('[fund]\ndirectional_capital = 0\n', '[fund]\ntraders_per_floor = 0\n',
                     '[fund]\nmin_trader_share = 0.3\n', '[fund]\nsupervisor_every_days = 0\n',
                     '[strategies]\nmin_days = 1\n', '[strategies]\nprobations_to_retire = 0\n',
                     '[tuning]\ngate_min_sharpe_lo = 2.5\n', '[tuning]\nmin_validation_sharpe_hi = 0.1\n',
                     '[tuning]\nstep = 0\n', '[lab]\ngate_min_sharpe = 3\n',
                     '[feed]\nticker_symbols = BTC-USD\n'):
            with self.subTest(text), self.assertRaises(ValueError):
                load(text)

    def test_example_file_documents_every_key(self):
        with open(os.path.join(config.SERVER_DIR, 'config.example.ini'), encoding='utf-8') as f:
            text = f.read()
        for section in ('[fund]', '[strategies]', '[tuning]'):
            self.assertIn(section, text)
        for key in ('directional_capital', 'market_neutral_capital', 'traders_per_floor', 'supervisor_every_days',
                    'min_trader_share', 'min_days', 'trail_days', 'probations_to_retire', 'check_seconds',
                    'min_validation_sharpe_lo', 'min_validation_sharpe_hi', 'gate_min_sharpe_lo',
                    'gate_min_sharpe_hi', 'tests_per_room_per_day', 'drought_days', 'step', 'ticker_symbols'):
            self.assertRegex(text, rf'(?m)^{key} =')


if __name__ == '__main__':
    unittest.main()
