"""Work package 2: each candidate is replayed by its vendored engine in a process of its own."""
import datetime as dt
import os
import unittest

import numpy as np

from trading_agents import engines as E
from trading_agents import market as M
from trading_agents import trials as T

from tests.helpers import D15, GOLDEN, TRIAL_IDS


def golden_bytes(tid):
    with open(os.path.join(GOLDEN, f'forward_{tid}.json'), 'rb') as f:
        return f.read()


class Replay(unittest.TestCase):
    def test_the_recorded_day_reproduces_the_golden_files_byte_for_byte(self):
        got = E.replay(M.FixtureMarket().load(D15))
        self.assertEqual(sorted(got), TRIAL_IDS)
        for tid in TRIAL_IDS:
            with self.subTest(tid):
                self.assertEqual(got[tid], golden_bytes(tid))

    def test_a_trial_without_two_complete_days_has_no_run(self):
        day = dt.date(2026, 12, 2)  # before carry's start, and the directional trials' first day
        got = E.replay(M.FixtureMarket(cutoff=day).load(day))
        self.assertEqual(got, {tid: None for tid in TRIAL_IDS})

    def test_only_the_given_candidates_are_replayed(self):
        files = {k: v for k, v in T.candidate_files().items() if k == 'carry_btc_eth'}
        got = E.replay(M.FixtureMarket().load(D15), files)
        self.assertEqual(got, {'carry_btc_eth': golden_bytes('carry_btc_eth')})

    def test_an_engine_that_fails_raises_engine_error(self):
        data = M.FixtureMarket().load(D15)
        data.arrays = {k: np.zeros((0, 7)) for k in data.arrays}
        files = {k: v for k, v in T.candidate_files().items() if k == 'trend_1d'}
        with self.assertRaises(E.EngineError) as cm:
            E.replay(data, files)
        self.assertIn('trend_1d', str(cm.exception))


if __name__ == '__main__':
    unittest.main()
