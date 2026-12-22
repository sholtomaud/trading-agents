"""Forward replay of a frozen strategy (docs/rooms-plan.md, Amendment 2, rule 1): a job function.

`replay` runs a strategy's frozen family and parameters on archive data from its data cut-off to
the latest complete day, with full costs, through the same Method API the lab's windows use, and
returns its daily equity and buy-and-hold benchmark. It is a pure function of the archive: the same
data gives the same curve, and a longer archive only adds days at the end. Evaluations see the
history before the cut-off for their indicators to warm up, but trade only from the cut-off.

Before the first complete forward day there is nothing to show: `{'warming': reason, 'equity': []}`.
Data the archive does not have is reported as `missing`; a failed evaluation as `error`.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from . import methods
from .methods.base import CAPITAL
from .types import Costs, Window
from .work import load


def _with_capital(points: list, capital: float) -> list:
    """velez_gate's run starts at the first day's close: put the capital in front, the day before."""
    if not points:
        return points
    first = dt.date.fromisoformat(points[0][0])
    return [[(first - dt.timedelta(days=1)).isoformat(), capital]] + [list(p) for p in points]


def replay(family: str, universe: list[str], params: dict, start: str, end: str, data: dict[str, Any],
           costs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Daily equity of `params` traded over [start, end) (ISO dates, end exclusive) with full costs."""
    method = methods.get(family, tuple(universe))
    c = Costs(**(costs or {}))
    if c.scale < 1.0:
        raise ValueError('costs.scale below 1 would understate costs')
    try:
        method.check(params)
        md, missing = load(method.needs(params), dict(data, end=end))
    except (ValueError, KeyError, TypeError) as e:
        return {'error': f'{type(e).__name__}: {e}'}
    if missing:
        return {'missing': missing}
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if (b - a).days < 2:
        return {'warming': 'no complete forward day yet', 'equity': []}
    try:
        ev = method.evaluate(params, md, Window('forward', a, b), c)
    except ValueError as e:
        text = str(e)
        if 'fewer than two days' in text or 'no whole day' in text:
            return {'warming': text, 'equity': []}
        return {'error': f'ValueError: {text}'}
    except Exception as e:  # noqa: BLE001 - reported, never made up
        return {'error': f'{type(e).__name__}: {e}'}
    equity = [list(p) for p in ev.equity]
    bench = dict(ev.benchmark) if ev.benchmark else None
    if family == 'velez_gate':
        equity = _with_capital(equity, CAPITAL)
        if bench:
            bench['equity'] = _with_capital(bench['equity'], CAPITAL)
    return {'equity': equity, 'benchmark': bench, 'trades': len(ev.trades), 'code_hash': method.code_hash()}
