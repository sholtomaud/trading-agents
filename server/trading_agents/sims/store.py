"""Batches of simulations on disk, in a SQLite file of their own (<data dir>/sims.sqlite3).

Nothing here is read by the live fund, its pool, its ledger or its events, and nothing of theirs is written. The
worker process of a run writes its own row as it goes, so a run can be watched while it trains and trades.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading
import zlib
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    start      TEXT NOT NULL,
    state      TEXT NOT NULL,
    plan       TEXT NOT NULL,
    settings   TEXT NOT NULL,
    history    TEXT,
    error      TEXT,
    job_id     INTEGER,
    began_at   TEXT,
    ended_at   TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    batch_id   INTEGER NOT NULL,
    n          INTEGER NOT NULL,
    seed       INTEGER NOT NULL,
    state      TEXT NOT NULL,
    day        INTEGER NOT NULL DEFAULT 0,
    trials     INTEGER NOT NULL DEFAULT 0,
    graduates  INTEGER NOT NULL DEFAULT 0,
    summary    TEXT,
    curve      TEXT,
    replay     BLOB,
    error      TEXT,
    job_id     INTEGER,
    PRIMARY KEY (batch_id, n)
);
"""
ACTIVE = ('preparing', 'running')         # batch states with work left; the others: done, stopped, failed


class Stopped(Exception):
    """The owner stopped (or deleted) the batch this run belongs to."""


class SimStore:
    def __init__(self, path: str):
        self.path = path
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self._db = sqlite3.connect(path, timeout=30, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.executescript(SCHEMA)
        self._lock = threading.RLock()

    def close(self) -> None:
        self._db.close()

    def _all(self, sql: str, *args) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _do(self, sql: str, *args) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    # -- batches

    def add_batch(self, plan: dict, settings: dict, start: dt.date, now: dt.datetime, seeds: list[int]) -> int:
        with self._lock:
            self._db.execute('BEGIN IMMEDIATE')
            try:
                cur = self._db.execute('INSERT INTO batches (created_at, start, state, plan, settings) VALUES (?, ?, ?, ?, ?)',
                                       (now.isoformat(), start.isoformat(), 'preparing', json.dumps(plan), json.dumps(settings)))
                self._db.executemany('INSERT INTO runs (batch_id, n, seed, state) VALUES (?, ?, ?, ?)',
                                     [(cur.lastrowid, i + 1, s, 'queued') for i, s in enumerate(seeds)])
                self._db.execute('COMMIT')
            except BaseException:
                self._db.execute('ROLLBACK')
                raise
            return int(cur.lastrowid)

    @staticmethod
    def _batch(r: sqlite3.Row) -> dict[str, Any]:
        return dict(r, plan=json.loads(r['plan']), settings=json.loads(r['settings']),
                    history=json.loads(r['history']) if r['history'] else None)

    def batch(self, batch_id: int) -> dict | None:
        rows = self._all('SELECT * FROM batches WHERE id = ?', batch_id)
        return self._batch(rows[0]) if rows else None

    def batches(self, active: bool = False) -> list[dict]:
        rows = [self._batch(r) for r in self._all('SELECT * FROM batches ORDER BY id DESC')]
        return [b for b in rows if b['state'] in ACTIVE] if active else rows

    def update_batch(self, batch_id: int, **kw) -> None:
        if 'history' in kw:
            kw['history'] = json.dumps(kw['history'])
        self._do(f'UPDATE batches SET {", ".join(f"{k} = ?" for k in kw)} WHERE id = ?', *kw.values(), batch_id)

    def delete(self, batch_id: int) -> None:
        with self._lock:
            self._do('DELETE FROM runs WHERE batch_id = ?', batch_id)
            self._do('DELETE FROM batches WHERE id = ?', batch_id)

    # -- runs

    def runs(self, batch_id: int) -> list[dict]:
        rows = self._all('SELECT batch_id, n, seed, state, day, trials, graduates, summary, curve, error, job_id FROM runs '
                         'WHERE batch_id = ? ORDER BY n', batch_id)
        return [dict(r, summary=json.loads(r['summary']) if r['summary'] else None,
                     curve=json.loads(r['curve']) if r['curve'] else []) for r in rows]

    def update_run(self, batch_id: int, n: int, **kw) -> None:
        self._do(f'UPDATE runs SET {", ".join(f"{k} = ?" for k in kw)} WHERE batch_id = ? AND n = ?', *kw.values(), batch_id, n)

    def progress(self, batch_id: int, n: int, day: int, trials: int, graduates: int) -> None:
        """A run's worker reports in. Raises Stopped when the batch is no longer wanted."""
        if not self._do("UPDATE runs SET state = 'running', day = ?, trials = ?, graduates = ? WHERE batch_id = ? AND n = ? "
                        "AND state IN ('queued', 'running')", day, trials, graduates, batch_id, n):
            raise Stopped(f'simulation {batch_id}/{n} was stopped')

    def finish(self, batch_id: int, n: int, summary: dict, curve: list, replay: dict) -> None:
        self._do("UPDATE runs SET state = 'done', summary = ?, curve = ?, replay = ? WHERE batch_id = ? AND n = ? "
                 "AND state = 'running'", json.dumps(summary), json.dumps(curve),
                 zlib.compress(json.dumps(replay).encode()), batch_id, n)

    def stop_runs(self, batch_id: int) -> None:
        self._do("UPDATE runs SET state = 'stopped' WHERE batch_id = ? AND state IN ('queued', 'running')", batch_id)

    def replay(self, batch_id: int, n: int) -> dict | None:
        rows = self._all('SELECT replay FROM runs WHERE batch_id = ? AND n = ? AND replay IS NOT NULL', batch_id, n)
        return json.loads(zlib.decompress(rows[0]['replay'])) if rows else None
