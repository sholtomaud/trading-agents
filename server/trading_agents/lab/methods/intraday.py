"""Shared plumbing of the families that decide on bars shorter than an hour: signals, simulator, evaluation.

A minute-bar window holds about a million bars, too many to ask `decide` about one by one. A family here
computes its signals for every bar at once (`Signals`), and `run` visits only the bars where something
happens: entries, exits, funding prints and the last bar of each day. The rules and the arithmetic are the
bar-by-bar simulator's (simulator.py, whose `Book` does the accounting): fills at the close of the bar
decided on, full fees and slippage per side, funding on the open position. tests/test_lab_methods_intraday.py
checks that both give the same trades and the same equity.

Signals are causal: the value at bar i uses bars up to i only.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

import numpy as np

from .. import metrics as _metrics
from ..types import Costs, Window
from . import simulator as S
from .base import CAPITAL, DAY_MS, Choice, Evaluation, Float, Int, Needs, SpaceMethod, iso_day, ms

BAR_MS = {'1m': 60_000, '3m': 180_000, '5m': 300_000, '15m': 900_000, '30m': 1_800_000}
INTERVALS = tuple(BAR_MS)
# History loaded before a window: the longest warm-up (780 bars of 30 minutes, 17 days) and 4 spare days.
LEAD_DAYS = 21
MAX_WARMUP = 780


@dataclass
class Signals:
    entry: np.ndarray                                     # -1, 0 or 1 per bar: the side to open when flat
    size: np.ndarray                                      # notional over equity per bar; 0 opens nothing
    hold: int                                             # closed after this many bars at the latest
    exit_at: Callable[[int, int, int], 'int | None']      # (entry bar, side, last bar) -> first bar to close at


def first(mask: np.ndarray, start: int) -> int | None:
    """The bar of the first True, `mask` starting at bar `start`."""
    if not len(mask):
        return None
    k = int(mask.argmax())
    return start + k if mask[k] else None


def run(bars: np.ndarray, bar_ms: int, window: Window, costs: Costs, prints: np.ndarray | None, sig: Signals,
        capital: float = CAPITAL) -> S.Result:
    t, c = bars[:, 0], bars[:, 4]
    a, e = S.window_bounds(t, window)
    book = S.Book(costs, capital)
    day = (t[a:e] // DAY_MS).astype(np.int64)
    ends = a + np.r_[np.nonzero(np.diff(day))[0], e - a - 1]          # the last bar of each day
    marks = np.empty(len(ends))
    f = prints if (costs.funding and prints is not None and len(prints)) else np.zeros((0, 2))
    due = np.searchsorted(t + bar_ms, f[:, 0])                        # the bar at whose close a print is charged
    entries = a + np.nonzero((sig.entry[a:e] != 0) & (sig.size[a:e] > 0))[0]
    dead = False

    def mark(lo, hi):
        """Equity at the day ends in [lo, hi), over which cash and position do not change."""
        k = slice(*np.searchsorted(ends, (lo, hi)))
        marks[k] = np.maximum(book.equity(c[ends[k]]), 0.0)

    cur, free = a, a                                  # state unchanged since `cur`; may open from `free`
    while True:
        n = int(np.searchsorted(entries, free))
        if not dead and cur > a and book.cash <= 0 and cur + 1 < e:
            dead = True                               # the closing costs took the rest
        if dead or n == len(entries):
            mark(cur, e)
            break
        i = int(entries[n])
        mark(cur, i)
        side = int(sig.entry[i])
        book.open(side, book.equity(c[i]) * float(sig.size[i]), c[i], t[i] + bar_ms)
        last = min(i + sig.hold, e - 1)
        out = sig.exit_at(i, side, last)
        if out is None and i + sig.hold <= e - 1:
            out = i + sig.hold
        stop = e - 1 if out is None else out
        q, q1 = np.searchsorted(due, (i + 1, stop + 1))
        s = i
        while True:                                   # from one funding print to the next
            while q < q1 and due[q] == s:
                book.fund(float(f[q, 1]), c[s])
                q += 1
            nxt = int(due[q]) if q < q1 else stop + 1
            lo = max(s, i + 1)
            broke = first(book.equity(c[lo:nxt]) <= 0, lo)
            if broke is not None:
                dead, out = True, broke
                break
            if nxt > stop:
                break
            mark(s, nxt)
            s = nxt
        if out is None:
            mark(s, e)
            break
        mark(s, out)
        book.close(c[out], t[out] + bar_ms)
        cur, free = out, out + 1
    closes = [float(c[a - 1]) if a > 0 else float(bars[a, 1])] + [float(x) for x in c[ends]]
    equity = [[iso_day(ms(window.start) - DAY_MS), float(capital)]] + [[iso_day(t[k]), float(v)]
                                                                      for k, v in zip(ends, marks)]
    return S.Result(equity, book.trades, closes, a, e, dict(wiped_out=dead))


# ----------------------------------------------------------------------------- causal rolling statistics, O(n)

def rolling_sum(x: np.ndarray, n: int) -> np.ndarray:
    """out[i] = sum(x[i-n+1 .. i]), NaN before n values."""
    s = np.r_[0.0, np.cumsum(x)]
    out = np.full(len(x), np.nan)
    out[n - 1:] = s[n:] - s[:-n]
    return out


def prior_max(x: np.ndarray, n: int) -> np.ndarray:
    """out[i] = max(x[i-n .. i-1]), NaN before n values: two overlapping blocks of a power of two."""
    out = np.full(len(x), np.nan)
    if len(x) <= n:
        return out
    m, w = x, 1
    while 2 * w <= n:
        m = np.maximum(m[:-w], m[w:])
        w *= 2
    out[n:] = np.maximum(m[:len(x) - n], m[n - w:n - w + len(x) - n])
    return out


def prior_min(x: np.ndarray, n: int) -> np.ndarray:
    return -prior_max(-x, n)


def lagged_return(c: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(c), np.nan)
    out[n:] = c[n:] / c[:-n] - 1
    return out


def bar_vol(c: np.ndarray, n: int) -> np.ndarray:
    """Standard deviation of the last n one-bar log returns up to and including bar i; NaN when they are flat."""
    r = np.r_[0.0, np.diff(np.log(c))]
    var = rolling_sum(r * r, n) / n - (rolling_sum(r, n) / n) ** 2
    var[:n] = np.nan
    return np.sqrt(np.where(var > 1e-14, var, np.nan))


# ----------------------------------------------------------------------------- the families' base

class IntradayMethod(SpaceMethod):
    """A family trading one USD-M perpetual on its own 1 to 30 minute bars, funding charged."""
    helpers = (os.path.abspath(S.__file__), os.path.abspath(__file__))
    lead_days = LEAD_DAYS             # history the loaders read before a window (lab/work.py, live/engines.py)
    common = dict(interval=Choice(INTERVALS), vol_lookback=Int(60, 720), vol_target=Float(0.1, 1.0),
                  max_lev=Float(0.25, 3.0), direction=Choice(('both', 'long')))

    def needs(self, params):
        return Needs(bars=((params['symbol'], params['interval'], 'perp'),), funding=(params['symbol'],))

    def warmup(self, params) -> int:
        """Bars needed before the window's first decision, at most MAX_WARMUP."""
        raise NotImplementedError

    def signals(self, params, data) -> Signals:
        raise NotImplementedError

    def sized(self, params, side: np.ndarray, sd: np.ndarray, hold: int, exit_at) -> Signals:
        """Signals sized as the hourly families are: equity x min(max_lev, vol_target / realised vol)."""
        if params['direction'] == 'long':
            side = np.where(side > 0, side, 0)
        annual = sd * np.sqrt(365 * DAY_MS / BAR_MS[params['interval']])
        size = np.nan_to_num(np.minimum(params['max_lev'], params['vol_target'] / annual), nan=0.0)
        return Signals(side.astype(np.int8), size, hold, exit_at)

    def evaluate(self, params, data, window: Window, costs: Costs) -> Evaluation:
        bar_ms = BAR_MS[params['interval']]
        bars = data.bars(params['symbol'], params['interval'], 'perp').data
        a, _ = S.window_bounds(bars[:, 0], window)
        if a < self.warmup(params):
            raise ValueError(f'{self.family}: {window.start} leaves {a} bars of history, {self.warmup(params)} needed')
        prints = data.funding(params['symbol']).data if costs.funding else None
        res = run(bars, bar_ms, window, costs, prints, self.signals(params, data))
        p0 = res.day_closes[0]
        bench = dict(name=f"{params['symbol']} perp buy-and-hold",
                     equity=[[d, CAPITAL * p / p0] for (d, _), p in zip(res.equity, res.day_closes)])
        m = _metrics.summarise(res.equity, res.trades, res.day_closes, costs)
        config = dict(symbol=params['symbol'], market='perp', interval=params['interval'], fee=costs.fee,
                      slippage=costs.slippage, cost_scale=costs.scale, funding=costs.funding)
        return Evaluation(self.family, params, window, res.equity, res.trades, m, bench, config, res.extra)
