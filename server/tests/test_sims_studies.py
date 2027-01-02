"""Studies (sims/studies.py): one training, thousands of funds, what each floor and agent made, and the API."""
import dataclasses
import os
import tempfile
import unittest

import numpy as np
from fastapi.testclient import TestClient

from tests import sim_fixtures
from tests.helpers import stub_app
from tests.test_sims_service import NOW, Idle
from tests.test_sims_training import history, settings
from trading_agents import config
from trading_agents.lab.jobs import InlineWorker
from trading_agents.sims import jobs, studies
from trading_agents.sims.service import Busy, SimService
from trading_agents.sims.studies import StudyPlan

PLAN = dict(funds=6, days=30, seed=1, agents_per_room=4, generations=3, training_seed=7)


class Plan(unittest.TestCase):
    def test_numbers_out_of_range_are_refused(self):
        for kw in (dict(funds=0), dict(funds=10 ** 6), dict(days=5), dict(randomness=3), dict(generations=0)):
            with self.subTest(kw), self.assertRaises(ValueError):
                StudyPlan(**kw)

    def test_a_curve_keeps_both_ends(self):
        for days in (30, 365, 1095):
            at = studies.chart_days(days)
            self.assertEqual((at[0], at[-1]), (0, days))
            self.assertLessEqual(len(at), studies.POINTS)


class Config(unittest.TestCase):
    def test_how_much_agents_train_is_a_setting(self):
        self.assertEqual((config.SimSettings().agents_per_room, config.SimSettings().generations), (120, 40))
        with tempfile.NamedTemporaryFile('w', suffix='.ini') as f:
            f.write('[sims]\ngenerations = 0\n')
            f.flush()
            with self.assertRaisesRegex(ValueError, r'\[sims\] generations'):
                config.load(f.name)


class Service(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'h.npz')
        history().save(self.path)
        self.addCleanup(setattr, jobs, 'prepare', jobs.prepare)
        jobs.prepare = lambda **kw: dict(path=self.path, symbols=list(history().symbols), first='2024-01-01', last='2024-09-16',
                                         days=260, recorded_for_tests=True)
        self.addCleanup(setattr, studies, 'CHUNK', studies.CHUNK)
        studies.CHUNK = 2
        s = settings()
        self.settings = dataclasses.replace(s, data_dir=tmp.name, costs=dataclasses.replace(s.costs, salary_monthly=608.75))
        self.sims = self.make()
        self.addCleanup(lambda: self.sims.close())

    def make(self):
        return SimService(lambda: self.settings, clock=lambda: NOW, sampler=Idle(), power=lambda: 'ac', worker_factory=InlineWorker)

    def until(self, sid, *states, steps=60):
        for _ in range(steps):
            s = self.sims.studies.study(sid)
            if s['state'] in states:
                return s
            self.sims.step()
        self.fail(f'{s["state"]}: {s["error"]}')

    def run_one(self, **kw):
        return self.until(self.sims.studies.start(**dict(PLAN, **kw))['id'], 'done')

    def test_a_study_trains_once_then_lives_through_every_fund(self):
        s = self.run_one()
        self.assertEqual((s['finished'], s['outcome']['runs'], s['training']['agents'], s['training']['share']), (6, 6, 8, 1.0))
        self.assertGreater(s['training']['tried'], 0)
        self.assertEqual(s['outcome']['trials'], s['training']['tried'])
        self.assertLess(s['history']['last'], s['history']['held_first'])

    def test_floors_spend_and_money_add_up(self):
        s = self.run_one()
        made = sum(f['average'] for f in s['floors'])
        for f in s['floors']:
            self.assertAlmostEqual(sum(a['average'] for a in f['agents']) + f['other'], f['average'], delta=0.05)
        rows = self.sims.studies.store.funds(s['id'])[1]
        final, costs = rows[:, studies.HEAD.index('final')].mean(), sum(x['average'] for x in s['spend'])
        self.assertAlmostEqual(20000 + made - costs, final, delta=0.5)
        self.assertEqual({x['label'] for x in s['spend']}, {'Your salary', 'Hosting'})

    def test_the_chart_has_a_band_and_the_three_funds_people_ask_for(self):
        s = self.run_one()
        self.assertEqual((s['band'][0], s['band'][-1][0]), ([0, 20000.0, 20000.0, 20000.0], 30))
        self.assertTrue(all(lo <= mid <= hi for _, lo, mid, hi in s['band']))
        self.assertEqual({x['pick']: x['n'] for x in s['lines']}, s['outcome']['picks'])

    def test_a_fund_can_be_replayed_and_is_the_one_that_was_counted(self):
        s = self.run_one()
        r = self.sims.studies.replay(s['id'], 4)
        row = self.sims.studies.store.funds(s['id'])[1][3]
        self.assertAlmostEqual(r['summary']['final'], row[studies.HEAD.index('final')], places=1)
        self.assertEqual((r['n'], len(r['nav'])), (4, 31))
        self.assertIsNone(self.sims.studies.replay(s['id'], 99))

    def test_the_next_study_uses_the_same_agents_until_new_ones_are_asked_for(self):
        a = self.run_one()
        calls = []
        keep = studies.train_group
        self.addCleanup(setattr, studies, 'train_group', keep)
        studies.train_group = lambda **kw: calls.append(kw) or keep(**kw)
        again = {k: v for k, v in PLAN.items() if k != 'training_seed'}
        b = self.until(self.sims.studies.start(**dict(again, seed=2))['id'], 'done')
        self.assertEqual((calls, b['training']), ([], a['training']))
        self.assertNotEqual(a['outcome'], b['outcome'])
        self.until(self.sims.studies.start(retrain=True, **dict(again, funds=1))['id'], 'done')
        self.assertEqual(len(calls), 2)
        self.assertNotEqual(calls[0]['seed'], PLAN['training_seed'])

    def test_agents_that_failed_trade_only_when_asked_and_are_marked(self):
        self.settings = dataclasses.replace(self.settings, lab=dataclasses.replace(self.settings.lab, gate_min_sharpe=50.0))
        agents = lambda s: [a for f in s['floors'] for a in f['agents'] if a['agent']]  # noqa: E731
        self.assertEqual(agents(self.run_one(funds=2)), [])
        let_in = agents(self.run_one(funds=2, everyone=True))
        self.assertTrue(let_in)
        self.assertEqual({a['passed'] for a in let_in}, {False})

    def test_every_agent_is_listed_the_ones_that_passed_first(self):
        s = self.run_one()
        xs = self.sims.studies.agents(s['id'])
        self.assertEqual(sum(x['outcome'] == 'passed' for x in xs), s['training']['passed'])
        self.assertGreater(s['training']['passed'], 0)
        self.assertEqual(xs[0]['outcome'], 'passed')
        self.assertEqual(len({x['id'] for x in xs}), len(xs))
        traded = {a['agent'] for f in s['floors'] for a in f['agents'] if a['agent']}
        self.assertEqual(traded, {x['id'] for x in xs if x['outcome'] == 'passed'})

    def test_one_at_a_time_with_the_other_simulations_too(self):
        sid = self.sims.studies.start(**PLAN)['id']
        for start in (self.sims.start, self.sims.studies.start):
            with self.assertRaises(Busy):
                start()
        self.assertEqual(self.sims.studies.stop(sid)['state'], 'stopped')
        self.sims.start(runs=1, days=30)

    def test_stopped_funds_stay_and_no_more_are_added(self):
        sid = self.sims.studies.start(**PLAN)['id']
        while self.sims.studies.study(sid)['finished'] < 2:
            self.sims.step()
        self.sims.studies.stop(sid)
        n = self.sims.studies.study(sid)['finished']
        self.assertEqual(studies.fund_chunk(self.sims.store.path, sid, 1, 6), {'state': 'stopped'})
        for _ in range(5):
            self.sims.step()
        s = self.sims.studies.study(sid)
        self.assertEqual((s['state'], s['finished']), ('stopped', n))

    def test_a_restart_goes_on_where_it_was(self):
        sid = self.sims.studies.start(**PLAN)['id']
        while self.sims.studies.study(sid)['finished'] < 2:
            self.sims.step()
        self.sims.close()
        self.sims = self.make()
        self.sims.queue.recover(2)
        self.assertEqual(self.until(sid, 'done')['finished'], 6)

    def test_one_broken_fund_does_not_stop_the_others(self):
        keep = studies.one_fund
        self.addCleanup(setattr, studies, 'one_fund', keep)

        def broken(study, h, n):
            if n == 3:
                raise ZeroDivisionError('a made-up failure')
            return keep(study, h, n)
        studies.one_fund = broken
        with self.assertLogs('trading_agents.sims.studies', 'ERROR'):
            self.assertEqual(self.run_one()['finished'], 5)

    def test_too_little_history_is_said_in_words(self):
        sim_fixtures.history(days=120).save(self.path)
        jobs._history.cache_clear()
        self.addCleanup(jobs._history.cache_clear)
        s = self.until(self.sims.studies.start(**PLAN)['id'], 'failed')
        self.assertIn('too few to train on', s['error'])

    def test_nothing_reaches_the_live_funds_files(self):
        self.run_one(funds=1)
        self.assertEqual({f.split('-')[0].split('.')[0] for f in os.listdir(self.settings.data_dir)}, {'h', 'sims'})

    def test_over_the_api(self):
        app = stub_app()
        app.state.ctx.sims = self.sims
        self.settings = dataclasses.replace(self.settings, sims=config.SimSettings(agents_per_room=4, generations=3))
        with TestClient(app) as c:
            self.assertEqual(c.post('/api/studies', json={'funds': 0}).status_code, 422)
            sid = c.post('/api/studies', json={'funds': 2, 'days': 30}).json()['id']
            self.assertEqual(c.post('/api/studies', json={'funds': 2}).status_code, 422)
            self.until(sid, 'done')
            self.assertEqual(c.get(f'/api/studies/{sid}').json()['finished'], 2)
            self.assertTrue(c.get(f'/api/studies/{sid}/agents').json())
            self.assertEqual(c.get(f'/api/studies/{sid}/funds/1').json()['n'], 1)
            self.assertEqual(c.get(f'/api/studies/{sid}/funds/9').status_code, 404)
            all_ = c.get('/api/studies').json()
            self.assertEqual((all_['enabled'], all_['busy'], len(all_['studies'])), (True, False, 1))
            self.assertIsNotNone(all_['trained_at'])
            self.assertEqual(c.post(f'/api/studies/{sid}/stop').json()['state'], 'done')
            self.assertEqual(c.post(f'/api/studies/{sid}/delete').json()['studies'], [])
            self.assertEqual(c.get(f'/api/studies/{sid}').status_code, 404)

    def test_a_server_without_simulations_says_so(self):
        with TestClient(stub_app()) as c:
            self.assertFalse(c.get('/api/studies').json()['enabled'])
            self.assertEqual(c.post('/api/studies', json={}).status_code, 503)


if __name__ == '__main__':
    unittest.main()
