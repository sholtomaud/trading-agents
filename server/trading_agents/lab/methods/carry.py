"""The vendored funding carry (vendor/velez_research/carry/paper_carry.py `replay`) as a plug-in.

Long spot and short USD-M perpetual of each coin in `coins`, hedged 1:1, `notional_per_coin` of
the capital each, held through the window. P&L is the basis drift between spot and perp plus the
funding the short perp receives, less the entry costs.

Costs: the engine charges its own Binance schedule per leg (spot fee 0.10%, perp fee 0.05%,
slippage 2 bp on BTC/ETH and 5 bp on other coins, on both legs) because the two legs pay different
fees. `costs.fee` and `costs.slippage` therefore do not apply; `costs.scale` multiplies that
schedule (2.0 = doubled costs). Funding is the strategy's income, so it is always counted.
As in the vendored forward trial, the exit costs of the open hedge are not taken off the marks.

Data: daily spot and perp bars of each coin (from the day before the window) and its funding
prints, summed per UTC day as paper_carry.daily_funding does.
"""
from __future__ import annotations

import datetime as dt
import threading

import numpy as np

from .. import metrics as _metrics
from ..types import Costs, Window
from ..vendored import paper_carry as _pc
from ..vendored import path as vendor_path
from .base import CAPITAL, Evaluation, Method, Needs, describe, iso_day

MAX_COINS = 5
MIN_NOTIONAL = 0.05
_COST_LOCK = threading.Lock()


class _ScaledCosts:
    """The vendored carry module with its cost schedule multiplied, for paper_carry.replay."""

    def __init__(self, mod, scale):
        self._mod, self._scale = mod, scale

    def cost_per_notional(self, coins, mult=1.0):
        return self._mod.cost_per_notional(coins, mult * self._scale)

    def __getattr__(self, name):
        return getattr(self._mod, name)


class Carry(Method):
    family = 'carry'
    vendored = (vendor_path('carry', 'paper_carry.py'), vendor_path('carry', 'carry.py'),
                vendor_path('carry', 'carry_data.py'))

    def coins(self):
        return [s[:-4] for s in self.universe if s.endswith('USDT')]

    def needs(self, params):
        bars = tuple((c + 'USDT', '1d', m) for c in params['coins'] for m in ('spot', 'perp'))
        return Needs(bars=bars, funding=tuple(c + 'USDT' for c in params['coins']))

    def sample(self, rng):
        pool = self.coins()
        k = int(rng.integers(1, min(MAX_COINS, len(pool)) + 1))
        coins = sorted(rng.choice(pool, size=k, replace=False).tolist())
        return dict(coins=coins, notional_per_coin=float(rng.uniform(MIN_NOTIONAL, 1.0 / k)))

    def mutate(self, params, rng, strength=1.0):
        coins = list(params['coins'])
        pool = self.coins()
        if rng.random() < min(1.0, 0.3 * strength):
            out = [c for c in pool if c not in coins]
            r = rng.random()
            if r < 1 / 3 and len(coins) > 1:
                coins.pop(int(rng.integers(len(coins))))
            elif r < 2 / 3 and out and len(coins) < MAX_COINS:
                coins.append(out[int(rng.integers(len(out)))])
            elif out:
                coins[int(rng.integers(len(coins)))] = out[int(rng.integers(len(out)))]
        hi = 1.0 / len(coins)
        n = float(params['notional_per_coin']) + rng.normal(0, 0.1 * strength * hi)
        return dict(coins=sorted(coins), notional_per_coin=float(np.clip(n, MIN_NOTIONAL, hi)))

    def check(self, params):
        if set(params) != {'coins', 'notional_per_coin'}:
            raise ValueError(f'carry: parameters {sorted(params)} are not coins, notional_per_coin')
        coins = params['coins']
        if not coins or len(coins) > MAX_COINS or len(set(coins)) != len(coins) or not set(coins) <= set(self.coins()):
            raise ValueError(f'carry: coins {coins} must be 1 to {MAX_COINS} distinct coins of the universe')
        n = params['notional_per_coin']
        if not (MIN_NOTIONAL <= n <= 1.0 / len(coins) + 1e-12):
            raise ValueError(f'carry: notional_per_coin {n} outside {MIN_NOTIONAL}..1/len(coins)')

    def _fetcher(self, data):
        def closes(sym, market):
            a = data.bars(sym, '1d', market).data
            return {dt.date.fromisoformat(iso_day(t)): (None if not np.isfinite(c) else float(c)) for t, c in a[:, [0, 4]]}

        def fetch(coin, days):
            sym = coin + 'USDT'
            f = data.funding(sym).data
            fund = {}
            for t, r in f:                       # sum per settlement day, in time order
                d = dt.date.fromisoformat(iso_day(t))
                fund[d] = fund.get(d, 0.0) + float(r)
            return {'spot': closes(sym, 'spot'), 'perp': closes(sym, 'perp'),
                    'fund': {d: (v, False) for d, v in fund.items()}}
        return fetch

    def evaluate(self, params, data, window: Window, costs: Costs) -> Evaluation:
        pc = _pc()
        cand = dict(name=self.family, coins=list(params['coins']), notional_per_coin=params['notional_per_coin'],
                    trial_start=window.start.isoformat())
        with _COST_LOCK:
            saved = pc.C
            pc.C = _ScaledCosts(saved, costs.scale) if costs.scale != 1.0 else saved
            try:
                run = pc.replay(cand, today=window.end, fetcher=self._fetcher(data))
                entry = sum(cand['notional_per_coin'] * CAPITAL * c
                            for c in pc.C.cost_per_notional(cand['coins']))
            finally:
                pc.C = saved
        if len(run['equity']) < 2:
            raise ValueError(f'carry: no complete day of data for {params["coins"]} in {window}')
        prices = self._basket(data, params['coins'], [p[0] for p in run['equity']])
        bench = run.get('benchmark') or dict(name='equal-weight spot buy-and-hold',
                                             equity=[[d, round(CAPITAL * float(p / prices[0]), 2)]
                                                     for d, p in zip([q[0] for q in run['equity']], prices)])
        m = _metrics.summarise(run['equity'], run['trades'], prices, costs, fees=entry)
        return Evaluation(self.family, params, window, run['equity'], run['trades'], m, bench, run['config'])

    @staticmethod
    def _basket(data, coins, days):
        """Equal-weight spot basket of the coins on the run's dates (the buy-and-hold baseline)."""
        cols = []
        for c in coins:
            a = data.bars(c + 'USDT', '1d', 'spot').data
            by = {iso_day(t): x for t, x in a[:, [0, 4]]}
            col = np.array([by[d] for d in days])
            cols.append(col / col[0])
        return np.mean(cols, axis=0)

    def behaviour(self, ev):
        days = max(len(ev.equity) - 1, 1)
        traded = sum(t['notional'] * 2 for t in ev.trades)      # both legs
        return describe(days * 24, traded / CAPITAL / days, 0.0, 0.5)
