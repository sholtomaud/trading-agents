"""Work package 11: trainee agents, rooms, the diversity archive and the room manager."""
import datetime as dt
import os
import tempfile
import time
import tracemalloc
import unittest

import numpy as np

from tests.lab_stub import registered
from trading_agents import config
from trading_agents.lab import agents as A
from trading_agents.lab import archive as AR
from trading_agents.lab.rooms import Lab

T0 = dt.datetime(2026, 12, 16, 9, 0, tzinfo=dt.timezone.utc)


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += dt.timedelta(seconds=seconds)


def fixture_settings(d, **lab):
    kw = dict(enabled=True, rooms=1, agents_per_room=4, seed=3, room_families=(('velez_gate',),),
              symbols=('BTCUSDT',), symbols_per_room=1, train_start=dt.date(2026, 4, 1),
              validation_start=dt.date(2026, 8, 1), test_start=dt.date(2026, 10, 1), test_end=dt.date(2026, 12, 1),
              history_days=31, children=3, generation_seconds=0, cull_after=50)
    kw.update(lab)
    return config.Settings(data_dir=d, market='fixtures', lab=config.LabSettings(**kw))


class ArchiveCells(unittest.TestCase):
    def test_cells_and_novelty(self):
        self.assertEqual(AR.cell((0.0, 0.3, 0.5, 1.0), 4), '0-1-2-3')
        self.assertEqual(AR.cell((0.99, 0.0, 0.0, 0.0), 2), '1-0-0-0')
        self.assertEqual(AR.novelty((0.1, 0.1, 0.1, 0.1), {'0-0-0-0'}, 4), 0.0)
        self.assertEqual(AR.novelty((0.9, 0.1, 0.1, 0.1), {'0-0-0-0'}, 4), 1.0)
        self.assertEqual(AR.score(1.5, 1.0, 0.25), 1.75)
        self.assertEqual(AR.score(None, 1.0, 0.25), float('-inf'))


class AgentSearch(unittest.TestCase):
    def test_round_keeps_params_small_and_in_bounds(self):
        self.assertEqual(A.tidy({'a': 0.1234567891, 'g': [1.00000004, -8.0], 's': 'BTCUSDT', 'n': 3}),
                         {'a': 0.123457, 'g': [1.0, -8.0], 's': 'BTCUSDT', 'n': 3})

    def test_proposals_are_deterministic_per_seed_and_generation(self):
        from trading_agents.lab import methods
        m = methods.get('velez_gate', ('BTCUSDT',))
        a = A.Agent(id='r1-0001', room_id='room-1', family='velez_gate', seed=11)
        p1, p2 = A.propose(a, m, 3), A.propose(a, m, 3)
        self.assertEqual(p1, p2)
        self.assertEqual(len(p1), 3)
        for p in p1:
            m.check(p)
        a.parent, a.generation = p1[0], 1
        kids = A.propose(a, m, 3)
        self.assertEqual(len(kids), 3)
        self.assertNotEqual(kids, p1)
        for p in kids:
            m.check(p)


class RoomOnFixtures(unittest.TestCase):
    """One room of velez_gate agents on the recorded BTCUSDT market."""

    def run_lab(self, d, generations=3, **lab):
        clock = Clock()
        lab = Lab(fixture_settings(d, **lab), clock=clock)
        lab.setup()
        lab.run_inline(generations)
        return lab

    def test_generations_fill_the_ledger_archive_and_curves(self):
        with tempfile.TemporaryDirectory() as d:
            lab = self.run_lab(d)
            agents = lab.store.agents()
            self.assertEqual(len(agents), 4)
            for a in agents:
                self.assertGreaterEqual(a.generation, 3, a)
                self.assertIn(a.state, ('searching', 'evaluating', 'graduated', 'idle'))
                curve = lab.store.curve(a.id)
                self.assertEqual([c['generation'] for c in curve][:3], [1, 2, 3])
                # Every generation: 3 train trials and 1 validation trial, all in the ledger.
                self.assertEqual(lab.ledger.count(agent_id=a.id, kind='train'), 3 * a.generation)
                self.assertEqual(lab.ledger.count(agent_id=a.id, kind='validation'), a.generation)
                self.assertEqual(a.trials, lab.ledger.count(agent_id=a.id))
            ov = lab.overview()
            room = ov['rooms'][0]
            self.assertEqual(room['floor'], 'directional')
            self.assertEqual(room['agents'], 4)
            self.assertGreater(room['archive']['filled'], 0)
            self.assertEqual(room['archive']['cells'], 4 ** 4)
            self.assertEqual(room['trials'], lab.ledger.count(room_id='room-1'))
            lab.close()

    def test_deterministic_with_a_seed(self):
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            a, b = self.run_lab(d1, 2), self.run_lab(d2, 2)
            ta = [(t.agent_id, t.window.kind, t.params, t.metrics['sharpe']) for t in a.ledger.trials()]
            tb = [(t.agent_id, t.window.kind, t.params, t.metrics['sharpe']) for t in b.ledger.trials()]
            self.assertEqual(ta, tb)
            a.close()
            b.close()

    def test_missing_data_is_a_note_not_a_trial(self):
        with tempfile.TemporaryDirectory() as d:
            lab = self.run_lab(d, 1, room_families=(('breakout',),), agents_per_room=2)
            for a in lab.store.agents():
                self.assertEqual(a.generation, 0)
                self.assertEqual(a.state, 'idle')
                self.assertIn('missing data: perp 1h bars for BTCUSDT', a.note)
            self.assertEqual(lab.ledger.count(), 0)
            lab.close()


class RoomManagerStub(unittest.TestCase):
    def setUp(self):
        self.reg = registered()
        self.reg.__enter__()
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.reg.__exit__(None, None, None)
        self.tmp.cleanup()

    def settings(self, **lab):
        kw = dict(enabled=True, rooms=2, agents_per_room=5, seed=1, room_families=(('stub',), ('stub',)),
                  symbols=('BTCUSDT',), train_start=dt.date(2026, 4, 1), validation_start=dt.date(2026, 8, 1),
                  test_start=dt.date(2026, 10, 1), test_end=dt.date(2026, 12, 1), children=2, generation_seconds=0,
                  min_validation_sharpe=99.0)
        kw.update(lab)
        return config.Settings(data_dir=self.tmp.name, market='fixtures', lab=config.LabSettings(**kw))

    def test_stagnant_agents_are_retired_and_replaced(self):
        lab = Lab(self.settings(cull_after=1), clock=Clock())
        lab.setup()
        lab.run_inline(4)
        retired = lab.store.agents(state='retired')
        self.assertTrue(retired)
        self.assertTrue(all('no better validation' in a.retired_reason for a in retired))
        for room in ('room-1', 'room-2'):
            active = [a for a in lab.store.agents(room_id=room) if a.state not in ('retired', 'graduated')]
            self.assertEqual(len(active), 5)
        lab.close()

    def test_generation_seconds_spaces_an_agents_steps(self):
        clock = Clock()
        lab = Lab(self.settings(generation_seconds=60), clock=clock)
        lab.setup()
        lab.tick()
        jobs = lab.queue.counts()
        self.assertEqual(sum(c['queued'] for c in jobs.values()), 10)   # one step per agent
        lab.drain_inline()
        lab.tick()                                                     # harvest; next step not due yet
        self.assertEqual(sum(c['queued'] for c in lab.queue.counts().values()), 0)
        clock.advance(61)
        lab.tick()
        self.assertEqual(sum(c['queued'] for c in lab.queue.counts().values()), 10)
        lab.close()

    def test_rooms_get_pool_shares(self):
        class Pool:
            def __init__(self):
                self.shares = {}

            def set_share(self, room, w):
                self.shares[room] = w
        pool = Pool()
        lab = Lab(self.settings(), clock=Clock(), pool=pool)
        lab.setup()
        self.assertEqual(pool.shares, {'room-1': 1.0, 'room-2': 1.0})
        ov = lab.overview()
        self.assertEqual([r['compute_share'] for r in ov['rooms']], [0.5, 0.5])
        lab.close()

    def test_harvested_jobs_are_compacted(self):
        lab = Lab(self.settings(), clock=Clock())
        lab.setup()
        lab.run_inline(1)
        done = [lab.queue.get(i) for i in range(1, 11)]
        self.assertTrue(all(j.state == 'done' and j.result is None for j in done))
        lab.close()

    def test_scale_three_rooms_of_120(self):
        s = self.settings(rooms=3, agents_per_room=120, room_families=(('stub',),), children=4)
        tracemalloc.start()
        t0 = time.perf_counter()
        lab = Lab(s, clock=Clock())
        lab.setup()
        lab.run_inline(3)
        elapsed = time.perf_counter() - t0
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        agents = lab.store.agents()
        self.assertEqual(len(agents), 360)
        self.assertTrue(all(a.generation >= 3 for a in agents))
        self.assertEqual(lab.ledger.count(), 360 * 3 * 5)
        self.assertLess(elapsed, 120, f'{elapsed:.1f}s')
        self.assertLess(peak, 200 * 2 ** 20, f'{peak / 2 ** 20:.0f} MiB')
        import threading
        self.assertLessEqual(threading.active_count(), 2)    # no per-agent threads
        page = lab.agents_page(room='room-2', sort='validation', limit=50, offset=50)
        self.assertEqual((page['total'], len(page['agents'])), (120, 50))
        lab.close()


if __name__ == '__main__':
    unittest.main()
