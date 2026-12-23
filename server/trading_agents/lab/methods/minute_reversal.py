"""Minute-bar reversal on one perpetual: fade a sudden move that came with unusual volume.

The idea: liquidations and stop orders push price past where buyers and sellers agree, and part of the move
comes back within minutes to hours. At each bar's close (1 to 30 minute bars):

    move    close / close[lookback bars ago] - 1
    flat:   |move| >= min_move, |move| >= entry_z x sd x sqrt(lookback), and the volume of those bars is at least
            volume_mult x its usual level -> open against the move (longs only when direction = 'long')
            sd is that of the vol_lookback one-bar returns before the move
    open:   exit when `take` of the move has come back, when it has gone `stop` x the move further, or after
            max_hold bars
    size:   notional = equity x min(max_lev, vol_target / realised vol)

Costs, funding and fills: intraday.py.
"""
from __future__ import annotations

import numpy as np

from . import intraday as X
from .base import Float, Int


class MinuteReversal(X.IntradayMethod):
    family = 'minute_reversal'
    space = dict(X.IntradayMethod.common, lookback=Int(3, 60), entry_z=Float(2.0, 8.0), min_move=Float(0.003, 0.04),
                 volume_mult=Float(0.0, 5.0), take=Float(0.2, 1.0), stop=Float(0.3, 2.0), max_hold=Int(5, 480))

    def warmup(self, params):
        return params['lookback'] + params['vol_lookback'] + 1

    def signals(self, params, data):
        bars = data.bars(params['symbol'], params['interval'], 'perp').data
        c, L, n = bars[:, 4], params['lookback'], params['vol_lookback']
        move = X.lagged_return(c, L)
        sd = np.r_[np.full(L, np.nan), X.bar_vol(c, n)[:-L]]              # before the move
        usual = np.r_[np.full(L, np.nan), X.rolling_sum(bars[:, 5], n)[:-L]] / n * L
        size = np.abs(move)
        with np.errstate(invalid='ignore'):
            on = ((size >= params['min_move']) & (size >= params['entry_z'] * sd * np.sqrt(L))
                  & (X.rolling_sum(bars[:, 5], L) >= params['volume_mult'] * usual))
        side = np.where(on, -np.sign(move), 0)
        take, stop = params['take'], params['stop']

        def exit_at(i, s, last):
            gain = s * (c[i + 1:last + 1] / c[i] - 1)
            return X.first((gain >= take * size[i]) | (gain <= -stop * size[i]), i + 1)
        return self.sized(params, side, sd, params['max_hold'], exit_at)
