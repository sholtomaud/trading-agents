"""The fund and the CEO service call each other from request threads, so they must take their locks
in one order. A page that asks for /api/headline, /api/fund and /api/directives at once hung the
server when FundService.book() asked the CEO service for its policy while holding the fund's lock
and the CEO service asked for the book while holding its own (docs/ceo-plan.md, work package 20).
"""
import shutil
import tempfile
import threading
import time
import unittest

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.lab import work
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN


class LockOrder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-ceo-locks-')
        work.clear_cache()
        s = config.Settings(data_dir=self.dir, runs_dir=GOLDEN, ceo=config.CeoSettings(paths=200))
        self.ctx = create_app(s, RunDirSource(s.runs_dir)).state.ctx

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def test_the_book_never_asks_for_the_policy_while_holding_the_funds_lock(self):
        fund, ceo = self.ctx.fund, self.ctx.ceo
        held = []
        policy = ceo.policy

        def watched():
            held.append(fund._lock._is_owned())
            return policy()

        ceo.policy = watched
        fund.book()
        self.assertTrue(held, 'book() should consult the directives in force')
        self.assertFalse(any(held), 'book() asked for the policy while holding the fund lock')

    def test_headline_fund_and_directives_at_once_all_answer(self):
        fund, ceo = self.ctx.fund, self.ctx.ceo
        calls = [ceo.headline, fund.fund, ceo.directives, ceo.treasury] * 4
        start = threading.Barrier(len(calls))
        errors = []

        def run(fn):
            try:
                start.wait(5)
                fn()
            except Exception as e:  # noqa: BLE001 - reported below
                errors.append(repr(e))

        threads = [threading.Thread(target=run, args=(fn,), daemon=True) for fn in calls]
        for t in threads:
            t.start()
        deadline = time.monotonic() + 60
        for t in threads:
            t.join(max(0.0, deadline - time.monotonic()))
        self.assertFalse([t for t in threads if t.is_alive()], 'requests deadlocked')
        self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
