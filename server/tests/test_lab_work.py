"""Work package 11: the job function that evaluates an agent's candidates on real (fixture) data."""
import datetime as dt
import tempfile
import unittest

import numpy as np

from trading_agents.lab import methods, work

WINDOWS = [['train', '2026-04-01', '2026-08-01'], ['validation', '2026-08-01', '2026-10-01']]


class EvaluateOnFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = dict(root=cls.tmp.name, market='fixtures', history_start='2026-03-01', end='2026-12-01')
        m = methods.get('velez_gate', ('BTCUSDT',))
        cls.params = [m.sample(np.random.default_rng(s)) for s in (1, 2)]

    @classmethod
    def tearDownClass(cls):
        work.clear_cache()
        cls.tmp.cleanup()

    def test_train_and_validation_metrics_with_full_costs(self):
        out = work.evaluate(family='velez_gate', universe=['BTCUSDT'], candidates=self.params, windows=WINDOWS,
                            data=self.data)
        self.assertEqual(out['code_hash'], methods.get('velez_gate', ('BTCUSDT',)).code_hash())
        self.assertEqual(len(out['results']), 2)
        for r in out['results']:
            self.assertEqual(set(r['evals']), {'train', 'validation'})
            for kind, ev in r['evals'].items():
                m = ev['metrics']
                for key in ('sharpe', 'sharpe_daily', 'trades', 'total_return', 'buy_and_hold_return', 'fees'):
                    self.assertIn(key, m)
                self.assertEqual(len(ev['behaviour']), 4)
                self.assertNotIn('equity', ev)
            self.assertGreater(r['evals']['train']['metrics']['fees'], 0)   # costs are charged
        # Deterministic: the same candidates on the same data give the same numbers.
        again = work.evaluate(family='velez_gate', universe=['BTCUSDT'], candidates=self.params, windows=WINDOWS,
                              data=self.data)
        self.assertEqual(out, again)

    def test_test_window_returns_the_daily_equity(self):
        out = work.evaluate(family='velez_gate', universe=['BTCUSDT'], candidates=self.params[:1],
                            windows=[['test', '2026-10-01', '2026-12-01']], data=self.data, equity=True)
        ev = out['results'][0]['evals']['test']
        self.assertGreater(len(ev['equity']), 50)
        self.assertEqual(ev['equity'][0], 10000.0)

    def test_missing_data_is_reported_not_fabricated(self):
        m = methods.get('breakout', ('BTCUSDT',))
        p = m.sample(np.random.default_rng(0))
        out = work.evaluate(family='breakout', universe=['BTCUSDT'], candidates=[p], windows=WINDOWS, data=self.data)
        r = out['results'][0]
        self.assertNotIn('evals', r)
        self.assertEqual(r['missing'], ['perp 1h bars for BTCUSDT'])
        # ETH funding is not in the fixtures, so velez_gate on ETHUSDT cannot charge it.
        vg = methods.get('velez_gate', ('ETHUSDT',)).sample(np.random.default_rng(0))
        out = work.evaluate(family='velez_gate', universe=['ETHUSDT'], candidates=[vg], windows=WINDOWS, data=self.data)
        self.assertEqual(out['results'][0]['missing'], ['funding for ETHUSDT'])

    def test_an_evaluation_error_is_reported_per_candidate(self):
        m = methods.get('trend', ('BTCUSDT',))
        p = m.sample(np.random.default_rng(0))
        out = work.evaluate(family='trend', universe=['BTCUSDT'], candidates=[p], windows=WINDOWS, data=self.data)
        self.assertIn('history', out['results'][0]['error'])

    def test_malformed_params_are_an_error(self):
        out = work.evaluate(family='velez_gate', universe=['BTCUSDT'], candidates=[{'symbol': 'BTCUSDT'}],
                            windows=WINDOWS, data=self.data)
        self.assertIn('error', out['results'][0])


if __name__ == '__main__':
    unittest.main()
