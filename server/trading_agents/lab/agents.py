"""Trainee agents: one learner each, a method family and a small search state, kept in SQLite.

An agent runs a (1 + lambda) search (docs/rooms-plan.md, "How an agent learns"):

    generation 0    lambda random configurations of its family (`Method.sample`)
    generation g    lambda mutations of its parent (`Method.mutate`)

Each generation is one pool job (`work.generation`): every child on the train window, the child
with the best selection fitness (train Sharpe plus the room's novelty bonus) on the validation
window. The child replaces the parent when its fitness is at least the parent's. The best
validation candidate so far is what the graduation gate tests (gate.py).

Hundreds of agents are cheap: an agent is a row (its RNG is derived from its seed and generation,
so the search state is a few numbers and the parent's parameters), there are no per-agent threads
or processes, and the pool is the only concurrency. Parameters are rounded to 6 decimals when they
are made, so what is evaluated, stored and frozen is the same thing, and the ledger stays small.

States: idle (waiting for its next step, or for data), searching (a generation is queued or
running), evaluating (its best candidate is on the test window), graduated (passed the gate and
frozen), struck (sent back from a floor; floor v2), retired (culled for stagnation).
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
from dataclasses import asdict, dataclass, fields
from typing import Any

import numpy as np

STATES = ('idle', 'searching', 'evaluating', 'graduated', 'struck', 'retired')
ACTIVE = ('idle', 'searching', 'evaluating')
DECIMALS = 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY,
    idx INTEGER NOT NULL,
    name TEXT NOT NULL,
    floor TEXT NOT NULL,
    families TEXT NOT NULL,
    universe TEXT NOT NULL,
    share REAL NOT NULL,
    seed INTEGER NOT NULL,
    spawned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL,
    family TEXT NOT NULL,
    seed INTEGER NOT NULL,
    state TEXT NOT NULL,
    generation INTEGER NOT NULL,
    parent TEXT,
    parent_fitness REAL,
    best_train REAL,
    best_validation REAL,
    best_validation_trial INTEGER,
    best_validation_trades INTEGER,
    tested_trial INTEGER,
    stagnant INTEGER NOT NULL,
    trials INTEGER NOT NULL,
    strikes INTEGER NOT NULL,
    job_id INTEGER,
    note TEXT,
    retired_reason TEXT,
    next_step_at TEXT,
    created_at TEXT NOT NULL,
    last_activity TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS agents_room_state ON agents (room_id, state);
CREATE TABLE IF NOT EXISTS generations (
    agent_id TEXT NOT NULL,
    generation INTEGER NOT NULL,
    best_train REAL,
    median_train REAL,
    validation REAL,
    best_validation REAL,
    evaluated INTEGER NOT NULL,
    novel INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, generation)
);
CREATE TABLE IF NOT EXISTS archive (
    room_id TEXT NOT NULL,
    cell TEXT NOT NULL,
    fitness REAL NOT NULL,
    trial_id INTEGER NOT NULL,
    agent_id TEXT NOT NULL,
    PRIMARY KEY (room_id, cell)
);
"""


def tidy(x: Any) -> Any:
    """Parameters with floats rounded to DECIMALS (numpy scalars made plain)."""
    if isinstance(x, dict):
        return {k: tidy(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [tidy(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return round(float(x), DECIMALS) + 0.0
    return x


@dataclass
class Agent:
    id: str
    room_id: str
    family: str
    seed: int
    state: str = 'idle'
    generation: int = 0
    parent: dict | None = None
    parent_fitness: float | None = None
    best_train: float | None = None
    best_validation: float | None = None
    best_validation_trial: int | None = None
    best_validation_trades: int | None = None
    tested_trial: int | None = None
    stagnant: int = 0
    trials: int = 0
    strikes: int = 0
    job_id: int | None = None
    note: str | None = None
    retired_reason: str | None = None
    next_step_at: str | None = None
    created_at: str = ''
    last_activity: str = ''

    def rng(self, purpose: int = 0) -> np.random.Generator:
        return np.random.default_rng([self.seed, self.generation, purpose])


def propose(agent: Agent, method, children: int) -> list[dict]:
    """The candidates of the agent's next generation (deterministic in its seed and generation)."""
    rng = agent.rng()
    if agent.parent is None:
        return [tidy(method.sample(rng)) for _ in range(children)]
    return [tidy(method.mutate(agent.parent, rng)) for _ in range(children)]


_COLS = [f.name for f in fields(Agent)]


def _row(a: Agent) -> tuple:
    d = asdict(a)
    d['parent'] = json.dumps(d['parent']) if d['parent'] is not None else None
    return tuple(d[c] for c in _COLS)


def _agent(r: sqlite3.Row) -> Agent:
    d = {c: r[c] for c in _COLS}
    d['parent'] = json.loads(d['parent']) if d['parent'] else None
    return Agent(**d)


SORTS = {
    'validation': 'best_validation IS NULL, best_validation DESC, id',
    'train': 'best_train IS NULL, best_train DESC, id',
    'trials': 'trials DESC, id',
    'generation': 'generation DESC, id',
    'activity': 'last_activity DESC, id',
    'id': 'id',
}


class AgentStore:
    """Rooms, agents, their training curves and the rooms' archives, in the lab's SQLite file."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        if path != ':memory:':
            self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # -- rooms

    def add_room(self, room: dict) -> None:
        with self._lock, self.db:
            self.db.execute('INSERT INTO rooms (id, idx, name, floor, families, universe, share, seed, created_at)'
                            ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                            (room['id'], room['index'], room['name'], room['floor'], json.dumps(room['families']),
                             json.dumps(room['universe']), room['share'], room['seed'], room['created_at']))

    def rooms(self) -> list[dict]:
        with self._lock:
            rows = self.db.execute('SELECT * FROM rooms ORDER BY idx').fetchall()
        return [dict(id=r['id'], index=r['idx'], name=r['name'], floor=r['floor'],
                     families=tuple(json.loads(r['families'])), universe=tuple(json.loads(r['universe'])),
                     share=r['share'], seed=r['seed'], spawned=r['spawned'], created_at=r['created_at'])
                for r in rows]

    def next_serial(self, room_id: str) -> int:
        with self._lock, self.db:
            self.db.execute('UPDATE rooms SET spawned = spawned + 1 WHERE id = ?', (room_id,))
            return int(self.db.execute('SELECT spawned FROM rooms WHERE id = ?', (room_id,)).fetchone()[0])

    # -- agents

    def add(self, a: Agent) -> None:
        with self._lock, self.db:
            self.db.execute(f'INSERT INTO agents ({", ".join(_COLS)}) VALUES ({", ".join("?" * len(_COLS))})', _row(a))

    def save(self, a: Agent) -> None:
        with self._lock, self.db:
            self.db.execute(f'UPDATE agents SET {", ".join(c + " = ?" for c in _COLS[1:])} WHERE id = ?',
                            _row(a)[1:] + (a.id,))

    def get(self, agent_id: str) -> Agent | None:
        with self._lock:
            r = self.db.execute('SELECT * FROM agents WHERE id = ?', (agent_id,)).fetchone()
        return _agent(r) if r else None

    def agents(self, *, room_id: str | None = None, state: str | None = None) -> list[Agent]:
        where, args = _where(room_id=room_id, state=state)
        with self._lock:
            return [_agent(r) for r in self.db.execute(f'SELECT * FROM agents{where} ORDER BY id', args)]

    def page(self, *, room_id=None, state=None, family=None, sort='validation', limit=100, offset=0
             ) -> tuple[int, list[Agent]]:
        if sort not in SORTS:
            raise ValueError(f'sort {sort!r}: expected one of {", ".join(SORTS)}')
        where, args = _where(room_id=room_id, state=state, family=family)
        with self._lock:
            total = int(self.db.execute(f'SELECT COUNT(*) FROM agents{where}', args).fetchone()[0])
            rows = self.db.execute(f'SELECT * FROM agents{where} ORDER BY {SORTS[sort]} LIMIT ? OFFSET ?',
                                   args + [int(limit), int(offset)]).fetchall()
        return total, [_agent(r) for r in rows]

    def counts(self, room_id: str | None = None) -> dict[str, int]:
        where, args = _where(room_id=room_id)
        out = dict.fromkeys(STATES, 0)
        with self._lock:
            for r in self.db.execute(f'SELECT state, COUNT(*) n FROM agents{where} GROUP BY state', args):
                out[r['state']] = r['n']
        return out

    def families(self) -> list[str]:
        with self._lock:
            return [r[0] for r in self.db.execute('SELECT DISTINCT family FROM agents ORDER BY family')]

    # -- training curves

    def add_generation(self, agent_id: str, row: dict) -> None:
        with self._lock, self.db:
            self.db.execute('INSERT OR REPLACE INTO generations (agent_id, generation, best_train, median_train,'
                            ' validation, best_validation, evaluated, novel, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                            (agent_id, row['generation'], row['best_train'], row['median_train'], row['validation'],
                             row['best_validation'], row['evaluated'], row['novel'], row['created_at']))

    def median_validation(self, room_id: str) -> dict[str, float]:
        """{agent id: median of its generations' validation Sharpes} for the room's agents that have any."""
        with self._lock:
            rows = self.db.execute('SELECT g.agent_id, g.validation FROM generations g JOIN agents a ON a.id = g.agent_id'
                                   ' WHERE a.room_id = ? AND g.validation IS NOT NULL', (room_id,)).fetchall()
        by: dict[str, list[float]] = {}
        for agent_id, v in rows:
            by.setdefault(agent_id, []).append(float(v))
        return {k: float(np.median(v)) for k, v in by.items()}

    def curve(self, agent_id: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute('SELECT * FROM generations WHERE agent_id = ? ORDER BY generation',
                                   (agent_id,)).fetchall()
        return [{k: r[k] for k in r.keys() if k != 'agent_id'} for r in rows]

    # -- the rooms' diversity archives

    def filled(self, room_id: str) -> set[str]:
        with self._lock:
            return {r[0] for r in self.db.execute('SELECT cell FROM archive WHERE room_id = ?', (room_id,))}

    def offer(self, room_id: str, cell: str, fitness: float, trial_id: int, agent_id: str) -> bool:
        """Keep the candidate if its cell is empty or it beats the cell's elite."""
        with self._lock, self.db:
            r = self.db.execute('SELECT fitness FROM archive WHERE room_id = ? AND cell = ?', (room_id, cell)).fetchone()
            if r is not None and r[0] >= fitness:
                return False
            self.db.execute('INSERT OR REPLACE INTO archive (room_id, cell, fitness, trial_id, agent_id)'
                            ' VALUES (?, ?, ?, ?, ?)', (room_id, cell, fitness, trial_id, agent_id))
            return True

    def archive_size(self, room_id: str) -> int:
        with self._lock:
            return int(self.db.execute('SELECT COUNT(*) FROM archive WHERE room_id = ?', (room_id,)).fetchone()[0])


def _where(**kw):
    parts, args = [], []
    for k, v in kw.items():
        if v is not None:
            parts.append(f'{k} = ?')
            args.append(v)
    return (' WHERE ' + ' AND '.join(parts)) if parts else '', args


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).isoformat().replace('+00:00', 'Z')
