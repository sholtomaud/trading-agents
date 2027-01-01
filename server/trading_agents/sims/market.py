"""Synthetic markets for simulations: recorded days in a new order, with some randomness on top.

`History` is what was recorded: hourly spot and perpetual bars and funding prints for a few coins, on a full
hourly grid. `World` is one made-up market drawn from it with a seed:

  * Days are taken in stretches (mean `block_days`) and put in a new order. Every coin takes the same stretch, so
    coins still move together, and a day keeps its shape, its volume, its perpetual premium and its funding.
  * Randomness: each coin gets a random walk of its own, `randomness` times its own hourly volatility, and each
    stretch is made calmer or wilder by a random factor. Spot and perpetual get the same walk.
  * The recorded days are first split in two. One unbroken part (`holdout`, placed at random) supplies the days
    the fund trades; the rest supplies the past the agents learn from. So an agent can't have memorised a day
    it later trades. (`held` names that part instead: the days after the ones agents trained on, training.py.) A strategy that was fitted to the recorded market itself has seen both (engine.py).
  * Trading starts at the last recorded price.

A World answers `bars` and `funding` like lab.data.SymbolCache, so the lab's own code runs on it unchanged.
Nothing computed on one is evidence that a strategy works (AGENTS.md, rule 2).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from ..lab.methods.simulator import resample
from ..lab.types import Bars, Funding
from .plan import SimPlan

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
STEP_MS = {'1h': HOUR_MS, '2h': 2 * HOUR_MS, '4h': 4 * HOUR_MS, '6h': 6 * HOUR_MS, '8h': 8 * HOUR_MS,
           '12h': 12 * HOUR_MS, '1d': DAY_MS}
MARKETS = ('spot', 'perp')


def day_ms(d: dt.date) -> int:
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def _date(ms: float) -> dt.date:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date()


@dataclass(frozen=True)
class History:
    symbols: tuple[str, ...]
    first: dt.date
    bars: dict[tuple[str, str], np.ndarray] = field(repr=False)     # (symbol, market): (days x 24, 7), no gaps
    funding: dict[str, np.ndarray] = field(repr=False)              # symbol: (n, 2) of (t_ms, rate)

    @property
    def days(self) -> int:
        return len(self.bars[self.symbols[0], 'spot']) // 24

    @property
    def last(self) -> dt.date:
        return self.first + dt.timedelta(days=self.days - 1)

    def save(self, path: str) -> None:
        arrays = {f'{m}_{s}': self.bars[s, m] for s in self.symbols for m in MARKETS}
        arrays |= {f'funding_{s}': self.funding[s] for s in self.symbols}
        with open(path, 'wb') as f:
            np.savez(f, symbols=np.array(self.symbols), first=np.array(self.first.isoformat()), **arrays)

    @classmethod
    def load(cls, path: str) -> 'History':
        with np.load(path, allow_pickle=False) as z:
            symbols = tuple(str(s) for s in z['symbols'])
            return cls(symbols, dt.date.fromisoformat(str(z['first'])),
                       {(s, m): z[f'{m}_{s}'] for s in symbols for m in MARKETS},
                       {s: z[f'funding_{s}'] for s in symbols})


def build_history(bars: Callable, funding: Callable, symbols, start: dt.date, end: dt.date) -> History:
    """`bars(symbol, '1h', market, start, end)` and `funding(symbol, start, end)` as SymbolCache answers them, cut
    to the whole days every series covers. An hour nobody recorded keeps the last price, with no volume."""
    raw = {(s, m): bars(s, '1h', m, start, end).data for s in symbols for m in MARKETS}
    prints = {s: funding(s, start, end).data for s in symbols}
    for name, a in [(f'{s} {m} prices', a) for (s, m), a in raw.items()] + [(f'{s} funding', a) for s, a in prints.items()]:
        if not len(a):
            raise ValueError(f'no {name} from {start} to {end}')
    series = list(raw.values()) + list(prints.values())
    first = max(start, max(_date(a[0, 0]) + dt.timedelta(days=int(a[0, 0] % DAY_MS >= 9 * HOUR_MS)) for a in series))
    stop = min(end, min(_date(a[-1, 0]) for a in series) + dt.timedelta(days=1))
    if (stop - first).days < 2:
        raise ValueError(f'the prices recorded for {", ".join(symbols)} do not overlap from {start} to {end}')
    lo, n = day_ms(first), (stop - first).days * 24
    out = {}
    for key, a in raw.items():
        i = ((a[:, 0] - lo) // HOUR_MS).astype(np.int64)
        ok = (i >= 0) & (i < n)
        grid = np.full((n, 7), np.nan)
        grid[i[ok]] = a[ok]
        known = np.isfinite(grid[:, 4])
        if not known[0]:
            grid[0, 1:5], grid[0, 5:] = grid[int(known.argmax()), 1], 0.0
            known[0] = True
        near = np.maximum.accumulate(np.where(known, np.arange(n), 0))
        gap = ~known
        grid[gap, 1:5] = grid[near[gap], 4][:, None]
        grid[gap, 5:] = 0.0
        grid[:, 0] = lo + np.arange(n) * HOUR_MS
        out[key] = grid
    cut = {s: a[(a[:, 0] >= lo) & (a[:, 0] < lo + n * HOUR_MS)] for s, a in prints.items()}
    return History(tuple(symbols), first, out, cut)


class World:
    def __init__(self, history: History, plan: SimPlan, seed: int, start: dt.date, held: tuple[int, int] | None = None):
        self.history, self.plan, self.start = history, plan, start
        self.pre, self.total = plan.pre_days, plan.pre_days + plan.days
        self.first = start - dt.timedelta(days=self.pre)
        self.end = start + dt.timedelta(days=plan.days)
        rng = np.random.default_rng([seed, 1])
        n = history.days
        usable = np.arange(1, n)                        # a day needs the close before it
        size = max(1, round(len(usable) * plan.holdout)) if held is None else held[1] - held[0]
        if len(usable) - size < 1:
            raise ValueError(f'{n} recorded days are too few to simulate from')
        at = int(rng.integers(0, len(usable) - size + 1)) if held is None else held[0] - 1
        held = usable[at:at + size]
        self.traded_from = (history.first + dt.timedelta(days=int(held[0])), history.first + dt.timedelta(days=int(held[-1])))
        a, scale_a = self._draw(rng, np.r_[usable[:at], usable[at + size:]], self.pre)
        b, scale_b = self._draw(rng, held, plan.days)
        self.source, self.scale = np.r_[a, b], np.r_[scale_a, scale_b]
        self._noise = {}
        for k, s in enumerate(history.symbols):      # a stream each: a longer simulation starts out the same
            walk = np.random.default_rng([seed, 2, k])
            step = np.diff(np.log(history.bars[s, 'spot'][:, 4])).std() * plan.randomness
            self._noise[s] = np.r_[0.0, np.cumsum(walk.normal(0.0, 1.0, self.total * 24) * step)]
        self._hourly: dict[tuple[str, str], np.ndarray] = {}
        self._bars: dict[tuple[str, str, str], np.ndarray] = {}

    def _draw(self, rng, pool: np.ndarray, days: int) -> tuple[np.ndarray, np.ndarray]:
        source, scale = [], []
        while len(source) < days:
            i = int(rng.integers(len(pool)))
            n = min(int(rng.geometric(1 / self.plan.block_days)), days - len(source))
            wild = float(np.clip(np.exp(rng.normal(0, 0.4 * self.plan.randomness)), 0.5, 2.0))
            while n and i < len(pool):
                source.append(pool[i])
                scale.append(wild)
                n -= 1
                if i + 1 == len(pool) or pool[i + 1] != pool[i] + 1:
                    break
                i += 1
        return np.array(source, dtype=np.int64), np.array(scale)

    def _hours(self, symbol: str, market: str) -> np.ndarray:
        key = (symbol, market)
        if key in self._hourly:
            return self._hourly[key]
        spot, a = self.history.bars[symbol, 'spot'], self.history.bars[key]
        src, k, noise = self.source, self.scale[:, None], self._noise[symbol]
        ref = np.log(spot[src * 24 - 1, 4])                              # the recorded close before each day
        hours = src[:, None] * 24 + np.arange(24)
        moved = noise[24::24] - noise[:-1:24]
        net = self.scale * (np.log(spot[src * 24 + 23, 4]) - ref) + moved      # each day's whole move, in logs
        level = np.r_[0.0, np.cumsum(net)]
        level = level[:-1] - level[self.pre] + np.log(spot[-1, 4])       # trading starts at the last recorded price
        w0 = noise[:-1].reshape(-1, 24) - noise[:-1:24, None]
        w1 = noise[1:].reshape(-1, 24) - noise[:-1:24, None]
        logs = [np.log(a[hours, c]) - ref[:, None] for c in (1, 2, 3, 4)]
        o, h, l, c = (np.exp(level[:, None] + k * x + w)
                      for x, w in zip(logs, (w0, np.maximum(w0, w1), np.minimum(w0, w1), w1)))
        h, l = np.maximum(h, np.maximum(o, c)), np.minimum(l, np.minimum(o, c))
        t = day_ms(self.first) + np.arange(self.total * 24, dtype=float) * HOUR_MS
        out = np.column_stack([t] + [x.ravel() for x in (o, h, l, c, a[hours, 5], a[hours, 6])])
        self._hourly[key] = out
        return out

    # -- what lab.work asks of a SymbolCache

    def bars(self, symbol: str, interval: str, market: str, start: dt.date, end: dt.date) -> Bars:
        if interval not in STEP_MS:
            raise ValueError(f'simulations have no {interval} bars')
        if (symbol, market) not in self.history.bars:
            return Bars(symbol, interval, market, np.zeros((0, 7)))
        key = (symbol, interval, market)
        if key not in self._bars:
            self._bars[key] = resample(self._hours(symbol, market), HOUR_MS, STEP_MS[interval])
        a = self._bars[key]
        lo, hi = np.searchsorted(a[:, 0], (day_ms(start), day_ms(end)))
        return Bars(symbol, interval, market, a[lo:hi])

    def funding(self, symbol: str, start: dt.date, end: dt.date) -> Funding:
        f = self.history.funding.get(symbol)
        if f is None:
            return Funding(symbol, np.zeros((0, 2)))
        base = day_ms(self.history.first)
        at = np.searchsorted(f[:, 0], base + np.arange(self.history.days + 1) * DAY_MS)
        parts = []
        for d in range(max(0, (start - self.first).days), min(self.total, (end - self.first).days)):
            s = self.source[d]
            x = f[at[s]:at[s + 1]].copy()
            x[:, 0] += day_ms(self.first) + d * DAY_MS - (base + s * DAY_MS)
            parts.append(x)
        return Funding(symbol, np.concatenate(parts) if parts else np.zeros((0, 2)))

    def close(self) -> None:
        self._hourly.clear()
        self._bars.clear()
