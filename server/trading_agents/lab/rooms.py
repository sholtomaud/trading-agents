"""Rooms of trainee agents and the room manager (docs/rooms-plan.md, work package 11).

A room is a team of agents sharing a compute share of the pool, a symbol universe and a diversity
archive. Its floor follows its families: a room of carry agents (hedged) feeds the market-neutral
floor, the others the directional floor. `[lab]` in the .ini sets how many rooms, how many agents
each, their families, the windows and the search.

`Lab` is the whole lab: rooms, agents, the trial ledger, the gate and the job queue, all in one
SQLite file (`[compute] db`, default <data dir>/lab.sqlite3). Its `tick()` is the room manager:

  1. harvest: each finished job updates its agent (every evaluation goes to the ledger, the
     room's archive takes candidates into empty or weaker cells, the training curve gains a row),
     and the agent's next step is due `generation_seconds` later;
  2. cull: an agent with `cull_after` generations without a better validation score is retired
     and a new agent with a fresh seed takes its place, so the room keeps its size;
  3. gate: an agent whose best validation candidate qualifies sends it to the test window once
     (gate.py); a graduate is frozen and a new agent takes its place;
  4. schedule: every due agent gets its next generation queued. The pool runs them in proportion
     to the rooms' shares (`AdaptivePool.set_share`), so the pool's size is the only limit on how
     many agents train at once.

Everything is deterministic for a seed: agents' seeds come from the lab seed, the room and the
agent's serial number; their RNG from their seed and generation.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import os
import statistics
from typing import Any, Callable

import numpy as np

from ..config import MINUTE_FAMILIES, Settings
from . import evolve, methods
from . import metrics as _metrics
from .agents import ACTIVE, Agent, AgentStore, iso, propose
from .gate import Gate, floor_of
from .jobs import DEFAULT_ALLOWED, JobQueue, execute
from .ledger import TrialLedger, _trial
from .types import Trial, Window

log = logging.getLogger(__name__)

WORK = 'trading_agents.lab.work'
RETRY_SECONDS = 3600.0        # an agent whose data is missing asks again after this long
RECENT_TRIALS = 20
TOP_CANDIDATES = 5


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse(ts: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(ts.replace('Z', '+00:00')) if ts else None


def params_summary(params: dict) -> str:
    """A short line for a configuration: lists as their length, floats to 3 significant figures, and an
    evolved network (the neuro family) as its size."""
    out = []
    for k, v in params.items():
        if isinstance(v, dict) and set(v) == {'nodes', 'conns'}:
            links = sum(1 for c in v['conns'] if c[3])
            out.append(f'{k}: {len(v["nodes"]) - 1} hidden, {links} links')
        elif isinstance(v, list) and v and all(isinstance(x, (int, float)) for x in v):
            out.append(f'{k}: {len(v)} genes')
        elif isinstance(v, list):
            out.append(f'{k}: {", ".join(map(str, v))}')
        elif isinstance(v, float):
            out.append(f'{k}={v:.3g}')
        else:
            out.append(f'{k}={v}')
    return ' · '.join(out)


def robust_score(full, folds, how: str = 'min'):
    """A validation score from the folds' Sharpe ratios (`how`: min, median or mean), or the whole window's
    with no folds. None when any fold, or the window, has no finite Sharpe."""
    xs = list(folds) if folds else [full]
    if any(x is None or not math.isfinite(x) for x in xs):
        return None
    if how == 'min':
        return min(xs)
    if how == 'median':
        return statistics.median(xs)
    return statistics.fmean(xs)


def _finite(x):
    return float(x) if isinstance(x, (int, float)) and math.isfinite(x) else None


class Lab:
    def __init__(self, settings: Settings, clock: Callable[[], dt.datetime] = utcnow, pool: Any = None,
                 queue: JobQueue | None = None, universe: Callable[[], list[str]] | None = None):
        self.settings, self.lab, self.clock, self.pool = settings, settings.lab, clock, pool
        path = settings.lab_db
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self._own_queue = queue is None and not (pool is not None and hasattr(pool, 'queue'))
        self.queue = queue or (pool.queue if not self._own_queue else JobQueue(path))
        self.store = AgentStore(path)
        self.ledger = TrialLedger(path)
        for db in (self.store.db, self.ledger.db):
            db.execute('PRAGMA synchronous=NORMAL')
        self.gate = Gate(path, self.ledger, self.lab.gate_min_sharpe, self.lab.gate_min_trades,
                         self.lab.gate_max_luck)
        # The room manager's validation bar: [lab] min_validation_sharpe until the bots tune it
        # (pool.FundService; docs/rooms-plan.md, Amendment 2, rule 4). The gate's Sharpe is gate.min_sharpe.
        self.min_validation_sharpe = self.lab.min_validation_sharpe
        self._universe = universe
        train, validation, test = self.lab.windows()
        self.train, self.validation, self.test = train, validation, test
        self.folds = self.lab.validation_windows()
        self.data = dict(root=settings.data_dir, market=settings.market, history_start=self.lab.history_start.isoformat(),
                         end=self.lab.test_end.isoformat(), max_bytes=int(settings.cache_max_gb * 10 ** 9))
        self._methods: dict[tuple, methods.Method] = {}
        self._rooms: list[dict] | None = None
        # (room id, floor, family, now) -> True when a family_ban directive is in force; None: no directives.
        self.barred: Callable[[str, str | None, str, dt.datetime], bool] | None = None

    def close(self) -> None:
        for x in (self.store, self.ledger, self.gate):
            x.close()
        if self._own_queue:
            self.queue.close()

    # ------------------------------------------------------------------ set-up

    def universe(self) -> list[str]:
        if self.lab.symbols:
            return list(self.lab.symbols)
        if self._universe is not None:
            return list(self._universe())
        from .data import SymbolCache
        cache = SymbolCache.from_settings(self.settings)
        try:
            return cache.universe(self.settings.universe_size)
        finally:
            cache.close()

    def rooms(self) -> list[dict]:
        if self._rooms is None:
            self._rooms = self.store.rooms()
        return self._rooms

    def setup(self) -> None:
        """Create the rooms and their agents the first time, and minute rooms a lab does not have yet; give the
        pool the rooms' shares."""
        if not self.store.rooms():
            symbols = self.universe()
            now = iso(self.clock())
            n = self.lab.rooms
            for i in range(n):
                fams = self.lab.families_of(i)
                uni = symbols[i::n][:self.lab.symbols_per_room] if len(symbols) >= n else symbols[:self.lab.symbols_per_room]
                floor = 'market_neutral' if all(floor_of(f) == 'market_neutral' for f in fams) else 'directional'
                self._add_room(i, floor, fams, uni, now)
            self._rooms = None
            for room in self.rooms():
                for _ in range(self.lab.agents_per_room):
                    self._spawn(room, now)
        self._add_rooms_of(MINUTE_FAMILIES, self.lab.minute_rooms)
        self._add_rooms_of(('explorer',), self.lab.explorer_rooms)
        self._rooms = None
        if self.pool is not None:
            for room in self.rooms():
                self.pool.set_share(room['id'], room['share'])

    def _add_room(self, i: int, floor: str, families, universe, now: str) -> None:
        self.store.add_room(dict(id=f'room-{i + 1}', index=i, name=f'Room {i + 1}', floor=floor, families=list(families),
                                 universe=list(universe), share=1.0, created_at=now,
                                 seed=int(np.random.SeedSequence([self.lab.seed, i]).generate_state(1)[0])))

    def _add_rooms_of(self, families: tuple[str, ...], wanted: int) -> None:
        """Rooms of the minute-bar families or of explorers, up to `wanted`, also in a lab that is already running. They
        search the most traded symbols, where a paper fill at the close is closest to a real one. The recorded
        fixtures have no perpetual bars, so a lab on them gets none."""
        if self.settings.market == 'fixtures':
            return
        rooms = self.store.rooms()
        missing = wanted - sum(set(r['families']) <= set(families) for r in rooms)
        if missing <= 0:
            return
        now, symbols = iso(self.clock()), self.universe()[:self.lab.symbols_per_room]
        start = max((r['index'] for r in rooms), default=-1) + 1
        for i in range(start, start + missing):
            self._add_room(i, 'directional', families, symbols, now)
        self._rooms = None
        for room in self.rooms():
            if room['index'] >= start:
                for _ in range(self.lab.agents_per_room):
                    self._spawn(room, now)

    def _barred(self, room: dict, family: str) -> bool:
        """A family_ban directive in force now (ceo.directives.Policy.lab_barred, wired by __main__.build)."""
        return self.barred is not None and bool(self.barred(room['id'], room.get('floor'), family, self.clock()))

    def _spawn(self, room: dict, now: str) -> Agent | None:
        """A new agent of the room's next family; a family banned by a directive is skipped, and with every
        family banned no agent is spawned."""
        fams = room['families']
        if self.barred is not None and all(self._barred(room, f) for f in fams):
            return None
        serial = self.store.next_serial(room['id'])
        if self.lab.family_selection == 'adaptive' and len(fams) > 1:
            family = self._adaptive_family(room, serial)
        else:
            family = fams[(serial - 1) % len(fams)]
            k = 0
            while self.barred is not None and self._barred(room, family) and k < len(fams):
                k += 1
                family = fams[(serial - 1 + k) % len(fams)]
        seed = int(np.random.SeedSequence([self.lab.seed, room['index'], serial]).generate_state(1)[0])
        a = Agent(id=f"r{room['index'] + 1}-{serial:04d}", room_id=room['id'], family=family,
                  seed=seed, created_at=now, last_activity=now, next_step_at=now)
        self.store.add(a)
        return a

    def family_weights(self, room: dict) -> dict[str, float]:
        """The chance each of the room's families has of being the next agent's (evolve.py)."""
        barred = {f for f in room['families'] if self._barred(room, f)}
        scores = self.typical_validation(room) if self.lab.family_evidence == 'median' else None
        return evolve.family_weights(room['families'], self.store.agents(room_id=room['id']),
                                     explore=self.lab.family_explore, temperature=self.lab.family_temperature,
                                     barred=barred, scores=scores)

    def typical_validation(self, room: dict) -> dict[str, float]:
        """Each agent's median validation Sharpe over its generations: unlike its best, it does not grow
        with the number of generations it has had."""
        return self.store.median_validation(room['id'])

    def _adaptive_family(self, room: dict, serial: int) -> str:
        rng = np.random.default_rng([self.lab.seed, room['index'], serial, 1])
        return evolve.choose(self.family_weights(room), rng)

    def method(self, family: str, universe) -> methods.Method:
        key = (family, tuple(universe))
        if key not in self._methods:
            self._methods[key] = methods.get(family, tuple(universe))
        return self._methods[key]

    # ------------------------------------------------------------------ the room manager

    def tick(self, until_generation: int | None = None) -> None:
        """One pass of the room manager. `until_generation` (inline runs) schedules no agent past it."""
        now = self.clock()
        for room in self.rooms():
            agents = self.store.agents(room_id=room['id'])
            for a in agents:
                if a.job_id is not None:
                    self._harvest(room, a, now)
            filled = sorted(self.store.filled(room['id']))
            for a in agents:
                if until_generation is not None and a.generation >= until_generation:
                    continue
                if a.state == 'idle' and a.job_id is None and (a.next_step_at is None or _parse(a.next_step_at) <= now):
                    if self._barred(room, a.family):
                        continue  # a family_ban directive: no new generation while it is in force
                    self._schedule(room, a, filled, now)

    def _schedule(self, room: dict, a: Agent, filled: list[str], now: dt.datetime) -> None:
        cands = propose(a, self.method(a.family, room['universe']), self.lab.children)
        w = lambda x: [x.kind, x.start.isoformat(), x.end.isoformat()]  # noqa: E731
        kwargs = dict(family=a.family, universe=list(room['universe']), candidates=cands, train=w(self.train),
                      validation=w(self.validation), data=self.data, filled=filled, bins=self.lab.archive_bins,
                      novelty_weight=self.lab.novelty_weight)
        if self.lab.complexity_cost:
            kwargs['complexity_cost'] = self.lab.complexity_cost
        if self.folds:
            kwargs['folds'] = [w(x) for x in self.folds]
        if self.lab.min_validation_dsr > 0:
            kwargs['validation_equity'] = True
        a.job_id = self.queue.submit(room['id'], a.id, 'generation', {'fn': f'{WORK}:generation', 'kwargs': kwargs})
        a.state = 'searching'
        a.last_activity = iso(now)
        self.store.save(a)

    def _harvest(self, room: dict, a: Agent, now: dt.datetime) -> None:
        job = self.queue.get(a.job_id)
        if job is None or job.state in ('queued', 'running'):
            return
        a.job_id = None
        a.last_activity = iso(now)
        if job.state == 'failed':
            a.note = f'job failed: {job.error}'
            if a.state == 'evaluating':
                self.gate.record(self.ledger.get(a.tested_trial), {'error': job.error}, self.test, self._windows(), iso(now))
            a.state = 'idle'
            a.next_step_at = iso(now + dt.timedelta(seconds=max(self.lab.generation_seconds, 60.0)))
        elif job.kind == 'test':
            self._absorb_test(room, a, job.result, now)
        else:
            self._absorb_generation(room, a, job.kwargs, job.result, now)
        self.store.save(a)
        self.queue.compact(job.id)

    def _absorb_generation(self, room: dict, a: Agent, kwargs: dict, res: dict, now: dt.datetime) -> None:
        method = self.method(a.family, room['universe'])
        stamp = iso(now)
        code_hash = res['code_hash']
        sharpes, problems, novel, evaluated = [], [], 0, 0
        selected = res.get('selected')
        sel_score = None
        for i, (params, r) in enumerate(zip(kwargs['candidates'], res['results'])):
            if 'evals' not in r:
                problems.append(r.get('error') or 'missing data: ' + ', '.join(r.get('missing') or []))
                continue
            ev = r['evals']['train']
            t = self._trial(a, method, params, self.train, ev, code_hash, now)
            evaluated += 1
            s = _finite(ev['metrics'].get('sharpe'))
            if s is not None:
                sharpes.append(s)
                self.store.offer(a.room_id, r['cell'], s, t.id, a.id)
            novel += int(bool(r.get('novel')))
            if i == selected:
                sel_score = r.get('score')
        if not evaluated:
            a.note = problems[0] if problems else 'nothing was evaluated'
            a.state = 'idle'
            a.next_step_at = iso(now + dt.timedelta(seconds=max(self.lab.generation_seconds, RETRY_SECONDS)))
            return
        vs, vtrial = None, None
        v = res.get('validation')
        if selected is not None and v and 'evals' in v:
            ev = v['evals']['validation']
            extra = self._robustness(room, v['evals'], kwargs)
            vtrial = self._trial(a, method, kwargs['candidates'][selected], self.validation, ev, code_hash, now, extra)
            evaluated += 1
            vs = _finite(extra['score']) if 'score' in extra else _finite(ev['metrics'].get('sharpe'))
        elif v:
            problems.append(v.get('error') or 'missing data: ' + ', '.join(v.get('missing') or []))
        if selected is not None:
            sel = sel_score if sel_score is not None else -math.inf
            parent = a.parent_fitness if a.parent_fitness is not None else -math.inf
            if a.parent is None or sel >= parent:
                a.parent = kwargs['candidates'][selected]
                a.parent_fitness = _finite(sel_score)
        if sharpes:
            a.best_train = max(sharpes + ([a.best_train] if a.best_train is not None else []))
        if vs is not None and (a.best_validation is None or vs > a.best_validation):
            a.best_validation, a.best_validation_trial = vs, vtrial.id
            a.best_validation_trades = int(vtrial.metrics.get('trades') or 0)
            a.stagnant = 0
        else:
            a.stagnant += 1
        a.generation += 1
        a.trials += evaluated
        a.note = f'{len(problems)} of {len(kwargs["candidates"])} candidates not evaluated: {problems[0]}' if problems else None
        self.store.add_generation(a.id, dict(generation=a.generation, best_train=max(sharpes) if sharpes else None,
                                             median_train=statistics.median(sharpes) if sharpes else None,
                                             validation=vs, best_validation=a.best_validation, evaluated=evaluated,
                                             novel=novel, created_at=stamp))
        a.state = 'idle'
        a.next_step_at = iso(now + dt.timedelta(seconds=self.lab.generation_seconds))
        if a.stagnant >= self.lab.cull_after:
            a.state = 'retired'
            a.retired_reason = f'{a.stagnant} generations with no better validation score'
            a.next_step_at = None
            self._spawn(room, stamp)
        elif self._qualifies(a):
            self._send_to_test(room, a, now)

    def _robustness(self, room: dict, evals: dict, kwargs: dict) -> dict:
        """A validation trial's extra: its folds' Sharpe ratios and their aggregate (`score`), and the deflated
        Sharpe ratio of its validation equity charged for the room's trials so far (`dsr`, `n_trials`)."""
        extra: dict = {}
        full = evals['validation']
        if kwargs.get('folds'):
            folds = [(evals.get(k) or {}).get('metrics', {}).get('sharpe') for k, _, _ in kwargs['folds']]
            extra['folds'] = folds
            extra['score'] = robust_score(full['metrics'].get('sharpe'), folds, self.lab.validation_aggregate)
        if 'equity' in full:
            n = self.ledger.count(room_id=room['id']) + 1
            dsr, _ = _metrics.deflated_sharpe(full['equity'], n, self.ledger.sharpe_variance(room['id']))
            extra['dsr'], extra['n_trials'] = float(dsr), n
        return extra

    def _trial(self, a: Agent, method, params, window: Window, ev: dict, code_hash: str, now,
               extra: dict | None = None) -> Trial:
        t = Trial(agent_id=a.id, room_id=a.room_id, family=a.family, params=params,
                  symbols=method.needs(params).symbols, window=window, metrics=ev['metrics'],
                  behaviour=tuple(ev['behaviour']), code_hash=code_hash, created_at=now, extra=extra or {})
        self.ledger.append(t)
        return t

    def _qualifies(self, a: Agent) -> bool:
        ok = (a.best_validation_trial is not None and a.best_validation_trial != a.tested_trial
              and a.best_validation is not None and a.best_validation >= self.min_validation_sharpe
              and (a.best_validation_trades or 0) >= self.lab.min_validation_trades)
        if ok and self.lab.min_validation_dsr > 0:
            dsr = self.ledger.get(a.best_validation_trial).extra.get('dsr')
            ok = dsr is not None and dsr >= self.lab.min_validation_dsr
        return ok

    def _send_to_test(self, room: dict, a: Agent, now: dt.datetime) -> None:
        trial = self.ledger.get(a.best_validation_trial)
        kwargs = dict(family=a.family, universe=list(room['universe']), candidates=[trial.params],
                      windows=[['test', self.test.start.isoformat(), self.test.end.isoformat()]], data=self.data,
                      equity=True)
        a.job_id = self.queue.submit(room['id'], a.id, 'test', {'fn': f'{WORK}:evaluate', 'kwargs': kwargs})
        a.tested_trial = trial.id
        a.state = 'evaluating'
        a.next_step_at = None

    def _windows(self) -> dict:
        return {w.kind: {'start': w.start.isoformat(), 'end': w.end.isoformat()}
                for w in (self.train, self.validation, self.test)}

    def _absorb_test(self, room: dict, a: Agent, res: dict, now: dt.datetime) -> None:
        trial = self.ledger.get(a.tested_trial)
        verdict = self.gate.record(trial, res['results'][0], self.test, self._windows(), iso(now))
        if verdict['passed']:
            a.state = 'graduated'
            a.next_step_at = None
            self._spawn(room, iso(now))
        else:
            a.state = 'idle'
            a.next_step_at = iso(now)

    # ------------------------------------------------------------------ running

    def drain_inline(self) -> int:
        """Run every queued job in this process (tests and `python -m trading_agents.lab`)."""
        n = 0
        while (job := self.queue.claim()) is not None:
            kind, value = execute(job.fn, job.kwargs, DEFAULT_ALLOWED)
            if kind == 'done':
                self.queue.complete(job.id, value)
            else:
                self.queue.fail(job.id, value, retry=False)
            n += 1
        return n

    def run_inline(self, generations: int, max_rounds: int | None = None) -> None:
        """Tick and run jobs in this process until every active agent has `generations` generations
        (or `max_rounds` rounds pass). A clock with `advance(seconds)` moves on a generation each round."""
        for _ in range(max_rounds or generations * 3 + 3):
            self.tick(until_generation=generations)
            ran = self.drain_inline()
            if hasattr(self.clock, 'advance'):
                self.clock.advance(self.lab.generation_seconds if ran else max(self.lab.generation_seconds, RETRY_SECONDS))
            if not ran:
                active = [a for a in self.store.agents() if a.state in ACTIVE]
                if all(a.generation >= generations and a.job_id is None for a in active):
                    return

    async def run(self, ctx: Any = None) -> None:
        """Background task of the server: set up, then tick every [lab] tick_seconds."""
        await asyncio.to_thread(self.setup)
        while True:
            try:
                await asyncio.to_thread(self.tick)
            except Exception:  # noqa: BLE001 - keep the rooms running; the error is logged
                log.exception('lab tick failed')
            await asyncio.sleep(self.lab.tick_seconds)

    # ------------------------------------------------------------------ what the API shows

    def overview(self) -> dict:
        rooms = self.rooms()
        jobs = self.queue.counts()
        shares = {r['id']: (self.pool.shares.get(r['id'], r['share']) if self.pool is not None else r['share'])
                  for r in rooms}
        total = sum(shares.values()) or 1.0
        cells = self.lab.archive_bins ** 4
        out = []
        for r in rooms:
            counts = self.store.counts(r['id'])
            verdicts, passes = self.gate.counts(r['id'])
            j = jobs.get(r['id'], dict.fromkeys(('queued', 'running', 'done', 'failed'), 0))
            out.append(dict(id=r['id'], name=r['name'], floor=r['floor'], families=list(r['families']),
                            universe=list(r['universe']), agents=sum(counts[s] for s in ACTIVE), states=counts,
                            trials=self.ledger.count(room_id=r['id']), tests=verdicts, graduations=passes,
                            jobs=j, share=shares[r['id']], compute_share=shares[r['id']] / total,
                            archive=dict(filled=self.store.archive_size(r['id']), cells=cells, bins=self.lab.archive_bins)))
        return dict(enabled=True, running=self.pool is not None, rooms=out, windows=self._windows(),
                    gate=dict(min_sharpe=self.gate.min_sharpe, min_trades=self.gate.min_trades,
                              min_validation_sharpe=self.min_validation_sharpe,
                              min_validation_trades=self.lab.min_validation_trades),
                    families=self.store.families(), generation_seconds=self.lab.generation_seconds,
                    agents_per_room=self.lab.agents_per_room)

    def _summary(self, a: Agent) -> dict:
        gates = self.gate.results(agent_id=a.id)
        last = gates[-1] if gates else None
        test = None
        if last is not None:
            m = last['metrics'] or {}
            test = dict(passed=last['passed'], sharpe=m.get('sharpe'), trades=m.get('trades'),
                        total_return=m.get('total_return'), buy_and_hold_return=m.get('buy_and_hold_return'),
                        deflated_sharpe=last['deflated_sharpe'])
        return dict(id=a.id, room_id=a.room_id, family=a.family, state=a.state, generation=a.generation, trials=a.trials,
                    best_train=a.best_train, best_validation=a.best_validation, test=test, tests=len(gates),
                    strikes=a.strikes, stagnant=a.stagnant, note=a.note, last_activity=a.last_activity)

    def agents_page(self, room=None, state=None, family=None, sort='validation', limit=100, offset=0) -> dict:
        total, agents = self.store.page(room_id=room, state=state, family=family, sort=sort, limit=limit, offset=offset)
        return dict(total=total, offset=offset, limit=limit, counts=self.store.counts(room),
                    agents=[self._summary(a) for a in agents])

    def _candidate(self, t: Trial) -> dict:
        test = self.ledger.test_result(t.id)
        train = None
        if t.window.kind == 'validation':
            r = self.ledger.db.execute("SELECT metrics FROM trials WHERE candidate = (SELECT candidate FROM trials"
                                       " WHERE id = ?) AND window_kind = 'train' ORDER BY id LIMIT 1", (t.id,)).fetchone()
            if r is not None:
                import json
                train = json.loads(r[0])
        return dict(trial_id=t.id, window=t.window.kind, params=params_summary(t.params), symbols=list(t.symbols),
                    metrics=_pick(t.metrics), train=_pick(train) if train else None, behaviour=list(t.behaviour),
                    tested=test is not None, created_at=iso(t.created_at) if t.created_at.tzinfo else t.created_at.isoformat())

    def agent_detail(self, agent_id: str) -> dict | None:
        a = self.store.get(agent_id)
        if a is None:
            return None
        room = next((r for r in self.rooms() if r['id'] == a.room_id), None)
        top = self.ledger.best_by_validation(agent_id=a.id, limit=TOP_CANDIDATES)
        rows = self.ledger.db.execute('SELECT * FROM trials WHERE agent_id = ? ORDER BY id DESC LIMIT ?',
                                      (a.id, RECENT_TRIALS)).fetchall()
        recent = [_trial(r) for r in rows]
        gates = self.gate.results(agent_id=a.id)
        best = None
        if a.best_validation_trial is not None:
            best = self.ledger.get(a.best_validation_trial)
        return dict(**self._summary(a), seed=a.seed, retired_reason=a.retired_reason,
                    created_at=a.created_at, next_step_at=a.next_step_at,
                    parent=params_summary(a.parent) if a.parent else None,
                    room=dict(id=room['id'], name=room['name'], floor=room['floor'], universe=list(room['universe']))
                    if room else None,
                    windows=self._windows(), curve=self.store.curve(a.id),
                    candidates=[self._candidate(t) for t in top],
                    behaviour=list(best.behaviour) if best else None,
                    gate=[_gate_view(g) for g in gates], recent=[self._candidate(t) for t in recent],
                    graduate=_graduate_view(self.gate.graduate(a.id)),
                    room_trials=self.ledger.count(room_id=a.room_id))

    def graduates(self) -> list[dict]:
        return [_graduate_view(g) for g in self.gate.graduates()]

    # -- candidates (issue #10): every configuration scored, browsable; backtest numbers only

    CANDIDATE_NOTE = ('Every configuration the trainees scored, with its backtest Sharpe on the train and validation '
                      'windows after full costs. These are search results, never a ranking: only a candidate that '
                      'passes the gate becomes a strategy and is ranked on forward paper.')

    def _graduated(self) -> dict[str, str]:
        """Candidate key -> strategy id, for every gate graduate."""
        out = {}
        for g in self.gate.graduates():
            r = self.ledger.db.execute('SELECT candidate FROM trials WHERE id = ?', (g['trial_id'],)).fetchone()
            if r is not None:
                out[r['candidate']] = f"{g['family']}-{g['agent_id']}"
        return out

    def _candidate_row(self, c: dict, graduated: dict[str, str]) -> dict:
        sid = graduated.get(c['candidate'])
        return dict(id=c['id'], agent_id=c['agent_id'], room_id=c['room_id'], family=c['family'],
                    params_summary=params_summary(c['params']), symbols=list(c['symbols']),
                    train_sharpe=c['train_sharpe'], validation_sharpe=c['validation_sharpe'],
                    evaluations=c['evaluations'], tested=c['tested'], graduated=sid is not None, strategy_id=sid,
                    created_at=c['created_at'])

    def candidates_page(self, room=None, family=None, agent=None, tested=None, validated=None, sort='validation',
                        limit=50, offset=0) -> dict:
        total, rows = self.ledger.candidates_page(room_id=room, family=family, agent_id=agent, tested=tested,
                                                  validated=validated, sort=sort, limit=limit, offset=offset)
        graduated = self._graduated()
        return dict(total=total, evaluations=self.ledger.count(), offset=offset, limit=limit, note=self.CANDIDATE_NOTE,
                    candidates=[self._candidate_row(c, graduated) for c in rows])

    def candidate_detail(self, trial_id: int) -> dict | None:
        try:
            history = self.ledger.evaluations(trial_id)
        except KeyError:
            return None
        first = history[0]
        key = self.ledger.db.execute('SELECT candidate FROM trials WHERE id = ?', (first.id,)).fetchone()['candidate']
        ids = {t.id for t in history}
        tr = next((t for t in history if t.window.kind == 'train'), None)
        va = next((t for t in reversed(history) if t.window.kind == 'validation'), None)
        test = self.ledger.test_result(first.id)
        verdict = next((g for g in self.gate.results(agent_id=first.agent_id) if g['trial_id'] in ids), None)
        row = self._candidate_row(dict(
            id=first.id, candidate=key, agent_id=first.agent_id, room_id=first.room_id, family=first.family,
            params=first.params, symbols=list(first.symbols),
            train_sharpe=_finite(tr.metrics.get('sharpe')) if tr else None,
            validation_sharpe=_finite(va.metrics.get('sharpe')) if va else None, evaluations=len(history),
            tested=test is not None, created_at=iso(first.created_at)), self._graduated())
        room = next((r for r in self.rooms() if r['id'] == first.room_id), None)
        return dict(**row, params=first.params, code_hash=first.code_hash,
                    room=dict(id=room['id'], name=room['name'], floor=room['floor'], universe=list(room['universe']))
                    if room else None,
                    windows=self._windows(),
                    gate_rules=dict(min_sharpe=self.gate.min_sharpe, min_trades=self.gate.min_trades,
                                    min_validation_sharpe=self.min_validation_sharpe,
                                    min_validation_trades=self.lab.min_validation_trades),
                    history=[dict(trial_id=t.id, window=t.window.kind, start=t.window.start, end=t.window.end,
                                  metrics=_pick(t.metrics), created_at=iso(t.created_at)) for t in history],
                    gate=_gate_view(verdict) if verdict else None,
                    room_trials=self.ledger.count(room_id=first.room_id))


METRIC_KEYS = ('sharpe', 'total_return', 'max_dd', 'trades', 'win_rate', 'fees', 'buy_and_hold_return', 'days')


def _pick(m: dict | None) -> dict | None:
    if m is None:
        return None
    return {k: m.get(k) for k in METRIC_KEYS}


def _gate_view(g: dict) -> dict:
    return dict(id=g['id'], trial_id=g['trial_id'], passed=g['passed'], reasons=g['reasons'],
                metrics=_pick(g['metrics']), deflated_sharpe=g['deflated_sharpe'], n_trials=g['n_trials'],
                window=g['window'], created_at=g['created_at'])


def _graduate_view(g: dict | None) -> dict | None:
    if g is None:
        return None
    return dict(id=g['id'], agent_id=g['agent_id'], room_id=g['room_id'], floor=g['floor'], family=g['family'],
                params=g['params'], params_summary=params_summary(g['params']), symbols=g['symbols'],
                code_hash=g['code_hash'], data_cutoff=g['data_cutoff'], windows=g['windows'],
                validation=_pick(g['validation']), test=_pick(g['test']), deflated_sharpe=g['deflated_sharpe'],
                n_trials=g['n_trials'], trial_id=g['trial_id'], created_at=g['created_at'])
