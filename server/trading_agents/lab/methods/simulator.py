"""The perp simulator the lab's own families (mean reversion, breakout) trade through.

One position at a time on one USD-M perpetual. A family's `decide(i, side, held)` is called at the
close of every bar i inside the window, after any funding due by then, with the current side
(-1, 0, 1) and bars held, and returns None to do nothing or (side, size) to move to that side with a
notional of `size` x equity. Rules:

  * Fills at the bar's close price. Fee + slippage are charged per side on notional (entry notional
    when opening, position value when closing), so a round trip at a flat price loses exactly
    2 x (fee + slippage) x notional; `costs.scale` multiplies both.
  * Funding (when `costs.funding`): a print at time tf is paid by the position held over tf, i.e.
    after the previous close and up to this close, valued at this close: side x value x rate, so a
    long pays a positive rate and a short receives it.
  * Daily marks at the last bar of each UTC day: cash plus the open position's unrealised P&L.
    The first point is the starting capital, dated the day before the window.
  * An account marked at or below zero is closed out and stops trading.
  * A position still open at the end of the window stays open (exit fields None), as in the
    vendored engines.

Trades come out in velez-run/v1 shape: entry/exit time (the fill bar's close), side, prices,
notional, fee (fees and slippage, both sides), pnl (price P&L net of fees and slippage) and funding
(paid, separately).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from ..types import Costs, Window
from .base import CAPITAL, DAY_MS, INTERVAL_MS, iso_day, iso_time, ms, parse_time  # noqa: F401  (re-exported)

Decide = Callable[[int, int, int], 'tuple[int, float] | None']


@dataclass
class Result:
    equity: list[list]
    trades: list[dict]
    day_closes: list[float]            # close at each equity point (the first is the close before the window)
    a: int                             # first bar of the window
    e: int                             # one past its last bar
    extra: dict = field(default_factory=dict)


def resample(a: np.ndarray, bar_ms: int, out_ms: int) -> np.ndarray:
    """Bars of `bar_ms` into whole periods of `out_ms` (as velez_gate.resample does for 5m bars)."""
    if out_ms == bar_ms:
        return a
    g = (a[:, 0] // out_ms).astype(np.int64)
    starts = np.r_[0, np.nonzero(np.diff(g))[0] + 1]
    ends = np.r_[starts[1:], len(a)]
    return np.column_stack([g[starts] * out_ms, a[starts, 1], np.maximum.reduceat(a[:, 2], starts),
                            np.minimum.reduceat(a[:, 3], starts), a[ends - 1, 4],
                            np.add.reduceat(a[:, 5], starts), np.add.reduceat(a[:, 6], starts)])


def window_bounds(t: np.ndarray, window: Window) -> tuple[int, int]:
    a = int(np.searchsorted(t, ms(window.start)))
    e = int(np.searchsorted(t, ms(window.end)))
    if e <= a:
        raise ValueError(f'no bars in {window}')
    return a, e


class Book:
    def __init__(self, costs: Costs, capital: float = CAPITAL):
        self.rate = (costs.fee + costs.slippage) * costs.scale
        self.cash = capital
        self.side = 0
        self.notional = 0.0
        self.entry = 0.0
        self.held = 0
        self.trade = None
        self.trades: list[dict] = []

    def unrealised(self, price):
        return self.notional * (price / self.entry - 1) * self.side if self.side else 0.0

    def equity(self, price):
        return self.cash + self.unrealised(price)

    def open(self, side, notional, price, t_ms):
        cost = notional * self.rate
        self.cash -= cost
        self.side, self.notional, self.entry, self.held = side, notional, price, 0
        self.trade = dict(entry_time=iso_time(t_ms), exit_time=None, side='long' if side > 0 else 'short',
                          entry_price=float(price), exit_price=None, notional=float(notional), fee=cost,
                          pnl=None, funding=0.0)
        self.trades.append(self.trade)

    def close(self, price, t_ms):
        gain = self.unrealised(price)
        cost = self.notional * price / self.entry * self.rate
        self.cash += gain - cost
        tr = self.trade
        tr.update(exit_time=iso_time(t_ms), exit_price=float(price), fee=tr['fee'] + cost)
        tr['pnl'] = gain - tr['fee']
        self.side, self.notional, self.entry, self.trade = 0, 0.0, 0.0, None

    def fund(self, rate, price):
        amount = self.side * self.notional * price / self.entry * rate
        self.cash -= amount
        self.trade['funding'] += amount


def run(bars: np.ndarray, bar_ms: int, window: Window, costs: Costs, prints: np.ndarray | None,
        decide: Decide, capital: float = CAPITAL) -> Result:
    t, c = bars[:, 0], bars[:, 4]
    a, e = window_bounds(t, window)
    book = Book(costs, capital)
    f = prints if (costs.funding and prints is not None and len(prints)) else np.zeros((0, 2))
    q = int(np.searchsorted(f[:, 0], t[a], side='right')) if len(f) else 0    # prints before the window are not ours
    equity = [[iso_day(ms(window.start) - DAY_MS), float(capital)]]
    closes = [float(c[a - 1]) if a > 0 else float(bars[a, 1])]
    dead = False
    for i in range(a, e):
        close_ms = t[i] + bar_ms
        price = c[i]
        while q < len(f) and f[q, 0] <= close_ms:
            if book.side:
                book.fund(float(f[q, 1]), price)
            q += 1
        if book.side:
            book.held += 1
        if not dead and book.equity(price) <= 0:
            if book.side:
                book.close(price, close_ms)
            dead = True
        if not dead:
            want = decide(i, book.side, book.held)
            if want is not None:
                side, size = int(want[0]), float(want[1])
                if side != book.side:
                    if book.side:
                        book.close(price, close_ms)
                    eq = book.equity(price)
                    if side and size > 0 and eq > 0:
                        book.open(side, eq * size, price, close_ms)
        if i == e - 1 or iso_day(t[i + 1]) != iso_day(t[i]):
            equity.append([iso_day(t[i]), max(float(book.equity(price)), 0.0)])
            closes.append(float(price))
    return Result(equity, book.trades, closes, a, e, dict(wiped_out=dead))


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    """out[i] = std(x[i-n+1 .. i]) (NaN before n values); each window is computed on its own, so causal."""
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = np.lib.stride_tricks.sliding_window_view(x, n).std(axis=1)
    return out


def rolling_mean(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = np.lib.stride_tricks.sliding_window_view(x, n).mean(axis=1)
    return out


def realised_vol(c: np.ndarray, n: int, bar_ms: int) -> np.ndarray:
    """Annualised std of the last n log returns up to and including bar i."""
    lr = np.r_[np.nan, np.diff(np.log(c))]
    v = rolling_std(lr, n)
    return v * np.sqrt(365 * DAY_MS / bar_ms)


def vol_size(vol: float, target: float, max_lev: float) -> float:
    if not np.isfinite(vol) or vol <= 0:
        return 0.0
    return float(min(max_lev, target / vol))
