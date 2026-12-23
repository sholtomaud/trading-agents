"""Lead-lag on one perpetual: follow bitcoin's move into a coin that has not caught up yet.

The leader is BTCUSDT (ETHUSDT when the coin traded is BTCUSDT). At each bar's close (1 to 30 minute bars):

    beta    slope of the coin's one-bar returns on the leader's over the beta_lookback bars before those of `lookback`,
            in [0, 3]: the move being judged must not set its own yardstick
    gap     beta x the leader's return over `lookback` bars - the coin's return over them
    flat:   |leader's return| >= lead_move and the gap is at least `gap` (the parameter) in that direction
            -> open the coin in that direction (longs only when direction = 'long')
    open:   exit when the gap left is at most close_gap of what it was, when the position is down by `stop`,
            or after max_hold bars
    size:   notional = equity x min(max_lev, vol_target / realised vol of the last vol_lookback returns)

A bar the leader did not trade opens nothing. Costs, funding and fills: intraday.py.
"""
from __future__ import annotations

import numpy as np

from . import intraday as X
from .base import Float, Int, Needs


class LeadLag(X.IntradayMethod):
    family = 'lead_lag'
    space = dict(X.IntradayMethod.common, lookback=Int(1, 30), beta_lookback=Int(120, 720), gap=Float(0.002, 0.02),
                 lead_move=Float(0.002, 0.03), close_gap=Float(0.0, 0.8), stop=Float(0.003, 0.03), max_hold=Int(2, 240))

    @staticmethod
    def leader(symbol: str) -> str:
        return 'ETHUSDT' if symbol == 'BTCUSDT' else 'BTCUSDT'

    def needs(self, params):
        s, i = params['symbol'], params['interval']
        return Needs(bars=((s, i, 'perp'), (self.leader(s), i, 'perp')), funding=(s,))

    def warmup(self, params):
        return max(params['beta_lookback'] + params['lookback'], params['vol_lookback']) + 1

    def signals(self, params, data):
        s, iv, L, n = params['symbol'], params['interval'], params['lookback'], params['beta_lookback']
        bars, lead = data.bars(s, iv, 'perp').data, data.bars(self.leader(s), iv, 'perp').data
        c, t = bars[:, 4], bars[:, 0]
        k = np.searchsorted(lead[:, 0], t, side='right') - 1              # the leader's newest bar by then
        known = k >= 0
        b = np.where(known, lead[np.maximum(k, 0), 4], lead[0, 1])        # flat before its first bar
        fresh = known & (lead[np.maximum(k, 0), 0] == t)
        x, y = np.r_[0.0, np.diff(np.log(b))], np.r_[0.0, np.diff(np.log(c))]
        mx, my = X.rolling_sum(x, n) / n, X.rolling_sum(y, n) / n
        var = X.rolling_sum(x * x, n) / n - mx * mx
        with np.errstate(invalid='ignore', divide='ignore'):
            beta = np.clip(np.where(var > 1e-14, (X.rolling_sum(x * y, n) / n - mx * my) / var, np.nan), 0.0, 3.0)
            beta = np.r_[np.full(L, np.nan), beta[:-L]]
            r = X.lagged_return(b, L)
            gap = beta * r - X.lagged_return(c, L)
            on = fresh & (np.abs(r) >= params['lead_move']) & (np.sign(r) * gap >= params['gap'])
        side = np.where(on, np.sign(r), 0)
        close, stop = params['close_gap'], params['stop']

        def exit_at(i, s, last):
            own = c[i + 1:last + 1] / c[i] - 1
            left = s * (gap[i] + beta[i] * (b[i + 1:last + 1] / b[i] - 1) - own)
            return X.first((left <= close * abs(gap[i])) | (s * own <= -stop), i + 1)
        return self.sized(params, side, X.bar_vol(c, params['vol_lookback']), params['max_hold'], exit_at)
