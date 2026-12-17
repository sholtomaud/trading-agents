"""A refresh that cannot produce marks says so in the activity feed instead of failing silently.

On a fresh Mac the store starts empty; if the first archive check finds nothing or the engines
crash, the Home page must not just sit at "waiting for the first full day" with no reason.
"""
import asyncio
import os
import tempfile
import unittest

from trading_agents import market as M
from trading_agents import store as S
from trading_agents.refresh import Refresher

from tests.helpers import NOW, Counter


class Ctx:
    next_refresh_at = None

    class hub:
        seq = 0

        @classmethod
        def next_seq(cls):
            cls.seq += 1
            return cls.seq


def run_passes(refresher, seconds=0.2):
    async def main():
        task = asyncio.create_task(refresher.run_forever(Ctx))
        await asyncio.sleep(seconds)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(main())


class EmptyStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = S.Store(os.path.join(self.tmp.name, 's.sqlite3'))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_no_published_day_at_all_is_data_late(self):
        class Nothing(M.FixtureMarket):
            def latest_day(self):
                return None

        r = Refresher(self.store, Nothing(), next_seq=Counter(0), clock=lambda: NOW).refresh()
        self.assertEqual([e.kind for e in r.events], ['data_late'])
        self.assertIn('no complete day', r.events[0].message)
        again = Refresher(self.store, Nothing(), next_seq=Counter(1), clock=lambda: NOW).refresh()
        self.assertEqual(again.events, [], 'reported once, not every hour')

    def test_an_unexpected_failure_is_an_error_event_once(self):
        class Crashing(M.FixtureMarket):
            loads = 0

            def load(self, day):
                Crashing.loads += 1
                raise RuntimeError('engine process died')

        results = []
        r = Refresher(self.store, Crashing(), clock=lambda: NOW, interval=0.01, on_result=results.append)
        run_passes(r)
        events = [e for res in results for e in res.events]
        self.assertEqual([e.kind for e in events], ['error'])
        self.assertIn('engine process died', events[0].message)
        self.assertEqual([e.kind for e in self.store.events()], ['error'])
        self.assertGreater(Crashing.loads, 1, 'the schedule keeps going after a failure')


if __name__ == '__main__':
    unittest.main()
