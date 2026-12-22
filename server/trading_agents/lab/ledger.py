"""The trial ledger: every configuration any agent evaluates, pass or fail, in SQLite (stdlib).

AGENTS.md: count your trials. Rooms append a `Trial` for every train and validation evaluation; the
counts and the variance of the Sharpe across a room's trials feed the deflated Sharpe ratio of
whatever the room reports. The test window is different: it is scored once per candidate through
`record_test`, which refuses a second score of the same candidate (same family, parameters, symbols
and code hash), and `append` refuses test-window trials so nothing can go around that rule.

One connection per process; WAL mode and a busy timeout let job processes write side by side.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import threading
from typing import Any

import numpy as np

from .types import Trial, Window

SCHEMA = """
CREATE TABLE IF NOT EXISTS trials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    room_id TEXT NOT NULL,
    family TEXT NOT NULL,
    params TEXT NOT NULL,
    symbols TEXT NOT NULL,
    window_kind TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    metrics TEXT NOT NULL,
    sharpe REAL,
    sharpe_daily REAL,
    behaviour TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    candidate TEXT NOT NULL,
    created_at TEXT NOT NULL,
    extra TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trials_room ON trials (room_id, window_kind);
CREATE INDEX IF NOT EXISTS trials_agent ON trials (agent_id);
CREATE INDEX IF NOT EXISTS trials_candidate ON trials (candidate);
CREATE TABLE IF NOT EXISTS test_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate TEXT NOT NULL UNIQUE,
    trial_id INTEGER NOT NULL REFERENCES trials (id),
    room_id TEXT NOT NULL,
    metrics TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class TestWindowUsed(RuntimeError):
    """The candidate has already been scored on its test window."""


def _json(x) -> str:
    def default(o):
        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, (dt.date, dt.datetime)):
            return o.isoformat()
        raise TypeError(f'not JSON serialisable: {type(o).__name__}')
    return json.dumps(x, sort_keys=True, default=default, allow_nan=True)


def candidate_key(trial: Trial) -> str:
    """Identity of a candidate: what it would trade, not when or by whom it was evaluated."""
    blob = _json(dict(family=trial.family, params=trial.params, symbols=list(trial.symbols), code_hash=trial.code_hash))
    return hashlib.sha256(blob.encode()).hexdigest()


class TrialLedger:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        if path != ':memory:':
            self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        self.db.close()

    # ------------------------------------------------------------------ writing

    def append(self, trial: Trial) -> int:
        """Store one evaluated trial and return its id (also set on `trial.id`)."""
        if trial.window.kind == 'test':
            raise ValueError('test-window scores go through record_test, once per candidate')
        m = trial.metrics
        row = (trial.agent_id, trial.room_id, trial.family, _json(trial.params), _json(list(trial.symbols)),
               trial.window.kind, trial.window.start.isoformat(), trial.window.end.isoformat(), _json(m),
               _num(m.get('sharpe')), _num(m.get('sharpe_daily')), _json(list(trial.behaviour)), trial.code_hash,
               candidate_key(trial), trial.created_at.isoformat(), _json(trial.extra))
        with self._lock, self.db:
            cur = self.db.execute(
                'INSERT INTO trials (agent_id, room_id, family, params, symbols, window_kind, window_start, window_end,'
                ' metrics, sharpe, sharpe_daily, behaviour, code_hash, candidate, created_at, extra)'
                ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', row)
        trial.id = int(cur.lastrowid)
        return trial.id

    def record_test(self, trial_id: int, metrics: dict[str, Any]) -> int:
        """Record the one test-window score of the candidate behind `trial_id`; a second one raises TestWindowUsed."""
        r = self.db.execute('SELECT candidate, room_id FROM trials WHERE id = ?', (trial_id,)).fetchone()
        if r is None:
            raise KeyError(trial_id)
        try:
            with self._lock, self.db:
                cur = self.db.execute('INSERT INTO test_results (candidate, trial_id, room_id, metrics, created_at)'
                                      ' VALUES (?, ?, ?, ?, ?)',
                                      (r['candidate'], trial_id, r['room_id'], _json(metrics),
                                       dt.datetime.now(dt.timezone.utc).isoformat()))
        except sqlite3.IntegrityError:
            raise TestWindowUsed(f'trial {trial_id}: its candidate was already scored on the test window') from None
        return int(cur.lastrowid)

    # ------------------------------------------------------------------ reading

    def get(self, trial_id: int) -> Trial:
        r = self.db.execute('SELECT * FROM trials WHERE id = ?', (trial_id,)).fetchone()
        if r is None:
            raise KeyError(trial_id)
        return _trial(r)

    def trials(self, *, agent_id=None, room_id=None, family=None, kind=None) -> list[Trial]:
        where, args = _where(agent_id=agent_id, room_id=room_id, family=family, window_kind=kind)
        return [_trial(r) for r in self.db.execute(f'SELECT * FROM trials{where} ORDER BY id', args)]

    def count(self, *, agent_id=None, room_id=None, family=None, kind=None) -> int:
        where, args = _where(agent_id=agent_id, room_id=room_id, family=family, window_kind=kind)
        return int(self.db.execute(f'SELECT COUNT(*) FROM trials{where}', args).fetchone()[0])

    def count_tests(self, *, room_id=None) -> int:
        where, args = _where(room_id=room_id)
        return int(self.db.execute(f'SELECT COUNT(*) FROM test_results{where}', args).fetchone()[0])

    def sharpe_variance(self, room_id: str, *, kind=None, annualised: bool = False) -> float:
        """Sample variance of the Sharpe across the room's trials: daily units (for deflated Sharpe) by default."""
        where, args = _where(room_id=room_id, window_kind=kind)
        col = 'sharpe' if annualised else 'sharpe_daily'
        xs = [r[0] for r in self.db.execute(f'SELECT {col} FROM trials{where}', args) if r[0] is not None]
        return float(np.var(xs, ddof=1)) if len(xs) > 1 else 0.0

    def best_by_validation(self, *, room_id=None, agent_id=None, family=None, limit: int = 1) -> list[Trial]:
        """Validation trials, highest validation Sharpe first."""
        where, args = _where(room_id=room_id, agent_id=agent_id, family=family, window_kind='validation')
        q = f'SELECT * FROM trials{where} AND sharpe IS NOT NULL ORDER BY sharpe DESC, id LIMIT ?'
        return [_trial(r) for r in self.db.execute(q, args + [int(limit)])]

    def test_result(self, trial_id: int) -> dict | None:
        """The test-window score recorded for this trial's candidate, if any."""
        r = self.db.execute('SELECT t.* FROM test_results t JOIN trials c ON c.candidate = t.candidate WHERE c.id = ?',
                            (trial_id,)).fetchone()
        if r is None:
            return None
        return dict(id=r['id'], trial_id=r['trial_id'], metrics=json.loads(r['metrics']), created_at=r['created_at'])


    # ------------------------------------------------------------------ candidates (issue #10)

    CANDIDATE_SORTS = {
        # Unvalidated candidates last; a backtest order for finding candidates, never a rank.
        'validation': 'c.validation_sharpe IS NULL, c.validation_sharpe DESC, c.train_sharpe IS NULL, '
                      'c.train_sharpe DESC, c.id',
        'train': 'c.train_sharpe IS NULL, c.train_sharpe DESC, c.id',
        'newest': 'c.last_at DESC, c.id DESC',
        'oldest': 'c.id',
    }

    def candidates_page(self, *, room_id=None, family=None, agent_id=None, tested: bool | None = None,
                        validated: bool | None = None, sort: str = 'validation', limit: int = 50,
                        offset: int = 0) -> tuple[int, list[dict]]:
        """Every distinct configuration scored (a candidate), one row each, a page at a time.

        A candidate's id is its first trial's id. It carries its train and validation Sharpe (null if
        it never reached validation), how many evaluations it had, and whether its test window was
        spent. Filters on room, family and agent apply to its evaluations.
        """
        if sort not in self.CANDIDATE_SORTS:
            raise ValueError(f'unknown sort {sort!r}')
        where, args = _where(room_id=room_id, family=family, agent_id=agent_id)
        outer = []
        if tested is not None:
            outer.append('tr.id IS NOT NULL' if tested else 'tr.id IS NULL')
        if validated is not None:
            outer.append('c.validation_sharpe IS NOT NULL' if validated else 'c.validation_sharpe IS NULL')
        outer_sql = (' WHERE ' + ' AND '.join(outer)) if outer else ''
        base = (
            'WITH c AS (SELECT candidate, MIN(id) AS id,'
            " MAX(CASE WHEN window_kind = 'train' THEN sharpe END) AS train_sharpe,"
            " MAX(CASE WHEN window_kind = 'validation' THEN sharpe END) AS validation_sharpe,"
            ' COUNT(*) AS evaluations, MAX(created_at) AS last_at'
            f' FROM trials{where} GROUP BY candidate)'
            ' SELECT c.*, t.agent_id, t.room_id, t.family, t.params, t.symbols, t.created_at,'
            ' tr.id AS test_id FROM c JOIN trials t ON t.id = c.id'
            f' LEFT JOIN test_results tr ON tr.candidate = c.candidate{outer_sql}')
        total = int(self.db.execute(f'SELECT COUNT(*) FROM ({base})', args).fetchone()[0])
        q = f'{base} ORDER BY {self.CANDIDATE_SORTS[sort]} LIMIT ? OFFSET ?'
        rows = [dict(id=int(r['id']), candidate=r['candidate'], agent_id=r['agent_id'], room_id=r['room_id'],
                     family=r['family'], params=json.loads(r['params']), symbols=json.loads(r['symbols']),
                     train_sharpe=_num(r['train_sharpe']), validation_sharpe=_num(r['validation_sharpe']),
                     evaluations=int(r['evaluations']), tested=r['test_id'] is not None,
                     created_at=r['created_at'], last_at=r['last_at'])
                for r in self.db.execute(q, args + [int(limit), int(offset)])]
        return total, rows

    def evaluations(self, trial_id: int) -> list[Trial]:
        """Every evaluation of the candidate behind `trial_id`, oldest first."""
        r = self.db.execute('SELECT candidate FROM trials WHERE id = ?', (trial_id,)).fetchone()
        if r is None:
            raise KeyError(trial_id)
        return [_trial(x) for x in self.db.execute('SELECT * FROM trials WHERE candidate = ? ORDER BY id',
                                                   (r['candidate'],))]

def _num(x):
    return float(x) if x is not None and np.isfinite(x) else None


def _where(**kw):
    parts, args = [], []
    for k, v in kw.items():
        if v is not None:
            parts.append(f'{k} = ?')
            args.append(v)
    return (' WHERE ' + ' AND '.join(parts)) if parts else ' WHERE 1 = 1', args


def _trial(r) -> Trial:
    return Trial(agent_id=r['agent_id'], room_id=r['room_id'], family=r['family'], params=json.loads(r['params']),
                 symbols=tuple(json.loads(r['symbols'])),
                 window=Window(r['window_kind'], dt.date.fromisoformat(r['window_start']), dt.date.fromisoformat(r['window_end'])),
                 metrics=json.loads(r['metrics']), behaviour=tuple(json.loads(r['behaviour'])), code_hash=r['code_hash'],
                 created_at=dt.datetime.fromisoformat(r['created_at']), id=int(r['id']), extra=json.loads(r['extra']))
