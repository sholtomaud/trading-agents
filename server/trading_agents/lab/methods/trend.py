"""The vendored trend + volatility target engine (vendor/velez_research/realdata/trend_gate.py).

Daily spot bars, long or cash, no leverage, so no funding. Parameters: `symbol` and the 9-gene
`genome` (5 lookback weights, threshold, steepness, volatility target, rebalance band). Sampling
and mutation follow the vendored search: N(0, 1) genomes, N(0, 0.3) added to 20% of the genes,
kept within +/-GENOME_BOUND. Fee and slippage per side go to the engine as one cost rate.
"""
from __future__ import annotations

import numpy as np

from .. import metrics as _metrics
from ..types import Costs, Window
from ..vendored import path as vendor_path
from ..vendored import trend_gate as _tg
from .base import Evaluation, Method, Needs, ms

GL = 9
GENOME_BOUND = 8.0


class Trend(Method):
    family = 'trend'
    vendored = (vendor_path('realdata', 'trend_gate.py'), vendor_path('realdata', 'velez_gate.py'))

    def needs(self, params):
        return Needs(bars=((params['symbol'], '1d', 'spot'),))

    def sample(self, rng):
        return dict(symbol=self.universe[int(rng.integers(len(self.universe)))],
                    genome=[float(x) for x in np.clip(rng.normal(0, 1, GL), -GENOME_BOUND, GENOME_BOUND)])

    def mutate(self, params, rng, strength=1.0):
        g = np.array(params['genome'], dtype=float)
        g = g + (rng.random(GL) < min(1.0, 0.2 * strength)) * rng.normal(0, 0.3 * strength, GL)
        return dict(params, genome=[float(x) for x in np.clip(g, -GENOME_BOUND, GENOME_BOUND)])

    def check(self, params):
        if set(params) != {'symbol', 'genome'}:
            raise ValueError(f'trend: parameters {sorted(params)} are not genome, symbol')
        if params['symbol'] not in self.universe:
            raise ValueError('trend: symbol outside the universe')
        g = np.asarray(params['genome'], dtype=float)
        if g.shape != (GL,) or not np.all(np.isfinite(g)) or np.abs(g).max() > GENOME_BOUND:
            raise ValueError('trend: genome must be 9 finite genes within the bounds')

    def evaluate(self, params, data, window: Window, costs: Costs) -> Evaluation:
        tg = _tg()
        bars = data.bars(params['symbol'], '1d', 'spot').data
        T, C = np.ascontiguousarray(bars[:, 0]), np.ascontiguousarray(bars[:, 4])
        a = int(np.searchsorted(T, ms(window.start)))
        b = int(np.searchsorted(T, ms(window.end))) - 1          # last whole day in the window
        if a < tg.WARMUP:
            raise ValueError(f'trend: {window.start} leaves fewer than {tg.WARMUP} days of history')
        if b <= a:
            raise ValueError(f'trend: fewer than two days in {window}')
        fee = (costs.fee + costs.slippage) * costs.scale
        run = tg.to_run(params['genome'], T, C, a, b, self.family, '', window.kind, None, fee=fee)
        m = _metrics.summarise(run['equity'], run['trades'], C[a:b + 1], costs)
        return Evaluation(self.family, params, window, run['equity'], run['trades'], m, run['benchmark'],
                          dict(run['config'], symbol=params['symbol']))

    def behaviour(self, ev):
        from .base import describe
        days = max(len(ev.equity) - 1, 1)
        exposure, pos, k = [], 0.0, 0
        dates = [p[0] for p in ev.equity]
        for d in dates:                             # exposure held over each day, from the rebalances
            while k < len(ev.trades) and ev.trades[k]['entry_time'][:10] <= d:
                pos = ev.trades[k]['exposure_after']
                k += 1
            exposure.append(pos)
        net = float(np.mean(exposure[:-1])) if len(exposure) > 1 else 0.0
        mean_eq = float(np.mean(_metrics.values(ev.equity)))
        traded = sum(t['notional'] for t in ev.trades)
        hold = days * 24 / max(len(ev.trades), 1) if net > 0 else 0.0
        return describe(hold, traded / mean_eq / days, net, 1.0 if net > 0 else 0.5)
