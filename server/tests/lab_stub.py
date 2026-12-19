"""A stub method family for the rooms tests: no market data, numbers made from its parameters.

Plumbing only (AGENTS.md): nothing it produces is a return or a Sharpe of any market. `x` sets how
well a candidate scores on every window; `test_x`, if given, overrides it on the test window so a
test can make the gate pass or fail on purpose.
"""
import contextlib
import datetime as dt

import numpy as np

from trading_agents.lab import methods
from trading_agents.lab import metrics as M
from trading_agents.lab.methods.base import CAPITAL, Evaluation, Method, Needs, describe


class Stub(Method):
    family = 'stub'

    def needs(self, params):
        return Needs()

    def sample(self, rng):
        return {'x': float(rng.uniform(-1, 1)), 'trades': int(rng.integers(0, 80))}

    def mutate(self, params, rng, strength=1.0):
        return dict(params, x=float(np.clip(params['x'] + rng.normal(0, 0.2 * strength), -1, 1)))

    def check(self, params):
        if not -1 <= params.get('x', 99) <= 1:
            raise ValueError('stub: x outside -1..1')

    def evaluate(self, params, data, window, costs):
        x = params.get('test_x', params['x']) if window.kind == 'test' else params['x']
        days = (window.end - window.start).days
        rng = np.random.default_rng(int((x + 2) * 1e6) + days)
        r = rng.normal(x * 0.004, 0.01, days)
        eq = CAPITAL * np.exp(np.cumsum(r))
        dates = [(window.start + dt.timedelta(days=i)).isoformat() for i in range(days + 1)]
        equity = [[dates[0], CAPITAL]] + [[d, float(v)] for d, v in zip(dates[1:], eq)]
        trades = [dict(entry_time=dates[0], exit_time=dates[1], side='long', notional=CAPITAL, fee=1.0, pnl=0.0)
                  for _ in range(int(params.get('trades', 40)))]
        bh = [CAPITAL] * (days + 1)
        m = M.summarise(equity, trades, bh, costs)
        return Evaluation(self.family, params, window, equity, trades, m)

    def behaviour(self, ev):
        x = ev.params['x']
        return describe(abs(x) * 100, abs(x), x, (x + 1) / 2)


@contextlib.contextmanager
def registered():
    methods.REGISTRY['stub'] = Stub
    try:
        yield
    finally:
        methods.REGISTRY.pop('stub', None)
