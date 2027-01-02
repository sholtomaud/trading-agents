"""One strategy, decided at its own bar's close: the engines behind the desk (docs/schema-v0.md, "The desk").

`decider(row)` takes a strategy of the pool (pool.PoolStore.strategies) and gives an object with

    interval                       how often it decides: '1h', '4h', '1d', ...
    needs                          the bars and funding it reads (lab/methods/base.py `Needs`)
    due(through)                   the newest close it can decide on when its bars are complete to `through`
    decide(book, funding, upto)    its trades, position and equity after that close, as a `View`

Prices become P&L only in the engines the daily replays use, so the desk can only be earlier than the
replay, not different: velez_gate, trend and carry go through their bar-by-bar versions (each checked
against the golden runs), the lab's other families through their own `evaluate` on the bars closed so
far. Costs are the replay's: a seed's own fee, the lab's fee, slippage and funding.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..lab import methods
from ..lab.methods import explorer
from ..lab.methods.base import CAPITAL, DAY_MS, HOUR_MS, iso_day
from ..lab.types import Bars, Costs, Funding, Window
from . import cadence
from .bars import BarBook
from .carry_step import CarryStepper
from .trend_step import TrendStepper
from .velez_gate_step import LateInput, VelezGateStepper

# The history the seeds' daily replay reads: whole months from 260 days before the first trial starts
# (vendor/velez_research/realdata/paper.py, `fetch`).
SEED_WARMUP_DAYS = 260
SEED_CROSS = 'ETHUSDT'


@dataclass
class View:
    """A strategy after the close at `as_of` (ms). Amounts are on its own $10,000 book."""
    as_of: int
    equity: float | None = None
    trades: list[dict] = field(default_factory=list)      # velez-run/v1 trades, each with its `symbol`
    legs: list[dict] = field(default_factory=list)        # what it holds now; [] is flat
    waiting: str | None = None                            # why it has not decided anything yet
    waiting_for: str | None = None                        # while it holds nothing: what would open a trade


def _iso(t_ms: float) -> str:
    return dt.datetime.fromtimestamp(int(t_ms) // 1000, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


class Decider:
    def __init__(self, row: dict):
        self.row = row
        self.id, self.seed = row['id'], row['source'] == 'seed'
        self.start: dt.date = row['forward_start']
        self.params = self.method_params()
        self.method = methods.get(row['family'], self.universe())
        self.needs = self.method.needs(self.params)
        self.interval = cadence.interval_of(self.params, self.needs)
        self.costs = Costs()
        self._last: tuple[int, View] | None = None

    def universe(self) -> tuple[str, ...]:
        return tuple(self.row['symbols'])

    def method_params(self) -> dict[str, Any]:
        return self.row['params']

    def history_start(self) -> dt.date:
        lead = getattr(self.method, 'lead_days', None)
        if lead is not None:                    # a minute-bar family: its warm-up, as the forward replay reads
            return self.start - dt.timedelta(days=lead)
        if not self.seed and self.row.get('history_start'):
            return dt.date.fromisoformat(self.row['history_start'])
        return (self.start - dt.timedelta(days=SEED_WARMUP_DAYS)).replace(day=1)

    def filled_at(self, time_: str) -> dt.datetime:
        """When a trade happened, from the time its engine writes: the close it was decided on."""
        return dt.datetime.fromisoformat(time_.replace('Z', '+00:00'))

    def due(self, through: float) -> int:
        return cadence.last_close(through, self.interval)

    def decide(self, book: BarBook, funding: dict[str, np.ndarray], upto: float) -> View:
        """The view after the newest of the strategy's own closes at or before `upto`."""
        at = self.due(upto)
        if self._last is None or self._last[0] != at:
            self._last = (at, self._decide(book, funding, at))
        return self._last[1]

    def _decide(self, book: BarBook, funding: dict[str, np.ndarray], at: int) -> View:
        raise NotImplementedError

    def _leg(self, equity: float, at: int, symbol: str, market: str, side: str, value: float, mark: float,
             entry_time: str, entry_price: float, spot: float | None = None) -> dict:
        return dict(strategy_id=self.id, floor=self.row['floor'], symbol=symbol, market=market, side=side,
                    units=value / mark, notional=value, share=value / equity if equity > 0 else 0.0,
                    entry_time=entry_time, entry_price=entry_price, mark_price=mark, ref_price=mark,
                    spot_ref_price=spot, as_of=_iso(at))

    def _candidate(self, **more: Any) -> dict:
        return dict(name=self.row['name'], trial_start=self.start.isoformat(), trial_days=0,
                    frozen_on=self.start.isoformat(), why='', **more)


class VelezGateDecider(Decider):
    """The stepper is kept between decisions: warming it up reads the whole history once."""

    def __init__(self, row: dict):
        super().__init__(row)
        self._stepper: VelezGateStepper | None = None

    def universe(self):
        return tuple(dict.fromkeys(self.row['symbols'] + ([SEED_CROSS] if self.seed else [])))

    def method_params(self):
        p = self.row['params']
        if not self.seed:
            return p
        return dict(symbol=self.row['symbols'][0], cross=SEED_CROSS, features=p['features'], lev=float(p['lev']),
                    genome=p['genome'])

    def filled_at(self, time_):
        return super().filled_at(time_) + dt.timedelta(hours=1)      # this engine writes the bar's open

    def _new(self) -> VelezGateStepper:
        p, own = self.params, self.row['params']
        fee, slip = (own['fee'], own['slip']) if self.seed else (self.costs.fee, self.costs.slippage)
        return VelezGateStepper(self.id, self._candidate(bar='1h', features=p['features'], lev=p['lev'],
                                                         genome=p['genome'], fee=fee, slip=slip))

    def _inputs(self, s: VelezGateStepper, main: np.ndarray, cross: np.ndarray, prints: np.ndarray):
        """The bars after the stepper's newest, each with the cross bars and funding prints up to it."""
        f = s.features
        rows = main if f.last_t is None else main[main[:, 0] > f.last_t]
        j = 0 if f.eth_t is None else int(np.searchsorted(cross[:, 0], f.eth_t, side='right'))
        q = 0 if f.fund_t is None else int(np.searchsorted(prints[:, 0], f.fund_t, side='right'))
        for row in rows:
            e0, q0 = j, q
            while j < len(cross) and cross[j, 0] <= row[0]:
                j += 1
            while q < len(prints) and prints[q, 0] <= row[0]:
                q += 1
            yield dict(btc=row.tolist(), eth=cross[e0:j].tolist(), funding=prints[q0:q].tolist())

    def _decide(self, book, funding, at):
        sym, start = self.params['symbol'], _day_ms(self.history_start())
        cut = lambda a: a[a[:, 0] >= start]  # noqa: E731
        main = cut(book.array((sym, '1h', 'spot'), at))
        key = (self.params['cross'], '1h', 'spot')
        cross = cut(book.array(key, at)) if key in self.needs.bars else np.zeros((0, 7))
        prints = funding.get(sym, np.zeros((0, 2)))
        for attempt in (0, 1):
            if self._stepper is None or (self._stepper.last and self._stepper.last[0] + HOUR_MS > at):
                self._stepper = self._new()
            try:
                for bar in self._inputs(self._stepper, main, cross, prints):
                    self._stepper.step(bar)
                break
            except (LateInput, ValueError) as e:
                self._stepper = None                 # half fed: a print came late, or history is incomplete
                if attempt or not isinstance(e, LateInput):
                    return View(at, waiting=str(e))
        s = self._stepper
        pos = s.position()
        if pos is None:
            return View(at, waiting=f'starts with the first bar of {self.start}')
        trades, equity = s.trades(), pos['equity']
        if not self.seed:
            marks, trades = self.method._charge_funding([[iso_day(s.a_t), CAPITAL], [iso_day(s.last[0]), equity]], trades,
                                                        main[:, 0], main[:, 4], len(main), prints)
            equity = marks[-1][1]
        trades = [dict(t, symbol=sym) for t in trades]
        legs = []
        if pos['side']:
            value = pos['notional'] * pos['close'] / pos['entry_price']
            # Priced on spot bars, but it can be short and leveraged and pays funding: a perpetual position.
            legs.append(self._leg(equity, at, sym, 'perp', pos['side'], value, pos['close'], trades[-1]['entry_time'],
                                  pos['entry_price'], pos['close']))
        why = None
        if not legs and s.signal is not None:
            why = f'its model signal is {s.signal:+.2f}; it goes long above {s.et:+.2f} and short below {-s.et:+.2f}'
        return View(at, equity, trades, legs, waiting_for=why)


class TrendDecider(Decider):
    def method_params(self):
        p = self.row['params']
        return dict(symbol=self.row['symbols'][0], genome=p['genome']) if self.seed else p

    def _decide(self, book, funding, at):
        sym = self.params['symbol']
        fee = self.row['params']['fee'] if self.seed else self.costs.fee + self.costs.slippage
        s = TrendStepper(self.id, self._candidate(genome=self.params['genome'], fee=fee))
        try:
            for row in book.array((sym, '1d', 'spot'), at):
                if row[0] >= _day_ms(self.history_start()):
                    s.step((row[0], row[4]))
        except ValueError as e:
            return View(at, waiting=str(e))
        pos = s.position()
        if pos is None:
            return View(at, waiting=f'starts with the first bar of {self.start}')
        trades = [dict(t, symbol=sym) for t in s.trades()]
        legs = []
        if pos['exposure'] > 0:
            since = 0                                 # the rebalance that opened what it holds now
            for i, t in enumerate(trades):
                if t['exposure_after'] > 0 and (i == 0 or trades[i - 1]['exposure_after'] <= 0):
                    since = i
            legs.append(self._leg(pos['equity'], at, sym, 'spot', 'long', pos['exposure'] * pos['equity'], pos['close'],
                                  trades[since]['entry_time'], trades[since]['entry_price']))
        why = None
        if not legs and s.target is not None:
            why = (f'its trend score asks for {s.target:.0%} in {_coin(sym)}; it buys when that passes {s.band:.0%}, '
                   'after a sustained rise')
        return View(at, pos['equity'], trades, legs, waiting_for=why)


class CarryDecider(Decider):
    def method_params(self):
        p = self.row['params']
        return dict(coins=list(p['coins']), notional_per_coin=p['notional_per_coin'])

    def _decide(self, book, funding, at):
        coins = self.params['coins']
        s = CarryStepper(self.id, self._candidate(**self.params))
        closes, paid = {}, {}
        for c in coins:
            for m in ('spot', 'perp'):
                closes[c, m] = {iso_day(r[0]): float(r[4]) for r in book.array((c + 'USDT', '1d', m), at)}
            paid[c] = {}
            for t, rate in funding.get(c + 'USDT', ()):
                if t < at:
                    d = iso_day(t)
                    paid[c][d] = paid[c].get(d, 0.0) + float(rate)
        day, last = self.start - dt.timedelta(days=1), iso_day(at - DAY_MS)
        try:
            while day.isoformat() <= last:
                d = day.isoformat()
                s.step({'date': d, 'coins': {c: {'spot': closes[c, 'spot'].get(d), 'perp': closes[c, 'perp'].get(d),
                                                 'fund': [paid[c][d], False] if d in paid[c] else None}
                                             for c in coins}})
                day += dt.timedelta(days=1)
        except ValueError as e:
            return View(at, waiting=str(e))
        pos = s.position()
        if pos is None:
            return View(at, waiting=f'opens at the close before {self.start}')
        trades = [dict(t, symbol=c + 'USDT') for c, t in zip(coins, s.trades())]
        legs = []
        for c, t in zip(coins, trades):
            spot, perp = closes[c, 'spot'][last], closes[c, 'perp'][last]
            entry = pos['legs'][c]
            for m, side, mark, op in (('spot', 'long', spot, entry['entry_spot']), ('perp', 'short', perp, entry['entry_perp'])):
                legs.append(self._leg(pos['equity'], at, c + 'USDT', m, side, entry['notional'], mark, t['entry_time'], op,
                                      spot if m == 'perp' else None))
        return View(at, pos['equity'], trades, legs)


class EvaluateDecider(Decider):
    """The lab's other families: their own evaluation on the bars closed so far. Deciding again on a longer
    history repeats the same past, because a decision at a close reads nothing after it."""

    def _decide(self, book, funding, at):
        end = dt.date.fromisoformat(iso_day(at - 1)) + dt.timedelta(days=1)
        if end <= self.start:
            return View(at, waiting=f'starts with the first bar of {self.start}')
        start = _day_ms(self.history_start())
        bars = []
        for s, i, m in self.needs.bars:
            a = book.array((s, i, m), at)
            bars.append(Bars(s, i, m, a[a[:, 0] >= start]))
        prints = [Funding(s, f[f[:, 0] <= at]) for s in self.needs.funding
                  if (f := funding.get(s, np.zeros((0, 2)))) is not None]
        try:
            ev = self.method.evaluate(self.params, methods.MarketData(bars, prints), Window('forward', self.start, end),
                                      self.costs)
        except Exception as e:  # noqa: BLE001 - a family's failure is shown, never made up
            return View(at, waiting=str(e) or type(e).__name__)
        equity = float(ev.equity[-1][1])
        trades = [dict(t, symbol=t.get('symbol') or self.params.get('symbol') or self.row['symbols'][0]) for t in ev.trades]
        market = {s: m for s, _, m in self.needs.bars}
        close = {b.symbol: float(b.data[-1, 4]) for b in bars if len(b.data)}
        last = {(b.symbol, b.market): float(b.data[-1, 4]) for b in bars if len(b.data)}
        legs = []
        for t in trades:
            sym = t['symbol']
            if t.get('exit_time') is None and t['side'] == explorer.HEDGED_SIDE and {(sym, 'spot'), (sym, 'perp')} <= set(last):
                spot = last[sym, 'spot']
                value = float(t['notional']) * spot / float(t['entry_price'])
                for m, side in explorer.legs(t):
                    legs.append(self._leg(equity, at, sym, m, side, value, last[sym, m], t['entry_time'],
                                          float(t['entry_price']), spot if m == 'perp' else None))
            elif t.get('exit_time') is None and sym in close and t['side'] in ('long', 'short'):
                value = float(t['notional']) * close[sym] / float(t['entry_price'])
                legs.append(self._leg(equity, at, sym, market.get(sym, 'perp'), t['side'], value, close[sym],
                                      t['entry_time'], float(t['entry_price'])))
        return View(at, equity, trades, legs, waiting_for=None if legs else self._levels(bars))

    def _levels(self, bars: list[Bars]) -> str | None:
        """The next closes that would open a breakout (lab/methods/breakout.py); other families name no price."""
        p = self.params
        if self.row['family'] != 'breakout' or len(bars[0].data) < p['entry_n']:
            return None
        last = bars[0].data[-p['entry_n']:]
        text = f"it buys {_coin(p['symbol'])} if a {p['interval']} bar closes above ${last[:, 2].max():,.2f}"
        return text + (f' and goes short below ${last[:, 3].min():,.2f}' if p['direction'] == 'both' else '')


def _coin(symbol: str) -> str:
    return symbol.removesuffix('USDT')


def _day_ms(day: dt.date) -> int:
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


DECIDERS = {'velez_gate': VelezGateDecider, 'trend': TrendDecider, 'carry': CarryDecider}


def decider(row: dict) -> Decider:
    return DECIDERS.get(row['family'], EvaluateDecider)(row)
