"""Step-by-step `trend` engine (vendor/velez_research/realdata/trend_gate.py), one daily close at a time.

`trend_gate._sim` decides at the close of day t (trend score from the 10/20/50/100/200-day returns,
scaled by a 30-day volatility target, traded only outside a rebalance band) and earns day t+1's
return. Here day t+1's return is applied when that close arrives, then the decision at t+1 is made.
Every float operation is done in the order `_sim` does it, so the run is the batch run bit for bit.

A decision made at the newest close is a trade straight away (`trades()`, and a `trade` change), but
the batch run, which stops at the last close, only lists it once the next close is in; `to_run()`
follows the batch.
"""
from __future__ import annotations

import math

import numpy as np

from .common import CAPITAL, DAY_MS, day_ms, describe, iso_day

LOOKBACKS = (10, 20, 50, 100, 200)
HISTORY = 201          # c[t - 200] is the oldest close a decision reads


def daily_closes(bars5m):
    """(T, C): the time and close of each UTC day's last 5m bar, as `trend_gate.daily` reads them."""
    a = np.asarray(bars5m)
    day = (a[:, 0] // DAY_MS).astype(np.int64)
    last = np.r_[np.nonzero(np.diff(day))[0], len(day) - 1]
    return np.ascontiguousarray(a[last, 0]), np.ascontiguousarray(a[last, 4])


def _params(g):
    th = math.tanh(g[5]) * 0.5
    k = 2 + 18 / (1 + math.exp(-g[6]))
    tv = 0.2 + 0.8 / (1 + math.exp(-g[7]))
    band = 0.05 + 0.45 / (1 + math.exp(-g[8]))
    wsum = 0.0
    for w in g[:5]:
        wsum += abs(w)
    return th, k, tv, band, wsum


class TrendStepper:
    engine = 'trend'

    def __init__(self, trial_id: str, candidate: dict, state: dict | None = None):
        self.trial_id = trial_id
        self.cand = candidate
        self.g = [float(x) for x in candidate['genome']]
        self.fee = float(candidate['fee'])
        self.start_ms = day_ms(candidate['trial_start'])
        self._p = _params(self.g)
        s = state or {}
        self.closes = list(s.get('closes', []))          # the last HISTORY closes
        self.last_t = s.get('last_t')                     # time of the newest close
        self.started = s.get('started', False)
        self.c0 = s.get('c0')                             # close at the trial's first day
        self.eq = s.get('eq', 1.0)                        # equity as a fraction of the capital
        self.pos = s.get('pos', 0.0)
        self.equity = [list(p) for p in s.get('equity', [])]
        self.bench = [list(p) for p in s.get('bench', [])]
        self.log = [list(r) for r in s.get('log', [])]   # [day index, t, close, exposure, traded, fee]
        self.day = s.get('day', -1)                       # index of the newest close since the trial start
        self.target = None                                # the BTC share the newest decision asked for

    # -- state

    def to_state(self) -> dict:
        return dict(trial_id=self.trial_id, closes=self.closes, last_t=self.last_t, started=self.started,
                    c0=self.c0, eq=self.eq, pos=self.pos, equity=self.equity, bench=self.bench,
                    log=self.log, day=self.day)

    @classmethod
    def from_state(cls, candidate: dict, state: dict) -> TrendStepper:
        return cls(state['trial_id'], candidate, state)

    # -- stepping

    def warm_up(self, days) -> None:
        """Feed history (e.g. the 260 days before the trial) once; only the last 201 closes are kept."""
        for d in days:
            self.step(d)

    def step(self, bar) -> list[dict]:
        """One complete UTC day: (t_ms of its last 5m bar, close). Returns the changes it caused."""
        t, c = int(bar[0]), float(bar[1])
        if self.last_t is not None and t // DAY_MS <= self.last_t // DAY_MS:
            raise ValueError(f'{self.trial_id}: day {iso_day(t)} is not after {iso_day(self.last_t)}')
        changes = []
        if not self.started and t >= self.start_ms:
            if len(self.closes) < HISTORY:
                raise ValueError(f'{self.trial_id}: trial starts with {len(self.closes)} days of history; '
                                 f'{HISTORY - 1} are needed')
            self.started, self.c0, self.day = True, c, -1
        if self.started:
            self.day += 1
            if self.day > 0:
                self.eq *= 1 + self.pos * (c / self.closes[-1] - 1)
            date = iso_day(t)
            self.equity.append([date, round(float(self.eq * CAPITAL), 2)])
            self.bench.append([date, round(CAPITAL * float(c / self.c0), 2)])
            changes.append(dict(type='mark', trial_id=self.trial_id, date=date,
                                equity=self.equity[-1][1], benchmark=self.bench[-1][1]))
        self.closes.append(c)
        del self.closes[:-HISTORY]
        self.last_t = t
        if self.started:
            trade = self._decide(t, c)
            if trade:
                changes.append(dict(type='trade', trial_id=self.trial_id, index=len(self.log) - 1, trade=trade))
        return changes

    def _decide(self, t, c):
        g, cl = self.g, self.closes
        th, k, tv, band, wsum = self._p
        n = len(cl) - 1                                    # cl[n] is today's close
        s = 0.0
        for i, lb in enumerate(LOOKBACKS):
            s += g[i] * math.tanh((c / cl[n - lb] - 1) * 5)
        s /= (wsum + 1e-9)
        raw = 1 / (1 + math.exp(-k * (s - th)))
        m = 0.0
        v = 0.0
        for j in range(n - 29, n + 1):
            r = math.log(cl[j] / cl[j - 1])
            m += r
            v += r * r
        m /= 30
        vol = math.sqrt(max(v / 30 - m * m, 1e-12) * 365)
        target = self.target = min(1.0, raw * min(1.0, tv / vol))
        if abs(target - self.pos) > band:
            traded = abs(target - self.pos) * self.eq
            cost = self.eq * abs(target - self.pos) * self.fee
            self.eq -= cost
            self.pos = target
            self.log.append([self.day, t, c, target, traded, cost])
            return self._trade(self.log[-1])
        return None

    # -- views

    @staticmethod
    def _trade(r):
        _, t, c, target, traded, cost = r
        return dict(entry_time=iso_day(t) + 'T23:59:59Z', exit_time=None, side='long',
                    entry_price=round(float(c), 2), exit_price=None,
                    notional=round(float(traded * CAPITAL), 2), fee=round(float(cost * CAPITAL), 2), pnl=None,
                    exposure_after=round(float(target), 3))

    def marks(self) -> list:
        return [list(p) for p in self.equity]

    def trades(self) -> list[dict]:
        """Every rebalance so far, including one decided at the newest close."""
        return [self._trade(r) for r in self.log]

    @property
    def band(self) -> float:
        """How far `target` must be from what it holds before it trades."""
        return self._p[3]

    def position(self) -> dict | None:
        """State after the newest close: exposure going into the next day, and equity after any
        rebalance fee charged at that close (the day's mark is taken before it)."""
        if not self.started:
            return None
        return dict(trial_id=self.trial_id, date=self.equity[-1][0], exposure=self.pos,
                    equity=round(float(self.eq * CAPITAL), 2), close=self.closes[-1])

    def to_run(self) -> dict | None:
        """The velez-run/v1 document `paper.py one` writes from the same days, or None before 3 days."""
        if len(self.equity) < 3:
            return None
        c = self.cand
        # the batch replays up to the newest close but decides only on the days before it
        trades = [self._trade(r) for r in self.log if r[0] < self.day]
        # marks are taken at each close before that close's rebalance, as the batch marks them
        equity = [list(p) for p in self.equity]
        run = {'schema': 'velez-run/v1', 'strategy': c['name'], 'description': describe(c),
               'config': dict(design='trend + volatility target, BTC or cash', bar='1d', fee=self.fee, lev=1),
               'window': {'kind': 'forward', 'start': equity[0][0], 'end': equity[-1][0]},
               'start_capital': CAPITAL, 'equity': equity,
               'benchmark': {'name': 'BTC buy-and-hold', 'equity': [list(p) for p in self.bench]},
               'trades': trades, 'trials': None}
        run['trial'] = dict(start=c['trial_start'], planned_days=c['trial_days'], frozen_on=c['frozen_on'])
        return run
