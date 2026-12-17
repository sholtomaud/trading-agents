"""The vendored velez_gate genome engine (vendor/velez_research/realdata/velez_gate.py) as a plug-in.

Hourly bars (the vendored module is imported once with VELEZ_BAR=1h), long/short with leverage, a
small evolved network over the 10 base inputs plus any of the 'flow', 'funding', 'cross' and
'slow' input groups. Parameters:

    symbol, cross     traded market and the 'cross' reference market (spot bars)
    features          'base', 'all' or a comma list of the input groups
    lev               leverage, 1 to 5
    genome            the network weights and 4 trading parameters (vendored layout)

`sample` and `mutate` follow the vendored search (`run_gate`): new genomes are N(0, 1) with the
extra inputs' weights starting at zero (NEAT-style), and a mutation adds N(0, 0.3) to 15% of the
genes. Mutation can also switch an input group on (its weights start at zero) or off, or change the
leverage. Genes are kept within +/-GENOME_BOUND.

The engine charges fee and slippage per side but no funding. When `costs.funding` is set, funding
on the open position is charged afterwards from the trade log at each print (a long pays a positive
rate); it is subtracted from the daily marks and reported per trade, but does not feed back into
the engine's position sizing. The golden forward run is reproduced with `funding=False`.
"""
from __future__ import annotations

import os
import tempfile
import threading

import numpy as np

from ..types import Costs, Window
from ..vendored import path as vendor_path
from ..vendored import velez_gate as _vg
from .base import (DAY_MS, HOUR_MS, Choice, Evaluation, MarketData, Method, Needs, ms, parse_time)
from .. import metrics as _metrics

GROUPS = ('flow', 'funding', 'cross', 'slow')          # build_features' order
WIDTH = {'flow': 3, 'funding': 2, 'cross': 3, 'slow': 3}
LEVERAGE = (1.0, 2.0, 3.0, 5.0)
GENOME_BOUND = 8.0
_DATA_LOCK = threading.Lock()


def groups(features: str) -> list[str]:
    names = _vg().feature_names(features)
    bad = [n for n in names if n not in GROUPS]
    if bad:
        raise ValueError(f'velez_gate: input groups {bad} are not supported in the lab')
    return [g for g in GROUPS if g in names]


def canonical(names) -> str:
    names = [g for g in GROUPS if g in names]
    return 'all' if names == list(GROUPS) else ','.join(names) or 'base'


def _offset(names, group):
    """Index of the group's first input row in the genome's input-weight block."""
    vg = _vg()
    return vg.NB + sum(WIDTH[g] for g in GROUPS if g in names and GROUPS.index(g) < GROUPS.index(group))


class VelezGate(Method):
    family = 'velez_gate'
    interval = '1h'
    vendored = (vendor_path('realdata', 'velez_gate.py'),)

    def needs(self, params):
        bars = [(params['symbol'], '1h', 'spot')]
        if 'cross' in groups(params['features']):
            bars.append((params['cross'], '1h', 'spot'))
        return Needs(bars=tuple(bars), funding=(params['symbol'],))

    # ------------------------------------------------------------------ search

    def sample(self, rng):
        vg = _vg()
        names = [g for g in GROUPS if rng.random() < 0.5]
        sym = self.universe[int(rng.integers(len(self.universe)))]
        others = [s for s in self.universe if s != sym] or [sym]
        cross = others[int(rng.integers(len(others)))]
        base = rng.normal(0, 1, vg.genome_len(0))
        nx = sum(WIDTH[g] for g in names)
        genome = np.insert(base, [vg.NB * vg.NH] * (nx * vg.NH), 0.0)
        lev = LEVERAGE[int(rng.integers(len(LEVERAGE)))]
        return dict(symbol=sym, cross=cross, features=canonical(names), lev=lev,
                    genome=[float(x) for x in np.clip(genome, -GENOME_BOUND, GENOME_BOUND)])

    def mutate(self, params, rng, strength=1.0):
        vg = _vg()
        g = np.array(params['genome'], dtype=float)
        names = groups(params['features'])
        if rng.random() < min(1.0, 0.1 * strength):
            grp = GROUPS[int(rng.integers(len(GROUPS)))]
            at = _offset(names, grp) * vg.NH
            if grp in names:
                g = np.delete(g, np.s_[at:at + WIDTH[grp] * vg.NH])
                names = [n for n in names if n != grp]
            else:
                g = np.insert(g, [at] * (WIDTH[grp] * vg.NH), 0.0)
                names = [n for n in GROUPS if n in names or n == grp]
        g = g + (rng.random(len(g)) < min(1.0, 0.15 * strength)) * rng.normal(0, 0.3 * strength, len(g))
        lev = Choice(LEVERAGE).mutate(float(params['lev']), rng, 0.3 * strength)
        out = dict(params, features=canonical(names), lev=lev,
                   genome=[float(x) for x in np.clip(g, -GENOME_BOUND, GENOME_BOUND)])
        if len(self.universe) > 1 and rng.random() < 0.05 * strength:
            out['cross'] = self.universe[int(rng.integers(len(self.universe)))]
        return out

    def check(self, params):
        vg = _vg()
        want = {'symbol', 'cross', 'features', 'lev', 'genome'}
        if set(params) != want:
            raise ValueError(f'velez_gate: parameters {sorted(params)} are not {sorted(want)}')
        if params['symbol'] not in self.universe or params['cross'] not in self.universe:
            raise ValueError('velez_gate: symbol outside the universe')
        names = groups(params['features'])
        if not (1.0 <= float(params['lev']) <= 5.0):
            raise ValueError(f"velez_gate: leverage {params['lev']} outside 1..5")
        g = np.asarray(params['genome'], dtype=float)
        if g.shape != (vg.genome_len(sum(WIDTH[n] for n in names)),):
            raise ValueError(f'velez_gate: genome of {g.size} genes does not fit inputs {names}')
        if not np.all(np.isfinite(g)) or np.abs(g).max() > GENOME_BOUND:
            raise ValueError('velez_gate: gene outside the bounds')

    # ------------------------------------------------------------------ evaluation

    def _prepare(self, params, data: MarketData):
        vg = _vg()
        btc = data.bars(params['symbol'], '1h', 'spot').data
        names = groups(params['features'])
        with _DATA_LOCK, tempfile.TemporaryDirectory(prefix='lab-velez-') as tmp:
            # build_features reads the cross market and funding from files under DATA; 1h bars
            # resample to themselves (velez_gate.resample of whole hours), so they go in as they are.
            if 'cross' in names:
                np.save(os.path.join(tmp, f'{vg.CROSS.lower()}_5m.npy'), data.bars(params['cross'], '1h', 'spot').data)
            if 'funding' in names:
                np.save(os.path.join(tmp, f'{vg.SYMBOL.lower()}_funding.npy'), data.funding(params['symbol']).data)
            old, vg.DATA = vg.DATA, tmp
            try:
                return vg.prepare(params['features'], btc)
            finally:
                vg.DATA = old

    def evaluate(self, params, data, window: Window, costs: Costs) -> Evaluation:
        vg = _vg()
        T, C, REG, X, labels, start = self._prepare(params, data)
        a = int(np.searchsorted(T, ms(window.start)))
        e = int(np.searchsorted(T, ms(window.end)))
        days = (e - a) // vg.DAY
        if days < 1:
            raise ValueError(f'velez_gate: no whole day of bars in {window}')
        if a < start:
            raise ValueError(f'velez_gate: {window.start} leaves too little history to warm up the inputs')
        b = a + days * vg.DAY
        fee, slip = costs.fee * costs.scale, costs.slippage * costs.scale
        run = vg.to_run(params['genome'], T, C, REG, X, a, b, fee, slip, float(params['lev']), self.family, '',
                        window.kind, dict(features=params['features'], symbol=params['symbol']), None)
        equity, trades = run['equity'], run['trades']
        extra = {}
        if costs.funding:
            equity, trades = self._charge_funding(equity, trades, T, C, b, data.funding(params['symbol']).data)
            extra['funding_after_engine'] = True
        bench = run['benchmark']['equity']
        # to_run keeps one point per date, so its first point is the first day's close, not the
        # starting capital; the metrics put the capital back in front so the first day counts.
        cap = run['start_capital']
        m = _metrics.summarise([cap] + [p[1] for p in equity], trades, [cap] + [p[1] for p in bench], costs)
        return Evaluation(self.family, params, window, equity, trades, m, run['benchmark'], run['config'], extra)

    def _charge_funding(self, equity, trades, T, C, b, prints):
        close_t = T + HOUR_MS
        end = close_t[b - 1]
        paid_at = []                   # (print time, amount paid)
        out = []
        for t in trades:
            side = 1 if t['side'] == 'long' else -1
            a_ms = parse_time(t['entry_time']) + HOUR_MS          # filled at the close of the entry bar
            b_ms = parse_time(t['exit_time']) + HOUR_MS if t['exit_time'] else end
            sel = prints[(prints[:, 0] > a_ms) & (prints[:, 0] <= b_ms)]
            total = 0.0
            for tf, rate in sel:
                i = int(np.searchsorted(close_t, tf, side='right')) - 1   # last close at or before the print
                amount = side * t['notional'] * float(C[i] / t['entry_price']) * float(rate)
                paid_at.append((tf, amount))
                total += amount
            out.append(dict(t, funding=round(total, 2)))
        paid_at.sort()
        times = np.array([p[0] for p in paid_at]) if paid_at else np.zeros(0)
        cum = np.cumsum([p[1] for p in paid_at]) if paid_at else np.zeros(0)
        marks = []
        for d, v in equity:
            k = int(np.searchsorted(times, ms_day_end(d), side='right'))
            marks.append([d, round(max(v - (float(cum[k - 1]) if k else 0.0), 0.0), 2)])
        marks[0] = list(equity[0])
        return marks, out


def ms_day_end(day: str) -> float:
    return parse_time(day) + DAY_MS
