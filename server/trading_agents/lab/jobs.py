"""The lab's job queue (SQLite) and the adaptive pool of worker processes that runs it.

A job is one unit of an agent's work: one candidate evaluation, or one generation of a search.
Its payload names the function to run by dotted path, `{"fn": "package.module:function",
"kwargs": {...}}`; the worker imports it, calls `function(**kwargs)` and sends back the result,
which must be JSON. Only modules under the pool's `allowed` prefixes may be named
(`trading_agents.` by default).

`AdaptivePool` keeps the laptop usable (docs/rooms-plan.md, decision 3):

- It starts with one worker, and adds one only while CPU and memory headroom
  (`lab.resources.Sampler`) stay at or above `[compute] min_cpu_headroom` / `min_mem_headroom`
  for `grow_after` seconds and there is queued work for it. It sheds one as soon as either drops
  below: the extra worker finishes its current job and takes no new one (nothing is killed).
  At most one is shed per `shed_every` seconds (15), because the 1-minute load average lags
  behind the change. It never goes below one worker for load alone, so work still creeps forward on a busy machine,
  except when memory headroom is under half its threshold (critical): then it takes none.
- The hard maximum is `[compute] max_workers`, or the CPUs the process may use (cores, or the
  container's quota if lower) minus one.
- `pause()` / `resume()`, quiet hours (at most `quiet_max_workers`) and pause-on-battery cap it
  at once. Running jobs are never interrupted by a cap; they finish and no new ones start.
- Rooms get slots in proportion to their shares (`set_share`, default 1.0 each); between rooms
  equally short of their share, the one that has started fewest jobs for its share goes first,
  so rooms take turns even on a single worker.
- A job whose worker dies (killed, out of memory, crashed interpreter) is retried until it has had
  `[compute] max_attempts` attempts. A job whose function raises fails at once: the inputs are
  fixed data and fixed code, so a retry would raise again.
- Workers are separate processes started with `spawn` and run at `nice` 10, one job at a time,
  each with its own pipe, so one dying affects only its own job.

The clock, sampler, power source and worker factory are injectable: tests drive `tick()` with a
fake clock and fake workers, and `InlineWorker` runs jobs in the calling process.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import importlib
import json
import math
import multiprocessing
import os
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from ..config import ComputeSettings
from .resources import Load, Sampler, power_source

STATES = ('queued', 'running', 'done', 'failed')
DEFAULT_ALLOWED = ('trading_agents.',)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id     TEXT NOT NULL,
    agent_id    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    payload     TEXT NOT NULL,
    state       TEXT NOT NULL DEFAULT 'queued',
    attempts    INTEGER NOT NULL DEFAULT 0,
    result      TEXT,
    error       TEXT,
    created_at  TEXT NOT NULL,
    started_at  TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS jobs_state_room ON jobs (state, room_id, id);
"""


@dataclass(frozen=True)
class Job:
    id: int
    room_id: str
    agent_id: str
    kind: str
    payload: dict[str, Any]
    state: str
    attempts: int
    result: Any
    error: str | None
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None

    @property
    def fn(self) -> str:
        return self.payload['fn']

    @property
    def kwargs(self) -> dict[str, Any]:
        return self.payload.get('kwargs') or {}


def _ts(value: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(value) if value else None


def check_payload(payload: dict[str, Any]) -> None:
    fn = payload.get('fn') if isinstance(payload, dict) else None
    if not isinstance(fn, str) or fn.count(':') != 1 or not all(fn.split(':')):
        raise ValueError(f'job payload needs "fn": "module:function", got {fn!r}')
    if not isinstance(payload.get('kwargs', {}), dict):
        raise ValueError('job payload "kwargs" must be an object')
    json.dumps(payload)


class JobQueue:
    """Jobs in one SQLite file. Safe to share between threads of one process."""

    def __init__(self, path: str, clock: Callable[[], dt.datetime] = dt.datetime.now, max_attempts: int = 3):
        self.path, self.clock, self.max_attempts = path, clock, max_attempts
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.executescript(SCHEMA)
        self._lock = threading.RLock()

    def close(self) -> None:
        self._db.close()

    def _now(self) -> str:
        return self.clock().isoformat()

    @staticmethod
    def _job(row: sqlite3.Row) -> Job:
        return Job(id=row['id'], room_id=row['room_id'], agent_id=row['agent_id'], kind=row['kind'],
                   payload=json.loads(row['payload']), state=row['state'], attempts=row['attempts'],
                   result=json.loads(row['result']) if row['result'] is not None else None, error=row['error'],
                   created_at=_ts(row['created_at']), started_at=_ts(row['started_at']),
                   finished_at=_ts(row['finished_at']))

    def submit(self, room_id: str, agent_id: str, kind: str, payload: dict[str, Any]) -> int:
        check_payload(payload)
        with self._lock:
            cur = self._db.execute(
                'INSERT INTO jobs (room_id, agent_id, kind, payload, created_at) VALUES (?, ?, ?, ?, ?)',
                (room_id, agent_id, kind, json.dumps(payload), self._now()))
            return int(cur.lastrowid)

    def get(self, job_id: int) -> Job | None:
        with self._lock:
            row = self._db.execute('SELECT * FROM jobs WHERE id = ?', (job_id,)).fetchone()
        return self._job(row) if row else None

    def claim(self, room_id: str | None = None) -> Job | None:
        """The oldest queued job (of `room_id`, if given), now running with one more attempt."""
        with self._lock:
            self._db.execute('BEGIN IMMEDIATE')
            try:
                sql = "SELECT id FROM jobs WHERE state = 'queued'" + (' AND room_id = ?' if room_id else '')
                row = self._db.execute(sql + ' ORDER BY id LIMIT 1', (room_id,) if room_id else ()).fetchone()
                if row is None:
                    self._db.execute('COMMIT')
                    return None
                self._db.execute("UPDATE jobs SET state = 'running', attempts = attempts + 1, started_at = ?, "
                                 'finished_at = NULL WHERE id = ?', (self._now(), row['id']))
                self._db.execute('COMMIT')
            except BaseException:
                self._db.execute('ROLLBACK')
                raise
            return self.get(row['id'])

    def complete(self, job_id: int, result: Any) -> None:
        with self._lock:
            self._db.execute("UPDATE jobs SET state = 'done', result = ?, error = NULL, finished_at = ? WHERE id = ?",
                             (json.dumps(result), self._now(), job_id))

    def fail(self, job_id: int, error: str, retry: bool, max_attempts: int | None = None) -> str:
        """Record a failure. With `retry`, the job is queued again while it has attempts left.
        Returns the job's new state."""
        limit = max_attempts or self.max_attempts
        with self._lock:
            job = self.get(job_id)
            state = 'queued' if retry and job is not None and job.attempts < limit else 'failed'
            self._db.execute('UPDATE jobs SET state = ?, error = ?, finished_at = ? WHERE id = ?',
                             (state, error, self._now() if state == 'failed' else None, job_id))
        return state

    def compact(self, job_id: int) -> None:
        """Drop a harvested job's result and arguments, keeping its row (state, timings) for the counts."""
        with self._lock:
            row = self._db.execute('SELECT payload FROM jobs WHERE id = ?', (job_id,)).fetchone()
            if row is None:
                return
            fn = json.loads(row['payload']).get('fn')
            self._db.execute('UPDATE jobs SET result = NULL, payload = ? WHERE id = ?',
                             (json.dumps({'fn': fn, 'kwargs': {}}), job_id))

    def release(self, job_id: int) -> None:
        """Back to the queue without using up an attempt (the pool shut down under it)."""
        with self._lock:
            self._db.execute("UPDATE jobs SET state = 'queued', attempts = MAX(attempts - 1, 0), started_at = NULL "
                             "WHERE id = ? AND state = 'running'", (job_id,))

    def recover(self, max_attempts: int | None = None) -> int:
        """Jobs left running by a server that stopped without shutting down: queued again, or
        failed when out of attempts. Call before a pool starts. Returns how many there were."""
        with self._lock:
            ids = [r['id'] for r in self._db.execute("SELECT id FROM jobs WHERE state = 'running'")]
            for jid in ids:
                self.fail(jid, 'server stopped while the job was running', retry=True, max_attempts=max_attempts)
        return len(ids)

    def counts(self) -> dict[str, dict[str, int]]:
        """{room_id: {state: n}} for every room with a job."""
        out: dict[str, dict[str, int]] = {}
        with self._lock:
            rows = self._db.execute('SELECT room_id, state, COUNT(*) n FROM jobs GROUP BY room_id, state').fetchall()
        for r in rows:
            out.setdefault(r['room_id'], dict.fromkeys(STATES, 0))[r['state']] = r['n']
        return dict(sorted(out.items()))


# -- running a job -------------------------------------------------------------------------------

def resolve(path: str, allowed: tuple[str, ...]) -> Callable[..., Any]:
    module, _, name = path.partition(':')
    if not any(module == p.rstrip('.') or module.startswith(p) for p in allowed):
        raise PermissionError(f'module {module!r} is not allowed (allowed: {", ".join(allowed)})')
    return getattr(importlib.import_module(module), name)


def execute(fn: str, kwargs: dict[str, Any], allowed: tuple[str, ...]) -> tuple[str, Any]:
    """('done', result) or ('error', message). The result is checked to be JSON."""
    try:
        result = resolve(fn, allowed)(**kwargs)
    except Exception as e:  # noqa: BLE001 - reported as the job's error
        return 'error', f'{type(e).__name__}: {e}'
    try:
        return 'done', json.loads(json.dumps(result))
    except (TypeError, ValueError) as e:
        return 'error', f'result is not JSON: {e}'


class Worker(Protocol):
    job: Job | None

    def submit(self, job: Job) -> None: ...
    def poll(self) -> tuple[str, Any] | None: ...
    def stop(self) -> None: ...


class InlineWorker:
    """Runs each job in the calling process when it is submitted (tests, debugging)."""

    def __init__(self, allowed: tuple[str, ...] = DEFAULT_ALLOWED):
        self.allowed = allowed
        self.job: Job | None = None
        self._outcome: tuple[str, Any] | None = None

    def submit(self, job: Job) -> None:
        self.job = job
        self._outcome = execute(job.fn, job.kwargs, self.allowed)

    def poll(self) -> tuple[str, Any] | None:
        out, self._outcome = self._outcome, None
        if out is not None:
            self.job = None
        return out

    def stop(self) -> None:
        self.job = None


def _worker_main(conn, allowed: tuple[str, ...]) -> None:
    try:
        os.nice(10)
    except (AttributeError, OSError):
        pass
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            return
        if msg is None:
            return
        fn, kwargs = msg
        conn.send(execute(fn, kwargs, allowed))


class ProcessWorker:
    """One spawned process that runs one job at a time, sent over its own pipe."""

    def __init__(self, allowed: tuple[str, ...] = DEFAULT_ALLOWED):
        ctx = multiprocessing.get_context('spawn')
        self._conn, child = ctx.Pipe()
        self._proc = ctx.Process(target=_worker_main, args=(child, allowed), daemon=True, name='lab-worker')
        self._proc.start()
        child.close()
        self.job: Job | None = None

    def submit(self, job: Job) -> None:
        self.job = job
        self._conn.send((job.fn, job.kwargs))

    def poll(self) -> tuple[str, Any] | None:
        if self.job is None:
            return None
        try:
            if self._conn.poll():
                out = self._conn.recv()
                self.job = None
                return out
        except (EOFError, OSError):
            pass
        else:
            if self._proc.is_alive():
                return None
        self._proc.join(1)
        self.job = None
        return 'died', f'exit code {self._proc.exitcode}'

    def stop(self) -> None:
        if self._proc.is_alive() and self.job is None:
            try:
                self._conn.send(None)
            except OSError:
                pass
            self._proc.join(2)
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(2)
        self._conn.close()
        self.job = None


# -- the pool ------------------------------------------------------------------------------------

def in_quiet_hours(now: dt.time, hours: tuple[dt.time, dt.time] | None) -> bool:
    if not hours:
        return False
    start, end = hours
    return start <= now < end if start <= end else (now >= start or now < end)


class AdaptivePool:
    """Runs a `JobQueue` on worker processes, sized to the machine's headroom. Call `tick()`
    regularly (`run()` does, as a background task)."""

    POWER_EVERY = 60.0   # seconds between power-source checks (pmset is a subprocess)

    def __init__(self, queue: JobQueue, settings: ComputeSettings, sampler: Any = None,
                 power: Callable[[], str] = power_source, clock: Callable[[], dt.datetime] = dt.datetime.now,
                 worker_factory: Callable[[], Worker] | None = None,
                 allowed: tuple[str, ...] = DEFAULT_ALLOWED, grow_after: float = 30.0, shed_every: float = 15.0):
        self.queue, self.settings = queue, settings
        self.sampler = sampler or Sampler()
        self.power_fn, self.clock, self.allowed, self.grow_after = power, clock, allowed, grow_after
        self.shed_every = shed_every
        self._shed_at: dt.datetime | None = None
        self.worker_factory = worker_factory or (lambda: ProcessWorker(self.allowed))
        self.workers: list[Worker] = []
        self.draining: set[int] = set()        # id() of workers that take no new job
        self.shares: dict[str, float] = {}
        self.served: dict[str, int] = {}       # jobs started per room: breaks ties, so rooms take turns
        self.paused = False
        self.target = 1
        self.effective = 0
        self.hard_max = 1
        self.limited_by: str | None = None
        self._headroom = 'ok'
        self.load: Load | None = None
        self.power = 'unknown'
        self._power_at: dt.datetime | None = None
        self._ok_since: dt.datetime | None = None
        self.sampled_at: dt.datetime | None = None

    # -- controls

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def set_share(self, room_id: str, weight: float) -> None:
        if weight < 0:
            raise ValueError('a share cannot be negative')
        self.shares[room_id] = float(weight)

    # -- one scheduling step

    def tick(self) -> None:
        now = self.clock()
        self._harvest()
        self._size(now)
        counts = self.queue.counts()
        queued = {r: c['queued'] for r, c in counts.items() if c['queued']}
        busy = [w for w in self.workers if w.job is not None]
        # Grow only when the work outruns the workers.
        if queued and len(busy) >= self.effective and self._grow_ready(now):
            self.target = min(self.target + 1, self.hard_max)
            self._size(now, sample=False)
        self._shed(bool(queued))
        self._assign(queued)

    def _harvest(self) -> None:
        for w in list(self.workers):
            job = w.job
            if job is None:
                continue
            out = w.poll()
            if out is None:
                continue
            kind, value = out
            if kind == 'done':
                self.queue.complete(job.id, value)
            elif kind == 'error':
                self.queue.fail(job.id, value, retry=False, max_attempts=self.settings.max_attempts)
            else:
                self.queue.fail(job.id, f'worker died: {value}', retry=True, max_attempts=self.settings.max_attempts)
                self._remove(w)
                continue
            if id(w) in self.draining:
                self._remove(w)

    def _remove(self, w: Worker) -> None:
        w.stop()
        self.workers.remove(w)
        self.draining.discard(id(w))

    def _size(self, now: dt.datetime, sample: bool = True) -> None:
        if sample:
            self.load = self.sampler.sample()
            self.sampled_at = now
            if self._power_at is None or (now - self._power_at).total_seconds() >= self.POWER_EVERY:
                self.power = self.power_fn()
                self._power_at = now
            s, load = self.settings, self.load
            self.hard_max = s.max_workers or max(1, math.floor(load.cpus) - 1)
            ok = load.cpu_headroom >= s.min_cpu_headroom and load.mem_headroom >= s.min_mem_headroom
            critical = load.mem_headroom < s.min_mem_headroom / 2
            if ok:
                if self._ok_since is None:
                    self._ok_since = now
            else:
                self._ok_since = None
                if critical:
                    self.target = 0
                elif self._shed_at is None or (now - self._shed_at).total_seconds() >= self.shed_every:
                    self.target = max(1, self.target - 1)
                    self._shed_at = now
            self.target = min(self.target, self.hard_max)
            if ok and self.target == 0:
                self.target = 1
            self._headroom = 'ok' if ok else ('memory' if critical else 'headroom')
        s = self.settings
        cap, why = self.hard_max, None
        if self.paused:
            cap, why = 0, 'paused'
        elif s.pause_on_battery and self.power == 'battery':
            cap, why = 0, 'battery'
        elif in_quiet_hours(now.time(), s.quiet_hours) and s.quiet_max_workers < self.hard_max:
            cap, why = s.quiet_max_workers, 'quiet_hours'
        self.effective = min(self.target, cap)
        if why is None and self._headroom != 'ok':
            why = self._headroom
        self.limited_by = why

    def _grow_ready(self, now: dt.datetime) -> bool:
        if self._ok_since is None or self.target >= self.hard_max or self.limited_by:
            return False
        if (now - self._ok_since).total_seconds() >= self.grow_after:
            self._ok_since = now
            return True
        return False

    def _shed(self, have_work: bool) -> None:
        active = [w for w in self.workers if id(w) not in self.draining]
        excess = len(active) - (self.effective if have_work else 0)
        # Idle ones go first; then the most recently started jobs' workers drain.
        for w in sorted(active, key=lambda w: (w.job is not None, -w.job.id if w.job else 0)):
            if excess <= 0:
                break
            if w.job is None:
                self._remove(w)
            else:
                self.draining.add(id(w))
            excess -= 1
        # Workers that were draining but are needed again rejoin.
        active = [w for w in self.workers if id(w) not in self.draining]
        for w in [w for w in self.workers if id(w) in self.draining]:
            if have_work and len(active) < self.effective:
                self.draining.discard(id(w))
                active.append(w)

    def _assign(self, queued: dict[str, int]) -> None:
        if not queued or self.effective == 0:
            return
        running: dict[str, int] = {}
        for w in self.workers:
            if w.job is not None:
                running[w.job.room_id] = running.get(w.job.room_id, 0) + 1
        while queued:
            active = [w for w in self.workers if id(w) not in self.draining]
            idle = [w for w in active if w.job is None]
            if not idle:
                if len(active) >= self.effective:
                    return
                w = self.worker_factory()
                self.workers.append(w)
                idle = [w]
            rooms = set(queued) | set(running)
            total = sum(self.shares.get(r, 1.0) for r in rooms) or 1.0
            room = min(queued, key=lambda r: (running.get(r, 0) - self.shares.get(r, 1.0) / total * self.effective,
                                              self.served.get(r, 0) / (self.shares.get(r, 1.0) or 1e-9), r))
            job = self.queue.claim(room)
            if job is None:
                del queued[room]
                continue
            idle[0].submit(job)
            self.served[room] = self.served.get(room, 0) + 1
            running[room] = running.get(room, 0) + 1
            queued[room] -= 1
            if not queued[room]:
                del queued[room]

    # -- lifetime

    async def run(self, ctx: Any = None, interval: float = 2.0) -> None:
        """Background task: recover jobs a previous server left running, then tick forever."""
        self.queue.recover(self.settings.max_attempts)
        try:
            while True:
                self.tick()
                await asyncio.sleep(interval)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Stop every worker; jobs they were running go back to the queue with their attempt back."""
        for w in list(self.workers):
            if w.job is not None:
                self.queue.release(w.job.id)
            w.stop()
        self.workers.clear()
        self.draining.clear()

    def stats(self) -> dict[str, Any]:
        counts = self.queue.counts()
        running_here: dict[str, int] = {}
        for w in self.workers:
            if w.job is not None:
                running_here[w.job.room_id] = running_here.get(w.job.room_id, 0) + 1
        rooms = []
        for room in sorted(set(counts) | set(self.shares)):
            c = counts.get(room, dict.fromkeys(STATES, 0))
            rooms.append({'room_id': room, 'share': self.shares.get(room, 1.0), **c})
        total = {k: sum(c[k] for c in counts.values()) for k in STATES}
        q = self.settings.quiet_hours
        return {
            'enabled': True,
            'paused': self.paused,
            'limited_by': self.limited_by,
            'target': self.effective,
            'hard_max': self.hard_max,
            'workers': len(self.workers),
            'running': sum(running_here.values()),
            'queued': total['queued'],
            'done': total['done'],
            'failed': total['failed'],
            'rooms': rooms,
            'load': self.load.as_dict() if self.load else None,
            'power': self.power,
            'quiet_hours': f'{q[0]:%H:%M}-{q[1]:%H:%M}' if q else None,
            'min_cpu_headroom': self.settings.min_cpu_headroom,
            'min_mem_headroom': self.settings.min_mem_headroom,
            'sampled_at': self.sampled_at.astimezone() if self.sampled_at else None,
        }
