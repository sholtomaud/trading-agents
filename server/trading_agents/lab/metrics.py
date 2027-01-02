"""Performance metrics for lab evaluations, computed with the vendored report's functions.

Every evaluation reports its own numbers next to buy-and-hold of the same market over the same
window, net of the same costs (AGENTS.md, "Count your trials and show baselines"). The deflated
Sharpe ratio takes the number of trials and the variance of the daily Sharpe across them, which the
trial ledger supplies (`TrialLedger.count`, `TrialLedger.sharpe_variance`).
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np

from .types import Costs
from .vendored import report

CAPITAL = 10000.0


def values(equity) -> np.ndarray:
    """Equity values from [[date, value], ...] points or a plain sequence."""
    if len(equity) and isinstance(equity[0], (list, tuple)):
        return np.array([float(p[1]) for p in equity])
    return np.asarray(equity, dtype=float)


def daily_sharpe(v) -> float:
    """Non-annualised Sharpe of daily log returns: the statistic `deflated_sharpe` deflates."""
    v = values(v)
    r = np.log(np.maximum(v[1:], 1e-9) / np.maximum(v[:-1], 1e-9))
    return float(r.mean() / r.std()) if len(r) > 1 and r.std() > 0 else 0.0


def deflated_sharpe(v, n_trials: int, sharpe_variance: float) -> tuple[float, float]:
    """(probability the true Sharpe beats the best of n_trials no-edge tries, that luck Sharpe), daily units."""
    return report().deflated_sharpe(values(v), int(n_trials), float(sharpe_variance))


def chance_of_luck(v, tests: int) -> float:
    """The chance that the best of `tests` strategies with no edge has a Sharpe ratio as high as this equity's.

    One strategy's chance is the vendored deflated Sharpe's with no allowance for other tries (it takes fat tails
    and the length of the record into account); the best of several independent ones is luckier."""
    one = 1.0 - report().deflated_sharpe(values(v), 1, 0.0)[0]
    return float(1.0 - (1.0 - one) ** max(int(tests), 1))


def buy_and_hold(prices: Sequence[float], costs: Costs, capital: float = CAPITAL) -> list[float]:
    """Equity of buying `capital` of notional at the first price and selling at the last.

    Fee + slippage are charged per side on notional, as the lab's simulators charge them: on the
    entry notional when buying and on the exit value when selling, so a flat price loses exactly
    2 x (fee + slippage)."""
    p = np.asarray(prices, dtype=float)
    side = (costs.fee + costs.slippage) * costs.scale
    eq = [capital] + [capital * float(x / p[0]) - capital * side for x in p[1:]]
    eq[-1] -= capital * float(p[-1] / p[0]) * side
    return eq


def _core(v: np.ndarray) -> dict:
    rep = report()
    days = len(v) - 1
    ratio = v[-1] / v[0] if v[0] > 0 else 0.0
    return dict(sharpe=rep.sharpe(v) if days > 1 else 0.0,
                total_return=float(ratio - 1),
                cagr=float(ratio ** (365 / days) - 1) if ratio > 0 and days > 0 else -1.0,
                max_dd=rep.max_drawdown(v) if v.min() > 0 else 1.0)


def summarise(equity, trades: Iterable[dict] = (), benchmark_prices=None, costs: Costs | None = None,
              fees: float | None = None) -> dict:
    """Metrics of one evaluation. `equity` is daily marks (first point = starting capital)."""
    v = values(equity)
    m = _core(v)
    m['days'] = len(v) - 1
    m['sharpe_daily'] = daily_sharpe(v)
    trades = list(trades)
    m['trades'] = len(trades)
    closed = [t for t in trades if t.get('pnl') is not None]
    net = [float(t['pnl']) - float(t.get('funding') or 0.0) for t in closed]
    m['win_rate'] = sum(1 for x in net if x > 0) / len(net) if net else None
    m['fees'] = float(sum(float(t.get('fee') or 0.0) for t in trades)) if fees is None else float(fees)
    m['funding'] = float(sum(float(t.get('funding') or 0.0) for t in trades))
    if benchmark_prices is not None and len(benchmark_prices) > 1:
        bh = np.asarray(buy_and_hold(benchmark_prices, costs or Costs()))
        b = _core(bh)
        m.update(buy_and_hold_return=b['total_return'], buy_and_hold_sharpe=b['sharpe'], buy_and_hold_max_dd=b['max_dd'])
    for k, x in m.items():
        if isinstance(x, float) and not math.isfinite(x):
            m[k] = None
    return m
