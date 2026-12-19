"""Channel breakout on one perpetual (Donchian), with an ATR trailing stop and a volatility-targeted size.

At each bar's close (1h, 4h or 1d bars):

    flat:   close > highest high of the previous entry_n bars -> long
            close < lowest low of the previous entry_n bars   -> short (unless direction = 'long')
    long:   exit when close < lowest low of the previous exit_n bars, or
            close < highest close since entry - atr_stop x ATR(atr_n)          (short: the mirror image)
    size:   notional = equity x min(max_lev, vol_target / realised vol of the last vol_lookback returns)

ATR is the mean true range of the last atr_n bars including this one. Fees, slippage and funding are
charged by the simulator (simulator.py).
"""
from __future__ import annotations

import numpy as np

from . import simulator as S
from .base import Choice, Float, Int
from .perp import PerpMethod


def _prior(x, n, fn):
    """out[i] = fn(x[i-n .. i-1]): the channel of the n bars before i."""
    out = np.full(len(x), np.nan)
    if len(x) > n:
        out[n:] = fn(np.lib.stride_tricks.sliding_window_view(x, n), axis=1)[:-1]
    return out


class Breakout(PerpMethod):
    family = 'breakout'
    space = dict(interval=Choice(('1h', '4h', '1d')), entry_n=Int(10, 200), exit_n=Int(5, 200), atr_n=Int(5, 50),
                 atr_stop=Float(1.0, 6.0), vol_lookback=Int(10, 240), vol_target=Float(0.1, 1.0),
                 max_lev=Float(0.25, 3.0), direction=Choice(('both', 'long')))

    def repair(self, params):
        if params['exit_n'] > params['entry_n']:
            params = dict(params, exit_n=params['entry_n'])
        return params

    def warmup(self, params):
        return max(params['entry_n'] + 1, params['atr_n'] + 1, params['vol_lookback'] + 1)

    def decider(self, params, bars, bar_ms):
        h, l, c = bars[:, 2], bars[:, 3], bars[:, 4]
        hi_in, lo_in = _prior(h, params['entry_n'], np.max), _prior(l, params['entry_n'], np.min)
        hi_out, lo_out = _prior(h, params['exit_n'], np.max), _prior(l, params['exit_n'], np.min)
        prev = np.r_[np.nan, c[:-1]]
        tr = np.fmax(h - l, np.fmax(np.abs(h - prev), np.abs(l - prev)))
        atr = S.rolling_mean(tr, params['atr_n'])
        vol = S.realised_vol(c, params['vol_lookback'], bar_ms)
        k, both = params['atr_stop'], params['direction'] == 'both'
        target, lev = params['vol_target'], params['max_lev']
        state = {'extreme': 0.0}

        def decide(i, side, held):
            ci = c[i]
            if side == 0:
                if ci > hi_in[i]:
                    state['extreme'] = ci
                    return 1, S.vol_size(vol[i], target, lev)
                if both and ci < lo_in[i]:
                    state['extreme'] = ci
                    return -1, S.vol_size(vol[i], target, lev)
                return None
            if side > 0:
                state['extreme'] = max(state['extreme'], ci)
                if ci < lo_out[i] or ci < state['extreme'] - k * atr[i]:
                    return 0, 0.0
            else:
                state['extreme'] = min(state['extreme'], ci)
                if ci > hi_out[i] or ci > state['extreme'] + k * atr[i]:
                    return 0, 0.0
            return None
        return decide
