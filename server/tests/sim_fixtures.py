"""A small made-up price history for the simulation tests: mechanics only, never evidence (AGENTS.md)."""
import datetime as dt
import functools

import numpy as np

from trading_agents.sims.market import DAY_MS, HOUR_MS, History, day_ms
from trading_agents.sims.plan import SimPlan

FIRST = dt.date(2024, 1, 1)


@functools.lru_cache(maxsize=None)
def history(days=260, symbols=('BTCUSDT', 'ETHUSDT', 'SOLUSDT'), seed=5):
    rng = np.random.default_rng(seed)
    t = day_ms(FIRST) + np.arange(days * 24) * HOUR_MS
    bars, funding = {}, {}
    for k, s in enumerate(symbols):
        c = 1000.0 * (k + 1) * np.exp(np.cumsum(rng.normal(0, 0.006, len(t))))
        o = np.r_[c[0], c[:-1]]
        v = rng.uniform(10, 20, len(t))
        spot = np.column_stack([t, o, np.maximum(o, c) * 1.001, np.minimum(o, c) * 0.999, c, v, v * 0.5])
        perp = spot.copy()
        perp[:, 1:5] *= 1.0005
        bars[s, 'spot'], bars[s, 'perp'] = spot, perp
        ft = day_ms(FIRST) + np.arange(days * 3) * (DAY_MS // 3)
        funding[s] = np.column_stack([ft, np.full(len(ft), 1e-4)])
    return History(tuple(symbols), FIRST, bars, funding)


def plan(**kw):
    base = dict(days=40, agents_per_room=2, warmup_days=235, train_days=60, validation_days=40, test_days=40,
                generation_days=10)
    base.update(kw)
    return SimPlan(**base)
