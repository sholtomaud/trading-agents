"""The bots tune the gate inside hard bounds (docs/rooms-plan.md, Amendment 2, rule 4)."""
import datetime as dt
import logging
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.lab.agents import Agent
from trading_agents.models import TuningState
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN
from tests.test_fund_api import FakeLab, graduate

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.timezone.utc)


def setUpModule():
    logging.getLogger('trading_agents.pool').setLevel(logging.CRITICAL)


def tearDownModule():
    logging.getLogger('trading_agents.pool').setLevel(logging.NOTSET)


def verdicts(n, at=NOW - dt.timedelta(hours=2)):
    return [dict(created_at=at.isoformat(), passed=False) for _ in range(n)]


class Tuning(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-tune-')

    def tearDown(self):
        shutil.rmtree(self.dir, True)

    def service(self, lab, **fund):
        s = config.Settings(data_dir=self.dir, runs_dir=GOLDEN, market='fixtures', fund=config.FundSettings(**fund))
        app = create_app(s, RunDirSource(GOLDEN))
        app.state.ctx.lab = lab
        svc = app.state.ctx.fund
        svc.clock = lambda: NOW
        return app, svc

    def test_room_manager_raises_the_validation_bar_over_budget_and_lowers_it_under(self):
        lab = FakeLab(results={'room-1': verdicts(8), 'room-2': verdicts(6)}, rooms=('room-1', 'room-2'))
        app, svc = self.service(lab)
        self.assertTrue(svc.tune_rooms(NOW))                   # 7 per room > 5
        self.assertAlmostEqual(lab.min_validation_sharpe, 1.1)
        lab.gate._r = {'room-1': verdicts(1), 'room-2': verdicts(9, at=NOW - dt.timedelta(days=2))}
        self.assertTrue(svc.tune_rooms(NOW))                   # 0.5 per room in the last day < 2.5
        self.assertAlmostEqual(lab.min_validation_sharpe, 1.0)
        lab.gate._r = {'room-1': verdicts(3), 'room-2': verdicts(3)}
        self.assertFalse(svc.tune_rooms(NOW))                  # within budget: no change
        t = TuningState.model_validate(TestClient(app).get('/api/lab/tuning').json())
        self.assertEqual([(h.name, h.old, h.new, h.by) for h in t.history],
                         [('min_validation_sharpe', 1.1, 1.0, 'room_manager'),
                          ('min_validation_sharpe', 1.0, 1.1, 'room_manager')])
        s = t.settings[0]
        self.assertEqual((s.set_by, s.value, s.lo, s.hi), ('room_manager', 1.0, 0.5, 2.0))
        self.assertIn('budget', s.reason)
        self.assertEqual((t.settings[2].name, t.settings[2].set_by), ('gate_min_trades', 'config'))

    def test_bounds_hold(self):
        lab = FakeLab(results={'room-1': []})
        app, svc = self.service(lab, min_validation_sharpe_lo=0.8)
        for _ in range(10):
            svc.tune_rooms(NOW)
        self.assertAlmostEqual(lab.min_validation_sharpe, 0.8)
        self.assertEqual(len(svc.tuning()['history']), 2)

    def test_tuned_values_survive_a_restart_and_reach_the_lab(self):
        lab = FakeLab(results={'room-1': verdicts(20)})
        _, svc = self.service(lab)
        svc.tune_rooms(NOW)
        lab2 = FakeLab()
        _, svc2 = self.service(lab2)
        svc2.sync()
        self.assertAlmostEqual(lab2.min_validation_sharpe, 1.1)
        self.assertEqual(svc2.current('min_validation_sharpe'), 1.1)

    def test_floor_supervisor_lowers_the_gate_in_a_drought_but_not_below_its_bound(self):
        lab = FakeLab()
        _, svc = self.service(lab, gate_min_sharpe_lo=0.8)
        self.assertFalse(svc.tune_gate(NOW))                   # starts the clock
        self.assertFalse(svc.tune_gate(NOW + dt.timedelta(days=13)))
        self.assertTrue(svc.tune_gate(NOW + dt.timedelta(days=14)))
        self.assertAlmostEqual(lab.gate.min_sharpe, 0.9)
        self.assertFalse(svc.tune_gate(NOW + dt.timedelta(days=20)))   # 14 days from the last change
        self.assertTrue(svc.tune_gate(NOW + dt.timedelta(days=28)))
        self.assertTrue(svc.tune_gate(NOW + dt.timedelta(days=60)) is False)
        self.assertAlmostEqual(lab.gate.min_sharpe, 0.8)

    def test_floor_supervisor_raises_the_gate_when_graduates_lose_forward(self):
        # A trend graduate replayed forward on the recorded market: with min_days 5 it is ranked, and
        # on this falling market its forward Sharpe is what it is; the rule reads the median of those.
        lab = FakeLab([graduate()])
        _, svc = self.service(lab, min_days=5)
        svc.sync()
        svc.replay_inline(svc.due())
        s = svc.strategy('trend-r1-0001')
        sharpe = s['forward']['sharpe']
        self.assertIsNotNone(sharpe)
        changed = svc.tune_gate(NOW)
        self.assertEqual(changed, sharpe < 0)
        if changed:
            self.assertAlmostEqual(lab.gate.min_sharpe, 1.1)

    def test_maybe_tune_runs_once_a_day_and_only_while_the_lab_trains(self):
        lab = FakeLab(results={'room-1': verdicts(20)})
        _, svc = self.service(lab)
        svc.maybe_tune(NOW)
        self.assertEqual(svc.tuning()['history'], [])          # no job pool: the lab is not training
        lab.pool = object()
        svc.maybe_tune(NOW)
        svc.maybe_tune(NOW + dt.timedelta(hours=1))
        self.assertEqual(len(svc.tuning()['history']), 1)
        svc.maybe_tune(NOW + dt.timedelta(days=1))
        self.assertEqual(len(svc.tuning()['history']), 2)


class LabUsesTunedValues(unittest.TestCase):
    def test_qualifying_and_the_overview_follow_the_tuned_validation_bar(self):
        from trading_agents.lab.rooms import Lab
        d = tempfile.mkdtemp(prefix='ta-tune-lab-')
        try:
            lab = Lab(config.Settings(data_dir=d), universe=lambda: ['BTCUSDT'])
            a = Agent(id='r1-0001', room_id='room-1', family='trend', seed=1, created_at='x', last_activity='x',
                      best_validation=1.5, best_validation_trial=3, best_validation_trades=20)
            self.assertTrue(lab._qualifies(a))
            lab.min_validation_sharpe = 1.6
            self.assertFalse(lab._qualifies(a))
            self.assertEqual(lab.overview()['gate']['min_validation_sharpe'], 1.6)
            lab.gate.min_sharpe = 1.3
            self.assertEqual(lab.overview()['gate']['min_sharpe'], 1.3)
            lab.close()
        finally:
            shutil.rmtree(d, True)


if __name__ == '__main__':
    unittest.main()
