"""The method plug-in API: what a family of strategies gives the rooms.

A `Method` is one family (velez_gate genome, trend, carry, mean reversion, breakout, ...). It is
stateless apart from its symbol universe; an agent's search state lives in its room. A method:

    family                         name used in the registry, the ledger and the UI
    code_hash()                    sha256 of its source files, the vendored engine files included, so a
                                   frozen graduate can be reproduced and a code change is a new candidate
    needs(params) -> Needs         which (symbol, interval, market) bars and which funding it reads
    sample(rng) -> params          a random configuration inside the family's bounds
    mutate(params, rng, strength)  a nearby configuration (strength 1 = the family's usual step)
    check(params)                  raises ValueError if params are malformed or out of bounds
    evaluate(params, data, window, costs) -> Evaluation
                                   daily equity marks, trades in velez-run/v1 shape, metrics with
                                   buy-and-hold on the same window and costs
    behaviour(evaluation)          a descriptor in [0, 1]^4 for the diversity archive (BEHAVIOUR_LABELS)
    trial(params, evaluation, agent_id=, room_id=) -> Trial   what the ledger stores

Evaluations see the whole history in `data` (indicators need warm-up) but trade only inside
`window`, and decide at a bar's close from data up to that close. Costs are always charged:
fee + slippage per side on notional, funding on perp holdings when `costs.funding`.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import inspect
import math
import os
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import numpy as np

from .. import metrics as _metrics
from ..types import Bars, Costs, Funding, Trial, Window

CAPITAL = 10000.0
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
INTERVAL_MS = {'5m': 300_000, '1h': HOUR_MS, '4h': 4 * HOUR_MS, '1d': DAY_MS}
BEHAVIOUR_LABELS = ('holding_time', 'turnover', 'net_exposure', 'long_share')
YEAR_HOURS = 24 * 365


@dataclass(frozen=True)
class Needs:
    """Market data a configuration reads: bars as (symbol, interval, market), funding by symbol."""
    bars: tuple[tuple[str, str, str], ...] = ()
    funding: tuple[str, ...] = ()

    @property
    def symbols(self) -> tuple[str, ...]:
        return tuple(sorted({b[0] for b in self.bars} | set(self.funding)))


class MarketData:
    """The bars and funding an evaluation may read, keyed as `Needs` names them."""

    def __init__(self, bars: Iterable[Bars] = (), funding: Iterable[Funding] = ()):
        self._bars = {(b.symbol, b.interval, b.market): b for b in bars}
        self._funding = {f.symbol: f for f in funding}

    def bars(self, symbol: str, interval: str, market: str = 'spot') -> Bars:
        try:
            return self._bars[(symbol, interval, market)]
        except KeyError:
            raise KeyError(f'no {market} {interval} bars for {symbol}') from None

    def funding(self, symbol: str) -> Funding:
        try:
            return self._funding[symbol]
        except KeyError:
            raise KeyError(f'no funding for {symbol}') from None

    def missing(self, needs: Needs) -> list[str]:
        out = [f'{m} {i} bars for {s}' for s, i, m in needs.bars if (s, i, m) not in self._bars]
        return out + [f'funding for {s}' for s in needs.funding if s not in self._funding]


@dataclass
class Evaluation:
    """One configuration run on one window."""
    family: str
    params: dict[str, Any]
    window: Window
    equity: list[list]                 # [[ISO date, value]]: daily marks, the first is the starting capital
    trades: list[dict]                 # velez-run/v1 trade dicts
    metrics: dict[str, Any]            # metrics.summarise
    benchmark: dict | None = None      # {'name', 'equity'}
    config: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_run(self, strategy: str | None = None, description: str = '', trials: int | None = None) -> dict:
        """The evaluation as a velez-run/v1 document (vendor/velez_research/report/RUN_FORMAT.md)."""
        run = {'schema': 'velez-run/v1', 'strategy': strategy or self.family, 'description': description,
               'config': dict(self.config, family=self.family),
               'window': {'kind': self.window.kind, 'start': self.equity[0][0], 'end': self.equity[-1][0]},
               'start_capital': CAPITAL, 'equity': self.equity, 'trades': self.trades, 'trials': trials}
        if self.benchmark:
            run['benchmark'] = self.benchmark
        return run


# ----------------------------------------------------------------------------- parameter spaces

@dataclass(frozen=True)
class Float:
    lo: float
    hi: float

    def sample(self, rng):
        return float(rng.uniform(self.lo, self.hi))

    def mutate(self, x, rng, strength):
        return float(np.clip(x + rng.normal(0, 0.1 * strength * (self.hi - self.lo)), self.lo, self.hi))

    def ok(self, x):
        return isinstance(x, (int, float)) and not isinstance(x, bool) and self.lo <= x <= self.hi


@dataclass(frozen=True)
class Int:
    lo: int
    hi: int

    def sample(self, rng):
        return int(rng.integers(self.lo, self.hi + 1))

    def mutate(self, x, rng, strength):
        step = rng.normal(0, 0.1 * strength * (self.hi - self.lo))
        step = int(round(step)) or int(rng.choice((-1, 1)))
        return int(np.clip(x + step, self.lo, self.hi))

    def ok(self, x):
        return isinstance(x, (int, np.integer)) and not isinstance(x, bool) and self.lo <= x <= self.hi


@dataclass(frozen=True)
class Choice:
    options: tuple

    def sample(self, rng):
        return self.options[int(rng.integers(len(self.options)))]

    def mutate(self, x, rng, strength):
        if len(self.options) > 1 and rng.random() < min(1.0, 0.3 * strength):
            return self.options[int(rng.integers(len(self.options)))]
        return x

    def ok(self, x):
        return x in self.options


# ----------------------------------------------------------------------------- the plug-in

class Method:
    """Base class of a method family. Subclasses set `family` and implement the abstract methods."""
    family = ''
    vendored: tuple[str, ...] = ()     # absolute paths of vendored engine files the family runs
    helpers: tuple[str, ...] = ()      # absolute paths of other lab modules the family runs

    def __init__(self, universe: Sequence[str] = ('BTCUSDT',)):
        if not universe:
            raise ValueError('a method needs at least one symbol')
        self.universe = tuple(universe)

    # identity
    def sources(self) -> list[str]:
        mods = {inspect.getfile(c) for c in type(self).__mro__ if c.__module__.startswith(__package__)}
        mods.add(os.path.abspath(__file__))
        return sorted(mods | set(self.helpers)) + list(self.vendored)

    def code_hash(self) -> str:
        h = hashlib.sha256()
        for p in self.sources():
            h.update(os.path.basename(p).encode() + b'\0')
            with open(p, 'rb') as f:
                h.update(f.read())
            h.update(b'\0')
        return h.hexdigest()

    # search
    def needs(self, params: dict) -> Needs:
        raise NotImplementedError

    def sample(self, rng: np.random.Generator) -> dict:
        raise NotImplementedError

    def mutate(self, params: dict, rng: np.random.Generator, strength: float = 1.0) -> dict:
        raise NotImplementedError

    def check(self, params: dict) -> None:
        raise NotImplementedError

    def size(self, params: dict) -> int:
        """How big a configuration's structure is, for `[lab] complexity_cost`: 0 for a fixed family."""
        return 0

    # evaluation
    def evaluate(self, params: dict, data: MarketData, window: Window, costs: Costs) -> Evaluation:
        raise NotImplementedError

    def behaviour(self, evaluation: Evaluation) -> tuple[float, ...]:
        return trade_behaviour(evaluation.trades, evaluation.equity)

    def trial(self, params: dict, evaluation: Evaluation, *, agent_id: str, room_id: str,
              created_at: dt.datetime | None = None) -> Trial:
        return Trial(agent_id=agent_id, room_id=room_id, family=self.family, params=params,
                     symbols=self.needs(params).symbols, window=evaluation.window, metrics=evaluation.metrics,
                     behaviour=self.behaviour(evaluation), code_hash=self.code_hash(),
                     created_at=created_at or dt.datetime.now(dt.timezone.utc))


class SpaceMethod(Method):
    """A family whose parameters are a flat `space` of Float, Int and Choice; `repair` enforces relations."""
    space: dict[str, Float | Int | Choice] = {}

    def _space(self):
        return dict(self.space, symbol=Choice(self.universe))

    def sample(self, rng):
        return self.repair({k: d.sample(rng) for k, d in self._space().items()})

    def mutate(self, params, rng, strength=1.0):
        return self.repair({k: d.mutate(params[k], rng, strength) for k, d in self._space().items()})

    def repair(self, params):
        return params

    def check(self, params):
        sp = self._space()
        if set(params) != set(sp):
            raise ValueError(f'{self.family}: parameters {sorted(params)} are not {sorted(sp)}')
        for k, d in sp.items():
            if not d.ok(params[k]):
                raise ValueError(f'{self.family}: {k}={params[k]!r} is out of bounds')
        if self.repair(dict(params)) != params:
            raise ValueError(f'{self.family}: {params} breaks a relation between parameters')


# ----------------------------------------------------------------------------- helpers

def ms(day: dt.date) -> int:
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def iso_day(t_ms) -> str:
    return dt.datetime.fromtimestamp(int(t_ms) // 1000, dt.timezone.utc).date().isoformat()


def iso_time(t_ms) -> str:
    return dt.datetime.fromtimestamp(int(t_ms) // 1000, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def parse_time(s: str) -> float:
    """ms of an ISO time ('2026-12-02T05:00:00Z') or day."""
    if 'T' not in s:
        return float(ms(dt.date.fromisoformat(s)))
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp() * 1000


def squash(x: float) -> float:
    """[0, inf) -> [0, 1)."""
    return float(x / (1 + x)) if x > 0 else 0.0


def describe(holding_hours: float, turnover_per_day: float, net_exposure: float, long_share: float) -> tuple[float, ...]:
    """The behaviour descriptor, each axis in [0, 1] (BEHAVIOUR_LABELS):

    holding time on a log scale from an hour to a year, daily turnover (notional traded / equity)
    squashed, mean net exposure (-inf..inf leverage) through tanh into [0, 1] with 0.5 = neutral, and
    the long share of gross exposure (0.5 when there is none)."""
    h = min(1.0, math.log1p(max(holding_hours, 0.0)) / math.log1p(YEAR_HOURS))
    vals = (h, squash(turnover_per_day), (math.tanh(net_exposure) + 1) / 2, min(1.0, max(0.0, long_share)))
    return tuple(float(v) if math.isfinite(v) else 0.5 for v in vals)


def _side(t: dict) -> int:
    s = str(t.get('side', ''))
    return 1 if s == 'long' else -1 if s == 'short' else 0


def trade_behaviour(trades: list[dict], equity: list[list]) -> tuple[float, ...]:
    """Behaviour of a run made of discrete positions (entry, exit, side, notional)."""
    v = _metrics.values(equity)
    mean_eq = float(np.mean(v)) if len(v) and np.mean(v) > 0 else CAPITAL
    end = parse_time(equity[-1][0]) + DAY_MS
    days = max(len(equity) - 1, 1)
    holds, traded, net, long_, short_ = [], 0.0, 0.0, 0.0, 0.0
    for t in trades:
        a = parse_time(t['entry_time'])
        b = parse_time(t['exit_time']) if t.get('exit_time') else end
        hold_days = max(b - a, 0.0) / DAY_MS
        n = float(t.get('notional') or 0.0)
        s = _side(t)
        holds.append(hold_days * 24)
        traded += n * (2 if t.get('exit_time') else 1)
        net += s * n * hold_days
        if s > 0:
            long_ += n * hold_days
        elif s < 0:
            short_ += n * hold_days
    gross = long_ + short_
    return describe(float(np.mean(holds)) if holds else 0.0, traded / mean_eq / days, net / mean_eq / days,
                    long_ / gross if gross > 0 else 0.5)
