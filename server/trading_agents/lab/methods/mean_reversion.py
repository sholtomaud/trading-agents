"""Mean reversion on one perpetual: fade large z-scores of price against its rolling mean.

At each bar's close (1h or 4h bars):

    z = (close - mean(close, lookback)) / std(close, lookback)       (both include this bar)
    flat:   z <= -entry_z  -> long;  z >= entry_z -> short (unless direction = 'long')
            with regime = 'flat', only while |close / close[regime_lookback bars ago] - 1| < regime_threshold
    long:   exit when z >= -exit_z or after max_hold bars;  short: z <= exit_z or max_hold
    size:   notional = equity x min(max_lev, vol_target / realised vol of the last vol_lookback returns)

Fees, slippage and funding are charged by the simulator (simulator.py).
"""
from __future__ import annotations

import numpy as np

from . import simulator as S
from .base import Choice, Float, Int
from .perp import PerpMethod


class MeanReversion(PerpMethod):
    family = 'mean_reversion'
    space = dict(interval=Choice(('1h', '4h')), lookback=Int(12, 240), entry_z=Float(1.0, 3.5),
                 exit_z=Float(0.0, 1.0), max_hold=Int(4, 240), vol_lookback=Int(24, 240),
                 vol_target=Float(0.1, 1.0), max_lev=Float(0.25, 3.0), regime=Choice(('none', 'flat')),
                 regime_lookback=Int(24, 480), regime_threshold=Float(0.02, 0.3), direction=Choice(('both', 'long')))

    def warmup(self, params):
        n = max(params['lookback'], params['vol_lookback'] + 1)
        return max(n, params['regime_lookback'] + 1) if params['regime'] == 'flat' else n

    def decider(self, params, bars, bar_ms):
        c = bars[:, 4]
        L = params['lookback']
        sd = S.rolling_std(c, L)
        with np.errstate(divide='ignore', invalid='ignore'):
            z = (c - S.rolling_mean(c, L)) / sd
        z[~(sd > 0)] = np.nan
        vol = S.realised_vol(c, params['vol_lookback'], bar_ms)
        R = params['regime_lookback']
        drift = np.full(len(c), np.nan)
        drift[R:] = c[R:] / c[:-R] - 1
        entry, exit_, both = params['entry_z'], params['exit_z'], params['direction'] == 'both'
        flat_only = params['regime'] == 'flat'
        thr, hold = params['regime_threshold'], params['max_hold']
        target, lev = params['vol_target'], params['max_lev']

        def decide(i, side, held):
            zi = z[i]
            if side == 0:
                if not np.isfinite(zi) or (flat_only and not abs(drift[i]) < thr):
                    return None
                if zi <= -entry:
                    return 1, S.vol_size(vol[i], target, lev)
                if both and zi >= entry:
                    return -1, S.vol_size(vol[i], target, lev)
                return None
            if held >= hold or (side > 0 and not zi < -exit_) or (side < 0 and not zi > exit_):
                return 0, 0.0
            return None
        return decide
