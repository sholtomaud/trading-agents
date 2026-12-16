"""One entry point for the steppers: pick the engine from the candidate, resume from SQLite if saved."""
import os
import tempfile
import unittest

from tests import live_fixtures as F
from trading_agents import live
from trading_agents.live.state import LiveStore


class OpenStepper(unittest.TestCase):
    def test_engine_comes_from_the_candidate(self):
        with tempfile.TemporaryDirectory() as tmp, LiveStore(os.path.join(tmp, 'l.sqlite')) as store:
            for trial_id, engine in (('hourly_5x', 'velez_gate'), ('trend_1d', 'trend'), ('carry_btc_eth', 'carry')):
                s = live.open_stepper(store, trial_id, F.candidate(trial_id))
                self.assertEqual((s.engine, s.trial_id), (engine, trial_id))
                self.assertIsNone(s.to_run())

    def test_resumes_saved_state(self):
        cand = F.candidate('carry_btc_eth')
        days = live.carry_step.days_from_series(F.carry_series(), cand['coins'])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'l.sqlite')
            with LiveStore(path) as store:
                s = live.open_stepper(store, 'carry_btc_eth', cand)
                for d in days[:4]:
                    s.step(d)
                store.save(s)
            with LiveStore(path) as store:
                s = live.open_stepper(store, 'carry_btc_eth', cand)
                self.assertEqual(len(s.marks()), 4)

    def test_unknown_engine_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp, LiveStore(os.path.join(tmp, 'l.sqlite')) as store:
            with self.assertRaises(ValueError):
                live.open_stepper(store, 'x', {'engine': 'neat'})


if __name__ == '__main__':
    unittest.main()
