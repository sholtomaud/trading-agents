"""Rooms plan, work package 11: rooms share the pool even when it has a single worker."""
import tempfile
import unittest

from tests.test_lab_jobs import ALLOWED, Clock, Sampler
from trading_agents.config import ComputeSettings
from trading_agents.lab import jobs as J


class OneWorker(unittest.TestCase):
    def test_rooms_with_equal_shares_take_turns(self):
        with tempfile.TemporaryDirectory() as d:
            q = J.JobQueue(f'{d}/jobs.sqlite3')
            pool = J.AdaptivePool(q, ComputeSettings(enabled=True, max_workers=1), sampler=Sampler(),
                                  power=lambda: 'mains', clock=Clock(), worker_factory=lambda: J.InlineWorker(ALLOWED),
                                  allowed=ALLOWED)
            ids = {room: [q.submit(room, 'a', 'k', {'fn': 'tests.lab_job_fns:add', 'kwargs': {'a': 1, 'b': 2}})
                          for _ in range(6)] for room in ('room-1', 'room-2')}
            for _ in range(6):
                pool.tick()
            done = {room: sum(q.get(i).state == 'done' for i in js) for room, js in ids.items()}
            self.assertGreaterEqual(min(done.values()), 2, done)
            pool.shutdown()
            q.close()


if __name__ == '__main__':
    unittest.main()
