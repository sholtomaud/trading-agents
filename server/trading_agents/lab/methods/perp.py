"""Shared plumbing of the lab's own single-perp families: data, warm-up, simulator call, baseline."""
from __future__ import annotations

import os

import numpy as np

from .. import metrics as _metrics
from ..types import Costs, Window
from . import simulator as S
from .base import CAPITAL, HOUR_MS, INTERVAL_MS, Evaluation, Needs, SpaceMethod


class PerpMethod(SpaceMethod):
    """A family trading one USD-M perpetual from its 1h bars (resampled to `interval`), funding charged."""
    helpers = (os.path.abspath(S.__file__), os.path.abspath(__file__))

    def needs(self, params):
        return Needs(bars=((params['symbol'], '1h', 'perp'),), funding=(params['symbol'],))

    def warmup(self, params) -> int:
        """Bars of `interval` needed before the window's first decision."""
        raise NotImplementedError

    def decider(self, params, bars: np.ndarray, bar_ms: int):
        """decide(i, side, held) for the simulator, from indicators computed on `bars`."""
        raise NotImplementedError

    def evaluate(self, params, data, window: Window, costs: Costs) -> Evaluation:
        bar_ms = INTERVAL_MS[params['interval']]
        raw = data.bars(params['symbol'], '1h', 'perp').data
        bars = S.resample(raw, HOUR_MS, bar_ms)
        a, _ = S.window_bounds(bars[:, 0], window)
        if a < self.warmup(params):
            raise ValueError(f'{self.family}: {window.start} leaves {a} bars of history, {self.warmup(params)} needed')
        prints = data.funding(params['symbol']).data if costs.funding else None
        res = S.run(bars, bar_ms, window, costs, prints, self.decider(params, bars, bar_ms))
        p0 = res.day_closes[0]
        bench = dict(name=f"{params['symbol']} perp buy-and-hold",
                     equity=[[d, CAPITAL * p / p0] for (d, _), p in zip(res.equity, res.day_closes)])
        m = _metrics.summarise(res.equity, res.trades, res.day_closes, costs)
        config = dict(symbol=params['symbol'], market='perp', interval=params['interval'], fee=costs.fee,
                      slippage=costs.slippage, cost_scale=costs.scale, funding=costs.funding)
        return Evaluation(self.family, params, window, res.equity, res.trades, m, bench, config, res.extra)
