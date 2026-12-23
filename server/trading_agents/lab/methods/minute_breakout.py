"""Minute-bar breakout on one perpetual: join a move out of a range when aggressive orders are behind it.

At each bar's close (1 to 30 minute bars):

    range   highest high and lowest low of the previous entry_n bars; its width over the close is at least min_range
    flat:   close above the range, and takers bought at least 0.5 + flow of the volume of the last flow_n bars
            -> long; close below it, and takers sold as much -> short (unless direction = 'long')
    open:   exit when price has come back stop x the range's width (at entry) from its best close since entry, or
            after max_hold bars
    size:   notional = equity x min(max_lev, vol_target / realised vol of the last vol_lookback returns)

Costs, funding and fills: intraday.py.
"""
from __future__ import annotations

import numpy as np

from . import intraday as X
from .base import Float, Int


class MinuteBreakout(X.IntradayMethod):
    family = 'minute_breakout'
    space = dict(X.IntradayMethod.common, entry_n=Int(20, 720), min_range=Float(0.003, 0.05), flow_n=Int(3, 60),
                 flow=Float(0.0, 0.15), stop=Float(0.2, 1.5), max_hold=Int(10, 960))

    def warmup(self, params):
        return max(params['entry_n'], params['vol_lookback'], params['flow_n']) + 1

    def signals(self, params, data):
        bars = data.bars(params['symbol'], params['interval'], 'perp').data
        c = bars[:, 4]
        hi, lo = X.prior_max(bars[:, 2], params['entry_n']), X.prior_min(bars[:, 3], params['entry_n'])
        width = hi - lo
        with np.errstate(invalid='ignore', divide='ignore'):
            bought = X.rolling_sum(bars[:, 6], params['flow_n']) / X.rolling_sum(bars[:, 5], params['flow_n'])
            wide = width / c >= params['min_range']
            up = wide & (c > hi) & (bought >= 0.5 + params['flow'])
            down = wide & (c < lo) & (bought <= 0.5 - params['flow'])
        side = up.astype(np.int8) - down.astype(np.int8)
        stop = params['stop']

        def exit_at(i, s, last):
            path = s * c[i:last + 1]
            return X.first((np.maximum.accumulate(path) - path)[1:] > stop * width[i], i + 1)
        return self.sized(params, side, X.bar_vol(c, params['vol_lookback']), params['max_hold'], exit_at)
