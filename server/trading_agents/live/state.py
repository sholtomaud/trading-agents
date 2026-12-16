"""SQLite state for the incremental engines.

One table per engine (`live_velez_gate`, `live_trend`, `live_carry`), one row per trial id. A row
holds the stepper's whole state as JSON. Python writes a float with `repr`, the shortest string that
reads back to the same double, so state round-trips bit for bit; NaN and infinities are written as
JSON's `NaN`/`Infinity` extensions, which `json.loads` reads back.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import numpy as np

ENGINES = ('velez_gate', 'trend', 'carry')
STATE_VERSION = 1


def _plain(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f'not JSON serialisable: {type(o).__name__}')


def _floats(o):
    # np.float64 subclasses float; store it as a plain float so it reads back as one.
    if isinstance(o, float):
        return float(o)
    if isinstance(o, dict):
        return {k: _floats(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_floats(v) for v in o]
    return o


def dumps(obj) -> str:
    return json.dumps(_floats(obj), default=_plain, allow_nan=True, separators=(',', ':'))


def loads(text: str):
    return json.loads(text)


def _table(engine: str) -> str:
    if engine not in ENGINES:
        raise ValueError(f'unknown engine {engine!r}; expected one of {ENGINES}')
    return f'live_{engine}'


class LiveStore:
    """The steppers' state in one SQLite file. Use as a context manager, or call close()."""

    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path)
        with self.conn:
            for e in ENGINES:
                self.conn.execute(f'create table if not exists {_table(e)} ('
                                  'trial_id text primary key, version integer not null, '
                                  'updated_at text not null, state text not null)')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def save_state(self, engine: str, trial_id: str, state: dict) -> None:
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
        with self.conn:
            self.conn.execute(f'insert or replace into {_table(engine)} (trial_id, version, updated_at, state) '
                              'values (?, ?, ?, ?)', (trial_id, STATE_VERSION, now, dumps(state)))

    def load_state(self, engine: str, trial_id: str) -> dict | None:
        row = self.conn.execute(f'select version, state from {_table(engine)} where trial_id = ?',
                                (trial_id,)).fetchone()
        if row is None:
            return None
        if row[0] != STATE_VERSION:
            raise ValueError(f'{engine}/{trial_id}: state version {row[0]}, this code reads {STATE_VERSION}')
        return loads(row[1])

    def trial_ids(self, engine: str) -> list[str]:
        return [r[0] for r in self.conn.execute(f'select trial_id from {_table(engine)} order by trial_id')]

    def save(self, stepper) -> None:
        """Save a stepper (anything with `engine`, `trial_id` and `to_state()`)."""
        self.save_state(stepper.engine, stepper.trial_id, stepper.to_state())
