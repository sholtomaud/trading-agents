"""Runs batches of simulations for the app: starts them, keeps them moving, and says how they went.

The live fund never waits for them and never sees them. They have their own worker processes, which shrink when the
computer is busy, as the lab's do (lab/jobs.py). The best run of a batch is partly luck, so the summary always gives
how many funds lasted and the typical and the worst one beside it.
"""
from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import logging
import secrets
import threading
from typing import Any, Callable

import numpy as np

from ..lab.jobs import AdaptivePool, JobQueue
from . import jobs
from .plan import SimPlan
from .store import ACTIVE, SimStore
from .studies import Studies

log = logging.getLogger(__name__)

GROW_AFTER = 4.0            # seconds of headroom before another worker starts: the owner is waiting for these
SECONDS_PER_DAY = 0.35      # a simulated day on one worker, until a run has been measured


class Busy(Exception):
    """Another batch is still running."""


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class SimService:
    def __init__(self, settings: Callable[[], Any], clock: Callable[[], dt.datetime] = utcnow, **pool):
        """`settings()` gives the settings in force now, so a batch uses what the owner last saved."""
        self.settings, self.clock = settings, clock
        s = settings()
        self.store = SimStore(s.sims_db)
        self.queue = JobQueue(s.sims_db, max_attempts=2)
        # The owner asked for these runs, so quiet hours and the battery rule (they are for the lab) don't hold them up.
        compute = dataclasses.replace(s.compute, enabled=True, quiet_hours=None, pause_on_battery=False,
                                      max_workers=s.sims.max_workers or s.compute.max_workers)
        self.pool = AdaptivePool(self.queue, compute, grow_after=pool.pop('grow_after', GROW_AFTER), **pool)
        self._lock = threading.RLock()
        self.studies = Studies(self)

    def busy(self) -> bool:
        return bool(self.store.batches(active=True) or self.studies.store.studies(active=True))

    # -- what the owner does

    def start(self, **asked) -> dict:
        """Start a batch. ValueError when a number is out of range, Busy while one runs."""
        plan = SimPlan(**dict(dict(seed=secrets.randbelow(10 ** 6)), **asked))
        with self._lock:
            if self.busy():
                raise Busy('Simulations are still running. Stop them or wait until they are done.')
            now, s = self.clock(), self.settings()
            batch = self.store.add_batch(plan.as_dict(), jobs.pack(s), now.date(), now,
                                         [plan.seed * 1000 + i for i in range(plan.runs)])
            job = self.queue.submit(f'batch-{batch}', 'history', 'prepare',
                                    dict(fn='trading_agents.sims.jobs:prepare', kwargs=jobs.source(s)))
            self.store.update_batch(batch, job_id=job)
        return self.batch(batch)

    def stop(self, batch_id: int) -> dict | None:
        """Stop a batch; the runs that finished stay. A run under way ends at its next report, within seconds."""
        with self._lock:
            b = self.store.batch(batch_id)
            if b is None:
                return None
            if b['state'] in ACTIVE:
                self._cancel(batch_id)
                self.store.update_batch(batch_id, state='stopped', ended_at=self.clock().isoformat())
        return self.batch(batch_id)

    def delete(self, batch_id: int) -> bool:
        with self._lock:
            if self.store.batch(batch_id) is None:
                return False
            self._cancel(batch_id)
            self.store.delete(batch_id)
        return True

    def _cancel(self, batch_id: int) -> None:
        self.store.stop_runs(batch_id)
        room = f'batch-{batch_id}'
        while (job := self.queue.claim(room)) is not None:
            self.queue.fail(job.id, 'stopped by the owner', retry=False)

    # -- keeping it moving

    def step(self) -> None:
        """One look at the work: harvest, hand out, and move each batch on."""
        with self._lock:
            for b in self.store.batches(active=True):
                self._advance(b)
            self.studies.advance()
            self.pool.tick()

    def _advance(self, b: dict) -> None:
        now = self.clock().isoformat()
        if b['state'] == 'preparing':
            job = self.queue.get(b['job_id']) if b['job_id'] else None
            if job is None or job.state == 'failed':
                why = job.error if job else 'the price history was never asked for'
                log.warning('simulations %s: no price history: %s', b['id'], why)
                self.store.stop_runs(b['id'])
                self.store.update_batch(b['id'], state='failed', ended_at=now,
                                        error=f'The recorded prices could not be read: {why}')
            elif job.state == 'done':
                self.store.update_batch(b['id'], state='running', history=job.result, began_at=now)
                for r in self.store.runs(b['id']):
                    job_id = self.queue.submit(f'batch-{b["id"]}', f'run-{r["n"]}', 'simulate', dict(
                        fn='trading_agents.sims.jobs:run', kwargs=dict(db=self.store.path, batch_id=b['id'], n=r['n'])))
                    self.store.update_run(b['id'], r['n'], job_id=job_id)
            return
        left = 0
        for r in self.store.runs(b['id']):
            if r['state'] in ('queued', 'running'):
                job = self.queue.get(r['job_id']) if r['job_id'] else None
                if job is not None and job.state in ('queued', 'running'):
                    left += 1
                else:                                  # the job is over but the run never reported its end
                    why = (job.error if job else None) or 'it ended without a result'
                    log.warning('simulation %s/%s failed: %s', b['id'], r['n'], why)
                    self.store.update_run(b['id'], r['n'], state='failed', error=why)
        if not left:
            self.store.update_batch(b['id'], state='done', ended_at=now)

    async def run(self, ctx: Any = None, interval: float = 1.0) -> None:
        self.queue.recover(2)
        try:
            while True:
                try:
                    self.step()
                except Exception:  # noqa: BLE001 - simulations must never take the app down
                    log.exception('simulations: a step failed')
                await asyncio.sleep(interval)
        finally:
            self.pool.shutdown()

    def close(self) -> None:
        self.pool.shutdown()
        self.queue.close()
        self.studies.close()
        self.store.close()

    # -- what the app shows

    def overview(self) -> dict:
        s = self.settings()
        fields = ('runs', 'days', 'randomness', 'agents_per_room')
        plan = SimPlan()
        return dict(enabled=True, busy=self.busy(), workers=len(self.pool.workers),
                    max_workers=max(self.pool.hard_max, 1), costs=_costs(jobs.pack(s)), defaults={k: getattr(plan, k) for k in fields},
                    start_capital=s.fund.directional_capital + s.fund.market_neutral_capital,
                    batches=[self._head(b) for b in self.store.batches()])

    def batch(self, batch_id: int) -> dict | None:
        b = self.store.batch(batch_id)
        if b is None:
            return None
        runs = self.store.runs(batch_id)
        rows = [dict(n=r['n'], state=r['state'], day=r['day'], trials=r['trials'], graduates=r['graduates'],
                     summary=r['summary'], curve=r['curve'], error=r['error']) for r in runs]
        return dict(self._head(b, runs), runs=rows)

    def replay(self, batch_id: int, n: int) -> dict | None:
        b = self.store.batch(batch_id)
        r = self.store.replay(batch_id, n) if b else None
        if r is None:
            return None
        runs = self.store.runs(batch_id)
        me = next(x for x in runs if x['n'] == n)
        return dict(r, batch=batch_id, n=n, summary=me['summary'], costs_monthly=_costs(b['settings']),
                    outcome=outcome([x['summary'] for x in runs if x['summary']], [x['n'] for x in runs if x['summary']]))

    def _head(self, b: dict, runs: list[dict] | None = None) -> dict:
        runs = self.store.runs(b['id']) if runs is None else runs
        done = [r for r in runs if r['summary']]
        plan = {k: b['plan'][k] for k in ('runs', 'days', 'randomness', 'agents_per_room', 'seed')}
        h = b['history']
        return dict(id=b['id'], created_at=b['created_at'], state=b['state'], error=b['error'], plan=plan,
                    costs=_costs(b['settings']),
                    history=dict(first=h['first'], last=h['last'], coins=[s.removesuffix('USDT') for s in h['symbols']],
                                 recorded_for_tests=h['recorded_for_tests']) if h else None,
                    finished=len(done), failed=sum(r['state'] == 'failed' for r in runs),
                    seconds_left=self._left(b, runs), outcome=outcome([r['summary'] for r in done], [r['n'] for r in done]))

    def _left(self, b: dict, runs: list[dict]) -> int | None:
        if b['state'] not in ACTIVE:
            return None
        todo = sum(b['plan']['days'] - r['day'] for r in runs if r['state'] in ('queued', 'running'))
        lived = sum(r['day'] for r in runs)
        spent = (self.clock() - dt.datetime.fromisoformat(b['began_at'])).total_seconds() if b['began_at'] else 0.0
        if lived >= 30 and spent > 0:
            return round(todo * spent / lived)
        return round(todo * SECONDS_PER_DAY / max(1, min(len(runs), self.pool.hard_max)))


def _costs(saved: dict) -> dict:
    c = saved['costs']
    return dict(monthly=round(sum(v for k, v in c.items() if k.endswith(('_monthly', '_budget'))), 2), salary=c['salary_monthly'])


def outcome(done: list[dict], numbers: list[int]) -> dict | None:
    """What a batch says about the fund, from every run that finished; None until one has.

    `score` puts closed funds below the ones that lasted: what was left, less what it would have taken to stay open.
    """
    if not done:
        return None
    score = np.array([s['final'] - s['top_up'] for s in done])
    order = np.argsort(score, kind='stable')
    pick = {k: numbers[int(order[i])] for k, i in (('worst', 0), ('typical', (len(done) - 1) // 2), ('best', len(done) - 1))}
    final = np.array([s['final'] for s in done])
    top = np.array([s['top_up'] for s in done])
    return dict(runs=len(done), survived=sum(s['survived'] for s in done), low=_q(final, 10), typical=_q(final, 50), high=_q(final, 90),
                worst=round(float(final.min()), 2), best=round(float(final.max()), 2), start_capital=done[0]['start_capital'],
                made_money=int(sum(s['trading'] > 0 for s in done)), covered_costs=int(sum(s['trading'] >= s['costs'] for s in done)),
                beat_bitcoin=int(sum(s['final'] > s['held_bitcoin'] for s in done)), typical_trading=_q([s['trading'] for s in done], 50),
                typical_held_bitcoin=_q([s['held_bitcoin'] for s in done], 50), typical_costs=_q([s['costs'] for s in done], 50),
                top_up=round(float(np.quantile(top, 0.9, method='higher')), 2), trials=int(sum(s['trials'] for s in done)), picks=pick)


def _q(xs, p: float) -> float:
    return round(float(np.percentile(xs, p)), 2)
