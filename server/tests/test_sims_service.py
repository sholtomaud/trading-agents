"""Batches of simulations: the worker job, the service that keeps them moving, the spread, and the API."""
import dataclasses
import datetime as dt
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from tests.helpers import stub_app
from tests.sim_fixtures import history, plan
from trading_agents import config
from trading_agents.lab.jobs import InlineWorker
from trading_agents.lab.resources import Load
from trading_agents.sims import jobs, service
from trading_agents.sims.service import Busy, SimService, outcome
from trading_agents.sims.store import SimStore

NOW = dt.datetime(2026, 12, 16, 3, 0, tzinfo=dt.timezone.utc)


class Idle:
    def sample(self):
        return Load(source='linux', cpu_pressure=None, mem_pressure=None, cpus=4, load1=0.0, cpu_headroom=1.0, mem_total=16 * 10 ** 9,
                    mem_available=16 * 10 ** 9, mem_headroom=1.0)


def summary(final=19000.0, survived=True, top_up=0.0, trading=100.0, costs=1000.0, held=20000.0):
    return dict(start_capital=20000.0, final=final, survived=survived, closed_on=None if survived else '2026-03-01', days=40,
                lowest=final, highest=20000.0, trading=trading, costs=costs, top_up=top_up, held_bitcoin=held, trials=10,
                graduates=0, trades=0, best_strategy=None, seed=1, seconds=1.0)


class Outcome(unittest.TestCase):
    def test_nothing_is_said_before_a_run_has_finished(self):
        self.assertIsNone(outcome([], []))

    def test_the_best_never_stands_alone(self):
        runs = [summary(final=f) for f in (100.0, 300.0, 200.0)]
        o = outcome(runs, [4, 7, 9])
        self.assertEqual(o['picks'], dict(worst=4, typical=9, best=7))
        self.assertEqual((o['worst'], o['typical'], o['best'], o['runs'], o['trials']), (100.0, 200.0, 300.0, 3, 30))

    def test_a_closed_fund_ranks_below_one_that_lasted_with_less(self):
        o = outcome([summary(final=300.0, survived=False, top_up=500.0), summary(final=200.0)], [1, 2])
        self.assertEqual((o['picks']['best'], o['picks']['worst'], o['survived']), (2, 1, 1))

    def test_the_top_up_keeps_at_least_nine_in_ten_open(self):
        needs = [0.0] * 7 + [100.0, 400.0, 900.0]
        o = outcome([summary(survived=not x, top_up=x) for x in needs], list(range(10)))
        self.assertGreaterEqual(sum(x <= o['top_up'] for x in needs), 9)

    def test_counts_compare_with_costs_and_with_holding_bitcoin(self):
        o = outcome([summary(trading=2000.0), summary(trading=-5.0, held=100.0)], [1, 2])
        self.assertEqual((o['made_money'], o['covered_costs'], o['beat_bitcoin']), (1, 1, 1))


class Files(unittest.TestCase):
    def test_settings_survive_the_trip_to_a_worker(self):
        s = config.Settings(costs=config.CostSettings(hosting_monthly=9.0), lab=dataclasses.replace(config.LabSettings(), gate_min_trades=7))
        back = jobs.unpack(jobs.pack(s))
        self.assertEqual((back.costs, back.fund, back.ceo, back.lab.gate_min_trades, back.lab.room_families),
                         (s.costs, s.fund, s.ceo, 7, s.lab.room_families))

    def test_a_curve_keeps_both_ends(self):
        c = jobs.curve([float(i) for i in range(366)])
        self.assertLessEqual(len(c), jobs.CURVE_POINTS)
        self.assertEqual((c[0], c[-1]), ([0, 0.0], [365, 365.0]))

    def test_the_test_recording_is_labelled_as_such(self):
        with tempfile.TemporaryDirectory() as d:
            h = jobs.prepare(d, 'fixtures', ['BTCUSDT'], '2022-01-01', '2026-12-01', 10 ** 9)
            self.assertTrue(h['recorded_for_tests'])
            self.assertEqual(h['symbols'], ['BTCUSDT', 'ETHUSDT'])
            self.assertGreater(h['days'], 200)


class Service(unittest.TestCase):
    """The whole path with inline workers and a small made-up history."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'h.npz')
        history().save(self.path)
        self.addCleanup(setattr, jobs, 'prepare', jobs.prepare)
        jobs.prepare = lambda **kw: dict(path=self.path, symbols=['BTCUSDT', 'ETHUSDT', 'SOLUSDT'], first='2024-01-01',
                                         last='2024-09-16', days=260, recorded_for_tests=True)
        self.addCleanup(setattr, service, 'SimPlan', service.SimPlan)
        service.SimPlan = lambda **kw: plan(**{k: v for k, v in kw.items() if k in ('runs', 'days', 'seed', 'randomness')})
        self.settings = config.Settings(data_dir=tmp.name, costs=config.CostSettings(hosting_monthly=25.0))
        self.sims = self.make()
        self.addCleanup(lambda: self.sims.close())

    def make(self):
        return SimService(lambda: self.settings, clock=lambda: NOW, sampler=Idle(), power=lambda: 'ac', worker_factory=InlineWorker)

    def finish(self, batch, steps=20):
        for _ in range(steps):
            self.sims.step()
            if self.sims.batch(batch)['state'] not in ('preparing', 'running'):
                return
        self.fail(self.sims.batch(batch)['state'])

    def test_a_batch_runs_to_the_end_and_each_run_can_be_replayed(self):
        b = self.sims.start(runs=2, days=30, seed=1)
        self.assertEqual((b['state'], b['costs']['monthly'], b['outcome']), ('preparing', 25.0, None))
        self.finish(b['id'])
        b = self.sims.batch(b['id'])
        self.assertEqual((b['state'], b['finished'], b['outcome']['runs']), ('done', 2, 2))
        self.assertEqual([r['day'] for r in b['runs']], [30, 30])
        self.assertNotEqual(b['runs'][0]['curve'], b['runs'][1]['curve'])
        r = self.sims.replay(b['id'], 2)
        self.assertEqual((r['nav'][-1], len(r['nav'])), (b['runs'][1]['summary']['final'], 31))
        self.assertIsNone(self.sims.replay(b['id'], 3))

    def test_nothing_reaches_the_live_funds_files(self):
        b = self.sims.start(runs=1, days=30, seed=1)
        self.finish(b['id'])
        self.assertEqual({f.split('-')[0].split('.')[0] for f in os.listdir(self.settings.data_dir)}, {'h', 'sims'})

    def test_one_batch_at_a_time_and_a_stopped_one_makes_room(self):
        b = self.sims.start(runs=3, days=30, seed=1)
        with self.assertRaises(Busy):
            self.sims.start(runs=1)
        self.sims.step()
        self.sims.step()
        self.assertEqual(self.sims.stop(b['id'])['state'], 'stopped')
        self.assertTrue(all(r['state'] in ('done', 'stopped') for r in self.sims.batch(b['id'])['runs']))
        self.sims.start(runs=1, days=30, seed=1)

    def test_a_stopped_run_ends_at_its_next_report(self):
        b = self.sims.start(runs=1, days=30, seed=1)
        self.sims.store.update_batch(b['id'], history=jobs.prepare())
        self.sims.stop(b['id'])
        self.assertEqual(jobs.run(self.sims.store.path, b['id'], 1), {'state': 'stopped'})
        self.assertIsNone(self.sims.batch(b['id'])['runs'][0]['summary'])

    def test_a_missing_price_history_is_said_in_words(self):
        def nothing(**kw):
            raise ValueError('no BTCUSDT spot prices')
        jobs.prepare = nothing
        b = self.sims.start(runs=1, days=30)
        self.finish(b['id'])
        b = self.sims.batch(b['id'])
        self.assertEqual(b['state'], 'failed')
        self.assertIn('no BTCUSDT spot prices', b['error'])

    def test_a_restart_picks_the_batch_up_again(self):
        b = self.sims.start(runs=2, days=30, seed=1)
        self.sims.close()
        self.sims = self.make()
        self.sims.queue.recover(2)
        self.finish(b['id'])
        self.assertEqual(self.sims.batch(b['id'])['finished'], 2)

    def test_a_deleted_batch_is_gone(self):
        b = self.sims.start(runs=1, days=30, seed=1)
        self.assertTrue(self.sims.delete(b['id']))
        self.assertFalse(self.sims.delete(b['id']))
        self.assertIsNone(self.sims.batch(b['id']))

    def test_over_the_api(self):
        app = stub_app()
        app.state.ctx.sims = self.sims
        with TestClient(app) as c:
            self.assertEqual(c.post('/api/sims', json={'runs': 0}).status_code, 422)
            b = c.post('/api/sims', json={'runs': 1, 'days': 30}).json()
            self.assertEqual(c.post('/api/sims', json={'runs': 1}).status_code, 422)
            self.finish(b['id'])
            all_ = c.get('/api/sims').json()
            self.assertEqual((all_['enabled'], all_['busy'], all_['start_capital'], len(all_['batches'])), (True, False, 20000.0, 1))
            self.assertEqual(c.get(f'/api/sims/{b["id"]}').json()['runs'][0]['state'], 'done')
            r = c.get(f'/api/sims/{b["id"]}/runs/1').json()
            self.assertEqual((r['days'], r['outcome']['runs'], r['costs_monthly']['monthly']), (30, 1, 25.0))
            self.assertEqual(c.get(f'/api/sims/{b["id"]}/runs/9').status_code, 404)
            self.assertEqual(c.post(f'/api/sims/{b["id"]}/delete').json()['batches'], [])
            self.assertEqual(c.get(f'/api/sims/{b["id"]}').status_code, 404)

    def test_a_server_without_simulations_says_so(self):
        with TestClient(stub_app()) as c:
            self.assertFalse(c.get('/api/sims').json()['enabled'])
            self.assertEqual(c.post('/api/sims', json={}).status_code, 503)


class Config(unittest.TestCase):
    def load(self, text):
        with tempfile.NamedTemporaryFile('w', suffix='.ini') as f:
            f.write(text)
            f.flush()
            return config.load(f.name)

    def test_defaults_and_the_file_beside_the_others(self):
        s = config.load('/nonexistent')
        self.assertTrue(s.sims.enabled)
        self.assertEqual(s.sims_db, os.path.join(s.data_dir, 'sims.sqlite3'))
        self.assertEqual(len(s.sims.symbols), 9)

    def test_bad_values_are_refused(self):
        for text in ('max_workers = -1', 'history_start = soon', 'history_end = 2022-02-01', 'symbols = BTCUSDT', 'symbols = BTCUSDT, ETHUSDT, a/b'):
            with self.subTest(text), self.assertRaisesRegex(ValueError, r'\[sims\]'):
                self.load(f'[sims]\n{text}\n')


if __name__ == '__main__':
    unittest.main()
