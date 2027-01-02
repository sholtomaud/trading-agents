"""The graduation gate and freezing (docs/rooms-plan.md, work package 12; decision 2).

When an agent's best candidate by validation qualifies ([lab] min_validation_sharpe and
min_validation_trades), the room scores it once on the test window (`TrialLedger.record_test`
refuses a second score of the same candidate) and applies velez-agent's gate, all after full costs:

    test Sharpe >= [lab] gate_min_sharpe (1.0)
    test trades >= [lab] gate_min_trades (30)
    total return beats buy-and-hold of the same market over the same window, net of the same costs

With [lab] gate_max_luck set (the .ini default is 0.10) a fourth rule allows for how many candidates have had a final
test: the chance that the best of that many strategies with no edge looks this good must be at most gate_max_luck.
A wider search therefore needs a better result, and testing until something passes does not work.

The deflated Sharpe ratio of the test-window equity is recorded with every verdict, with the
number of trials the room has run (N) and the variance of their daily Sharpe: the evidence a
reader needs to discount luck. Every verdict is kept, pass or fail.

A candidate that passes is frozen into `graduates`: family, parameters, symbols, the code hash of
its method, the data cut-off (the end of the test window) and the windows. It never changes again.
Graduates join a floor as forward paper trials (floor v2, work package 13); that forward period is
the only place their results count as evidence. Until then the API lists them.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any

from . import metrics as _metrics
from .ledger import TestWindowUsed, TrialLedger
from .types import Trial

FLOOR_OF_FAMILY = {'carry': 'market_neutral'}

SCHEMA = """
CREATE TABLE IF NOT EXISTS gate_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    room_id TEXT NOT NULL,
    trial_id INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    reasons TEXT NOT NULL,
    metrics TEXT,
    deflated_sharpe REAL,
    luck_sharpe REAL,
    n_trials INTEGER NOT NULL,
    sharpe_variance REAL NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS gate_results_agent ON gate_results (agent_id);
CREATE TABLE IF NOT EXISTS graduates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL UNIQUE,
    room_id TEXT NOT NULL,
    floor TEXT NOT NULL,
    family TEXT NOT NULL,
    params TEXT NOT NULL,
    symbols TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    data_cutoff TEXT NOT NULL,
    windows TEXT NOT NULL,
    validation TEXT NOT NULL,
    test TEXT NOT NULL,
    deflated_sharpe REAL,
    n_trials INTEGER NOT NULL,
    gate_id INTEGER NOT NULL,
    trial_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""


def floor_of(family: str, params: dict | None = None) -> str:
    """The floor a strategy trades on. An explorer chooses for itself whether it hedges, so its parameters decide."""
    if params and params.get('hedged') is True:
        return 'market_neutral'
    return FLOOR_OF_FAMILY.get(family, 'directional')


def _f(x, fmt='.2f'):
    """A number for a reason's text, with a real minus sign (U+2212) as the UI shows numbers."""
    return format(x, fmt).replace('-', '\u2212') if isinstance(x, (int, float)) else 'n/a'


def judge(m: dict[str, Any], min_sharpe: float = 1.0, min_trades: int = 30, luck: float | None = None, tests: int = 1,
          max_luck: float = 0.0) -> tuple[bool, list[dict]]:
    """velez-agent's gate on test-window metrics (after full costs): (passed, one reason per rule). `luck` is
    metrics.chance_of_luck after `tests` final tests, judged when `max_luck` is above 0."""
    sharpe, trades = m.get('sharpe'), m.get('trades')
    ret, bh = m.get('total_return'), m.get('buy_and_hold_return')
    rules = [
        dict(rule='sharpe', passed=sharpe is not None and sharpe >= min_sharpe, value=sharpe, threshold=min_sharpe,
             text=f'Test Sharpe {_f(sharpe)} {"≥" if sharpe is not None and sharpe >= min_sharpe else "<"} '
                  f'{min_sharpe:.2f}'),
        dict(rule='trades', passed=trades is not None and trades >= min_trades, value=trades, threshold=min_trades,
             text=f'{trades if trades is not None else "n/a"} test trades '
                  f'{"≥" if trades is not None and trades >= min_trades else "<"} {min_trades}'),
        dict(rule='buy_and_hold', passed=ret is not None and bh is not None and ret > bh, value=ret, threshold=bh,
             text=f'Return {_f(ret, "+.2%")} {"beats" if ret is not None and bh is not None and ret > bh else "does not beat"}'
                  f' buy-and-hold {_f(bh, "+.2%")}'),
    ]
    if max_luck > 0:
        ok = luck is not None and luck <= max_luck
        rules.append(dict(rule='luck', passed=ok, value=luck, threshold=max_luck,
                          text=f'{_f(luck, ".0%")} chance that luck alone does this well in {tests} final test{"" if tests == 1 else "s"}, '
                               + (f'at most {max_luck:.0%} allowed' if ok else f'more than the {max_luck:.0%} allowed')))
    return all(r['passed'] for r in rules), rules


class Gate:
    def __init__(self, path: str, ledger: TrialLedger, min_sharpe: float = 1.0, min_trades: int = 30,
                 max_luck: float = 0.0):
        self.ledger, self.min_sharpe, self.min_trades, self.max_luck = ledger, min_sharpe, min_trades, max_luck
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        if path != ':memory:':
            self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    def record(self, trial: Trial, result: dict[str, Any], test_window, windows: dict, now: str) -> dict:
        """Apply the gate to the test-window `result` of `trial` (the validation trial of the candidate).

        `result` is one entry of `work.evaluate`'s results: `evals.test` with metrics and equity, or
        `error` / `missing`. Returns the verdict as stored."""
        room = trial.room_id
        n = self.ledger.count(room_id=room)
        var = self.ledger.sharpe_variance(room)
        m, dsr, luck = None, None, None
        if 'evals' in result:
            ev = result['evals']['test']
            m = ev['metrics']
            try:
                self.ledger.record_test(trial.id, m)
            except TestWindowUsed:
                passed, reasons = False, [dict(rule='once', passed=False, value=None, threshold=None,
                                               text='This candidate was already scored on the test window')]
            else:
                tests = self.ledger.count_tests()
                passed, reasons = judge(m, self.min_sharpe, self.min_trades, _metrics.chance_of_luck(ev['equity'], tests),
                                        tests, self.max_luck)
                dsr, luck = _metrics.deflated_sharpe(ev['equity'], max(n, 1), var)
        else:
            why = result.get('error') or ('missing data: ' + ', '.join(result.get('missing') or []))
            passed, reasons = False, [dict(rule='data', passed=False, value=None, threshold=None,
                                           text=f'Could not be scored on the test window: {why}')]
        with self._lock, self.db:
            cur = self.db.execute(
                'INSERT INTO gate_results (agent_id, room_id, trial_id, passed, reasons, metrics, deflated_sharpe,'
                ' luck_sharpe, n_trials, sharpe_variance, window_start, window_end, created_at)'
                ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (trial.agent_id, room, trial.id, int(passed), json.dumps(reasons), json.dumps(m) if m else None,
                 dsr, luck, n, var, test_window.start.isoformat(), test_window.end.isoformat(), now))
            gate_id = int(cur.lastrowid)
            if passed:
                self.db.execute(
                    'INSERT INTO graduates (agent_id, room_id, floor, family, params, symbols, code_hash, data_cutoff,'
                    ' windows, validation, test, deflated_sharpe, n_trials, gate_id, trial_id, created_at)'
                    ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (trial.agent_id, room, floor_of(trial.family, trial.params), trial.family, json.dumps(trial.params),
                     json.dumps(list(trial.symbols)), trial.code_hash, test_window.end.isoformat(),
                     json.dumps(windows), json.dumps(trial.metrics), json.dumps(m), dsr, n, gate_id, trial.id, now))
        return self.result(gate_id)

    # -- reading

    @staticmethod
    def _gate(r) -> dict:
        return dict(id=r['id'], agent_id=r['agent_id'], room_id=r['room_id'], trial_id=r['trial_id'],
                    passed=bool(r['passed']), reasons=json.loads(r['reasons']),
                    metrics=json.loads(r['metrics']) if r['metrics'] else None, deflated_sharpe=r['deflated_sharpe'],
                    luck_sharpe=r['luck_sharpe'], n_trials=r['n_trials'], sharpe_variance=r['sharpe_variance'],
                    window={'kind': 'test', 'start': r['window_start'], 'end': r['window_end']},
                    created_at=r['created_at'])

    def result(self, gate_id: int) -> dict:
        with self._lock:
            return self._gate(self.db.execute('SELECT * FROM gate_results WHERE id = ?', (gate_id,)).fetchone())

    def results(self, agent_id: str | None = None, room_id: str | None = None) -> list[dict]:
        q, args = 'SELECT * FROM gate_results', []
        if agent_id:
            q, args = q + ' WHERE agent_id = ?', [agent_id]
        elif room_id:
            q, args = q + ' WHERE room_id = ?', [room_id]
        with self._lock:
            return [self._gate(r) for r in self.db.execute(q + ' ORDER BY id', args)]

    def counts(self, room_id: str) -> tuple[int, int]:
        """(gate verdicts, passes) of a room."""
        with self._lock:
            r = self.db.execute('SELECT COUNT(*), COALESCE(SUM(passed), 0) FROM gate_results WHERE room_id = ?',
                                (room_id,)).fetchone()
        return int(r[0]), int(r[1])

    @staticmethod
    def _graduate(r) -> dict:
        return dict(id=r['id'], agent_id=r['agent_id'], room_id=r['room_id'], floor=r['floor'], family=r['family'],
                    params=json.loads(r['params']), symbols=json.loads(r['symbols']), code_hash=r['code_hash'],
                    data_cutoff=r['data_cutoff'], windows=json.loads(r['windows']),
                    validation=json.loads(r['validation']), test=json.loads(r['test']),
                    deflated_sharpe=r['deflated_sharpe'], n_trials=r['n_trials'], trial_id=r['trial_id'],
                    created_at=r['created_at'])

    def graduates(self) -> list[dict]:
        with self._lock:
            return [self._graduate(r) for r in self.db.execute('SELECT * FROM graduates ORDER BY id')]

    def graduate(self, agent_id: str) -> dict | None:
        with self._lock:
            r = self.db.execute('SELECT * FROM graduates WHERE agent_id = ?', (agent_id,)).fetchone()
        return self._graduate(r) if r else None
