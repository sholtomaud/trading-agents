"""Work package 8: a SQLite job queue and an adaptive worker pool.

Jobs run in parallel up to the pool's size; pause and resume; a job whose worker dies is retried;
the pool's size follows cores, limits, headroom, quiet hours and the power source. The pool runs
deterministically here with a fake clock, a fake sampler and fake workers, and once for real in
spawned processes.
"""
import asyncio
import datetime as dt
import os
import tempfile
import time
import unittest

from trading_agents.config import ComputeSettings
from trading_agents.lab import jobs as J
from trading_agents.lab.resources import Load

T0 = dt.datetime(2026, 12, 17, 12, 0, 0)
ALLOWED = ('tests.', 'trading_agents.')


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += dt.timedelta(seconds=seconds)


def load(cpu=0.9, mem=0.9, cpus=4.0):
    return Load(source='linux', cpus=cpus, load1=0.1, cpu_headroom=cpu, mem_total=8 << 30,
                mem_available=int(mem * (8 << 30)), mem_headroom=mem, cpu_pressure=None, mem_pressure=None)


class Sampler:
    def __init__(self, reading=None):
        self.reading = reading or load()

    def sample(self):
        return self.reading


class FakeWorker:
    """Holds a job until the test decides its outcome."""

    def __init__(self):
        self.job = None
        self.outcome = None
        self.stopped = False
        self.history = []

    def submit(self, job):
        assert self.job is None and not self.stopped
        self.job = job
        self.history.append(job.id)

    def finish(self, result=None):
        self.outcome = ('done', result if result is not None else {'job': self.job.id})

    def die(self):
        self.outcome = ('died', 'exit code -9')

    def poll(self):
        out, self.outcome = self.outcome, None
        if out is not None:
            self.job = None
        return out

    def stop(self):
        self.stopped = True


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.q = J.JobQueue(os.path.join(self.tmp.name, 'lab.sqlite3'), clock=self.clock, max_attempts=3)
        self.addCleanup(self.q.close)

    def submit(self, room='r1', n=1, fn='tests.lab_job_fns:add', kwargs=None):
        return [self.q.submit(room, 'agent-1', 'evaluate', {'fn': fn, 'kwargs': kwargs if kwargs is not None else {'a': i, 'b': 1}})
                for i in range(n)]


class Queue(Base):
    def test_submit_claim_complete(self):
        jid = self.submit()[0]
        job = self.q.get(jid)
        self.assertEqual((job.state, job.attempts, job.room_id, job.agent_id, job.kind),
                         ('queued', 0, 'r1', 'agent-1', 'evaluate'))
        self.assertEqual(job.payload, {'fn': 'tests.lab_job_fns:add', 'kwargs': {'a': 0, 'b': 1}})
        self.assertEqual(job.created_at, T0)
        self.clock.advance(5)
        got = self.q.claim('r1')
        self.assertEqual((got.id, got.state, got.attempts, got.started_at), (jid, 'running', 1, self.clock.now))
        self.assertIsNone(self.q.claim('r1'))
        self.clock.advance(5)
        self.q.complete(jid, {'sum': 1})
        job = self.q.get(jid)
        self.assertEqual((job.state, job.result, job.finished_at), ('done', {'sum': 1}, self.clock.now))

    def test_claims_are_first_in_first_out_per_room(self):
        a = self.submit('r1', 2)
        b = self.submit('r2', 1)
        self.assertEqual(self.q.claim('r2').id, b[0])
        self.assertEqual(self.q.claim('r1').id, a[0])
        self.assertEqual(self.q.claim().id, a[1])

    def test_a_retried_job_fails_after_max_attempts(self):
        jid = self.submit()[0]
        for attempt in (1, 2):
            self.q.claim()
            self.assertEqual(self.q.fail(jid, 'worker died', retry=True), 'queued')
            self.assertEqual(self.q.get(jid).attempts, attempt)
        self.q.claim()
        self.assertEqual(self.q.fail(jid, 'worker died', retry=True), 'failed')
        job = self.q.get(jid)
        self.assertEqual((job.state, job.attempts, job.error), ('failed', 3, 'worker died'))

    def test_a_failure_without_retry_is_final(self):
        jid = self.submit()[0]
        self.q.claim()
        self.assertEqual(self.q.fail(jid, 'ValueError: x', retry=False), 'failed')

    def test_recover_requeues_jobs_a_dead_server_left_running(self):
        a, b = self.submit(n=2)
        self.q.claim()
        self.q.claim()
        with self.q._db:
            self.q._db.execute('UPDATE jobs SET attempts = 3 WHERE id = ?', (b,))
        self.assertEqual(self.q.recover(), 2)
        self.assertEqual((self.q.get(a).state, self.q.get(a).attempts), ('queued', 1))
        self.assertEqual(self.q.get(b).state, 'failed')

    def test_release_gives_the_attempt_back(self):
        jid = self.submit()[0]
        self.q.claim()
        self.q.release(jid)
        self.assertEqual((self.q.get(jid).state, self.q.get(jid).attempts), ('queued', 0))

    def test_counts_per_room(self):
        self.submit('r1', 3)
        self.submit('r2', 1)
        jid = self.q.claim('r1').id
        self.q.complete(jid, {})
        self.q.claim('r1')
        self.assertEqual(self.q.counts(), {
            'r1': {'queued': 1, 'running': 1, 'done': 1, 'failed': 0},
            'r2': {'queued': 1, 'running': 0, 'done': 0, 'failed': 0}})

    def test_payload_must_name_a_function(self):
        for payload in ({}, {'fn': 'no_colon'}, {'fn': 'a:b', 'kwargs': [1]}):
            with self.subTest(payload), self.assertRaises(ValueError):
                self.q.submit('r1', 'a', 'evaluate', payload)

    def test_jobs_persist(self):
        jid = self.submit()[0]
        q2 = J.JobQueue(self.q.path, clock=self.clock)
        self.addCleanup(q2.close)
        self.assertEqual(q2.get(jid).payload['fn'], 'tests.lab_job_fns:add')


class Pool(Base):
    def make(self, sampler=None, power='mains', **compute):
        self.workers = []

        def factory():
            w = FakeWorker()
            self.workers.append(w)
            return w

        self.sampler = sampler or Sampler()
        self.power = power
        settings = ComputeSettings(enabled=True, **compute)
        self.pool = J.AdaptivePool(self.q, settings, sampler=self.sampler, power=lambda: self.power,
                                   clock=self.clock, worker_factory=factory, allowed=ALLOWED, grow_after=30)
        return self.pool

    def live(self):
        return [w for w in self.workers if not w.stopped]

    def busy(self):
        return [w for w in self.live() if w.job is not None]

    def test_starts_with_one_worker_and_grows_while_there_is_headroom(self):
        pool = self.make()
        self.submit(n=10)
        pool.tick()
        self.assertEqual((pool.target, len(self.busy())), (1, 1))
        self.clock.advance(29)
        pool.tick()
        self.assertEqual(pool.target, 1)
        for want in (2, 3):
            self.clock.advance(30)
            pool.tick()
            self.assertEqual((pool.target, len(self.busy())), (want, want))
        self.clock.advance(30)
        pool.tick()
        self.assertEqual((pool.target, len(self.busy()), pool.hard_max), (3, 3, 3))  # 4 CPUs - 1

    def test_max_workers_overrides_the_core_count(self):
        pool = self.make(max_workers=6)
        self.submit(n=10)
        for _ in range(10):
            pool.tick()
            self.clock.advance(30)
        self.assertEqual((pool.hard_max, len(self.busy())), (6, 6))

    def test_container_cpu_limit_caps_the_pool(self):
        pool = self.make(sampler=Sampler(load(cpus=2.0)))
        self.submit(n=5)
        for _ in range(5):
            pool.tick()
            self.clock.advance(30)
        self.assertEqual((pool.hard_max, len(self.busy())), (1, 1))

    def test_no_growth_without_queued_work(self):
        pool = self.make()
        self.submit(n=1)
        for _ in range(4):
            pool.tick()
            self.clock.advance(30)
        self.assertEqual(pool.target, 1)

    def grown(self, n=3):
        pool = self.make()
        self.submit(n=20)
        for _ in range(n):
            pool.tick()
            self.clock.advance(30)
        self.assertEqual(len(self.busy()), n)
        return pool

    def test_sheds_a_worker_when_headroom_drops(self):
        pool = self.grown()
        self.sampler.reading = load(cpu=0.1)
        pool.tick()
        self.assertEqual(pool.target, 2)
        self.assertEqual(len(self.busy()), 3)       # nobody is killed: the extra worker drains
        draining = [w for w in self.busy() if w.job.id == max(x.job.id for x in self.busy())]
        for w in self.busy():
            w.finish()
        pool.tick()                                 # the load average lags: one shed per shed_every
        self.assertEqual(len(self.live()), 2)
        self.assertEqual(len(self.busy()), 2)
        self.assertTrue(draining[0].stopped)
        self.sampler.reading = load(mem=0.1)
        self.clock.advance(15)
        pool.tick()
        self.assertEqual(pool.target, 1)
        self.clock.advance(15)
        pool.tick()
        self.assertEqual(pool.target, 1)            # one worker keeps going under load ...
        self.sampler.reading = load(mem=0.05)
        pool.tick()                                 # critical memory does not wait
        self.assertEqual((pool.target, pool.limited_by), (0, 'memory'))  # ... unless memory is critical

    def test_regrows_only_after_headroom_holds(self):
        pool = self.grown()
        self.sampler.reading = load(cpu=0.1)
        pool.tick()
        self.sampler.reading = load()
        pool.tick()
        self.assertEqual(pool.target, 2)
        self.clock.advance(30)
        pool.tick()
        self.assertEqual(pool.target, 3)

    def test_pause_and_resume(self):
        pool = self.grown(2)
        pool.pause()
        pool.tick()
        self.assertEqual((pool.effective, pool.limited_by), (0, 'paused'))
        for w in self.busy():
            w.finish()
        pool.tick()
        self.assertEqual(self.busy(), [])
        self.assertEqual(self.q.counts()['r1']['running'], 0)
        pool.resume()
        pool.tick()
        self.assertEqual(len(self.busy()), 2)

    def test_quiet_hours_wrap_past_midnight(self):
        pool = self.make(quiet_hours=(dt.time(22, 0), dt.time(7, 0)), quiet_max_workers=1)
        self.submit(n=10)
        for _ in range(4):
            pool.tick()
            self.clock.advance(30)
        self.assertEqual(len(self.busy()), 3)
        self.clock.now = dt.datetime(2026, 12, 17, 23, 30)
        pool.tick()
        self.assertEqual((pool.effective, pool.limited_by), (1, 'quiet_hours'))
        self.clock.now = dt.datetime(2026, 12, 18, 6, 59)
        pool.tick()
        self.assertEqual(pool.effective, 1)
        self.clock.now = dt.datetime(2026, 12, 18, 7, 0)
        pool.tick()
        self.assertEqual((pool.effective, pool.limited_by), (3, None))

    def test_pause_on_battery(self):
        pool = self.make()
        self.submit(n=2)
        self.power = 'battery'
        pool.tick()
        self.assertEqual((pool.effective, pool.limited_by, self.busy()), (0, 'battery', []))
        self.power = 'unknown'   # in a container: treated as mains
        self.clock.advance(61)
        pool.tick()
        self.assertEqual(len(self.busy()), 1)

    def test_battery_is_ignored_when_not_configured(self):
        pool = self.make(pause_on_battery=False, power='battery')
        self.submit(n=1)
        pool.tick()
        self.assertEqual(len(self.busy()), 1)

    def test_rooms_get_slots_in_proportion_to_their_shares(self):
        pool = self.make(max_workers=4)
        pool.set_share('a', 3)
        pool.set_share('b', 1)
        self.submit('a', 10)
        self.submit('b', 10)
        for _ in range(5):
            pool.tick()
            self.clock.advance(30)
        rooms = sorted(w.job.room_id for w in self.busy())
        self.assertEqual(rooms, ['a', 'a', 'a', 'b'])

    def test_equal_shares_by_default(self):
        pool = self.make(max_workers=4)
        self.submit('a', 10)
        self.submit('b', 10)
        for _ in range(5):
            pool.tick()
            self.clock.advance(30)
        self.assertEqual(sorted(w.job.room_id for w in self.busy()), ['a', 'a', 'b', 'b'])

    def test_a_killed_job_is_retried_then_failed(self):
        pool = self.make(max_attempts=2)
        jid = self.submit()[0]
        pool.tick()
        self.busy()[0].die()
        pool.tick()
        self.assertEqual(self.q.get(jid).attempts, 2)
        self.assertEqual(self.q.get(jid).state, 'running')   # retried at once on a new worker
        self.busy()[0].die()
        pool.tick()
        job = self.q.get(jid)
        self.assertEqual((job.state, job.attempts, job.error), ('failed', 2, 'worker died: exit code -9'))

    def test_a_job_that_raises_fails_without_retry(self):
        pool = self.make()
        jid = self.submit()[0]
        pool.tick()
        w = self.busy()[0]
        w.outcome = ('error', 'ValueError: bad parameters')
        pool.tick()
        job = self.q.get(jid)
        self.assertEqual((job.state, job.attempts, job.error), ('failed', 1, 'ValueError: bad parameters'))

    def test_completed_results_land_in_the_queue(self):
        pool = self.make()
        jid = self.submit()[0]
        pool.tick()
        self.busy()[0].finish({'sum': 7})
        pool.tick()
        self.assertEqual((self.q.get(jid).state, self.q.get(jid).result), ('done', {'sum': 7}))
        self.assertEqual(self.live(), [])   # idle workers go when there is nothing queued

    def test_stats_for_the_ui(self):
        pool = self.make()
        pool.set_share('r2', 2)
        self.submit('r1', 2)
        self.submit('r2', 1)
        pool.tick()
        s = pool.stats()
        self.assertEqual((s['enabled'], s['paused'], s['target'], s['hard_max'], s['workers'], s['running']),
                         (True, False, 1, 3, 1, 1))
        self.assertEqual((s['queued'], s['done'], s['failed']), (2, 0, 0))
        rooms = {r['room_id']: r for r in s['rooms']}
        self.assertEqual(rooms['r2']['share'], 2.0)
        self.assertEqual(rooms['r2']['running'], 1)   # the larger share is served first
        self.assertEqual(rooms['r1']['queued'], 2)
        self.assertAlmostEqual(s['load']['cpu_headroom'], 0.9)
        self.assertEqual(s['power'], 'mains')
        self.assertEqual((s['min_cpu_headroom'], s['min_mem_headroom']), (0.25, 0.2))

    def test_shutdown_returns_running_jobs_to_the_queue(self):
        pool = self.make()
        jid = self.submit()[0]
        pool.tick()
        pool.shutdown()
        self.assertEqual((self.q.get(jid).state, self.q.get(jid).attempts), ('queued', 0))
        self.assertTrue(all(w.stopped for w in self.workers))


class Inline(Base):
    def pool(self):
        settings = ComputeSettings(enabled=True)
        return J.AdaptivePool(self.q, settings, sampler=Sampler(), power=lambda: 'mains', clock=self.clock,
                              worker_factory=lambda: J.InlineWorker(ALLOWED), allowed=ALLOWED)

    def test_inline_worker_runs_by_dotted_path(self):
        pool = self.pool()
        ok = self.submit(kwargs={'a': 2, 'b': 3})[0]
        bad = self.submit(fn='tests.lab_job_fns:boom', kwargs={})[0]
        odd = self.submit(fn='tests.lab_job_fns:not_json', kwargs={})[0]
        denied = self.submit(fn='os:getcwd', kwargs={})[0]
        for _ in range(8):
            pool.tick()
        self.assertEqual(self.q.get(ok).result, {'sum': 5})
        self.assertEqual(self.q.get(bad).error, 'ValueError: bad parameters')
        self.assertEqual(self.q.get(odd).state, 'failed')
        self.assertIn('not JSON', self.q.get(odd).error)
        self.assertEqual(self.q.get(denied).state, 'failed')
        self.assertIn('not allowed', self.q.get(denied).error)

    def test_run_loop_as_a_background_task(self):
        pool = self.pool()
        jid = self.submit()[0]

        async def main():
            task = asyncio.create_task(pool.run(interval=0.01))
            for _ in range(200):
                await asyncio.sleep(0.01)
                if self.q.get(jid).state == 'done':
                    break
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        asyncio.run(main())
        self.assertEqual(self.q.get(jid).state, 'done')


class RealProcesses(Base):
    """One end-to-end run with spawned worker processes."""

    def test_parallel_niced_and_retried_after_a_crash(self):
        settings = ComputeSettings(enabled=True, max_workers=2, max_attempts=2)
        pool = J.AdaptivePool(self.q, settings, sampler=Sampler(), power=lambda: 'mains', allowed=ALLOWED,
                              grow_after=0)
        self.addCleanup(pool.shutdown)
        marker = os.path.join(self.tmp.name, 'crashed')
        par = self.submit(n=2, fn='tests.lab_job_fns:pid_after', kwargs={'seconds': 1.5})
        crash = self.submit(fn='tests.lab_job_fns:crash_once', kwargs={'marker': marker})[0]
        deadline = time.monotonic() + 60
        overlap = False
        while time.monotonic() < deadline:
            pool.tick()
            overlap = overlap or self.q.counts()['r1']['running'] == 2
            if all(self.q.get(j).state in ('done', 'failed') for j in par + [crash]):
                break
            time.sleep(0.05)
        results = [self.q.get(j) for j in par]
        self.assertEqual([r.state for r in results], ['done', 'done'], [r.error for r in results])
        self.assertTrue(overlap, 'two jobs never ran at once')
        self.assertNotEqual(results[0].result['pid'], os.getpid())
        self.assertGreaterEqual(results[0].result['nice'], 10)
        c = self.q.get(crash)
        self.assertEqual((c.state, c.attempts, c.result['ok']), ('done', 2, True))


if __name__ == '__main__':
    unittest.main()
