"""The CEO's SQLite file ([ceo] db, default <data dir>/ceo.sqlite3).

    directives    every directive as issued; rows are never updated or deleted
    revocations   when a directive was revoked (one row per directive, written once)
    breaches      directive breaches: raised, and cleared when the condition no longer holds
    alerts        headline alerts: raised when an indicator enters warn or critical, cleared when it leaves
    runway_runs   every runway forecast, with the fund day it was run on
    snapshots     the headline's indicator values, one row per UTC day (for the trend arrows)
    meter         metered real costs (LLM tokens, compute), one row per charge
    settings      what the settings forms saved (settings_form.py): one row per save, never edited
    meta          key/value
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS directives (
    id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, scope_kind TEXT NOT NULL, scope_id TEXT,
    params TEXT NOT NULL, reason TEXT NOT NULL, issued_at TEXT NOT NULL, expires_at TEXT);
CREATE TABLE IF NOT EXISTS revocations (directive_id INTEGER PRIMARY KEY, revoked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS breaches (
    id INTEGER PRIMARY KEY AUTOINCREMENT, directive_id INTEGER NOT NULL, key TEXT NOT NULL, ts TEXT NOT NULL,
    message TEXT NOT NULL, cleared_at TEXT);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, level TEXT NOT NULL, indicator TEXT,
    message TEXT NOT NULL, cleared_at TEXT);
CREATE TABLE IF NOT EXISTS runway_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT NOT NULL, day TEXT NOT NULL, as_of TEXT, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots (day TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meter (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, usd REAL NOT NULL, what TEXT);
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, saved_at TEXT NOT NULL, grp TEXT NOT NULL, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS capital_flows (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, usd REAL NOT NULL, note TEXT NOT NULL);
"""


def parse_ts(x: str | None) -> dt.datetime | None:
    if not x:
        return None
    t = dt.datetime.fromisoformat(str(x).replace('Z', '+00:00'))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def iso(t: dt.datetime | None) -> str | None:
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat()


class CeoStore:
    def __init__(self, path: str):
        self.path = path
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        if path != ':memory:':
            self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        self.db.commit()
        self.lock = threading.RLock()
        self.version = 0     # bumped by every write that changes what directives are in force

    def close(self) -> None:
        self.db.close()

    def execute(self, sql: str, args: tuple = (), bump: bool = False) -> sqlite3.Cursor:
        with self.lock, self.db:
            cur = self.db.execute(sql, args)
            if bump:
                self.version += 1
            return cur

    def rows(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    # -- runway runs

    def add_run(self, run_at: dt.datetime, as_of: dt.date | None, doc: dict) -> None:
        self.execute('INSERT INTO runway_runs (run_at, day, as_of, doc) VALUES (?, ?, ?, ?)',
                     (iso(run_at), run_at.astimezone(dt.timezone.utc).date().isoformat(),
                      as_of.isoformat() if as_of else None, json.dumps(doc, default=str)))

    def runs(self, limit: int) -> list[dict]:
        return [dict(json.loads(r['doc']), _day=r['day'], _as_of=r['as_of'])
                for r in self.rows('SELECT * FROM runway_runs ORDER BY id DESC LIMIT ?', (limit,))]

    # -- snapshots

    def set_snapshot(self, day: dt.date, doc: dict) -> None:
        self.execute('INSERT OR REPLACE INTO snapshots (day, doc) VALUES (?, ?)', (day.isoformat(), json.dumps(doc)))

    def previous_snapshot(self, day: dt.date) -> dict | None:
        r = self.rows('SELECT doc FROM snapshots WHERE day < ? ORDER BY day DESC LIMIT 1', (day.isoformat(),))
        return json.loads(r[0]['doc']) if r else None

    # -- meter

    def charge(self, ts: dt.datetime, kind: str, usd: float, what: str | None) -> None:
        self.execute('INSERT INTO meter (ts, kind, usd, what) VALUES (?, ?, ?, ?)', (iso(ts), kind, float(usd), what))

    def charges(self) -> list[dict]:
        return [dict(ts=parse_ts(r['ts']), kind=r['kind'], usd=r['usd'], what=r['what'])
                for r in self.rows('SELECT * FROM meter ORDER BY id')]

    # -- settings

    def save_settings(self, ts: dt.datetime, group: str, values: dict) -> None:
        self.execute('INSERT INTO settings (saved_at, grp, doc) VALUES (?, ?, ?)', (iso(ts), group, json.dumps(values)),
                     bump=True)

    def settings_rows(self) -> list[dict]:
        return [dict(id=r['id'], saved_at=parse_ts(r['saved_at']), group=r['grp'], values=json.loads(r['doc']))
                for r in self.rows('SELECT * FROM settings ORDER BY id')]

    # -- meta

    def meta(self, key: str) -> str | None:
        r = self.rows('SELECT value FROM meta WHERE key = ?', (key,))
        return r[0][0] if r else None

    def set_meta(self, key: str, value: str) -> None:
        self.execute('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)', (key, value))

    def add_flow(self, ts: dt.datetime, usd: float, note: str) -> dict:
        """Money the owner put in (+) or took out (-). Rows are only ever added."""
        c = self.execute('INSERT INTO capital_flows (ts, usd, note) VALUES (?, ?, ?)', (iso(ts), float(usd), note))
        return self.flows_by_id(c.lastrowid)

    def flows_by_id(self, fid: int) -> dict:
        r = self.rows('SELECT * FROM capital_flows WHERE id = ?', (fid,))[0]
        return dict(id=r['id'], ts=parse_ts(r['ts']), usd=r['usd'], note=r['note'])

    def flows(self) -> list[dict]:
        """Oldest first."""
        return [dict(id=r['id'], ts=parse_ts(r['ts']), usd=r['usd'], note=r['note'])
                for r in self.rows('SELECT * FROM capital_flows ORDER BY ts, id')]
