"""Trial ledger: every evaluation is kept, counted, and the test window is touched once per candidate."""
import datetime as dt
import os
import tempfile
import unittest

import numpy as np

from trading_agents.lab.ledger import TestWindowUsed, TrialLedger
from trading_agents.lab.types import Trial, Window

TRAIN = Window('train', dt.date(2024, 1, 1), dt.date(2025, 1, 1))
VAL = Window('validation', dt.date(2025, 1, 1), dt.date(2025, 7, 1))
TEST = Window('test', dt.date(2025, 7, 1), dt.date(2026, 1, 1))
NOW = dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.timezone.utc)


def trial(sharpe=1.0, agent='a1', room='r1', family='trend', window=TRAIN, genome=(0.1, 0.2), code='abc'):
    return Trial(agent_id=agent, room_id=room, family=family, params={'genome': list(genome)},
                 symbols=('BTCUSDT',), window=window, metrics={'sharpe': sharpe, 'sharpe_daily': sharpe / 365 ** 0.5},
                 behaviour=(0.1, 0.5), code_hash=code, created_at=NOW)


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'trials.sqlite')
        self.L = TrialLedger(self.path)

    def tearDown(self):
        self.L.close()
        self.tmp.cleanup()

    def test_round_trip(self):
        t = trial()
        i = self.L.append(t)
        got = self.L.get(i)
        self.assertEqual(got.id, i)
        for f in ('agent_id', 'room_id', 'family', 'params', 'symbols', 'window', 'metrics', 'behaviour', 'code_hash', 'created_at'):
            self.assertEqual(getattr(got, f), getattr(t, f), f)

    def test_every_trial_is_kept_and_counted_pass_or_fail(self):
        for s in (-2.0, -0.1, 0.0, 0.5, 3.0):
            self.L.append(trial(s))
        self.L.append(trial(1.0, agent='a2'))
        self.L.append(trial(1.0, room='r2', family='carry'))
        self.assertEqual(self.L.count(), 7)
        self.assertEqual(self.L.count(room_id='r1'), 6)
        self.assertEqual(self.L.count(agent_id='a1', room_id='r1'), 5)
        self.assertEqual(self.L.count(family='carry'), 1)
        self.assertEqual([t.metrics['sharpe'] for t in self.L.trials(agent_id='a1', room_id='r1')], [-2.0, -0.1, 0.0, 0.5, 3.0])

    def test_persists_across_connections(self):
        self.L.append(trial())
        self.L.close()
        self.L = TrialLedger(self.path)
        self.assertEqual(self.L.count(), 1)

    def test_sharpe_variance_is_over_the_rooms_trials_in_daily_units(self):
        sh = [-1.0, 0.0, 0.5, 2.0]
        for s in sh:
            self.L.append(trial(s))
        self.L.append(trial(9.0, room='other'))
        want = float(np.var(np.array(sh) / 365 ** 0.5, ddof=1))
        self.assertAlmostEqual(self.L.sharpe_variance('r1'), want)
        self.assertAlmostEqual(self.L.sharpe_variance('r1', annualised=True), float(np.var(sh, ddof=1)))
        self.assertEqual(self.L.sharpe_variance('empty'), 0.0)

    def test_best_by_validation_uses_validation_trials_only(self):
        self.L.append(trial(5.0, window=TRAIN))
        a = self.L.append(trial(1.0, window=VAL, genome=(1, 1)))
        b = self.L.append(trial(2.0, window=VAL, genome=(2, 2)))
        best = self.L.best_by_validation(room_id='r1')
        self.assertEqual([t.id for t in best], [b])
        self.assertEqual([t.id for t in self.L.best_by_validation(room_id='r1', limit=5)], [b, a])

    def test_test_window_is_scored_once_per_candidate(self):
        v = self.L.append(trial(2.0, window=VAL))
        self.L.record_test(v, {'sharpe': -0.3, 'trades': 12})
        self.assertEqual(self.L.test_result(v)['metrics'], {'sharpe': -0.3, 'trades': 12})
        with self.assertRaises(TestWindowUsed):
            self.L.record_test(v, {'sharpe': 1.5})
        # the same candidate selected again (another validation trial with equal params) is still refused
        again = self.L.append(trial(2.0, window=VAL))
        with self.assertRaises(TestWindowUsed):
            self.L.record_test(again, {'sharpe': 1.5})
        self.assertEqual(self.L.test_result(v)['metrics']['sharpe'], -0.3)

    def test_a_different_candidate_gets_its_own_test(self):
        v1 = self.L.append(trial(2.0, window=VAL, genome=(1, 2)))
        v2 = self.L.append(trial(2.0, window=VAL, genome=(1, 3)))
        v3 = self.L.append(trial(2.0, window=VAL, genome=(1, 2), code='changed'))
        for v in (v1, v2, v3):
            self.L.record_test(v, {'sharpe': 0.1})
        self.assertEqual(self.L.count_tests(room_id='r1'), 3)

    def test_test_trials_cannot_be_appended_directly(self):
        with self.assertRaises(ValueError):
            self.L.append(trial(window=TEST))

    def test_unknown_trial_cannot_be_tested(self):
        with self.assertRaises(KeyError):
            self.L.record_test(999, {'sharpe': 1})


if __name__ == '__main__':
    unittest.main()
