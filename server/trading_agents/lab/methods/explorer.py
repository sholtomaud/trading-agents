"""An open-ended trader: its agent finds the speed, direction, instrument, coins, signals and size by itself.

The other families fix a style and search its numbers. Here the style is what is searched, from one minute to half
a year:

    interval      how often it decides: 1m, 5m, 15m, 1h, 4h or 1d bars
    hold_hours    the longest it holds a position, one bar to 180 days
    coins         1 to 5 of the room's coins (at most 2 on bars under an hour: the history is large)
    direction     both, long or short; `hedged` holds the coin and shorts its perpetual instead, which earns the
                  funding and not the price
    signals       1 to 4 of SIGNALS, each with its own look-back and weight; their weighted sum is the score
    relative      compare each coin's score with the average of its coins
    threshold     open when the score is past it, long above and short below
    max_open      positions at once; daily_risk and max_lev size them: equity x min(max_lev, daily_risk / the coin's
                  daily volatility) / max_open, and never more than max_lev in all
    stop          close after a loss of this many daily volatilities (0: no stop); leave_on_flip: close when the score
                  changes sign

Rules, as in simulator.py: decisions and fills at the close of a bar, from data up to that close. Fee and slippage are
charged per side on every leg, so a hedge pays twice; funding is charged or received on the perpetual. A coin needs
VOL_DAYS of its own history before it is traded, and one with no bars for a day is closed at its last price.
"""
from __future__ import annotations

import os

import numpy as np
from numba import njit

from .. import metrics as _metrics
from ..types import Costs, Window
from . import simulator as S
from .base import CAPITAL, DAY_MS, HOUR_MS, Choice, Evaluation, Float, Int, Method, Needs, iso_day, iso_time, ms

BAR_MS = {'1m': 60_000, '5m': 300_000, '15m': 900_000, '1h': HOUR_MS, '4h': 4 * HOUR_MS, '1d': DAY_MS}
INTERVALS = tuple(BAR_MS)
SIGNALS = ('momentum', 'value', 'range', 'volatility', 'volume', 'flow', 'funding', 'bitcoin', 'hour')
BITCOIN = 'BTCUSDT'
VOL_DAYS = 30
MAX_COINS, MAX_COINS_MINUTES, MAX_SIGNALS = 5, 2, 4
MAX_HOLD_HOURS = 180 * 24.0
MAX_LOOK_HOURS = 90 * 24.0
MAX_LOOK_HOURS_MINUTES = 20 * 24.0
MIN_VOL = 0.002                 # a day; a coin calmer than this is sized as if it were not
HEDGE_RISK = 0.005              # the daily move a hedge is sized for: spot and perpetual drift apart this little
WEIGHT = 3.0
HEDGED_SIDE = 'long spot / short perp'      # as the vendored carry names it
SPACE = dict(interval=Choice(INTERVALS), direction=Choice(('both', 'long', 'short')), threshold=Float(0.1, 3.0),
             max_open=Int(1, MAX_COINS), daily_risk=Float(0.002, 0.05), max_lev=Float(0.1, 3.0), stop=Float(0.0, 6.0))
FLAGS = ('hedged', 'relative', 'leave_on_flip')
KEYS = frozenset(SPACE) | frozenset(FLAGS) | {'hold_hours', 'coins', 'signals'}


def _log_uniform(rng, lo, hi):
    return float(np.exp(rng.uniform(np.log(lo), np.log(hi))))


def bar_hours(interval: str) -> float:
    return BAR_MS[interval] / HOUR_MS


def look_limits(interval: str) -> tuple[float, float]:
    h = bar_hours(interval)
    return 2 * h, MAX_LOOK_HOURS if h >= 1 else MAX_LOOK_HOURS_MINUTES


def legs(trade: dict) -> tuple[tuple[str, str], ...]:
    """(market, side) of each leg of an explorer's trade."""
    return (('spot', 'long'), ('perp', 'short')) if trade['side'] == HEDGED_SIDE else (('perp', trade['side']),)


class Explorer(Method):
    family = 'explorer'
    helpers = (os.path.abspath(S.__file__), os.path.abspath(__file__))
    lead_days = int(MAX_LOOK_HOURS / 24) + VOL_DAYS + 2

    # ------------------------------------------------------------------ search

    def _signal(self, rng, interval):
        name = SIGNALS[int(rng.integers(len(SIGNALS)))]
        look = float(rng.uniform(0, 24)) if name == 'hour' else _log_uniform(rng, *look_limits(interval))
        return [name, look, float(np.clip(rng.normal(), -WEIGHT, WEIGHT))]

    def sample(self, rng):
        interval = SPACE['interval'].sample(rng)
        k = int(rng.integers(1, min(MAX_COINS, len(self.universe)) + 1))
        p = {n: d.sample(rng) for n, d in SPACE.items() if n != 'interval'}
        p.update(interval=interval, hold_hours=_log_uniform(rng, bar_hours(interval), MAX_HOLD_HOURS),
                 coins=rng.choice(self.universe, size=k, replace=False).tolist(),
                 signals=[self._signal(rng, interval) for _ in range(int(rng.integers(1, 4)))],
                 hedged=bool(rng.random() < 0.2), relative=bool(rng.random() < 0.5), leave_on_flip=bool(rng.random() < 0.4),
                 daily_risk=_log_uniform(rng, 0.002, 0.03), stop=float(rng.choice((0.0, 1.0, 2.0, 4.0))))
        return self.repair(p)

    def mutate(self, params, rng, strength=1.0):
        p = dict(params, coins=list(params['coins']), signals=[list(s) for s in params['signals']])
        for _ in range(1 + int(rng.poisson(strength))):
            self._change(p, rng, strength)
        return self.repair(p)

    def _change(self, p, rng, strength):
        what = int(rng.integers(9))
        if what == 0:                       # a little faster or slower
            i = INTERVALS.index(p['interval']) + int(rng.choice((-1, 1)))
            p['interval'] = INTERVALS[int(np.clip(i, 0, len(INTERVALS) - 1))]
        elif what == 1:
            p['hold_hours'] *= float(np.exp(rng.normal(0, 0.8 * strength)))
        elif what == 2:                     # one signal more or less
            if len(p['signals']) > 1 and rng.random() < 0.5:
                p['signals'].pop(int(rng.integers(len(p['signals']))))
            else:
                p['signals'].append(self._signal(rng, p['interval']))
        elif what in (3, 4):
            s = p['signals'][int(rng.integers(len(p['signals'])))]
            s[2] = float(s[2] + rng.normal(0, 0.5 * strength))
            s[1] = float((s[1] + rng.normal(0, 3)) % 24) if s[0] == 'hour' else s[1] * float(np.exp(rng.normal(0, 0.5 * strength)))
        elif what == 5:
            out = [c for c in self.universe if c not in p['coins']]
            r = rng.random()
            if r < 1 / 3 and len(p['coins']) > 1:
                p['coins'].pop(int(rng.integers(len(p['coins']))))
            elif out and r < 2 / 3:
                p['coins'].insert(0, out[int(rng.integers(len(out)))])
            elif out:
                p['coins'][int(rng.integers(len(p['coins'])))] = out[int(rng.integers(len(out)))]
        elif what == 6:
            n = FLAGS[int(rng.integers(len(FLAGS)))]
            p[n] = not p[n]
        elif what == 7:
            p['direction'] = SPACE['direction'].sample(rng)
            p['stop'] = float(rng.choice((0.0, 1.0, 2.0, 4.0)))
        else:
            for n in ('threshold', 'max_open', 'daily_risk', 'max_lev'):
                p[n] = SPACE[n].mutate(p[n], rng, strength)

    def repair(self, p):
        """Inside the bounds, and consistent: a hedge is long the coin, and minute bars read less history."""
        p = dict(p)
        h, (lo, hi) = bar_hours(p['interval']), look_limits(p['interval'])
        p['hold_hours'] = float(np.clip(p['hold_hours'], h, MAX_HOLD_HOURS))
        p['coins'] = sorted(p['coins'][:MAX_COINS if h >= 1 else MAX_COINS_MINUTES])
        p['max_open'] = min(p['max_open'], len(p['coins']))
        p['signals'] = [[n, float(x) if n == 'hour' else float(np.clip(x, lo, hi)), float(np.clip(w, -WEIGHT, WEIGHT))]
                        for n, x, w in p['signals'][-MAX_SIGNALS:]]
        if p['hedged']:
            p.update(direction='long', stop=0.0)
        return p

    def check(self, params):
        def bad(why):
            return ValueError(f'explorer: {why}')
        if set(params) != KEYS:
            raise bad(f'parameters {sorted(params)} are not {sorted(KEYS)}')
        for k, d in SPACE.items():
            if not d.ok(params[k]):
                raise bad(f'{k}={params[k]!r} is out of bounds')
        if any(not isinstance(params[k], bool) for k in FLAGS):
            raise bad(f'{", ".join(FLAGS)} are true or false')
        h, (lo, hi) = bar_hours(params['interval']), look_limits(params['interval'])
        near = 1e-5                          # parameters are kept to 6 decimals
        if not h - near <= params['hold_hours'] <= MAX_HOLD_HOURS:
            raise bad(f'hold_hours={params["hold_hours"]!r} is out of bounds')
        coins = params['coins']
        if not coins or len(coins) > (MAX_COINS if h >= 1 else MAX_COINS_MINUTES) or len(set(coins)) != len(coins) \
                or not set(coins) <= set(self.universe):
            raise bad(f'coins {coins} must be a few distinct coins of the room')
        if params['max_open'] > len(coins):
            raise bad('max_open is more than its coins')
        if params['hedged'] and (params['direction'] != 'long' or params['stop']):
            raise bad('a hedge is long the coin, without a stop')
        if not 1 <= len(params['signals']) <= MAX_SIGNALS:
            raise bad(f'1 to {MAX_SIGNALS} signals')
        for n, x, w in params['signals']:
            ok = n in SIGNALS and abs(w) <= WEIGHT and (0 <= x <= 24 if n == 'hour' else lo - near <= x <= hi)
            if not ok:
                raise bad(f'signal {[n, x, w]!r} is out of bounds')

    def size(self, params):
        return len(params['signals']) - 1     # [lab] complexity_cost: each further signal has to earn its place

    def needs(self, params):
        i = params['interval']
        bars = [(c, i, m) for c in params['coins'] for m in (('perp', 'spot') if params['hedged'] else ('perp',))]
        if any(s[0] == 'bitcoin' for s in params['signals']) and (BITCOIN, i, 'perp') not in bars:
            bars.append((BITCOIN, i, 'perp'))
        return Needs(bars=tuple(bars), funding=tuple(params['coins']))

    # ------------------------------------------------------------------ trading

    def evaluate(self, params, data, window: Window, costs: Costs) -> Evaluation:
        g = Grid(params, data, window)
        a = int((ms(window.start) - g.t0) // g.step)
        warm = int(np.ceil(VOL_DAYS * DAY_MS / g.step))
        if a < warm:
            raise ValueError(f'{self.family}: {window.start} leaves {max(a, 0)} bars of history, {warm} needed')
        if len(g.t) <= a:
            raise ValueError(f'no bars in {window}')
        prints = g.funding(data) if costs.funding else np.zeros_like(g.perp)
        allow = {'both': 0, 'long': 1, 'short': -1}[params['direction']]
        hold = max(1, int(round(params['hold_hours'] * HOUR_MS / g.step)))
        vol = np.full_like(g.vol, HEDGE_RISK) if params['hedged'] else np.maximum(g.vol, MIN_VOL)
        vol[~np.isfinite(g.vol)] = np.nan
        marks, n, rec, dead = _trade(g.perp, g.spot, prints, vol, g.fresh, score(params, g), a, hold, allow, params['max_open'],
                                     params['threshold'], params['daily_risk'], params['max_lev'], params['stop'],
                                     params['leave_on_flip'], params['hedged'], (costs.fee + costs.slippage) * costs.scale, CAPITAL)
        ends = a + np.r_[np.flatnonzero(np.diff(g.t[a:] // DAY_MS)), len(g.t) - a - 1]
        days = [iso_day(ms(window.start) - DAY_MS)] + [iso_day(x) for x in g.t[ends]]
        equity = [[d, float(v)] for d, v in zip(days, np.r_[CAPITAL, marks[ends - a]])]
        trades = [self._record(params, g, r) for r in rec[:n]]
        closes = np.r_[[g.perp[a - 1]], g.perp[ends]]
        here = np.isfinite(closes[0])
        basket = (closes[:, here] / closes[0, here]).mean(axis=1) if here.any() else None
        names = ', '.join(params['coins'])
        bench = None if basket is None else dict(name=f'{names} perp buy-and-hold',
                                                 equity=[[d, float(CAPITAL * x)] for d, x in zip(days, basket)])
        m = _metrics.summarise(equity, trades, basket, costs)
        config = dict(coins=list(params['coins']), market='spot and perp' if params['hedged'] else 'perp', interval=params['interval'],
                      fee=costs.fee, slippage=costs.slippage, cost_scale=costs.scale, funding=costs.funding)
        return Evaluation(self.family, params, window, equity, trades, m, bench, config, dict(wiped_out=bool(dead)))

    @staticmethod
    def _record(params, g, r):
        coin, side, i, j, entry, exit_, notional, fee, pnl, funding = r
        done = j >= 0
        t = dict(symbol=params['coins'][int(coin)], entry_time=iso_time(g.t[int(i)] + g.step),
                 exit_time=iso_time(g.t[int(j)] + g.step) if done else None,
                 side=HEDGED_SIDE if params['hedged'] else 'long' if side > 0 else 'short', entry_price=float(entry),
                 exit_price=float(exit_) if done else None, notional=float(notional), fee=float(fee),
                 pnl=float(pnl) if done else None, funding=float(funding))
        return t

    def behaviour(self, ev):
        if not ev.params['hedged']:
            return super().behaviour(ev)
        h, turnover, _, _ = super().behaviour(ev)
        return h, turnover, 0.5, 0.5


class Grid:
    """The coins' bars on one clock up to the window's end: prices carried over gaps, and when each last traded."""

    def __init__(self, params, data, window):
        self.params, self.step = params, BAR_MS[params['interval']]
        raw = {c: data.bars(c, params['interval'], 'perp').data for c in params['coins']}
        end = ms(window.end)
        raw = {c: a[a[:, 0] < end] for c, a in raw.items()}
        known = [a for a in raw.values() if len(a)]
        if not known:
            raise ValueError(f'no bars in {window}')
        self.t0 = int(min(a[0, 0] for a in known))
        last = max(a[-1, 0] for a in known)
        if window.kind != 'forward':            # a coin that is gone is closed a day later; live, the newest bar is now
            last = end - self.step
        n = int((last - self.t0) // self.step) + 1
        self.t = self.t0 + np.arange(n, dtype=np.int64) * self.step
        self.perp, self.volume, self.bought, age = self._lay(list(raw.values()))
        self.fresh = age * self.step < DAY_MS                              # it has traded in the last day
        self.spot = self.perp
        if params['hedged']:
            self.spot, _, _, age = self._lay([data.bars(c, params['interval'], 'spot').data for c in params['coins']])
            self.fresh &= age * self.step < DAY_MS
        self.ret = self._returns(self.perp)
        w = max(2, VOL_DAYS * DAY_MS // self.step)
        self.vol = np.sqrt(np.maximum(_sum(self.ret ** 2, w), 0.0) / VOL_DAYS)
        for k in range(self.perp.shape[1]):                                # a coin's own first VOL_DAYS
            seen = np.flatnonzero(np.isfinite(self.perp[:, k]))
            self.vol[:(seen[0] + w if len(seen) else n), k] = np.nan
        self.btc = None
        if any(s[0] == 'bitcoin' for s in params['signals']):
            a = data.bars(BITCOIN, params['interval'], 'perp').data
            r = self._returns(self._lay([a[a[:, 0] < end]])[0])
            self.btc = r, np.sqrt(np.maximum(_sum(r ** 2, w), 0.0) / VOL_DAYS)
        self._data = data

    def _lay(self, arrays):
        n, k = len(self.t), len(arrays)
        price, volume, bought = np.full((n, k), np.nan), np.zeros((n, k)), np.zeros((n, k))
        last = np.full((n, k), -10 ** 12, dtype=np.int64)
        for j, a in enumerate(arrays):
            i = ((a[:, 0] - self.t0) // self.step).astype(np.int64)
            ok = (i >= 0) & (i < n) & np.isfinite(a[:, 4])
            i, a = i[ok], a[ok]
            price[i, j], volume[i, j], bought[i, j], last[i, j] = a[:, 4], a[:, 5], a[:, 6], i
        last = np.maximum.accumulate(last, axis=0)
        price = np.where(last >= 0, np.take_along_axis(price, np.maximum(last, 0), axis=0), np.nan)
        return price, volume, bought, np.arange(n)[:, None] - last

    @staticmethod
    def _returns(price):
        r = np.zeros_like(price)
        with np.errstate(invalid='ignore', divide='ignore'):
            r[1:] = np.diff(np.log(price), axis=0)
        return np.nan_to_num(r, nan=0.0, posinf=0.0, neginf=0.0)

    def funding(self, data):
        """The rate each coin's prints add up to in each bar: a print is paid at the first close from its time on."""
        out = np.zeros_like(self.perp)
        for k, c in enumerate(self.params['coins']):
            f = data.funding(c).data
            i = np.ceil((f[:, 0] - self.t0) / self.step).astype(np.int64) - 1
            ok = (i >= 0) & (i < len(out))
            np.add.at(out[:, k], i[ok], f[ok, 1])
        return out


def _sum(x, n):
    """Rolling sum of the last n rows (fewer at the start)."""
    c = np.cumsum(x, axis=0)
    out = c.copy()
    out[n:] -= c[:-n]
    return out


def signal(name: str, look: float, g: Grid) -> np.ndarray:
    """One signal for every bar and coin, in units of about one standard deviation, from data up to that bar."""
    n, days = max(2, int(round(look * HOUR_MS / g.step))), look / 24
    vol = np.maximum(g.vol, MIN_VOL)
    if name == 'momentum':                  # the move over the look-back
        x = _sum(g.ret, n) / (vol * days ** 0.5)
    elif name == 'value':                   # above (+) or below (-) its average price: value buying is a negative weight
        p = np.nan_to_num(np.log(g.perp))
        x = (p - _sum(p, n) / n) / (vol * days ** 0.5)
    elif name == 'range':                   # where the close is between the look-back's lowest and highest
        hi, lo = _highest(g.perp, n), -_highest(-g.perp, n)
        x = 3 * (g.perp - lo) / np.maximum(hi - lo, 1e-12) - 1.5
    elif name == 'volatility':              # wilder (+) or calmer (-) than its last month
        x = 2 * np.log(np.sqrt(np.maximum(_sum(g.ret ** 2, n), 1e-12) / days) / vol)
    elif name == 'volume':
        m = VOL_DAYS * DAY_MS // g.step
        x = np.log((np.maximum(_sum(g.volume, n), 0) / n + 1e-9) / (np.maximum(_sum(g.volume, m), 0) / m + 1e-9))
    elif name == 'flow':                    # more bought than sold by those who crossed the spread
        x = 20 * (_sum(g.bought, n) / np.maximum(_sum(g.volume, n), 1e-9) - 0.5)
    elif name == 'funding':                 # what longs paid shorts a day, over 0.03%
        m = max(n, DAY_MS // g.step)
        x = _sum(g.funding(g._data), m) / (m * g.step / DAY_MS) / 3e-4 - 1
    elif name == 'bitcoin':                 # bitcoin's own move
        r, v = g.btc
        x = np.broadcast_to(_sum(r, n) / (np.maximum(v, MIN_VOL) * days ** 0.5), g.perp.shape)
    else:                                   # 'hour': highest at `look` o'clock UTC
        clock = ((g.t + g.step) / HOUR_MS) % 24
        x = np.broadcast_to(1.4 * np.cos(2 * np.pi * (clock - look) / 24)[:, None], g.perp.shape)
    return np.clip(np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0), -4, 4)


def score(params, g: Grid) -> np.ndarray:
    out = sum(w * signal(n, look, g) for n, look, w in params['signals'])
    out = out / max(float(np.sqrt(sum(w * w for _, _, w in params['signals']))), 1e-9)
    if params['relative'] and out.shape[1] > 1:
        ok = np.isfinite(g.vol) & g.fresh
        out = out - (out * ok).sum(axis=1, keepdims=True) / np.maximum(ok.sum(axis=1, keepdims=True), 1)
    return out


@njit
def _highest(x, n):
    """Highest of the last n rows, this one included; NaN where there is no price."""
    rows, cols = x.shape
    out = np.full((rows, cols), np.nan)
    q = np.empty(rows, np.int64)
    for k in range(cols):
        head = tail = 0
        for i in range(rows):
            if np.isnan(x[i, k]):
                continue
            while tail > head and x[q[tail - 1], k] <= x[i, k]:
                tail -= 1
            q[tail] = i
            tail += 1
            while q[head] <= i - n:
                head += 1
            out[i, k] = x[q[head], k]
    return out


@njit
def _trade(perp, spot, prints, vol, fresh, score, a, hold, allow, places, threshold, risk, max_lev, stop, flip, hedged, rate,
           capital):
    """Equity at each close from bar `a`, and the trades: coin, side, entry and exit bar (-1: open), prices, notional,
    fee, pnl, funding. Prices are the coin's own: spot for a hedge, else the perpetual's."""
    rows, cols = perp.shape
    marks = np.empty(rows - a)
    rec = np.zeros((256, 10))
    n = 0
    at = np.full(cols, -1, np.int64)            # each coin's open trade
    units, hedge, held = np.zeros(cols), np.zeros(cols), np.zeros(cols, np.int64)     # units of the coin; of the short leg
    cash, open_, dead = capital, 0, False
    legs = 2.0 if hedged else 1.0

    def value(k, i):
        """(gain since entry, what the costs are charged on) of the open position in coin k at bar i."""
        r = rec[at[k]]
        if hedged:
            s, p = units[k] * spot[i, k], hedge[k] * perp[i, k]
            return (s - r[6]) - (p - r[6]), s + p
        v = units[k] * perp[i, k]
        return r[1] * (v - r[6]), v

    for i in range(a, rows):
        equity = cash
        for k in range(cols):
            if at[k] < 0:
                continue
            r = rec[at[k]]
            held[k] += 1
            due = (-hedge[k] if hedged else r[1] * units[k]) * perp[i, k] * prints[i, k]
            cash -= due
            r[9] += due
            equity += value(k, i)[0] - due
        broke = equity <= 0
        for k in range(cols):
            if at[k] < 0:
                continue
            r = rec[at[k]]
            gain, v = value(k, i)
            if broke or not fresh[i, k] or held[k] >= hold or (flip and score[i, k] * r[1] <= 0) \
                    or (stop > 0 and gain < -stop * vol[i, k] * r[6]):
                cost = v * rate
                cash += gain - cost
                r[3], r[5] = i, spot[i, k] if hedged else perp[i, k]
                r[7] += cost
                r[8] = gain - r[7]
                at[k] = -1
                open_ -= 1
        dead = dead or broke
        equity, gross = cash, 0.0
        for k in range(cols):
            if at[k] >= 0:
                gain, v = value(k, i)
                equity += gain
                gross += v / legs
        taken = np.zeros(cols, np.bool_)
        while not dead and equity > 0 and open_ < places:       # the strongest scores first
            best = -1
            for k in range(cols):
                x = score[i, k]
                if at[k] < 0 and not taken[k] and fresh[i, k] and np.isfinite(vol[i, k]) and abs(x) > threshold and x * allow >= 0 \
                        and (best < 0 or abs(x) > abs(score[i, best])):
                    best = k
            if best < 0:
                break
            k = best
            taken[k] = True
            lev = min(max_lev, 1.0) if hedged else max_lev
            notional = min(min(lev, risk / vol[i, k]) / places * equity, lev * equity - gross)
            if notional <= 1e-6 * capital:
                break
            if n == len(rec):
                rec = np.concatenate((rec, np.zeros_like(rec)))
            price = spot[i, k] if hedged else perp[i, k]
            cost = notional * rate * legs
            rec[n, 0], rec[n, 1], rec[n, 2], rec[n, 3] = k, 1.0 if score[i, k] > 0 else -1.0, i, -1
            rec[n, 4], rec[n, 6], rec[n, 7] = price, notional, cost
            units[k], hedge[k], held[k] = notional / price, notional / perp[i, k], 0
            cash -= cost
            equity -= cost
            gross += notional
            at[k] = n
            n += 1
            open_ += 1
        marks[i - a] = max(equity, 0.0)
    return marks, n, rec, dead
