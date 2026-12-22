"""Robust selection: validation folds and deflated-Sharpe promotion to the test window.

`[lab] validation_folds = N` splits the validation window into N consecutive folds; the selected
candidate of each generation is scored on every fold and its validation score is the folds'
`validation_aggregate` (min by default), so a candidate has to hold up in every part of the period,
not on its average. `[lab] min_validation_dsr` sends a candidate to the test window only when the
deflated Sharpe ratio of its validation equity, charged for every trial the room has run, reaches it.
Defaults (1 fold, no DSR bar) leave the lab as it was.
"""
import datetime as dt
import math
import os
import tempfile
import unittest

from tests.test_lab_rooms import Clock, fixture_settings
from trading_agents import config
from trading_agents.lab import rooms as R
from trading_agents.lab.rooms import Lab


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'c.ini')
        with open(path, 'w') as f:
            f.write(text)
        return config.load(path)


class Config(unittest.TestCase):
    def test_defaults_change_nothing(self):
        lab = config.LabSettings()
        self.assertEqual((lab.validation_folds, lab.validation_aggregate, lab.min_validation_dsr), (1, 'min', 0.0))
        self.assertEqual(lab.validation_windows(), [])

    def test_parse(self):
        s = load('[lab]\nvalidation_folds = 3\nvalidation_aggregate = median\nmin_validation_dsr = 0.9\n')
        self.assertEqual((s.lab.validation_folds, s.lab.validation_aggregate, s.lab.min_validation_dsr), (3, 'median', 0.9))

    def test_bad_values_are_refused(self):
        for text in ('validation_folds = 0', 'validation_aggregate = max', 'min_validation_dsr = 1.0',
                     'min_validation_dsr = -0.1'):
            with self.assertRaises(ValueError, msg=text):
                load(f'[lab]\n{text}\n')

    def test_folds_tile_the_validation_window(self):
        lab = config.LabSettings(validation_start=dt.date(2025, 1, 1), test_start=dt.date(2025, 10, 1), validation_folds=3)
        w = lab.validation_windows()
        self.assertEqual([x.kind for x in w], ['validation-1', 'validation-2', 'validation-3'])
        self.assertEqual(w[0].start, lab.validation_start)
        self.assertEqual(w[-1].end, lab.test_start)
        for a, b in zip(w, w[1:]):
            self.assertEqual(a.end, b.start)
            self.assertLess(a.start, a.end)
        lengths = [(x.end - x.start).days for x in w]
        self.assertLessEqual(max(lengths) - min(lengths), 1)

    def test_too_many_folds_for_the_window_is_refused(self):
        with self.assertRaises(ValueError):
            load('[lab]\nvalidation_start = 2025-01-01\ntest_start = 2025-01-20\nvalidation_folds = 4\n')


class Aggregate(unittest.TestCase):
    def test_no_folds_is_the_full_window(self):
        self.assertEqual(R.robust_score(1.2, [], 'min'), 1.2)

    def test_min_median_mean(self):
        self.assertEqual(R.robust_score(1.0, [2.0, -0.5, 1.0], 'min'), -0.5)
        self.assertEqual(R.robust_score(1.0, [2.0, -0.5, 1.0], 'median'), 1.0)
        self.assertAlmostEqual(R.robust_score(1.0, [2.0, -0.5, 1.0], 'mean'), 2.5 / 3)

    def test_an_unscored_fold_makes_no_score(self):
        self.assertIsNone(R.robust_score(1.0, [2.0, None], 'min'))
        self.assertIsNone(R.robust_score(1.0, [2.0, float('nan')], 'median'))
        self.assertIsNone(R.robust_score(None, [], 'min'))


class RoomWithFolds(unittest.TestCase):
    def run_lab(self, d, generations=2, **kw):
        lab = Lab(fixture_settings(d, **kw), clock=Clock())
        lab.setup()
        lab.run_inline(generations)
        return lab

    def test_validation_trials_carry_fold_scores_and_the_agent_keeps_the_worst(self):
        with tempfile.TemporaryDirectory() as d:
            lab = self.run_lab(d, validation_folds=2)
            vals = lab.ledger.trials(kind='validation')
            self.assertGreater(len(vals), 0)
            for t in vals:
                folds = t.extra['folds']
                self.assertEqual(len(folds), 2)
                self.assertEqual(t.extra['score'], R.robust_score(t.metrics.get('sharpe'), folds, 'min'))
            # Fold trials are not separate ledger rows: the ledger's trial count is unchanged by folds.
            self.assertEqual(lab.ledger.count(kind='validation-1'), 0)
            for a in lab.store.agents():
                if a.best_validation_trial is not None:
                    self.assertEqual(a.best_validation, lab.ledger.get(a.best_validation_trial).extra['score'])
            lab.close()

    def test_one_fold_scores_as_before(self):
        with tempfile.TemporaryDirectory() as d:
            lab = self.run_lab(d)
            for a in lab.store.agents():
                if a.best_validation_trial is not None:
                    self.assertEqual(a.best_validation, lab.ledger.get(a.best_validation_trial).metrics['sharpe'])
            lab.close()

    def test_dsr_is_recorded_and_bars_promotion(self):
        with tempfile.TemporaryDirectory() as d:
            lab = self.run_lab(d, min_validation_dsr=0.999999, min_validation_sharpe=-100.0, min_validation_trades=0)
            vals = lab.ledger.trials(kind='validation')
            self.assertGreater(len(vals), 0)
            for t in vals:
                self.assertTrue(0.0 <= t.extra['dsr'] <= 1.0)
                self.assertGreaterEqual(t.extra['n_trials'], 1)
            # With the bar at the very top nothing is sent to the test window.
            self.assertEqual(lab.ledger.count_tests(room_id='room-1'), 0)
            for a in lab.store.agents():
                self.assertNotEqual(a.state, 'evaluating')
                if a.best_validation_trial is not None and lab.ledger.get(a.best_validation_trial).extra['dsr'] < 0.999999:
                    self.assertFalse(lab._qualifies(a))
            lab.close()

    def test_the_same_room_without_the_bar_does_send_candidates_to_test(self):
        with tempfile.TemporaryDirectory() as d:
            lab = self.run_lab(d, min_validation_sharpe=-100.0, min_validation_trades=0)
            self.assertGreater(lab.ledger.count_tests(room_id='room-1') + sum(a.state == 'evaluating' for a in lab.store.agents()), 0)
            lab.close()

    def test_without_a_dsr_bar_nothing_extra_is_computed(self):
        with tempfile.TemporaryDirectory() as d:
            lab = self.run_lab(d, 1)
            for t in lab.ledger.trials(kind='validation'):
                self.assertNotIn('dsr', t.extra)
            lab.close()


if __name__ == '__main__':
    unittest.main()
