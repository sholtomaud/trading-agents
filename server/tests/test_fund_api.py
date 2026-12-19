"""GET /api/fund, /api/floors, /api/strategies, /api/traders and /api/lab/tuning (docs/rooms-plan.md, Amendment 2).

Seeds are the three paper trials, their forward equity taken from the trials (fixtures/golden). Lab
strategies are gate graduates replayed forward on recorded archive data (fixtures/market).
"""
import datetime as dt
import logging
import os
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.lab import work
from trading_agents.models import FloorDetail, FloorSummary, Fund, Leaderboard, Strategy, Trader, TuningState
from trading_agents.pool import FundService
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN, ROOT
from tests.lab_fixtures import candidate

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.timezone.utc)


def setUpModule():
    logging.getLogger('trading_agents.pool').setLevel(logging.CRITICAL)  # the fake graduate's code hash differs


def tearDownModule():
    logging.getLogger('trading_agents.pool').setLevel(logging.NOTSET)


def graduate(agent='r1-0001', family='trend', cutoff='2026-12-02', created='2026-12-10T08:00:00+00:00', **kw):
    g = dict(id=1, agent_id=agent, room_id='room-1', floor='directional', family=family,
             params=dict(symbol='BTCUSDT', genome=candidate('trend_1d')['genome']), symbols=['BTCUSDT'],
             code_hash='abc', data_cutoff=cutoff,
             windows={'train': {'start': '2026-04-01', 'end': '2026-08-01'},
                      'validation': {'start': '2026-08-01', 'end': '2026-10-01'},
                      'test': {'start': '2026-10-01', 'end': cutoff}},
             validation={'sharpe': 1.5, 'trades': 12}, test={'sharpe': 1.2, 'total_return': 0.05, 'trades': 31},
             deflated_sharpe=0.4, n_trials=480, trial_id=7, created_at=created)
    g.update(kw)
    return g


class FakeGate:
    def __init__(self, graduates=(), results=None):
        self._g, self._r, self.min_sharpe = list(graduates), results or {}, 1.0

    def graduates(self):
        return list(self._g)

    def results(self, agent_id=None, room_id=None):
        return list(self._r.get(room_id, []))


class FakeLab:
    def __init__(self, graduates=(), results=None, rooms=('room-1',)):
        self.gate = FakeGate(graduates, results)
        self.pool = None
        self.min_validation_sharpe = 1.0
        self._rooms = [{'id': r} for r in rooms]

    def rooms(self):
        return self._rooms

    def overview(self):
        states = dict(idle=2, searching=3, evaluating=1, graduated=len(self.gate.graduates()), struck=0, retired=0)
        return dict(rooms=[dict(id=r['id'], agents=6, states=states, trials=120) for r in self._rooms])


class Base(unittest.TestCase):
    runs = GOLDEN

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-fund-')
        work.clear_cache()

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def app(self, lab=None, **kw):
        s = config.Settings(data_dir=self.dir, runs_dir=self.runs, **kw)
        app = create_app(s, RunDirSource(s.runs_dir))
        app.state.ctx.lab = lab
        app.state.ctx.fund.clock = lambda: NOW
        return app

    def get(self, app, path, status=200):
        r = TestClient(app).get(path)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()


class Seeds(Base):
    def test_fund_with_the_lab_off_serves_the_three_seeds(self):
        app = self.app()
        fund = Fund.model_validate(self.get(app, '/api/fund'))
        self.assertFalse(fund.lab.enabled)
        self.assertEqual(fund.capital, 20000.0)
        self.assertEqual(fund.as_of, dt.date(2026, 12, 15))
        self.assertEqual({c.floor for c in fund.curves}, {'directional', 'market_neutral'})
        lb = Leaderboard.model_validate(self.get(app, '/api/strategies'))
        got = {s.id: (s.floor, s.source, s.family, s.forward.days, s.status, s.rank) for s in lb.strategies}
        self.assertEqual(got, {'hourly_5x': ('directional', 'seed', 'velez_gate', 13, 'warming_up', None),
                               'trend_1d': ('directional', 'seed', 'trend', 13, 'warming_up', None),
                               'carry_btc_eth': ('market_neutral', 'seed', 'carry', 9, 'warming_up', None)})
        self.assertEqual(lb.min_days, 14)
        s = Strategy.model_validate(self.get(app, '/api/strategies/hourly_5x'))
        self.assertEqual(s.trial_id, 'hourly_5x')
        self.assertEqual(s.discovered_by, 'velez-agent')
        trial = self.get(app, '/api/trials/hourly_5x')
        self.assertEqual([[d.isoformat(), v] for d, v in s.equity], trial['equity'])
        self.assertEqual(s.benchmark.model_dump(mode='json'), trial['benchmark'])
        self.assertAlmostEqual(s.forward.return_pct, (trial['equity'][-1][1] / 10000 - 1) * 100)
        self.assertEqual((s.backtest.sharpe, s.backtest.n_trials, s.backtest.trades), (1.14, 12000, 20))
        self.assertEqual(s.backtest.window_start, dt.date(2025, 6, 20))
        self.assertEqual(s.symbols, ['BTCUSDT'])
        carry = Strategy.model_validate(self.get(app, '/api/strategies/carry_btc_eth'))
        self.assertEqual(carry.symbols, ['BTCUSDT', 'ETHUSDT'])
        self.assertEqual(Leaderboard.model_validate(self.get(app, '/api/strategies?floor=market_neutral')).strategies[0].id,
                         'carry_btc_eth')
        self.get(app, '/api/strategies/nope', 404)

    def test_traders_hold_cash_until_something_is_ranked(self):
        app = self.app()
        floors = [FloorSummary.model_validate(f) for f in self.get(app, '/api/floors')]
        self.assertEqual([f.id for f in floors], ['directional', 'market_neutral'])
        d = FloorDetail.model_validate(self.get(app, '/api/floors/directional'))
        self.assertEqual(len(d.traders_list), 5)
        self.assertEqual(d.equity_now, 10000.0)
        self.assertEqual(d.name, 'Directional')
        t = Trader.model_validate(self.get(app, f'/api/traders/{d.traders_list[0].id}'))
        self.assertEqual(t.holdings, [])
        self.assertIn('cash', t.rebalances[0].reason)
        self.get(app, '/api/floors/nowhere', 404)
        self.get(app, '/api/traders/nobody', 404)

    def test_shorter_min_days_ranks_the_seeds(self):
        app = self.app(fund=config.FundSettings(min_days=5))
        lb = Leaderboard.model_validate(self.get(app, '/api/strategies?floor=directional'))
        self.assertEqual(sorted(s.rank for s in lb.strategies), [1, 2])
        held = Trader.model_validate(self.get(app, '/api/traders/directional-top1')).holdings
        self.assertEqual(len(held), 1)

    def test_tuning_with_the_lab_off_reports_the_config(self):
        app = self.app()
        t = TuningState.model_validate(self.get(app, '/api/lab/tuning'))
        self.assertEqual([s.name for s in t.settings], ['min_validation_sharpe', 'gate_min_sharpe', 'gate_min_trades'])
        self.assertTrue(all(s.set_by == 'config' for s in t.settings))
        self.assertEqual(t.settings[2].value, 30)
        self.assertEqual(t.history, [])

    def test_nothing_is_written_until_the_pool_is_used(self):
        self.app()
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'fund.sqlite3')))


class Empty(Base):
    runs = os.path.join(ROOT, 'client', 'e2e', 'empty-runs')

    def test_no_run_files_yet(self):
        app = self.app()
        fund = Fund.model_validate(self.get(app, '/api/fund'))
        self.assertIsNone(fund.as_of)
        self.assertEqual(fund.curves, [])
        self.assertEqual([f.rank for f in fund.floors], [None, None])
        lb = Leaderboard.model_validate(self.get(app, '/api/strategies'))
        self.assertTrue(all(s.forward.days == 0 and s.status == 'warming_up' for s in lb.strategies))


class Graduates(Base):
    def test_a_graduate_joins_its_floor_and_is_replayed_forward(self):
        lab = FakeLab([graduate()])
        app = self.app(lab=lab, market='fixtures')
        svc = app.state.ctx.fund
        svc.sync()
        self.assertEqual(svc.due(), ['trend-r1-0001'])
        svc.replay_inline(svc.due())
        self.assertEqual(svc.due(), [])
        s = Strategy.model_validate(self.get(app, '/api/strategies/trend-r1-0001'))
        self.assertEqual((s.source, s.floor, s.family, s.discovered_by), ('lab', 'directional', 'trend', 'r1-0001'))
        self.assertEqual(s.forward_start, dt.date(2026, 12, 2))
        self.assertEqual(s.frozen_on, dt.date(2026, 12, 10))
        self.assertEqual((s.equity[0][0], s.equity[-1][0]), (dt.date(2026, 12, 2), dt.date(2026, 12, 15)))
        self.assertEqual(s.forward.days, 13)
        self.assertIsNotNone(s.benchmark)
        self.assertEqual((s.backtest.sharpe, s.backtest.return_pct, s.backtest.n_trials, s.backtest.deflated_sharpe),
                         (1.2, 5.0, 480, 0.4))
        self.assertEqual(s.code_hash, 'abc')
        self.assertIsNone(s.trial_id)
        fund = Fund.model_validate(self.get(app, '/api/fund'))
        self.assertEqual(fund.lab.discovered_7d, 1)
        self.assertTrue(fund.lab.enabled)
        self.assertEqual(fund.lab.agents, 6)
        # The forward curve is stored: a new server shows it without replaying.
        work.clear_cache()
        again = self.app(lab=lab, market='fixtures')
        again.state.ctx.fund.sync()
        self.assertEqual(again.state.ctx.fund.due(), [])
        self.assertEqual(Strategy.model_validate(self.get(again, '/api/strategies/trend-r1-0001')).equity, s.equity)

    def test_a_graduate_without_a_forward_day_is_warming_up(self):
        lab = FakeLab([graduate(cutoff='2026-12-15')])
        app = self.app(lab=lab, market='fixtures')
        svc = app.state.ctx.fund
        svc.sync()
        svc.replay_inline(svc.due())
        s = Strategy.model_validate(self.get(app, '/api/strategies/trend-r1-0001'))
        self.assertEqual((s.forward.days, s.status, s.equity), (0, 'warming_up', []))

    def test_latest_complete_day(self):
        app = self.app(market='fixtures')
        self.assertEqual(app.state.ctx.fund.forward_end(), dt.date(2026, 12, 16))
        app = self.app(market='fixtures', market_cutoff=dt.date(2026, 12, 10))
        self.assertEqual(app.state.ctx.fund.forward_end(), dt.date(2026, 12, 11))
        app = self.app()
        self.assertEqual(app.state.ctx.fund.forward_end(), NOW.date())


class Background(Base):
    def test_run_replays_in_a_thread_without_blocking_the_loop(self):
        import asyncio
        lab = FakeLab([graduate()])
        app = self.app(lab=lab, market='fixtures')
        svc = app.state.ctx.fund

        async def go():
            task = asyncio.create_task(svc.run(app.state.ctx))
            ticks = 0
            while svc.due() != [] or not svc.store_strategies():
                await asyncio.sleep(0.01)
                ticks += 1
                if ticks > 3000:
                    break
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            return ticks

        self.assertGreater(asyncio.run(go()), 1)   # the loop kept turning while the replay ran
        self.assertEqual(Strategy.model_validate(self.get(app, '/api/strategies/trend-r1-0001')).forward.days, 13)


class OnTheJobPool(Base):
    def test_with_a_job_pool_the_replay_runs_as_a_job(self):
        import asyncio
        import types
        from trading_agents.lab.jobs import DEFAULT_ALLOWED, JobQueue, execute
        lab = FakeLab([graduate()])
        app = self.app(lab=lab, market='fixtures')
        queue = JobQueue(os.path.join(self.dir, 'jobs.sqlite3'))
        app.state.ctx.pool = types.SimpleNamespace(queue=queue)
        svc = app.state.ctx.fund
        svc.sync()

        async def worker():   # stands in for the pool's worker processes
            while True:
                job = queue.claim()
                if job is not None:
                    kind, value = await asyncio.to_thread(execute, job.fn, job.kwargs, DEFAULT_ALLOWED)
                    queue.complete(job.id, value) if kind == 'done' else queue.fail(job.id, value, retry=False)
                await asyncio.sleep(0.01)

        async def go():
            w = asyncio.create_task(worker())
            await svc.replay(svc.due())
            w.cancel()
            await asyncio.gather(w, return_exceptions=True)

        asyncio.run(go())
        self.assertEqual(svc.due(), [])
        self.assertEqual(queue.counts()['floors']['done'], 1)
        self.assertEqual(Strategy.model_validate(self.get(app, '/api/strategies/trend-r1-0001')).forward.days, 13)
        queue.close()


class Wiring(unittest.TestCase):
    def test_the_server_keeps_the_pool_current_in_the_background(self):
        from trading_agents import __main__ as entry
        from trading_agents.pool import run_fund
        with tempfile.TemporaryDirectory() as d:
            app = entry.build(config.Settings(data_dir=d))
            self.assertIn(run_fund, app.state.background)
            self.assertIsInstance(app.state.ctx.fund, FundService)


if __name__ == '__main__':
    unittest.main()
