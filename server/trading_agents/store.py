"""The SQLite store (work package 2): a `TrialSource` backed by one database file.

Tables:
    trials  one row per trial seen by a refresh; `run` is the latest velez-run/v1 document exactly
            as the engine wrote it (NULL while the trial is waiting for its first complete day)
    marks   daily marks: (trial_id, date, equity, benchmark)
    trades  (trial_id, idx, trade): the run file's trade object as JSON
    events  the activity feed, numbered on the stream's seq counter
    meta    key/value: data_as_of (last complete day replayed), refreshed_at, late_for

The schema version is PRAGMA user_version; the schema is created on open. A connection is shared
across threads (API handlers run in a thread pool, refreshes in another thread), behind one lock.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import sqlite3
import threading
from typing import Any, Iterator, NamedTuple

from . import trials as T
from .models import Candidate, Event, Trade, Trial

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE trials (id TEXT PRIMARY KEY, run BLOB, updated_at TEXT NOT NULL);
CREATE TABLE marks (
    trial_id TEXT NOT NULL, date TEXT NOT NULL, equity REAL NOT NULL, benchmark REAL,
    PRIMARY KEY (trial_id, date));
CREATE TABLE trades (trial_id TEXT NOT NULL, idx INTEGER NOT NULL, trade TEXT NOT NULL, PRIMARY KEY (trial_id, idx));
CREATE TABLE events (
    seq INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL, trial_id TEXT, message TEXT NOT NULL);
"""


class Mark(NamedTuple):
    date: dt.date
    equity: float
    benchmark: float | None


class Store:
    def __init__(self, path: str, candidate_globs: tuple[str, ...] = T.CANDIDATE_GLOBS):
        self.path = path
        self.candidate_globs = candidate_globs
        self._cands = T.load_candidates(candidate_globs)
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        try:
            self._migrate()
        except Exception:
            self._con.close()
            raise
        self._tx_depth = 0

    def _migrate(self) -> None:
        version = self._con.execute('PRAGMA user_version').fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(f'{self.path}: schema version {version} is newer than this server ({SCHEMA_VERSION})')
        if version == 0:
            self._con.executescript('BEGIN;' + SCHEMA + f'PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;')

    def close(self) -> None:
        with self._lock:
            self._con.close()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """All writes inside commit together or not at all. Holds the lock, so readers see no half-state."""
        with self._lock:
            outer = self._tx_depth == 0
            if outer:
                self._con.execute('BEGIN IMMEDIATE')
            self._tx_depth += 1
            try:
                yield
            except BaseException:
                self._tx_depth -= 1
                if outer:
                    self._con.execute('ROLLBACK')
                raise
            self._tx_depth -= 1
            if outer:
                self._con.execute('COMMIT')

    def _all(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._con.execute(sql, args).fetchall()

    def _one(self, sql: str, args: tuple = ()) -> tuple | None:
        with self._lock:
            return self._con.execute(sql, args).fetchone()

    # -- writes (call inside transaction()) ------------------------------------------------------

    def put_run(self, tid: str, raw: bytes | None, updated_at: dt.datetime | None = None) -> None:
        at = (updated_at or dt.datetime.now(dt.timezone.utc)).isoformat()
        self._con.execute('INSERT INTO trials (id, run, updated_at) VALUES (?, ?, ?) '
                          'ON CONFLICT (id) DO UPDATE SET run = excluded.run, updated_at = excluded.updated_at',
                          (tid, raw, at))

    def put_marks(self, tid: str, marks: list[Mark]) -> None:
        self._con.executemany('INSERT OR REPLACE INTO marks (trial_id, date, equity, benchmark) VALUES (?, ?, ?, ?)',
                              [(tid, m.date.isoformat(), m.equity, m.benchmark) for m in marks])

    def delete_marks(self, tid: str, dates: list[dt.date]) -> None:
        self._con.executemany('DELETE FROM marks WHERE trial_id = ? AND date = ?', [(tid, d.isoformat()) for d in dates])

    def put_trade(self, tid: str, index: int, trade: dict[str, Any]) -> None:
        self._con.execute('INSERT OR REPLACE INTO trades (trial_id, idx, trade) VALUES (?, ?, ?)',
                          (tid, index, json.dumps(trade, sort_keys=True)))

    def delete_trades_from(self, tid: str, index: int) -> None:
        self._con.execute('DELETE FROM trades WHERE trial_id = ? AND idx >= ?', (tid, index))

    def add_event(self, e: Event) -> None:
        self._con.execute('INSERT INTO events (seq, ts, kind, trial_id, message) VALUES (?, ?, ?, ?, ?)',
                          (e.seq, e.ts.isoformat(), e.kind, e.trial_id, e.message))

    def set_meta(self, key: str, value: str | None) -> None:
        if value is None:
            self._con.execute('DELETE FROM meta WHERE key = ?', (key,))
        else:
            self._con.execute('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)', (key, value))

    # -- reads -----------------------------------------------------------------------------------

    def meta(self, key: str) -> str | None:
        row = self._one('SELECT value FROM meta WHERE key = ?', (key,))
        return row[0] if row else None

    def has_trial(self, tid: str) -> bool:
        return self._one('SELECT 1 FROM trials WHERE id = ?', (tid,)) is not None

    def marks(self, tid: str) -> list[Mark]:
        return [Mark(dt.date.fromisoformat(d), e, b)
                for d, e, b in self._all('SELECT date, equity, benchmark FROM marks WHERE trial_id = ? ORDER BY date',
                                         (tid,))]

    def stored_trades(self, tid: str) -> dict[int, dict[str, Any]]:
        """{index: the run file's trade object} as stored."""
        return {i: json.loads(t) for i, t in self._all('SELECT idx, trade FROM trades WHERE trial_id = ? ORDER BY idx',
                                                       (tid,))}

    def max_seq(self) -> int:
        return self._one('SELECT COALESCE(MAX(seq), 0) FROM events')[0]

    def candidate(self, tid: str) -> dict[str, Any] | None:
        return self._cands.get(tid)

    # -- TrialSource -----------------------------------------------------------------------------

    def trial_ids(self) -> list[str]:
        return list(self._cands)

    def run_bytes(self, tid: str) -> bytes | None:
        row = self._one('SELECT run FROM trials WHERE id = ?', (tid,))
        return bytes(row[0]) if row and row[0] is not None else None

    def _run(self, tid: str) -> dict[str, Any] | None:
        raw = self.run_bytes(tid)
        return json.loads(raw) if raw is not None else None

    def trial(self, tid: str) -> Trial | None:
        if tid not in self._cands:
            return None
        return T.build_trial(tid, self._cands[tid], self._run(tid), data_as_of=self.data_as_of())

    def trades(self, tid: str) -> list[Trade]:
        cand = self._cands.get(tid)
        if cand is None:
            return []
        return [Trade(trial_id=tid, index=i, symbol=T.trade_symbol(cand, i), **t)
                for i, t in self.stored_trades(tid).items()]

    def events(self) -> list[Event]:
        return [Event(seq=s, ts=dt.datetime.fromisoformat(ts), kind=k, trial_id=tid, message=m)
                for s, ts, k, tid, m in self._all('SELECT seq, ts, kind, trial_id, message FROM events ORDER BY seq')]

    def candidates(self) -> list[Candidate]:
        return [T.candidate_model(tid, c) for tid, c in self._cands.items()]

    def data_as_of(self) -> dt.date | None:
        v = self.meta('data_as_of')
        return dt.date.fromisoformat(v) if v else None
